#!/usr/bin/env python3
"""Sync PrestaShop customers + order stats into Postgres presta_users.

Standalone server script — copy to scheduled_tasks like dn_triso_users.py.

Cron example:
  0 */6 * * * /usr/bin/python3 dn_presta_users.py >> presta_users.log 2>&1
"""

from __future__ import annotations

import argparse
import os
import time
from datetime import datetime
from pathlib import Path

import pandas as pd
import psycopg2
import requests
from dotenv import load_dotenv
from psycopg2.extras import execute_values
from requests.auth import HTTPBasicAuth

DEFAULT_API_URL = "https://donna.pl/api"
DEFAULT_DB_NAME = "test_don"
TABLE_NAME = "presta_users"
PAGE_SIZE = 100

CREATE_TABLE_SQL = f"""
CREATE TABLE IF NOT EXISTS {TABLE_NAME} (
    customer_id BIGINT PRIMARY KEY,
    email TEXT,
    registration_date TIMESTAMP,
    first_order_date TIMESTAMP,
    last_order_date TIMESTAMP,
    total_ordered NUMERIC(18, 2) NOT NULL DEFAULT 0,
    order_count INTEGER NOT NULL DEFAULT 0,
    newsletter BOOLEAN NOT NULL DEFAULT FALSE,
    last_update TIMESTAMP  -- last sync from PrestaShop API into Postgres (same idea as synced_at on orders)
);
"""

ORDER_STATS_SQL = """
    SELECT
        id_customer,
        COUNT(*)::INTEGER AS order_count,
        ROUND(SUM(COALESCE(total_paid_tax_incl, total_paid, 0))::numeric, 2) AS total_ordered,
        MIN(date_add) AS first_order_date,
        MAX(date_add) AS last_order_date
    FROM presta_orders
    WHERE id_customer IS NOT NULL AND id_customer > 0
      AND valid = 1
    GROUP BY id_customer
"""


def resolve_env_file() -> Path:
    explicit = os.environ.get("ENV_FILE", "").strip()
    if explicit:
        return Path(explicit)

    script_dir = Path(__file__).resolve().parent
    candidates = [
        script_dir / ".env",
        Path("/home/ubuntu/Consulting_Platform/platform_edu/.env"),
        Path("/home/ubuntu/scheduled_tasks/.env"),
        script_dir.parent / "platform_edu" / ".env",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[-1]


def log(message: str) -> None:
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {message}", flush=True)


def connect(db_name: str):
    return psycopg2.connect(
        host=os.environ["DB_HOST"].strip("'"),
        user=os.environ.get("DB_USER", "mateuszkostrz"),
        password=os.environ["DB_PASSWORD"].strip("'"),
        port=int(os.environ.get("DB_PORT", "5432")),
        dbname=db_name,
    )


def newsletter_on(value: object) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes"}


def load_order_stats(db_name: str) -> pd.DataFrame:
    with connect(db_name) as conn:
        return pd.read_sql(ORDER_STATS_SQL, conn)


def fetch_customers_page(
    *,
    offset: int,
    limit: int,
    api_url: str,
    auth: HTTPBasicAuth,
    session: requests.Session,
) -> list[dict]:
    response = session.get(
        f"{api_url}/customers",
        auth=auth,
        params={
            "output_format": "JSON",
            "display": "[id,email,date_add,newsletter]",
            "sort": "[id_ASC]",
            "limit": f"{offset},{limit}",
        },
        timeout=120,
    )
    response.raise_for_status()
    return response.json().get("customers") or []


def fetch_all_customers(*, api_url: str, api_key: str) -> pd.DataFrame:
    auth = HTTPBasicAuth(api_key, "")
    rows: list[dict] = []
    offset = 0

    with requests.Session() as session:
        while True:
            batch = fetch_customers_page(
                offset=offset,
                limit=PAGE_SIZE,
                api_url=api_url,
                auth=auth,
                session=session,
            )
            if not batch:
                break
            rows.extend(batch)
            if len(batch) < PAGE_SIZE:
                break
            offset += PAGE_SIZE
            if offset % 2000 == 0:
                log(f"  … fetched {offset:,} customers from Presta API")

    if not rows:
        raise RuntimeError("No customers returned from PrestaShop API")

    frame = pd.DataFrame(rows)
    frame = frame.rename(columns={"id": "customer_id", "date_add": "registration_date"})
    frame["customer_id"] = frame["customer_id"].astype("Int64")
    frame["email"] = frame["email"].astype(str).str.strip().str.lower()
    frame["registration_date"] = pd.to_datetime(
        frame["registration_date"], errors="coerce"
    )
    frame["newsletter"] = frame["newsletter"].map(newsletter_on).fillna(False).astype(bool)
    return frame[["customer_id", "email", "registration_date", "newsletter"]]


def build_presta_users_frame(
    customers: pd.DataFrame,
    order_stats: pd.DataFrame,
) -> pd.DataFrame:
    stats = order_stats.rename(columns={"id_customer": "customer_id"})
    merged = customers.merge(stats, on="customer_id", how="left")
    merged["order_count"] = merged["order_count"].fillna(0).astype(int)
    merged["total_ordered"] = merged["total_ordered"].fillna(0)
    merged["first_order_date"] = pd.to_datetime(merged["first_order_date"], errors="coerce")
    merged["last_order_date"] = pd.to_datetime(merged["last_order_date"], errors="coerce")
    merged["last_update"] = pd.Timestamp.utcnow().tz_localize(None)
    merged["total_ordered"] = pd.to_numeric(merged["total_ordered"], errors="coerce").fillna(0)

    output = merged[
        [
            "customer_id",
            "email",
            "registration_date",
            "first_order_date",
            "last_order_date",
            "total_ordered",
            "order_count",
            "newsletter",
            "last_update",
        ]
    ].copy()
    return output.replace({pd.NaT: None})


def ensure_table(conn) -> None:
    with conn.cursor() as cur:
        cur.execute(CREATE_TABLE_SQL)


def upsert_presta_users(frame: pd.DataFrame, *, db_name: str, replace: bool = False) -> int:
    if frame.empty:
        return 0

    columns = list(frame.columns)
    update_columns = [col for col in columns if col != "customer_id"]
    set_clause = ", ".join(f"{col} = EXCLUDED.{col}" for col in update_columns)

    with connect(db_name) as conn:
        ensure_table(conn)
        with conn.cursor() as cur:
            if replace:
                cur.execute(f"TRUNCATE TABLE {TABLE_NAME}")
            rows = [tuple(row[col] for col in columns) for _, row in frame.iterrows()]
            sql = f"""
                INSERT INTO {TABLE_NAME} ({", ".join(columns)})
                VALUES %s
                ON CONFLICT (customer_id) DO UPDATE SET {set_clause}
            """
            execute_values(cur, sql, rows, page_size=500)
        conn.commit()

    return len(frame)


def prune_stale(active_ids: list[int], *, db_name: str) -> int:
    if not active_ids:
        return 0
    with connect(db_name) as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"DELETE FROM {TABLE_NAME} WHERE NOT (customer_id = ANY(%s))",
                (active_ids,),
            )
            deleted = cur.rowcount
        conn.commit()
    return deleted


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync PrestaShop customers into presta_users.")
    parser.add_argument("--db-name", default=os.environ.get("DB_NAME", DEFAULT_DB_NAME))
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Truncate presta_users before upsert.",
    )
    parser.add_argument(
        "--no-prune",
        action="store_true",
        help="Do not delete rows whose customer_id disappeared from Presta.",
    )
    parser.add_argument("--env-file", type=Path, default=None)
    args = parser.parse_args()

    env_file = args.env_file or resolve_env_file()
    if env_file.exists():
        load_dotenv(env_file)
        log(f"Loaded env from {env_file}")

    api_url = os.environ.get("PRESTASHOP_API_URL", DEFAULT_API_URL).strip().strip('"').rstrip("/")
    api_key = os.environ.get("PRESTASHOP_API_KEY", "").strip().strip('"')
    if not api_key:
        log("ERROR: PRESTASHOP_API_KEY is not set")
        return 1
    if not os.environ.get("DB_HOST", "").strip():
        log("ERROR: DB_HOST is not set")
        return 1

    started = time.time()
    try:
        log("Loading paid order stats from presta_orders...")
        order_stats = load_order_stats(args.db_name)
        log(f"  {len(order_stats):,} customers with at least one paid order")

        log("Fetching all customers from PrestaShop API...")
        customers = fetch_all_customers(api_url=api_url, api_key=api_key)
        log(f"  {len(customers):,} customers from API")

        frame = build_presta_users_frame(customers, order_stats)
        log(
            f"  newsletter=yes: {int(frame['newsletter'].sum()):,} | "
            f"never ordered: {int((frame['order_count'] == 0).sum()):,}"
        )

        count = upsert_presta_users(frame, db_name=args.db_name, replace=args.replace)
        log(f"Upserted {count:,} rows into {args.db_name}.{TABLE_NAME}")

        if not args.no_prune and not args.replace:
            active_ids = frame["customer_id"].astype(int).tolist()
            removed = prune_stale(active_ids, db_name=args.db_name)
            if removed:
                log(f"Pruned {removed:,} stale customer rows")

        with connect(args.db_name) as conn:
            with conn.cursor() as cur:
                cur.execute(f"SELECT COUNT(*) FROM {TABLE_NAME}")
                total = cur.fetchone()[0]
        log(f"Table total: {total:,} rows | sync took {time.time() - started:.1f}s")
    except Exception as exc:
        log(f"ERROR: {exc}")
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
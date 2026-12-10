#!/usr/bin/env python3
"""Sanity-check Presta warehouse sync (Postgres) and optional Brevo list #47.

Exits 0 if checks pass, 1 if any hard failure or stale data (use in cron/monitoring).

Examples:
  python check_presta_sync_health.py --env-file ../platform_edu/.env
  python check_presta_sync_health.py --max-age-hours 30 --check-brevo-list 47
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import psycopg2
import requests
from dotenv import load_dotenv

DEFAULT_DB_NAME = "test_don"
BREVO_API_BASE = "https://api.brevo.com/v3"
DEFAULT_BREVO_LIST_ID = 47

# Columns set by sync scripts (see dn_presta_* / sync_presta_detailed_orders).
TABLE_CHECKS = (
    ("presta_orders", "synced_at", "date_upd"),
    ("presta_detailed_orders", "synced_at", "order_date_upd"),
    ("presta_users", "last_update", None),
)


def resolve_env_file(explicit: Path | None) -> Path:
    if explicit:
        return explicit
    script_dir = Path(__file__).resolve().parent
    for candidate in (
        script_dir.parent / "platform_edu" / ".env",
        Path("/home/ubuntu/Consulting_Platform/platform_edu/.env"),
        Path("/home/ubuntu/scheduled_tasks/.env"),
    ):
        if candidate.exists():
            return candidate
    return script_dir.parent / "platform_edu" / ".env"


def log(msg: str) -> None:
    print(msg, flush=True)


def connect(db_name: str):
    return psycopg2.connect(
        host=os.environ["DB_HOST"].strip("'"),
        user=os.environ.get("DB_USER", "mateuszkostrz"),
        password=os.environ["DB_PASSWORD"].strip("'"),
        port=int(os.environ.get("DB_PORT", "5432")),
        dbname=db_name,
    )


def table_exists(cur, name: str) -> bool:
    cur.execute(
        """
        SELECT 1 FROM information_schema.tables
        WHERE table_schema = 'public' AND table_name = %s
        """,
        (name,),
    )
    return cur.fetchone() is not None


def column_exists(cur, table: str, column: str) -> bool:
    cur.execute(
        """
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = %s AND column_name = %s
        """,
        (table, column),
    )
    return cur.fetchone() is not None


def fetch_metric(cur, table: str, sync_col: str | None, shop_col: str | None) -> dict:
    parts = ["COUNT(*)::bigint AS rows"]
    if sync_col and column_exists(cur, table, sync_col):
        parts.append(f"MAX({sync_col}) AS sync_ts")
    else:
        parts.append("NULL::timestamp AS sync_ts")
    if shop_col and column_exists(cur, table, shop_col):
        parts.append(f"MAX({shop_col}) AS shop_ts")
    else:
        parts.append("NULL::timestamp AS shop_ts")

    cur.execute(f"SELECT {', '.join(parts)} FROM {table}")
    rows, sync_ts, shop_ts = cur.fetchone()
    return {
        "rows": int(rows or 0),
        "sync_ts": sync_ts,
        "shop_ts": shop_ts,
        "sync_col": sync_col if sync_col and column_exists(cur, table, sync_col) else None,
    }


def age_hours(ts: datetime | None, *, now: datetime) -> float | None:
    if ts is None:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    now_utc = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    return (now_utc - ts.astimezone(timezone.utc)).total_seconds() / 3600.0


def brevo_list_count(list_id: int) -> tuple[bool, int | None, str]:
    key = os.environ.get("BREVO_API_KEY", "").strip().strip('"')
    if not key:
        return False, None, "BREVO_API_KEY not set"
    try:
        response = requests.get(
            f"{BREVO_API_BASE}/contacts/lists/{list_id}",
            headers={"api-key": key, "accept": "application/json"},
            timeout=30,
        )
        if response.status_code != 200:
            return False, None, f"HTTP {response.status_code}: {response.text[:300]}"
        data = response.json()
        total = data.get("uniqueSubscribers")
        if total is None:
            total = data.get("totalSubscribers")
        return True, int(total) if total is not None else None, ""
    except requests.RequestException as exc:
        return False, None, str(exc)


def count_presta_users_all_emails(cur) -> int:
    """Match sync_presta_users_to_brevo --all-contacts."""
    cur.execute(
        """
        SELECT COUNT(DISTINCT LOWER(TRIM(email)))
        FROM presta_users
        WHERE email IS NOT NULL
          AND TRIM(email) <> ''
          AND POSITION('@' IN TRIM(email)) > 0
        """
    )
    return int(cur.fetchone()[0] or 0)


def main() -> int:
    parser = argparse.ArgumentParser(description="Check Presta Postgres sync freshness.")
    parser.add_argument("--env-file", type=Path, default=None)
    parser.add_argument("--db-name", default=os.environ.get("DB_NAME", DEFAULT_DB_NAME))
    parser.add_argument(
        "--max-age-hours",
        type=float,
        default=36.0,
        help="Fail if sync timestamp older than this (default 36h).",
    )
    parser.add_argument(
        "--check-brevo-list",
        type=int,
        default=None,
        metavar="LIST_ID",
        help=f"Compare Brevo list size (e.g. {DEFAULT_BREVO_LIST_ID}).",
    )
    parser.add_argument(
        "--brevo-tolerance-pct",
        type=float,
        default=5.0,
        help="Warn if Brevo count differs from DB eligible by more than this %% (not a hard fail).",
    )
    args = parser.parse_args()

    env_file = resolve_env_file(args.env_file)
    if env_file.exists():
        load_dotenv(env_file)
        log(f"Env: {env_file}")
    else:
        log(f"WARNING: env file missing: {env_file}")

    if not os.environ.get("DB_HOST", "").strip():
        log("FAIL: DB_HOST not set")
        return 1

    now = datetime.now(timezone.utc)
    hard_fail = False
    warnings: list[str] = []

    log("")
    log("=== Postgres (Presta tables) ===")
    try:
        with connect(args.db_name) as conn:
            with conn.cursor() as cur:
                for table, sync_col, shop_col in TABLE_CHECKS:
                    if not table_exists(cur, table):
                        log(f"FAIL  {table}: table missing")
                        hard_fail = True
                        continue

                    m = fetch_metric(cur, table, sync_col, shop_col)
                    sync_age = age_hours(m["sync_ts"], now=now)
                    shop_age = age_hours(m["shop_ts"], now=now)

                    sync_s = (
                        f"{m['sync_ts']} ({sync_age:.1f}h ago)"
                        if m["sync_ts"]
                        else "n/a (column missing or all NULL — run new sync code)"
                    )
                    shop_s = (
                        f"{m['shop_ts']} ({shop_age:.1f}h ago)"
                        if m["shop_ts"]
                        else "n/a"
                    )
                    log(f"OK    {table}: rows={m['rows']:,}")
                    log(f"      sync ({m['sync_col'] or '-'}): {sync_s}")
                    log(f"      shop max: {shop_s}")

                    if sync_col and m["sync_col"]:
                        if m["sync_ts"] is None:
                            warnings.append(f"{table}: no {sync_col} yet")
                        elif sync_age is not None and sync_age > args.max_age_hours:
                            log(
                                f"FAIL  {table}: {sync_col} older than "
                                f"{args.max_age_hours}h ({sync_age:.1f}h)"
                            )
                            hard_fail = True

                all_emails = count_presta_users_all_emails(cur)
                log("")
                log(f"DB contacts for Brevo list 47 (--all-contacts): {all_emails:,}")

    except psycopg2.Error as exc:
        log(f"FAIL: database error: {exc}")
        return 1

    list_id = args.check_brevo_list
    if list_id is not None:
        log("")
        log(f"=== Brevo list #{list_id} ===")
        ok, count, err = brevo_list_count(list_id)
        if not ok:
            log(f"WARN  Brevo: {err}")
            warnings.append(f"Brevo list {list_id}: {err}")
        else:
            log(f"OK    Brevo unique subscribers: {count:,}")
            try:
                with connect(args.db_name) as conn:
                    with conn.cursor() as cur:
                        db_expected = count_presta_users_all_emails(cur)
                if count is not None and db_expected > 0:
                    diff_pct = abs(count - db_expected) / db_expected * 100.0
                    log(f"      DB expected (all emails): {db_expected:,} (diff {diff_pct:.1f}%)")
                    if diff_pct > args.brevo_tolerance_pct:
                        warnings.append(
                            f"Brevo #{list_id} count {count} vs DB {db_expected} "
                            f"(>{args.brevo_tolerance_pct}% diff) — run sync with --all-contacts"
                        )
            except psycopg2.Error:
                pass

    log("")
    if warnings:
        log("Warnings:")
        for w in warnings:
            log(f"  - {w}")

    if hard_fail:
        log("")
        log("RESULT: FAIL")
        return 1

    log("")
    log("RESULT: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
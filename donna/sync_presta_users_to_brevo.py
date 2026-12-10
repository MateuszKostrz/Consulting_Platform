#!/usr/bin/env python3
"""Upload presta_users rows to a Brevo list with full column attributes."""

from __future__ import annotations

import argparse
import os
import time
from datetime import datetime
from pathlib import Path

DEFAULT_TIMEZONE = "Europe/Warsaw"

import pandas as pd
import psycopg2
import requests
from dotenv import load_dotenv

from dn_sync_brevo_lists import brevo_headers, clear_brevo_list, get_list_subscriber_count  # noqa: E402

BREVO_API_BASE = "https://api.brevo.com/v3"
DEFAULT_DB_NAME = "test_don"
DEFAULT_LIST_ID = 47
TABLE_NAME = "presta_users"
IMPORT_CHUNK_SIZE = 5000
IMPORT_PROCESS_TIMEOUT_SECONDS = 600

# Brevo contact attribute names (create matching custom attrs in Brevo if needed)
ATTR_CUSTOMER_ID = "PRESTA_CUSTOMER_ID"
ATTR_REGISTRATION_DATE = "REGISTRATION_DATE"
ATTR_FIRST_ORDER_DATE = "FIRST_ORDER_DATE"
ATTR_LAST_ORDER_DATE = "LAST_ORDER_DATE"
ATTR_TOTAL_ORDERED = "TOTAL_ORDERED"
ATTR_ORDER_COUNT = "ORDER_COUNT"
ATTR_NEWSLETTER = "NEWSLETTER"
ATTR_LAST_UPDATE = "PRESTA_LAST_UPDATE"
ATTR_DAYS_SINCE_REGISTRATION = "DAYS_SINCE_REGISTRATION"
ATTR_DAYS_SINCE_FIRST_ORDER = "DAYS_SINCE_FIRST_ORDER"
ATTR_DAYS_SINCE_LAST_ORDER = "DAYS_SINCE_LAST_ORDER"


def resolve_env_file() -> Path:
    script_dir = Path(__file__).resolve().parent
    candidates = [
        script_dir.parent / "platform_edu" / ".env",
        Path("/home/ubuntu/Consulting_Platform/platform_edu/.env"),
        Path("/home/ubuntu/scheduled_tasks/.env"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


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


def format_brevo_date(value: object) -> str | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if pd.isna(value):
        return None
    return pd.to_datetime(value).strftime("%Y-%m-%d")


def load_presta_users(
    *,
    db_name: str,
    purchased_within_years: float,
    newsletter_only: bool,
    all_contacts: bool,
    limit: int | None,
) -> pd.DataFrame:
    clauses = [
        "email IS NOT NULL",
        "TRIM(email) <> ''",
        "POSITION('@' IN TRIM(email)) > 0",
    ]
    params: tuple[float, ...] | None = None
    if not all_contacts:
        clauses.extend(
            [
                "order_count > 0",
                "last_order_date IS NOT NULL",
                "last_order_date >= (NOW() AT TIME ZONE 'UTC' - (%s * INTERVAL '1 year'))",
            ]
        )
        params = (purchased_within_years,)
    if newsletter_only:
        clauses.append("newsletter IS TRUE")

    # Same email can map to several Presta customer_ids; keep the row with orders/stats.
    if all_contacts:
        order_by = (
            "order_count DESC, last_order_date DESC NULLS LAST, "
            "total_ordered DESC, customer_id DESC"
        )
    else:
        order_by = "last_order_date DESC NULLS LAST"
    limit_sql = f"LIMIT {int(limit)}" if limit is not None else ""
    query = f"""
        SELECT
            customer_id,
            email,
            registration_date,
            first_order_date,
            last_order_date,
            total_ordered,
            order_count,
            newsletter,
            last_update
        FROM {TABLE_NAME}
        WHERE {' AND '.join(clauses)}
        ORDER BY {order_by}
        {limit_sql}
    """
    with connect(db_name) as conn:
        if params:
            frame = pd.read_sql(query, conn, params=params)
        else:
            frame = pd.read_sql(query, conn)

    frame["email"] = frame["email"].astype(str).str.strip().str.lower()
    frame = frame.drop_duplicates(subset=["email"], keep="first")
    return enrich_day_counts(frame)


def enrich_day_counts(
    frame: pd.DataFrame,
    *,
    timezone: str = DEFAULT_TIMEZONE,
) -> pd.DataFrame:
    """Calendar days from registration / first / last order to today (shop TZ)."""
    if frame.empty:
        return frame
    reference = pd.Timestamp.now(tz=timezone).normalize()
    out = frame.copy()
    for date_col, day_col in (
        ("registration_date", "days_since_registration"),
        ("first_order_date", "days_since_first_order"),
        ("last_order_date", "days_since_last_order"),
    ):
        parsed = pd.to_datetime(out[date_col], utc=True, errors="coerce")
        out[day_col] = (
            reference - parsed.dt.tz_convert(timezone).dt.normalize()
        ).dt.days
    return out


def brevo_attributes(row: pd.Series) -> dict[str, object]:
    attributes: dict[str, object] = {
        ATTR_TOTAL_ORDERED: float(row.get("total_ordered") or 0),
        ATTR_ORDER_COUNT: int(row.get("order_count") or 0),
        ATTR_NEWSLETTER: 1 if bool(row.get("newsletter")) else 0,
    }
    if pd.notna(row.get("customer_id")):
        attributes[ATTR_CUSTOMER_ID] = int(row["customer_id"])

    for col, attr_name in (
        ("registration_date", ATTR_REGISTRATION_DATE),
        ("first_order_date", ATTR_FIRST_ORDER_DATE),
        ("last_order_date", ATTR_LAST_ORDER_DATE),
        ("last_update", ATTR_LAST_UPDATE),
    ):
        formatted = format_brevo_date(row.get(col))
        if formatted:
            attributes[attr_name] = formatted

    for col, attr_name in (
        ("days_since_registration", ATTR_DAYS_SINCE_REGISTRATION),
        ("days_since_first_order", ATTR_DAYS_SINCE_FIRST_ORDER),
        ("days_since_last_order", ATTR_DAYS_SINCE_LAST_ORDER),
    ):
        value = row.get(col)
        if pd.notna(value):
            attributes[attr_name] = int(value)

    return attributes


def _wait_for_import_process(process_id: int, *, session: requests.Session) -> None:
    deadline = time.time() + IMPORT_PROCESS_TIMEOUT_SECONDS
    url = f"{BREVO_API_BASE}/processes/{process_id}"
    while time.time() < deadline:
        response = session.get(url, headers=brevo_headers(), timeout=30)
        if response.status_code == 404:
            return
        response.raise_for_status()
        status = response.json().get("status")
        if status == "completed":
            return
        if status in {"error", "failed"}:
            raise RuntimeError(f"Brevo import process {process_id} failed")
        time.sleep(2)
    raise TimeoutError(f"Brevo import process {process_id} did not finish in {IMPORT_PROCESS_TIMEOUT_SECONDS}s")


def row_to_import_contact(row: pd.Series) -> dict[str, object] | None:
    email = str(row.get("email") or "").strip().lower()
    if not email or "@" not in email:
        return None
    return {"email": email, "attributes": brevo_attributes(row)}


def import_contacts_bulk(
    frame: pd.DataFrame,
    list_id: int,
    *,
    session: requests.Session,
) -> tuple[int, list[str]]:
    """Brevo /contacts/import in chunks (much faster than 1 POST per contact)."""
    contacts: list[dict[str, object]] = []
    for _, row in frame.iterrows():
        item = row_to_import_contact(row)
        if item:
            contacts.append(item)

    if not contacts:
        return 0, ["no contacts to import"]

    uploaded = 0
    errors: list[str] = []
    total_chunks = (len(contacts) + IMPORT_CHUNK_SIZE - 1) // IMPORT_CHUNK_SIZE

    for index in range(0, len(contacts), IMPORT_CHUNK_SIZE):
        chunk = contacts[index : index + IMPORT_CHUNK_SIZE]
        chunk_no = index // IMPORT_CHUNK_SIZE + 1
        log(f"  Brevo import chunk {chunk_no}/{total_chunks} ({len(chunk):,} contacts)...")

        response = session.post(
            f"{BREVO_API_BASE}/contacts/import",
            json={
                "jsonBody": chunk,
                "listIds": [list_id],
                "updateExistingContacts": True,
                "emptyContactsAttributes": False,
            },
            headers=brevo_headers(),
            timeout=120,
        )
        if response.status_code not in (200, 201, 202):
            errors.append(f"chunk {chunk_no}: {response.status_code} {response.text[:400]}")
            continue

        payload = response.json() if response.content else {}
        process_id = payload.get("processId")
        if process_id is not None:
            try:
                _wait_for_import_process(int(process_id), session=session)
            except (TimeoutError, RuntimeError) as exc:
                errors.append(f"chunk {chunk_no}: {exc}")
                continue
        uploaded += len(chunk)

    return uploaded, errors


def upsert_contact(
    row: pd.Series,
    list_id: int,
    *,
    session: requests.Session,
) -> tuple[bool, str]:
    email = str(row.get("email") or "").strip().lower()
    if not email or "@" not in email:
        return False, "missing email"

    payload = {
        "email": email,
        "attributes": brevo_attributes(row),
        "updateEnabled": True,
        "listIds": [list_id],
    }

    response = session.post(
        f"{BREVO_API_BASE}/contacts",
        json=payload,
        headers=brevo_headers(),
        timeout=30,
    )
    if response.status_code in (200, 201, 204):
        return True, ""

    return False, f"{response.status_code} {response.text[:400]}"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Sync presta_users to a Brevo list with DB columns as attributes.",
    )
    parser.add_argument("--env-file", type=Path, default=None)
    parser.add_argument("--db-name", default=os.environ.get("DB_NAME", DEFAULT_DB_NAME))
    parser.add_argument("--list-id", type=int, default=DEFAULT_LIST_ID)
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Max contacts (default: all matching filter).",
    )
    parser.add_argument(
        "--years",
        type=float,
        default=2.0,
        help="Include only customers with last_order_date within this many years (default: 2).",
    )
    parser.add_argument(
        "--newsletter-only",
        action="store_true",
        help="Sync only newsletter=true (default: newsletter and non-newsletter).",
    )
    parser.add_argument(
        "--all-contacts",
        action="store_true",
        help="All presta_users rows with a valid email (default: buyers with last order within --years).",
    )
    parser.add_argument(
        "--bulk-import",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Use Brevo /contacts/import (default: on). --no-bulk-import for one-by-one API.",
    )
    parser.add_argument("--skip-clear", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    env_file = args.env_file or resolve_env_file()
    if env_file.exists():
        load_dotenv(env_file)
        log(f"Loaded env from {env_file}")

    if not os.environ.get("DB_HOST", "").strip():
        log("ERROR: DB_HOST is not set")
        return 1
    if not args.dry_run and not os.environ.get("BREVO_API_KEY", "").strip():
        log("ERROR: BREVO_API_KEY is not set")
        return 1

    started = time.time()

    if args.all_contacts:
        log(
            f"Loading from {args.db_name}.{TABLE_NAME} "
            f"(all contacts with email, newsletter_only={args.newsletter_only})..."
        )
    else:
        log(
            f"Loading from {args.db_name}.{TABLE_NAME} "
            f"(purchased within {args.years:g}y, newsletter_only={args.newsletter_only})..."
        )
    frame = load_presta_users(
        db_name=args.db_name,
        purchased_within_years=args.years,
        newsletter_only=args.newsletter_only,
        all_contacts=args.all_contacts,
        limit=args.limit,
    )
    if not frame.empty:
        nl = int((frame["newsletter"] == True).sum())  # noqa: E712
        log(f"  newsletter=1: {nl:,} | newsletter=0: {len(frame) - nl:,}")
    unique_emails = frame["email"].nunique() if not frame.empty else 0
    log(
        f"  {len(frame):,} rows to sync ({unique_emails:,} unique emails; "
        f"Brevo stores one contact per email)"
    )

    if frame.empty:
        log("Nothing to sync.")
        return 0

    if args.dry_run:
        preview_cols = [
            "email",
            "days_since_registration",
            "days_since_first_order",
            "days_since_last_order",
        ]
        log(frame[preview_cols].head(5).to_string(index=False))
        log("Dry run — no Brevo changes.")
        return 0

    list_id = args.list_id
    with requests.Session() as session:
        if not args.skip_clear:
            log(f"Clearing Brevo list #{list_id}...")
            ok, error, removed, before, after = clear_brevo_list(list_id, session=session)
            if not ok:
                log(f"ERROR: could not clear list {list_id}: {error}")
                return 1
            log(f"  List #{list_id}: {before} -> {after} contacts")

        failed: list[str] = []
        if args.bulk_import:
            log(f"Bulk importing to Brevo list #{list_id}...")
            uploaded, failed = import_contacts_bulk(frame, list_id, session=session)
        else:
            uploaded = 0
            log(f"Uploading to Brevo list #{list_id} (one-by-one)...")
            for _, row in frame.iterrows():
                ok, error = upsert_contact(row, list_id, session=session)
                if ok:
                    uploaded += 1
                else:
                    failed.append(f"{row.get('email')}: {error}")
                if uploaded and uploaded % 100 == 0:
                    log(f"  {uploaded}/{len(frame)} uploaded...")

        log(f"Done: {uploaded}/{len(frame)} in {time.time() - started:.1f}s")
        for line in failed[:15]:
            log(f"  failed: {line}")
        if len(failed) > 15:
            log(f"  ... and {len(failed) - 15} more failures")

        after_count = get_list_subscriber_count(list_id, session=session)
        log(f"Brevo list #{list_id} subscriber count: {after_count}")

    return 0 if uploaded else 1


if __name__ == "__main__":
    raise SystemExit(main())
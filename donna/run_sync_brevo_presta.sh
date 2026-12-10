#!/bin/bash
# Push presta_users from Postgres to Brevo Presta lists (separate from DB sync).
#
# Run after run_sync_presta.sh (fresh presta_users). Add more sync_list lines for new lists.
#
# Cron example (daily, after morning data sync):
#   45 8 * * * /bin/bash /home/ubuntu/Consulting_Platform/donna/run_sync_brevo_presta.sh >> /home/ubuntu/scheduled_tasks/brevo_presta.log 2>&1
#
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
ENV_FILE="${ENV_FILE:-$REPO_ROOT/platform_edu/.env}"

resolve_python() {
  for candidate in \
    "$REPO_ROOT/venv/bin/python" \
    "/home/ubuntu/Consulting_Platform/venv/bin/python" \
    "$REPO_ROOT/env/bin/python" \
    "$REPO_ROOT/platform_edu/env/bin/python"
  do
    if [ -x "$candidate" ] && "$candidate" -c "import pandas, psycopg2, requests" >/dev/null 2>&1; then
      echo "$candidate"
      return 0
    fi
  done
  return 1
}

log() {
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"
}

if ! PYTHON="$(resolve_python)"; then
  log "ERROR: no Python with pandas/psycopg2/requests" >&2
  exit 1
fi

cd "$SCRIPT_DIR"

log "Brevo Presta sync start"

# List 47 — everyone in presta_users with a valid email
"$PYTHON" -u sync_presta_users_to_brevo.py \
  --env-file "$ENV_FILE" \
  --list-id 47 \
  --all-contacts

# Future lists, e.g. newsletter-only segment:
# "$PYTHON" -u sync_presta_users_to_brevo.py --env-file "$ENV_FILE" --list-id 48 --newsletter-only --all-contacts

log "Brevo Presta sync done"
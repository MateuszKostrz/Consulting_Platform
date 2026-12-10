#!/bin/bash
# Refresh PrestaShop (donna.pl) data in Postgres: orders → line items → customers.
#
# Designed to run from the git checkout on the Brevo/cron machine (same pattern as
# run_sync_brevo_39_40_41.sh). After git pull, only crontab needs to stay pointed here.
#
# Production cron example (every 6 hours; offset :15 so it does not clash with :30 Brevo):
#   15 */6 * * * /bin/bash /home/ubuntu/Consulting_Platform/donna/run_sync_presta.sh >> /home/ubuntu/scheduled_tasks/presta_sync.log 2>&1
#
# Optional env (can prefix the cron line):
#   PRESTA_LOOKBACK_HOURS=12  — wider window for order incremental sync (default 12 for 6h cadence)
#
# Brevo: not run here. Add a separate job later, e.g. run_sync_presta_brevo.sh, after this succeeds.
#
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
ENV_FILE="${ENV_FILE:-$REPO_ROOT/platform_edu/.env}"
LOOKBACK="${PRESTA_LOOKBACK_HOURS:-12}"

resolve_python() {
  for candidate in \
    "$REPO_ROOT/venv/bin/python" \
    "/home/ubuntu/Consulting_Platform/venv/bin/python" \
    "$REPO_ROOT/env/bin/python" \
    "$REPO_ROOT/platform_edu/env/bin/python" \
    "/home/ubuntu/Consulting_Platform/platform_edu/env/bin/python"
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
  log "ERROR: no Python with pandas/psycopg2/requests found." >&2
  exit 1
fi

if [ ! -f "$ENV_FILE" ]; then
  log "ERROR: env file not found: $ENV_FILE" >&2
  exit 1
fi

cd "$SCRIPT_DIR"

log "Presta sync start (lookback ${LOOKBACK}h, env=$ENV_FILE)"

log "Step 1/3: presta_orders (incremental)"
"$PYTHON" -u dn_presta_orders.py --env-file "$ENV_FILE" --lookback-hours "$LOOKBACK" "$@"

log "Step 2/3: presta_detailed_orders (incremental)"
"$PYTHON" -u sync_presta_detailed_orders.py --env-file "$ENV_FILE" "$@"

log "Step 3/3: presta_users (full API + stats from presta_orders)"
"$PYTHON" -u dn_presta_users.py --env-file "$ENV_FILE" "$@"

log "Presta sync done"
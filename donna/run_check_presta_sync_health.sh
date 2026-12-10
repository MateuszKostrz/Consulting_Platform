#!/bin/bash
# Quick health check for Presta sync + optional Brevo list #47.
#
#   ./run_check_presta_sync_health.sh
#   ./run_check_presta_sync_health.sh -- --check-brevo-list 47 --max-age-hours 48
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
    if [ -x "$candidate" ] && "$candidate" -c "import psycopg2, requests" >/dev/null 2>&1; then
      echo "$candidate"
      return 0
    fi
  done
  return 1
}

if ! PYTHON="$(resolve_python)"; then
  echo "ERROR: Python with psycopg2/requests not found" >&2
  exit 1
fi

cd "$SCRIPT_DIR"
exec "$PYTHON" -u check_presta_sync_health.py --env-file "$ENV_FILE" "$@"
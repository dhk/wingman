#!/usr/bin/env bash
# wingman-nightly-notify.sh — tell the operator, in Todoist, that the nightly
# job failed (#701). Run by systemd as the nightly unit's OnFailure= unit.
#
# Uses the Todoist token the shared service already has for sign-in notices
# (WINGMAN_OPERATOR_TODOIST_TOKEN, docs/SERVER.md), unless the nightly
# settings file gives its own. Every file is read as data with grep, never
# sourced. The token goes to curl in a mode-600 header file, never on a
# command line. Sends the host, the time and the job's last log lines; no
# tenant data is in those. With no token configured it says so in the
# journal and exits 0, so a missing token never turns into a second failure.
#
# Env overrides (tests): WINGMAN_NIGHTLY_CONF, WINGMAN_SHARED_USER,
#   WINGMAN_TODOIST_TASKS_URL
set -euo pipefail

CONF="${WINGMAN_NIGHTLY_CONF:-/etc/wingman/nightly.env}"
SERVICE_USER="${WINGMAN_SHARED_USER:-wingman-shared}"
URL="${WINGMAN_TODOIST_TASKS_URL:-https://api.todoist.com/api/v1/tasks}"
UNIT=wingman-nightly-redeploy.service

say() { printf '==> %s\n' "$*"; }

# value KEY FILE... — the first KEY= line across the files, quotes trimmed.
value() {
  local key="$1" file line
  shift
  for file in "$@"; do
    [ -r "$file" ] || continue
    line="$(grep -m1 "^$key=" "$file" 2>/dev/null)" || continue
    line="${line#"$key="}"
    line="${line%\"}"; line="${line#\"}"; line="${line%\'}"; line="${line#\'}"
    [ -n "$line" ] && { printf '%s' "$line"; return 0; }
  done
  return 1
}

service_home="$(getent passwd "$SERVICE_USER" | cut -d: -f6 || true)"
service_files=()
if [ -n "$service_home" ]; then
  service_files=("$service_home/.config/wingman/secrets.env" "$service_home/.config/wingman/wingman.env")
fi

token="$(value WINGMAN_NIGHTLY_TODOIST_TOKEN "$CONF" ||
  value WINGMAN_OPERATOR_TODOIST_TOKEN "${service_files[@]}" || true)"
if [ -z "$token" ]; then
  say "nightly job failed; no Todoist token configured, so this journal is the only notice"
  exit 0
fi
project="$(value WINGMAN_NIGHTLY_TODOIST_PROJECT_ID "$CONF" ||
  value WINGMAN_OPERATOR_TODOIST_PROJECT_ID "${service_files[@]}" || true)"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
chmod 700 "$work"
printf 'Authorization: Bearer %s\n' "$token" > "$work/headers"
chmod 600 "$work/headers"

log="$(journalctl -u "$UNIT" -n 15 --no-pager -o cat 2>/dev/null | tail -c 1500 || true)"
HOST="$(hostname)" WHEN="$(date '+%Y-%m-%d %H:%M %Z')" LOG="$log" PROJECT="$project" UNIT="$UNIT" \
  python3 -I - > "$work/body.json" <<'PY'
import json
import os

log = os.environ["LOG"] or "(no log lines)"
body = {
    "content": f"Wingman: nightly deploy failed on {os.environ['HOST']}",
    "description": (
        f"{os.environ['WHEN']}. Read the whole run with "
        f"`journalctl -u {os.environ['UNIT']}`. The last lines were:\n\n```\n{log}\n```"
    ),
    "due_string": "today",
}
if os.environ.get("PROJECT"):
    body["project_id"] = os.environ["PROJECT"]
print(json.dumps(body))
PY

status="$(curl -sS -m 10 -o /dev/null -w '%{http_code}' -X POST \
  -H @"$work/headers" -H 'Content-Type: application/json' \
  --data-binary @"$work/body.json" "$URL" || true)"
case "$status" in
  2??) say "Todoist task created for the failed nightly run" ;;
  *) echo "WARNING: Todoist notice failed (HTTP ${status:-none}); the journal has the failure" >&2 ;;
esac

#!/usr/bin/env bash
# wingman-install-nightly.sh — schedule the nightly shared redeploy (RFC-092).
#
# Copies the scripts the timer runs into a root-owned directory, so a root
# job never executes a file that an unprivileged account can edit. The copies
# do not update themselves: re-run this after any of them changes.
#
# Idempotent.
#
# Usage: sudo ./wingman-install-nightly.sh
# Env overrides: WINGMAN_NIGHTLY_ROOT (path prefix, for tests)

set -euo pipefail

ROOT="${WINGMAN_NIGHTLY_ROOT:-}"
LIB="$ROOT/usr/local/lib/wingman"
UNITS="$ROOT/etc/systemd/system"
SRC="$(cd "$(dirname "$0")" && pwd)"

say() { printf '==> %s\n' "$*"; }

if [ -z "$ROOT" ] && [ "$(id -u)" -ne 0 ]; then
  echo "run as root: sudo $0" >&2
  exit 1
fi

install -d -m 755 "$LIB" "$UNITS"
for script in wingman-nightly-redeploy.sh wingman-redeploy-shared.sh wingman-register-service.sh; do
  install -m 755 "$SRC/$script" "$LIB/$script"
done

cat > "$UNITS/wingman-nightly-redeploy.service" <<'UNIT'
[Unit]
Description=Redeploy the shared wingman process if main has moved (RFC-092)
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/local/lib/wingman/wingman-nightly-redeploy.sh
UNIT

# No Persistent=true: a missed night must not turn into a daytime restart.
# The zone is explicit: without it systemd reads 04:15 in the host's clock
# zone, and on a host kept on UTC that is 20:15 Pacific, in the evening while
# people are using it.
cat > "$UNITS/wingman-nightly-redeploy.timer" <<'UNIT'
[Unit]
Description=Run wingman-nightly-redeploy every night

[Timer]
OnCalendar=*-*-* 04:15 America/Los_Angeles

[Install]
WantedBy=timers.target
UNIT

systemctl daemon-reload
systemctl enable --now wingman-nightly-redeploy.timer
say "installed; next run: systemctl list-timers wingman-nightly-redeploy.timer"

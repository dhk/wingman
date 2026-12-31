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
# Env overrides: WINGMAN_NIGHTLY_ROOT (path prefix, for tests),
#   WINGMAN_DEPLOY_USER (who may start the redeploy without a password;
#   defaults to the account that ran sudo)

set -euo pipefail

ROOT="${WINGMAN_NIGHTLY_ROOT:-}"
LIB="$ROOT/usr/local/lib/wingman"
UNITS="$ROOT/etc/systemd/system"
SUDOERS="$ROOT/etc/sudoers.d"
SRC="$(cd "$(dirname "$0")" && pwd)"

say() { printf '==> %s\n' "$*"; }

if [ -z "$ROOT" ] && [ "$(id -u)" -ne 0 ]; then
  echo "run as root: sudo $0" >&2
  exit 1
fi

install -d -m 755 "$LIB" "$UNITS"
for script in wingman-nightly-redeploy.sh wingman-nightly-operator.sh wingman-nightly-notify.sh \
  wingman-redeploy-shared.sh wingman-register-service.sh; do
  install -m 755 "$SRC/$script" "$LIB/$script"
done

cat > "$UNITS/wingman-nightly-redeploy.service" <<'UNIT'
[Unit]
Description=Nightly wingman deploy: the shared process if main has moved, and the operator's checkout (RFC-092, #701)
Wants=network-online.target
After=network-online.target
OnFailure=wingman-nightly-redeploy-failed.service

[Service]
Type=oneshot
ExecStart=/usr/local/lib/wingman/wingman-nightly-redeploy.sh
UNIT

cat > "$UNITS/wingman-nightly-redeploy-failed.service" <<'UNIT'
[Unit]
Description=Tell the operator in Todoist that the nightly wingman deploy failed (#701)

[Service]
Type=oneshot
ExecStart=/usr/local/lib/wingman/wingman-nightly-notify.sh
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

# Deploy from chat: one account may start this one unit without a password,
# so a Claude session running as that account can run the same tested
# redeploy the timer runs, and nothing else. The rule names the exact
# command and arguments; sudo refuses any other systemctl call, and
# wingman-ctl itself stays behind a password.
DEPLOY_USER="${WINGMAN_DEPLOY_USER:-${SUDO_USER:-}}"
if [ -z "$DEPLOY_USER" ] || [ "$DEPLOY_USER" = root ]; then
  say "no deploy user (run with sudo from your own account, or set WINGMAN_DEPLOY_USER); skipping the sudoers rule"
elif ! [[ "$DEPLOY_USER" =~ ^[a-z_][a-z0-9_-]{0,31}$ ]]; then
  # A bash match over the whole value, not grep: grep matches line by line,
  # so a value with a newline would pass on its last line and smuggle a
  # second sudoers rule through.
  echo "refusing deploy user '$DEPLOY_USER': not a plain account name" >&2
  exit 1
else
  SYSTEMCTL="$(readlink -f "$(command -v systemctl)")"
  RULE="$(mktemp)"
  trap 'rm -f "$RULE"' EXIT
  printf '%s ALL=(root) NOPASSWD: %s start wingman-nightly-redeploy.service\n' \
    "$DEPLOY_USER" "$SYSTEMCTL" > "$RULE"
  chmod 440 "$RULE"
  if command -v visudo >/dev/null 2>&1; then
    visudo -cqf "$RULE" || { echo "visudo rejected the deploy rule; nothing installed" >&2; exit 1; }
  elif [ -z "$ROOT" ]; then
    echo "visudo not found; refusing to install a sudoers rule unchecked" >&2
    exit 1
  fi
  [ -d "$SUDOERS" ] || install -d -m 750 "$SUDOERS"
  install -m 440 "$RULE" "$SUDOERS/wingman-deploy"
  say "deploy rule: $DEPLOY_USER may run 'sudo systemctl start wingman-nightly-redeploy.service'"
fi

# The nightly job's own settings, read as data (never sourced). Written once
# and then left alone, so an edit (another operator, a Todoist project) is
# never overwritten by a re-run.
CONF_DIR="$ROOT/etc/wingman"
if [ ! -f "$CONF_DIR/nightly.env" ]; then
  # Never change an existing /etc/wingman: the shared provisioning sets it
  # 750 root:wingman, and that mode is the access boundary for what is in
  # it (the registry, broadcasts). Create it the same restricted way.
  [ -d "$CONF_DIR" ] || install -d -m 750 "$CONF_DIR"
  OPERATOR_LINE=""
  if [ -n "$DEPLOY_USER" ] && [ "$DEPLOY_USER" != root ]; then
    OPERATOR_LINE="WINGMAN_NIGHTLY_OPERATOR=$DEPLOY_USER"
  fi
  cat > "$CONF_DIR/nightly.env" <<CONF
# Settings for wingman-nightly-redeploy (#701). Read as data, never sourced.
# The account whose own checkout and wingman command the nightly job updates.
$OPERATOR_LINE
# Where a failed run's Todoist task goes. Leave unset to use the shared
# service's WINGMAN_OPERATOR_TODOIST_TOKEN / _PROJECT_ID (docs/SERVER.md).
# WINGMAN_NIGHTLY_TODOIST_PROJECT_ID=
# WINGMAN_NIGHTLY_TODOIST_TOKEN=
CONF
  # Root-only: only root's nightly units read it, and it may hold a token.
  chmod 600 "$CONF_DIR/nightly.env"
  say "wrote $CONF_DIR/nightly.env${OPERATOR_LINE:+ (operator: $DEPLOY_USER)}"
else
  say "kept $CONF_DIR/nightly.env as it is"
fi

systemctl daemon-reload
systemctl enable --now wingman-nightly-redeploy.timer
say "installed; next run: systemctl list-timers wingman-nightly-redeploy.timer"

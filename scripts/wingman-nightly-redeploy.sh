#!/usr/bin/env bash
# wingman-nightly-redeploy.sh — the one nightly deploy job (RFC-092, #701):
# redeploy the shared process only when it is not already running the head
# of main, and update the operator's own checkout and `wingman` command
# every night.
#
# A restart interrupts every tenant, so a night with nothing new must not
# cause one. "Already current" is read from the RUNNING process (/health),
# not from a checkout: a pull that succeeded before a failed install would
# otherwise look current forever.
#
# Installed root-owned, next to wingman-redeploy-shared.sh, by
# wingman-install-nightly.sh.
#
# Env overrides: WINGMAN_SHARED_USER (default wingman-shared),
#                WINGMAN_SHARED_PORT (default 8789),
#                WINGMAN_SHARED_CHECKOUT (default ~<user>/src/wingman),
#                WINGMAN_NIGHTLY_CONF (default /etc/wingman/nightly.env)
#
# Exit status: the shared half's, if it failed; otherwise 1 if the operator
# half failed; otherwise 0. A failure starts the OnFailure= notice unit.

set -euo pipefail

SERVICE_USER="${WINGMAN_SHARED_USER:-wingman-shared}"
PORT="${WINGMAN_SHARED_PORT:-8789}"
CONF="${WINGMAN_NIGHTLY_CONF:-/etc/wingman/nightly.env}"
HERE="$(cd "$(dirname "$0")" && pwd)"

say() { printf '==> %s\n' "$*"; }
die() { echo "ERROR: $* Nothing was restarted." >&2; exit 1; }

CHECKOUT="${WINGMAN_SHARED_CHECKOUT:-}"
if [ -z "$CHECKOUT" ]; then
  CHECKOUT="$(getent passwd "$SERVICE_USER" | cut -d: -f6)/src/wingman"
fi

# The operator's half first: it interrupts nobody, and it runs every night,
# whether or not the shared process needs a restart. Read as data, never
# sourced.
operator="$(grep -m1 '^WINGMAN_NIGHTLY_OPERATOR=' "$CONF" 2>/dev/null | cut -d= -f2- || true)"
operator_rc=0
if [ -n "$operator" ]; then
  "$HERE/wingman-nightly-operator.sh" "$operator" || operator_rc=$?
else
  say "no WINGMAN_NIGHTLY_OPERATOR in $CONF — not updating an operator checkout"
fi

# The shared half, in a subshell so its refusals end only this half.
shared_rc=0
(
  # git runs as the account that owns the checkout, never as root.
  as_service() { sudo -u "$SERVICE_USER" -H git -C "$CHECKOUT" "$@"; }

  branch="$(as_service rev-parse --abbrev-ref HEAD)" || die "cannot read $CHECKOUT."
  [ "$branch" = main ] || die "$CHECKOUT is on '$branch', not main."

  head="$(as_service ls-remote origin refs/heads/main | cut -f1)" || die "cannot reach origin."
  [ -n "$head" ] || die "origin has no main branch."

  # '0.6.1.dev158+g765cee816' -> '765cee816'. Empty when the service is down or
  # reports no commit, and either of those is a reason to redeploy.
  running="$(curl -s -m 10 "http://127.0.0.1:$PORT/health" 2>/dev/null |
    sed -n 's/.*"version":"[^"]*+g\([0-9a-f]\{7,\}\).*/\1/p' || true)"

  if [ -n "$running" ] && [ "${head#"$running"}" != "$head" ]; then
    say "shared process already runs $running (head of main) — no restart"
    exit 0
  fi

  say "running ${running:-unknown}, main is ${head:0:9} — redeploying"
  # Deploy the checkout that was just inspected, not the redeploy script's default.
  export WINGMAN_SHARED_CHECKOUT="$CHECKOUT"
  exec "$HERE/wingman-redeploy-shared.sh"
) || shared_rc=$?

# The timer runs root-owned copies, which update only when the installer is
# re-run. Say when they differ from the checkout just deployed; never update
# them from here, since that would let a pushed commit change what root runs.
drifted=()
for name in wingman-nightly-redeploy.sh wingman-nightly-operator.sh wingman-nightly-notify.sh \
  wingman-redeploy-shared.sh wingman-register-service.sh; do
  [ -f "$HERE/$name" ] || continue
  cmp -s "$HERE/$name" "$CHECKOUT/scripts/$name" 2>/dev/null || drifted+=("$name")
done
if [ "${#drifted[@]}" -gt 0 ]; then
  echo "WARNING: installed copies differ from $CHECKOUT/scripts: ${drifted[*]}." \
    "Re-run 'sudo scripts/wingman-install-nightly.sh' from a current checkout." >&2
fi

if [ "$shared_rc" -ne 0 ]; then
  exit "$shared_rc"
fi
[ "$operator_rc" -eq 0 ] || exit 1

#!/usr/bin/env bash
# wingman-nightly-redeploy.sh — redeploy the shared process only when it is
# not already running the head of main (RFC-092).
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
#                WINGMAN_SHARED_CHECKOUT (default ~<user>/src/wingman)

set -euo pipefail

SERVICE_USER="${WINGMAN_SHARED_USER:-wingman-shared}"
PORT="${WINGMAN_SHARED_PORT:-8789}"

say() { printf '==> %s\n' "$*"; }
die() { echo "ERROR: $* Nothing was restarted." >&2; exit 1; }

CHECKOUT="${WINGMAN_SHARED_CHECKOUT:-}"
if [ -z "$CHECKOUT" ]; then
  CHECKOUT="$(getent passwd "$SERVICE_USER" | cut -d: -f6)/src/wingman"
fi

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
exec "$(dirname "$0")/wingman-redeploy-shared.sh"

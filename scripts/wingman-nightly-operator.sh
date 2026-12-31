#!/usr/bin/env bash
# wingman-nightly-operator.sh — update the operator's own checkout and
# `wingman` command, as part of the nightly job (#701).
#
# The shared service runs from its own account's checkout, so redeploying it
# never touches the operator's. This replaces the retired
# wingman-upgrade-all timer for that half: pull with --ff-only, then
# reinstall from the checkout's own lock. It runs every night, even when the
# shared service is already current, and it stops nothing: local stdio
# servers keep running the old build until their clients restart.
#
# Root-run (installed root-owned by wingman-install-nightly.sh), but every
# step runs as the operator. The operator's settings file is read as data
# with grep, never sourced.
#
# Usage: wingman-nightly-operator.sh <account>
set -euo pipefail

say() { printf '==> %s\n' "$*"; }
# Until the reinstall, the wingman command is untouched (the checkout may not
# be: the changelog file is reset before the pull). A failed reinstall can
# leave a new, unverified build in place (it does not roll back), so its
# message must not claim the old install survived.
die() { echo "ERROR: operator update: $* Their wingman command was left as it was." >&2; exit 1; }
die_changed() { echo "ERROR: operator update: $* The checkout was updated; the wingman command may now be a new, unverified build." >&2; exit 1; }

OPERATOR="${1:-}"
[[ "$OPERATOR" =~ ^[a-z_][a-z0-9_-]{0,31}$ ]] || die "'$OPERATOR' is not a plain account name."
HOME_DIR="$(getent passwd "$OPERATOR" | cut -d: -f6)" || true
[ -n "$HOME_DIR" ] || die "no such account: $OPERATOR."

# WINGMAN_REPO from the canonical host settings file (RFC-046), the same
# lookup wingman-ctl makes; otherwise the lobster convention, ~/src/wingman.
REPO=""
settings="$HOME_DIR/.config/wingman/wingman.env"
if [ -f "$settings" ]; then
  REPO="$(grep -m1 '^WINGMAN_REPO=' "$settings" 2>/dev/null | cut -d= -f2- | tr -d '"'"'" | xargs || true)"
fi
REPO="${REPO:-$HOME_DIR/src/wingman}"

# sudo resets PATH; uv lives in the operator's ~/.local/bin.
as_operator() {
  sudo -u "$OPERATOR" -H env PATH="$HOME_DIR/.local/bin:/usr/local/bin:/usr/bin:/bin" "$@"
}

branch="$(as_operator git -C "$REPO" rev-parse --abbrev-ref HEAD)" || die "cannot read $REPO."
[ "$branch" = main ] || die "$REPO is on '$branch', not main."
# A local regeneration of changelog_data.py from before #730 would block the
# fast-forward; wingman-ctl discards it the same way before every pull.
as_operator git -C "$REPO" checkout -- src/wingman/changelog_data.py 2>/dev/null || true
as_operator git -C "$REPO" pull --ff-only \
  || die "pull in $REPO did not fast-forward (any local edit to src/wingman/changelog_data.py was discarded first)."
as_operator "$REPO/scripts/wingman-tool-install.sh" "$REPO" || die_changed "reinstall from $REPO failed."
say "operator $OPERATOR: checkout and wingman command current ($(as_operator git -C "$REPO" rev-parse --short HEAD))"

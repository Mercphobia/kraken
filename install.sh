#!/usr/bin/env bash
# One line, from nothing to `kraken`:
#
#   curl -fsSL https://raw.githubusercontent.com/Mercphobia/kraken/main/install.sh | bash
#
# Clones (or updates) the repository under $KRAKEN_DIR (default ~/kraken),
# then hands over to the platform installer (scripts/install-termux.sh on a
# phone, scripts/install-linux.sh elsewhere), which bootstraps .venv + the
# tools binary and links the `kraken` / `kraken-tui` commands.
#
# Overrides: KRAKEN_DIR, KRAKEN_REPO_URL, KRAKEN_REF.
# Extra args are passed through, e.g. `... | bash -s -- --tests`.
set -euo pipefail

KRAKEN_DIR="${KRAKEN_DIR:-$HOME/kraken}"
KRAKEN_REPO_URL="${KRAKEN_REPO_URL:-https://github.com/Mercphobia/kraken.git}"
KRAKEN_REF="${KRAKEN_REF:-main}"

step() { printf '\n== %s ==\n' "$*"; }
note() { printf '   %s\n' "$*"; }
fail() { printf 'error: %s\n' "$*" >&2; exit 1; }

if [ -n "${TERMUX_VERSION:-}" ] || [ -d /data/data/com.termux ]; then
  OS="termux"
else
  OS="linux"
fi

printf '  __                  __\n'
printf ' / /_____ ___________/ /__  kraken one-line install\n'
printf '/  %s_%s/ // / __/___/ //_/  %s (%s, %s)\n' "'" "'" "kraken" "$OS" "$(uname -m)"
printf '/_/\\_\\_,_/\\__/    \\_,_/\n'

# git is needed before anything can be cloned; on Termux pkg is the only
# package manager and needs no sudo. On Linux packages stay the user's call.
if ! command -v git >/dev/null 2>&1; then
  if [ "$OS" = "termux" ]; then
    step "packages"
    pkg install -y git >/dev/null 2>&1 || fail "git is missing: run 'pkg install git' first"
    note "git installed"
  else
    fail "git is missing: install git first (apt install git / dnf install git / pacman -S git)"
  fi
fi

step "source"
if [ -d "$KRAKEN_DIR/.git" ]; then
  git -C "$KRAKEN_DIR" fetch --quiet origin "$KRAKEN_REF" || true
  git -C "$KRAKEN_DIR" checkout --quiet "$KRAKEN_REF" || true
  if git -C "$KRAKEN_DIR" pull --ff-only --quiet; then
    note "$KRAKEN_DIR updated"
  else
    note "$KRAKEN_DIR kept as is (could not fast-forward)"
  fi
else
  git clone --quiet --depth 1 --branch "$KRAKEN_REF" "$KRAKEN_REPO_URL" "$KRAKEN_DIR" \
    || fail "clone failed: $KRAKEN_REPO_URL ($KRAKEN_REF)"
  note "cloned into $KRAKEN_DIR"
fi

if [ "$OS" = "termux" ]; then
  export KRAKEN_QUIET_BANNER=1
  exec bash "$KRAKEN_DIR/scripts/install-termux.sh" "$@"
else
  exec bash "$KRAKEN_DIR/scripts/install-linux.sh" "$@"
fi

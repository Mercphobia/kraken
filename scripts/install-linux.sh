#!/usr/bin/env bash
# Install Kraken on a Linux machine.
#
# System packages are the user's to install; this script measures first, names
# what is missing, and only stops for something it cannot work without. It
# never reaches for sudo on its own.
#
#   scripts/install-linux.sh [--tests]
set -euo pipefail

cd "$(dirname "$0")/.."
source scripts/lib.sh

usage() {
  cat <<'USAGE'
Install Kraken on a Linux machine: measure, name what is missing, bootstrap.
Never runs sudo; system packages are yours to install.

  scripts/install-linux.sh           set up .venv and the tools binary
  scripts/install-linux.sh --tests   set up, then run the Python and TUI suites
  scripts/install-linux.sh --help    this text
USAGE
}

case "${1:-}" in
  -h|--help)
    usage
    exit 0
    ;;
esac

banner "install" "Linux $(uname -m)"

step "system check"
bash scripts/check-platform.sh || true

step "requirements"
py="$(python_version || true)"
if [ -z "$py" ] || ! version_at_least "$py" "3.11"; then
  fail "python3 >= 3.11 is required${py:+ (found $py)}: install it with your package manager, then re-run"
  exit 1
fi
ok "python3 $py"

node="$(node_version || true)"
if [ -z "$node" ]; then
  warn "node not found: the TUI client needs node >= 22.18 (the engine works without it)"
elif ! version_at_least "$node" "22.18"; then
  warn "node $node is older than 22.18: the TUI client will not run"
else
  ok "node $node"
fi

if cargo_bin >/dev/null 2>&1; then
  ok "cargo $(cargo_bin)"
else
  warn "cargo not found: the tools binary is skipped, tier-1 tools fall back to Python"
  note "for the Rust tools: curl https://sh.rustup.rs -sSf | sh, then re-run"
fi

step "bootstrap"
KRAKEN_NO_NEXT_STEPS=1 ./bootstrap.sh "$@"

step "commands"
dest="$(link_commands "$(pwd)")"
ok "kraken      -> $dest/kraken"
ok "kraken-tui  -> $dest/kraken-tui"
ensure_on_path "$dest"

version="$(.venv/bin/kraken --version 2>/dev/null || echo kraken)"
summary "$version installed" \
  "" \
  "next:" \
  "  kraken setup      config.toml + IDENTITY.md, with defaults" \
  "  export the variable named by api_key_env" \
  "  kraken doctor     verify the machine" \
  "  kraken run \"hello\"    one turn in-process" \
  "  kraken-tui        the TUI in the current directory" \
  "" \
  "no key yet?  KRAKEN_PROVIDER=echo kraken run \"hello\""

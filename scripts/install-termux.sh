#!/usr/bin/env bash
# Install Kraken under Termux: Termux packages first, then bootstrap.
#
# Termux has no sudo and needs none; pkg is the whole interface. Rust is
# optional: a device where the package is unavailable still runs the engine,
# with the tier-1 tools on their Python fallback.
#
#   scripts/install-termux.sh [--tests]
set -euo pipefail

cd "$(dirname "$0")/.."
source scripts/lib.sh

usage() {
  cat <<'USAGE'
Install Kraken under Termux: pkg install first, then bootstrap.
Termux has no sudo and needs none; rust is optional (Python fallback).

  scripts/install-termux.sh           install packages and bootstrap
  scripts/install-termux.sh --tests   the same, then run the Python and TUI suites
  scripts/install-termux.sh --help    this text
USAGE
}

case "${1:-}" in
  -h|--help)
    usage
    exit 0
    ;;
esac

if [ ! -d /data/data/com.termux ] && [ -z "${TERMUX_VERSION:-}" ]; then
  fail "this installer is for Termux; on Linux use scripts/install-linux.sh"
  exit 1
fi

step "packages"
pkg install -y python nodejs git openssh ripgrep
if pkg install -y termux-api; then
  note "termux-api installed: clipboard, notification, open available"
else
  warn "termux-api unavailable: clipboard and notification degrade to printing"
fi
note "python: $(python_version || echo unknown), node: $(node_version || echo unknown)"
# rust is best-effort: pkg may not carry it for every architecture.
if pkg install -y rust; then
  note "rust installed"
else
  warn "rust unavailable: continuing without the tools binary (Python fallback)"
fi

step "platform"
scripts/check-platform.sh || true

step "bootstrap"
./bootstrap.sh "$@"

step "next steps"
cat <<'EOF'
  mkdir -p $HOME/.config/kraken
  cp config.example.toml $HOME/.config/kraken/config.toml
  edit base_url, model, and api_key_env, then export the key variable
  .venv/bin/kraken doctor                                     verify
  scripts/run-tui.sh                                          the TUI (picks the node flag)
  termux-wake-lock && scripts/run-tui.sh                      keep Android from suspending it
EOF

echo "installed: run .venv/bin/kraken doctor to verify"

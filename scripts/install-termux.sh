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

banner "kraken install" "Termux $(uname -m)"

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
KRAKEN_NO_NEXT_STEPS=1 ./bootstrap.sh "$@"

step "commands"
dest="$(link_commands "$(pwd)")"
note "kraken      -> $dest/kraken"
note "kraken-tui  -> $dest/kraken-tui"
ensure_on_path "$dest"

step "next steps"
cat <<'EOF'
  kraken setup            config.toml + IDENTITY.md, with defaults
  edit base_url/model and export the variable named by api_key_env
  kraken doctor           verify the machine (platform, termux, tty, provider)
  kraken run "hello"      one turn in-process
  kraken-tui              the TUI in the current directory
  termux-wake-lock && kraken-tui   keep Android from suspending a long session
  no key yet? KRAKEN_PROVIDER=echo kraken run "hello"
EOF

step "verify"
.venv/bin/kraken --version
note "installed: run 'kraken doctor' to verify"

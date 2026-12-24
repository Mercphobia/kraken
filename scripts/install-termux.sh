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

banner "install" "Termux $(uname -m)  $( [ -n "${TERMUX_VERSION:-}" ] && printf 'v%s' "$TERMUX_VERSION" || true)"

step "packages"
act "Installing python nodejs git openssh ripgrep with pkg..."
if pkg install -y python nodejs git openssh ripgrep >/dev/null 2>&1; then
  ok "python $(python_version || echo '?')  node $(node_version || echo '?')  ripgrep"
else
  pkg install -y python nodejs git openssh ripgrep || fail "pkg install failed; check the network and run it again"
fi
act "Installing termux-api (clipboard, notification, open)..."
if pkg install -y termux-api >/dev/null 2>&1; then
  ok "termux-api present"
else
  warn "termux-api unavailable: clipboard and notification degrade to printing"
fi
act "Installing rust (needed only to build the tools binary)..."
if cargo_bin >/dev/null 2>&1; then
  ok "cargo already present ($(cargo_bin))"
elif pkg install -y rust >/dev/null 2>&1; then
  ok "rust installed with pkg"
else
  warn "rust unavailable: continuing without the tools binary (Python fallback)"
fi

step "system check"
bash scripts/check-platform.sh || true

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
  "  kraken doctor     verify the machine (platform, termux, tty, provider)" \
  "  kraken run \"hello\"    one turn in-process" \
  "  kraken-tui        the TUI in the current directory" \
  "  termux-wake-lock && kraken-tui   keep Android from suspending a long session" \
  "" \
  "no key yet?  KRAKEN_PROVIDER=echo kraken run \"hello\""

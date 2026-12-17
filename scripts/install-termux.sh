#!/usr/bin/env bash
# Install Kraken under Termux: Termux packages first, then bootstrap.
# Termux has no sudo and needs none; pkg is the whole interface.
set -euo pipefail

cd "$(dirname "$0")/.."

if [ ! -d /data/data/com.termux ] && [ -z "${TERMUX_VERSION:-}" ]; then
  echo "this installer is for Termux; on Linux use scripts/install-linux.sh"
  exit 1
fi

pkg install -y python nodejs git openssh
# Rust is optional: a device where the package is unavailable still runs the
# engine, with the tier-1 tools on their Python fallback.
if ! pkg install -y rust; then
  echo "rust unavailable: continuing without the tools binary (Python fallback)"
fi

scripts/check-platform.sh
./bootstrap.sh "$@"
echo "installed: run .venv/bin/kraken doctor to verify"
echo "next: put your provider in \$HOME/.config/kraken/config.toml"
echo "  mkdir -p \$HOME/.config/kraken"
echo "  cp config.example.toml \$HOME/.config/kraken/config.toml"
echo "  edit base_url/model/api_key_env, then export the key variable"
echo "try the TUI: node tui/src/main.ts -- .venv/bin/kraken --stdio"

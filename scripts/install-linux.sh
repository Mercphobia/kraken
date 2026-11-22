#!/usr/bin/env bash
# Install Kraken on a Linux machine: check the platform, then bootstrap.
# System packages are the user's to install; this script names what is
# missing instead of reaching for sudo on its own.
set -euo pipefail

cd "$(dirname "$0")/.."

scripts/check-platform.sh

missing=0
command -v python3 >/dev/null 2>&1 || { echo "install python3 (>= 3.11) with your package manager"; missing=1; }
command -v node >/dev/null 2>&1 || { echo "install node (>= 22.18) for the TUI client"; missing=1; }
if ! command -v cargo >/dev/null 2>&1 && [ ! -x "$HOME/.cargo/bin/cargo" ]; then
  echo "cargo not found: install rustup (https://rustup.rs) for the tools binary, or continue without it"
fi
[ "$missing" -eq 0 ] || exit 1

./bootstrap.sh "$@"
echo "installed: run .venv/bin/kraken doctor to verify"

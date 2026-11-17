#!/usr/bin/env bash
# Install Kraken under Termux: Termux packages first, then bootstrap.
# Termux has no sudo and needs none; pkg is the whole interface.
set -euo pipefail

cd "$(dirname "$0")/.."

if [ ! -d /data/data/com.termux ] && [ -z "${TERMUX_VERSION:-}" ]; then
  echo "this installer is for Termux; on Linux use scripts/install-linux.sh"
  exit 1
fi

pkg install -y python nodejs rust

scripts/check-platform.sh
./bootstrap.sh "$@"
echo "installed: run .venv/bin/kraken doctor to verify"

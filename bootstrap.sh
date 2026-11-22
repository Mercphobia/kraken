#!/usr/bin/env bash
# Bootstrap a fresh copy of Kraken: everything lands inside this folder.
#
# A virtualenv in .venv, the package installed editable into it, and the
# Rust tools built into tools-rs/target. Nothing is installed globally;
# the only requirements are python3 (>= 3.11) and, for the tools binary,
# cargo -- without cargo the engine still runs, with the tier-1 tools on
# their Python fallback, and doctor will say so.
#
#   ./bootstrap.sh           set up only
#   ./bootstrap.sh --tests   set up, then run the Python and TUI suites
set -euo pipefail

cd "$(dirname "$0")"

echo "== venv =="
python3 -m venv .venv
.venv/bin/pip install --quiet -e . pytest

echo "== rust tools =="
if command -v cargo >/dev/null 2>&1 || [ -x "$HOME/.cargo/bin/cargo" ]; then
  scripts/build-tools.sh
else
  echo "  cargo not found: skipping the tools binary (tier-1 fallback applies)"
fi

if [ "${1:-}" = "--tests" ]; then
  echo "== python tests =="
  KRAKEN_IN_BOOTSTRAP=1 .venv/bin/pytest -q -p no:randomly
  if command -v node >/dev/null 2>&1; then
    echo "== tui tests =="
    ( cd tui && node --test tests/*.test.ts )
  else
    echo "  node not found: TUI tests skipped, the client needs node >= 22.18"
  fi
fi

echo "bootstrap: done"

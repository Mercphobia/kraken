#!/usr/bin/env bash
# Gate for every commit. One command, because a gate that needs seven
# remembered commands gets three run. Target: under 30 seconds on the
# development machine, see docs/12-risiko.md R13.
set -euo pipefail

cd "$(dirname "$0")"

echo "== language =="
python3 scripts/check_language.py

echo "== python tests =="
if [ -x .venv/bin/pytest ]; then
  .venv/bin/pytest -q -p no:randomly
else
  echo "  skipped: no .venv (run: python3 -m venv .venv && .venv/bin/pip install -e . pytest)"
fi

echo "== rust tools =="
TOOLS_BIN="tools-rs/target/release/kraken-tools"
if [ -x "$TOOLS_BIN" ]; then
  "$TOOLS_BIN" --version
else
  echo "  missing: $TOOLS_BIN (run: scripts/build-tools.sh)"
  echo "  python tests will fail on the tool contract, which is intended"
fi

echo "== tui tests =="
if [ -d tui/tests ]; then
  ( cd tui && node --test tests/*.test.ts )
else
  echo "  skipped: tui/tests not present yet"
fi

echo "== journal integrity =="
# `kraken verify` with no argument checks every journal it can find, which is
# the shape docs/04-wire.md defines. The earlier `sessions verify --all` here
# was invented before the CLI existed and matched nothing the CLI offers.
if [ -x .venv/bin/kraken ] && [ -f kraken/cli.py ]; then
  if .venv/bin/kraken verify; then
    echo "  ok: every journal chain verifies"
  else
    echo "journal check FAILED"
    exit 1
  fi
elif [ -x .venv/bin/kraken ]; then
  echo "  skipped: entry point installed but kraken/cli.py not written yet (M3)"
else
  echo "  skipped: kraken entry point not built yet"
fi

echo "== signatures =="
bash scripts/verify_commits.sh

cat <<'EOF'

Reminder, not automated: read the diff again with fresh context before
pushing (docs/16-aturan-koding.md K4). Nothing in this script can do that.
EOF

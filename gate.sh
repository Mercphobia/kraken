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
  # The release binary proves it built, not that it still behaves. A Rust fix
  # that breaks the tool contract must turn the gate red here, not in a probe
  # after the push.
  CARGO_BIN="$(command -v cargo || true)"
  if [ -z "$CARGO_BIN" ] && [ -x "$HOME/.cargo/bin/cargo" ]; then
    CARGO_BIN="$HOME/.cargo/bin/cargo"
  fi
  if [ -n "$CARGO_BIN" ]; then
    ( cd tools-rs && "$CARGO_BIN" test --release -q )
  else
    echo "  skipped: cargo not on PATH, so the tool tests did not run"
  fi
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

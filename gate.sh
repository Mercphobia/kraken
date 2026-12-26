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

echo "== python types =="
MYPY_BIN=""
if [ -x .venv/bin/mypy ]; then
  MYPY_BIN=".venv/bin/mypy"
elif command -v mypy >/dev/null 2>&1; then
  MYPY_BIN="$(command -v mypy)"
fi
if [ -n "$MYPY_BIN" ]; then
  "$MYPY_BIN" kraken/
else
  echo "  skipped mypy: install with (pip install mypy) or the dev extra"
fi

echo "== rust tools =="
TOOLS_BIN="tools-rs/target/release/kraken-tools"
# The release binary proves it built, not that it still behaves. Run the
# contract tests whenever cargo exists -- a fresh clone has no target/ yet,
# and that is exactly when a broken tool must not pass unnoticed.
CARGO_BIN="$(command -v cargo || true)"
if [ -z "$CARGO_BIN" ] && [ -x "$HOME/.cargo/bin/cargo" ]; then
  CARGO_BIN="$HOME/.cargo/bin/cargo"
fi
if [ -n "$CARGO_BIN" ]; then
  ( cd tools-rs && "$CARGO_BIN" test --release -q )
  if "$CARGO_BIN" clippy --version >/dev/null 2>&1; then
    ( cd tools-rs && "$CARGO_BIN" clippy --release -- -D warnings )
  else
    echo "  skipped: cargo clippy not installed (rustup component add clippy)"
  fi
else
  echo "  skipped: cargo not on PATH, so the tool tests did not run"
fi
if [ -x "$TOOLS_BIN" ]; then
  "$TOOLS_BIN" --version
else
  echo "  missing: $TOOLS_BIN (run: scripts/build-tools.sh)"
  echo "  python tests will fail on the tool contract, which is intended"
fi

echo "== tui tests =="
TSC_BIN=""
if [ -x "$(pwd)/tui/node_modules/.bin/tsc" ]; then
  TSC_BIN="$(pwd)/tui/node_modules/.bin/tsc"
elif command -v tsc >/dev/null 2>&1; then
  TSC_BIN="$(command -v tsc)"
fi
if [ -d tui/tests ]; then
  if [ -n "$TSC_BIN" ]; then
    ( cd tui && "$TSC_BIN" --noEmit )
  else
    echo "  skipped tsc: install with (cd tui && npm install)"
  fi
  ( cd tui && node --test tests/*.test.ts )
else
  echo "  skipped: tui/tests not present yet"
fi

echo "== journal integrity =="
# Deterministic fixture in the repo, not the user's home: a fresh clone has no
# personal journals, so verifying the home would pass on an empty set.
if [ -x .venv/bin/kraken ] && [ -f tests/fixtures/journals/fixture.ndjson ]; then
  if .venv/bin/kraken verify \
      --signers tests/fixtures/journals/allowed_signers \
      --principal op tests/fixtures/journals; then
    echo "  ok: fixture journal chain and anchor verify"
  else
    echo "journal check FAILED"
    exit 1
  fi
elif [ -x .venv/bin/kraken ]; then
  echo "  skipped: journal fixture not present"
else
  echo "  skipped: kraken entry point not built yet"
fi

echo "== no-filter probe =="
# The 40 blocklisted commands go through the real harness and the real binary.
# A test that asserts approval would not catch a scanner added later; this does.
if [ -x .venv/bin/python ] && [ -x "$TOOLS_BIN" ]; then
  .venv/bin/python scripts/probe_no_filter.py
else
  echo "  skipped: needs .venv/bin/python and $TOOLS_BIN"
fi

echo "== signatures =="
bash scripts/verify_commits.sh

cat <<'EOF'

Reminder, not automated: read the diff again with fresh context before
pushing (docs/16-aturan-koding.md K4). Nothing in this script can do that.
EOF

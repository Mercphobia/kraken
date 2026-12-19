#!/usr/bin/env bash
# Bootstrap a fresh copy of Kraken: everything lands inside this folder.
#
# A virtualenv in .venv, the package installed editable into it, and the
# Rust tools built into tools-rs/target. Nothing is installed globally;
# the requirements are python3 >= 3.11, node >= 22.18 for the TUI client,
# and cargo for the tools binary -- without cargo the engine still runs,
# with the tier-1 tools on their Python fallback, and doctor says so.
#
#   ./bootstrap.sh           set up only
#   ./bootstrap.sh --tests   set up, then run the Python and TUI suites
#   ./bootstrap.sh --help    this text
set -euo pipefail

cd "$(dirname "$0")"
source scripts/lib.sh

PY_NEED="3.11"
NODE_NEED="22.18"

usage() {
  cat <<'USAGE'
Bootstrap a fresh copy of Kraken: everything lands inside this folder.

  ./bootstrap.sh           create .venv, install the package, build the tools
  ./bootstrap.sh --tests   the same, then run the Python and TUI suites
  ./bootstrap.sh --help    this text

Requirements: python3 >= 3.11, node >= 22.18 for the TUI, cargo for the tools
binary (without cargo the tier-1 tools use the Python fallback).
USAGE
}

case "${1:-}" in
  -h|--help)
    usage
    exit 0
    ;;
esac

step "requirements"
py="$(python_version || true)"
if [ -z "$py" ]; then
  fail "python3 not found: install python >= $PY_NEED (e.g. apt install python3, or pkg install python on Termux)"
  exit 1
fi
if ! version_at_least "$py" "$PY_NEED"; then
  fail "python3 $py is older than $PY_NEED: the engine uses stdlib features that need $PY_NEED"
  exit 1
fi
note "python3 $py  ok (need >= $PY_NEED)"

node="$(node_version || true)"
if [ -z "$node" ]; then
  warn "node not found: the TUI client needs node >= $NODE_NEED; the engine works without it"
elif version_at_least "$node" "$NODE_NEED"; then
  note "node $node  ok (need >= $NODE_NEED for the TUI)"
else
  warn "node $node is older than $NODE_NEED: the TUI client will not run"
fi

step "venv"
if [ -x .venv/bin/python ]; then
  note ".venv exists, reusing it"
else
  python3 -m venv .venv
fi
# --quiet hides progress, not errors; the extra is what the test suite needs.
.venv/bin/pip install --quiet -e ".[dev]"
note "installed $(.venv/bin/kraken --version)"

step "rust tools"
if cargo_bin >/dev/null; then
  scripts/build-tools.sh
else
  warn "cargo not found: skipping the tools binary (tier-1 fallback applies)"
  note "install rustup (https://rustup.rs) and re-run ./bootstrap.sh to build it"
fi

if [ "${1:-}" = "--tests" ]; then
  step "python tests"
  KRAKEN_IN_BOOTSTRAP=1 .venv/bin/pytest -q -p no:randomly
  step "tui tests"
  if [ -n "$node" ]; then
    ( cd tui && node --test tests/*.test.ts )
  else
    note "node not found: TUI tests skipped, the client needs node >= $NODE_NEED"
  fi
fi

step "next steps"
cat <<'EOF'
  1. cp config.example.toml ~/.config/kraken/config.toml
     (or export KRAKEN_HOME=/path/to/dir so that dir holds config.toml)
  2. edit base_url and model, then export the variable named by api_key_env
  3. .venv/bin/kraken doctor          verify the machine
  4. .venv/bin/kraken run "hello"     one turn in-process
     node tui/src/main.ts -- .venv/bin/kraken --stdio    the TUI
  no key yet? KRAKEN_PROVIDER=echo .venv/bin/kraken run "hello"
EOF

echo "bootstrap: done"

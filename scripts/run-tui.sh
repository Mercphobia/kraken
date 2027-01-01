#!/usr/bin/env bash
# Launch the TUI with whatever Node this machine has.
#
# Termux ships Node 22 LTS: default type stripping is on from 22.18, needs
# --experimental-strip-types on 22.6-22.17, and is absent before 22.6. The
# launcher picks the right invocation instead of failing with a SyntaxError on
# the first `.ts` import.
#
#   scripts/run-tui.sh [engine args...]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$ROOT/scripts/lib.sh"

node_ver="$(node_version || true)"
if [ -z "$node_ver" ]; then
  fail "node not found: pkg install nodejs (Termux) or apt install nodejs (Linux)"
  exit 1
fi

flags=()
if version_at_least "$node_ver" "22.18"; then
  :
elif version_at_least "$node_ver" "22.6"; then
  flags+=(--experimental-strip-types)
  warn "node $node_ver: type stripping sits behind a flag until 22.18"
else
  fail "node $node_ver is older than 22.6: upgrade nodejs (pkg install nodejs)"
  exit 1
fi

engine="${KRAKEN_BIN:-$ROOT/.venv/bin/kraken}"
if [ ! -x "$engine" ]; then
  engine="$(command -v kraken || true)"
fi
if [ -z "$engine" ] || [ ! -x "$engine" ]; then
  fail "kraken engine not found: run ./bootstrap.sh first"
  exit 1
fi

# React + Ink is the default renderer and node_modules is not committed, so a
# fresh `git pull` has the code but not the packages: install them once here
# instead of silently falling back to the plain frame painter. The image
# preview decoders (pngjs, jpeg-js) are checked too, so a pull that only adds
# previews still installs them.
if [ ! -f "$ROOT/tui/node_modules/ink/package.json" ] || \
   [ ! -f "$ROOT/tui/node_modules/pngjs/package.json" ] || \
   [ ! -f "$ROOT/tui/node_modules/jpeg-js/package.json" ]; then
  if command -v npm >/dev/null 2>&1; then
    note "installing the TUI renderer packages (npm install in tui/)..."
    if ! (cd "$ROOT/tui" && npm install --no-audit --no-fund --silent); then
      warn "npm install failed: using the built-in frame painter instead"
    fi
  else
    warn "npm not found: React + Ink unavailable, using the built-in frame painter"
  fi
fi

# The caller's directory is the workspace: only the TUI script path is fixed.
# The client speaks JSON-RPC to the gateway (Hermes shape: client <-> gateway)
# and renders with React + Ink by default; KRAKEN_TUI_RENDERER=frame keeps the
# built-in frame painter.
exec node ${flags[@]+"${flags[@]}"} "$ROOT/tui/src/main.ts" -- "$engine" gateway "$@"

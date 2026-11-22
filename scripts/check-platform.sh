#!/usr/bin/env bash
# Report what this machine is, in the terms Kraken's tiers care about.
# Read-only: it changes nothing, it only measures.
set -euo pipefail

echo "os:        $(uname -s) $(uname -r)"
echo "arch:      $(uname -m)"
if [ -n "${TERMUX_VERSION:-}" ] || [ -d /data/data/com.termux ]; then
  echo "platform:  termux"
elif [ -f /.dockerenv ] || grep -qa container /proc/1/cgroup 2>/dev/null; then
  echo "platform:  container"
else
  echo "platform:  posix"
fi

if command -v python3 >/dev/null 2>&1; then
  echo "python3:   $(python3 --version 2>&1) (need >= 3.11)"
else
  echo "python3:   MISSING (need >= 3.11)"
fi

if command -v node >/dev/null 2>&1; then
  echo "node:      $(node --version) (need >= 22.18 for the TUI)"
else
  echo "node:      missing (the TUI client needs node >= 22.18)"
fi

if command -v cargo >/dev/null 2>&1 || [ -x "$HOME/.cargo/bin/cargo" ]; then
  echo "cargo:     present (tools binary can be built)"
else
  echo "cargo:     missing (tier-1 tools will use the Python fallback)"
fi

if [ -t 0 ] && [ -t 1 ]; then
  echo "terminal:  tty (frame mode available)"
else
  echo "terminal:  plain (line mode; no TTY on stdin/stdout)"
fi

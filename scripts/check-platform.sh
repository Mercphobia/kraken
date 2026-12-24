#!/usr/bin/env bash
# Report what this machine is, in the terms Kraken's tiers care about.
#
# Read-only: it changes nothing, it only measures. The exit status is non-zero
# only when a hard requirement is missing -- python >= 3.11. node and cargo are
# reported in place, with the consequence of not having them, and never turn a
# report into a failure.
set -euo pipefail

source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

PY_NEED="3.11"
NODE_NEED="22.18"
hard=0

printf 'os:        %s %s\n' "$(uname -s)" "$(uname -r)"
printf 'arch:      %s\n' "$(uname -m)"

if [ -n "${TERMUX_VERSION:-}" ] || [ -d /data/data/com.termux ]; then
  printf 'platform:  termux\n'
elif [ -f /.dockerenv ] || grep -qa container /proc/1/cgroup 2>/dev/null; then
  printf 'platform:  container\n'
else
  printf 'platform:  posix\n'
fi

py="$(python_version || true)"
if [ -z "$py" ]; then
  printf 'python3:   MISSING (need >= %s)\n' "$PY_NEED"
  hard=1
elif version_at_least "$py" "$PY_NEED"; then
  printf 'python3:   %s  ok (need >= %s)\n' "$py" "$PY_NEED"
else
  printf 'python3:   %s  TOO OLD (need >= %s)\n' "$py" "$PY_NEED"
  hard=1
fi

node="$(node_version || true)"
if [ -z "$node" ]; then
  printf 'node:      missing (the TUI client needs node >= %s)\n' "$NODE_NEED"
elif version_at_least "$node" "$NODE_NEED"; then
  printf 'node:      %s  ok (need >= %s for the TUI)\n' "$node" "$NODE_NEED"
else
  printf 'node:      %s  TOO OLD (need >= %s for the TUI)\n' "$node" "$NODE_NEED"
fi

if cargo_bin >/dev/null; then
  printf 'cargo:     present (tools binary can be built)\n'
else
  printf 'cargo:     missing (tier-1 tools will use the Python fallback)\n'
fi

clip="$(command -v termux-clipboard-set || command -v wl-copy || command -v xclip || true)"
if [ -n "$clip" ]; then
  printf 'clipboard: %s\n' "$clip"
else
  printf 'clipboard: none (copy degrades to printing the text)\n'
fi

opener="$(command -v termux-open || command -v xdg-open || true)"
if [ -n "$opener" ]; then
  printf 'opener:    %s\n' "$opener"
else
  printf 'opener:    none (paths are printed instead of opened)\n'
fi

if [ -n "${TERMUX_VERSION:-}" ] || [ -d /data/data/com.termux ]; then
  if command -v termux-notification >/dev/null 2>&1; then
    printf 'termux-api: present (notification, clipboard, open)\n'
  else
    printf 'termux-api: absent (pkg install termux-api for clipboard/notification)\n'
  fi
fi

if [ -t 0 ] && [ -t 1 ]; then
  printf 'terminal:  tty (frame mode available)\n'
else
  printf 'terminal:  plain (line mode; no TTY on stdin/stdout)\n'
fi

exit "$hard"

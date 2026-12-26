#!/usr/bin/env bash
# Point git at the repository's tracked hooks.
#
# The hooks in .githooks/ only run when core.hooksPath names them; a fresh
# clone has them inert otherwise. bootstrap.sh calls this, and it is safe to
# run by hand at any time.
set -euo pipefail

cd "$(dirname "$0")/.."

if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "  skipped: not a git checkout"
  exit 0
fi
if [ ! -d .githooks ]; then
  echo "  skipped: no .githooks directory"
  exit 0
fi

git config core.hooksPath .githooks
echo "  ok: git hooks -> .githooks"

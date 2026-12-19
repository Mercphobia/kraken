#!/usr/bin/env bash
# Build the tool binary and stamp it with the target triple and source hash.
#
# The hash is what makes `--version` useful: two builds of the same version
# number are otherwise indistinguishable, and "which binary am I running" is
# the first question after any behaviour change.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$ROOT/scripts/lib.sh"

# rustup puts cargo in ~/.cargo/bin, which non-login shells do not have on PATH.
export PATH="$HOME/.cargo/bin:$PATH"
if ! command -v cargo >/dev/null 2>&1; then
  fail "cargo not found: install rustup (https://rustup.rs) or skip the tools binary"
  exit 1
fi

TARGET="$(rustc -vV | awk '/^host:/ {print $2}')"
HASH="$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo unknown)"
if [ -n "$(git -C "$ROOT" status --porcelain -- tools-rs 2>/dev/null)" ]; then
  HASH="${HASH}-dirty"
fi

export KRAKEN_TARGET="$TARGET"
export KRAKEN_BUILD_HASH="$HASH"

cargo build --release --manifest-path "$ROOT/tools-rs/Cargo.toml" "$@"

BINARY="$ROOT/tools-rs/target/release/kraken-tools"
echo "built: $("$BINARY" --version) ($TARGET, $HASH)"

#!/usr/bin/env bash
# Shared helpers for the installer scripts. Sourced, never executed.
#
# Everything here is plain bash: no package manager, no network, no sudo.
# The installers only name what is missing and let the user decide -- a script
# that reaches for sudo on its own is a script that installs things you did not
# ask for.

# Print one step heading, the shape every bootstrap line uses.
step() {
  printf '== %s ==\n' "$*"
}

# Report one fact under a step. Two-space indent keeps headings readable.
note() {
  printf '  %s\n' "$*"
}

# Something the user should know but that does not stop the installation.
warn() {
  printf 'warning: %s\n' "$*" >&2
}

# Something that stops the installation, with the fix on the next line.
fail() {
  printf 'error: %s\n' "$*" >&2
}

# version_at_least HAVE NEED -- true when HAVE >= NEED, comparing dot-separated
# numeric components (prerelease suffixes are ignored: 22.18.0-rc1 counts as 22.18).
# why: pure bash, because Termux has no `sort -V` and a missing utility must not
# turn a version check into a false "too old".
version_at_least() {
  local have="${1%%-*}" need="${2%%-*}" i hi ni
  local -a h n
  IFS='.' read -r -a h <<<"$have"
  IFS='.' read -r -a n <<<"$need"
  for ((i = 0; i < ${#n[@]}; i++)); do
    hi="${h[i]:-0}"
    hi="${hi//[!0-9]/}"
    ni="${n[i]}"
    if ((10#${hi:-0} > 10#${ni:-0})); then return 0; fi
    if ((10#${hi:-0} < 10#${ni:-0})); then return 1; fi
  done
  return 0
}

# python_version -- "3.14" from the python3 on PATH, or empty when absent.
python_version() {
  command -v python3 >/dev/null 2>&1 || return 1
  python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null
}

# node_version -- "26.12" (major.minor) from the node on PATH, or empty.
node_version() {
  command -v node >/dev/null 2>&1 || return 1
  node --version 2>/dev/null | sed 's/^v//' | awk -F. '{ print $1 "." $2 }'
}

# cargo_bin -- "cargo" when on PATH or in ~/.cargo/bin, empty otherwise.
cargo_bin() {
  if command -v cargo >/dev/null 2>&1; then
    command -v cargo
  elif [ -x "$HOME/.cargo/bin/cargo" ]; then
    printf '%s\n' "$HOME/.cargo/bin/cargo"
  else
    return 1
  fi
}

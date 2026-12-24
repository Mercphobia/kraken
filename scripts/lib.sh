#!/usr/bin/env bash
# Shared helpers for the installer scripts. Sourced, never executed.
#
# Everything here is plain bash: no package manager, no network, no sudo.
# The installers only name what is missing and let the user decide -- a script
# that reaches for sudo on its own is a script that installs things you did not
# ask for.

# Colours only when stdout is a terminal, TERM is not dumb, NO_COLOR is unset.
if [ -t 1 ] && [ -z "${NO_COLOR:-}" ] && [ "${TERM:-dumb}" != "dumb" ]; then
  C_RESET=$'\033[0m'
  C_BOLD=$'\033[1m'
  C_DIM=$'\033[2m'
  C_STEP=$'\033[1;36m'
  C_OK=$'\033[32m'
  C_WARN=$'\033[33m'
  C_ERR=$'\033[31m'
  C_ACC=$'\033[95m'
else
  C_RESET='' C_BOLD='' C_DIM='' C_STEP='' C_OK='' C_WARN='' C_ERR='' C_ACC=''
fi

# Print the small wordmark at the top of an installer, with a subtitle.
banner() {
  [ -t 1 ] || return 0
  [ -z "${KRAKEN_QUIET_BANNER:-}" ] || return 0
  printf '\n%s' "$C_ACC"
  printf '  __                  __              \n'
  printf ' / /_____ ___________/ /__  %s%s%s\n' "$C_BOLD" "${1:-kraken}" "$C_RESET$C_ACC"
  printf '/  %s_%s/ // / __/___/ //_/  %s%s%s\n' "'" "'" "$C_DIM" "${2:-agent harness}" "$C_RESET$C_ACC"
  printf '/_/\_\\_,_/\__/    \_,_/            %s\n' "$C_RESET"
}

# Print one step heading, the shape every bootstrap line uses.
step() {
  printf '\n%s== %s ==%s\n' "$C_STEP" "$*" "$C_RESET"
}

# Report one fact under a step. Two-space indent keeps headings readable.
note() {
  printf '  %s-%s %s\n' "$C_DIM" "$C_RESET" "$*"
}

# Something the user should know but that does not stop the installation.
warn() {
  printf '%swarning:%s %s\n' "$C_WARN" "$C_RESET" "$*" >&2
}

# Something that stops the installation, with the fix on the next line.
fail() {
  printf '%serror:%s %s\n' "$C_ERR" "$C_RESET" "$*" >&2
}

# bin_dir -- where user-writable commands live: $PREFIX/bin on Termux (already
# on PATH), ~/.local/bin elsewhere.
bin_dir() {
  if [ -n "${TERMUX_VERSION:-}" ] || [ -d /data/data/com.termux ]; then
    printf '%s\n' "${PREFIX:-/data/data/com.termux/files/usr}/bin"
  else
    printf '%s\n' "$HOME/.local/bin"
  fi
}

# link_command SRC NAME DESTDIR -- drop a two-line wrapper so a command works
# from any directory after the installer finishes.
link_command() {
  local src="$1" name="$2" dest="$3"
  mkdir -p "$dest"
  cat >"$dest/$name" <<WRAPPER
#!/usr/bin/env bash
exec "$src" "\$@"
WRAPPER
  chmod +x "$dest/$name"
  printf '%s\n' "$dest/$name"
}

# link_commands ROOT -- install the `kraken` and `kraken-tui` wrappers and
# print where they went.
link_commands() {
  local root="$1" dest
  dest="$(bin_dir)"
  link_command "$root/.venv/bin/kraken" kraken "$dest" >/dev/null
  link_command "$root/scripts/run-tui.sh" kraken-tui "$dest" >/dev/null
  printf '%s\n' "$dest"
}

# ensure_on_path DIR -- warn once when DIR is not on PATH.
ensure_on_path() {
  case ":${PATH}:" in
    *":$1:"*) ;;
    *) warn "$1 is not on PATH: export PATH=\"$1:\$PATH\" and open a new shell" ;;
  esac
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

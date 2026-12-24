#!/usr/bin/env bash
# allow-non-ascii: installer status glyphs (arrow, check, cross) and the
# block-letter wordmark, used only on a UTF-8 terminal; every non-UTF-8 or
# piped run gets the ASCII fallbacks below.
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
  C_STEP=$'\033[1;35m'
  C_OK=$'\033[32m'
  C_WARN=$'\033[33m'
  C_ERR=$'\033[31m'
  C_ACC=$'\033[36m'
  C_RULE=$'\033[2;37m'
else
  C_RESET='' C_BOLD='' C_DIM='' C_STEP='' C_OK='' C_WARN='' C_ERR='' C_ACC='' C_RULE=''
fi

# Glyph set: Unicode when the terminal locale is UTF-8 and stdout is a
# terminal; plain words everywhere else (pipes, LC_ALL=C, TERM=dumb).
_lang="${LC_ALL:-${LC_CTYPE:-${LANG:-}}}"
_lang="${_lang,,}"
_utf8=0
case "$_lang" in
  *utf-8* | *utf8*) _utf8=1 ;;
esac
A_ARROW="->"
A_OK="ok"
A_FAIL="x"
A_DOT="-"
_art=0
if [ -t 1 ] && [ "$_utf8" = 1 ] && [ "${TERM:-dumb}" != "dumb" ]; then
  A_ARROW=$(printf '\342\206\222')
  A_OK=$(printf '\342\234\223')
  A_FAIL=$(printf '\342\234\227')
  A_DOT=$(printf '\302\267')
  _art=1
fi

# A dim rule across the terminal, for the closing card.
rule() {
  local width="${COLUMNS:-70}" i line=""
  [ "$width" -ge 40 ] 2>/dev/null || width=70
  [ "$width" -le 78 ] || width=78
  for ((i = 0; i < width; i++)); do line="$line-"; done
  printf '%s%s%s\n' "$C_RULE" "$line" "$C_RESET"
}

# banner TITLE SUBTITLE -- the block-letter wordmark on a wide UTF-8 terminal,
# a small ASCII mark everywhere else. Silent when not a terminal, or when the
# wrapping installer already drew it (KRAKEN_QUIET_BANNER=1).
banner() {
  [ -t 1 ] || return 0
  [ -z "${KRAKEN_QUIET_BANNER:-}" ] || return 0
  local width="${COLUMNS:-80}"
  printf '\n'
  if [ "$_art" = 1 ] && [ "$width" -ge 62 ]; then
    printf '%s' "$C_STEP"
    printf '██╗  ██╗██████╗  █████╗ ██╗  ██╗███████╗███╗   ██╗\n'
    printf '██║ ██╔╝██╔══██╗██╔══██╗██║ ██╔╝██╔════╝████╗  ██║\n'
    printf '█████╔╝ ██████╔╝███████║█████╔╝ █████╗  ██╔██╗ ██║\n'
    printf '██╔═██╗ ██╔══██╗██╔══██║██╔═██╗ ██╔══╝  ██║╚██╗██║\n'
    printf '██║  ██╗██║  ██║██║  ██║██║  ██╗███████╗██║ ╚████║\n'
    printf '╚═╝  ╚═╝╚═╝  ╚═╝╚═╝  ╚═╝╚═╝  ╚═╝╚══════╝╚═╝  ╚═══╝\n'
    printf '%s' "$C_RESET"
  else
    printf '%s  K R A K E N%s\n' "$C_STEP" "$C_RESET"
  fi
  printf '  %s%s%s  %s%s%s\n\n' "$C_BOLD" "${1:-install}" "$C_RESET" "$C_DIM" "${2:-agent harness}" "$C_RESET"
}

# Print one step heading, the shape every bootstrap line uses.
step() {
  printf '\n%s%s %s%s\n' "$C_STEP" "$A_ARROW" "$*" "$C_RESET"
}

# Something being worked on right now: "-> checking for git...".
act() {
  printf '  %s%s%s %s\n' "$C_ACC" "$A_ARROW" "$C_RESET" "$*"
}

# A finished thing: "✓ git found".
ok() {
  printf '  %s%s%s %s\n' "$C_OK" "$A_OK" "$C_RESET" "$*"
}

# Report one fact under a step.
note() {
  printf '  %s%s%s %s\n' "$C_DIM" "$A_DOT" "$C_RESET" "$*"
}

# Something the user should know but that does not stop the installation.
warn() {
  printf '  %s%s%s %swarning:%s %s\n' "$C_WARN" "$A_FAIL" "$C_RESET" "$C_WARN" "$C_RESET" "$*" >&2
}

# Something that stops the installation, with the fix on the next line.
fail() {
  printf '  %s%s%s %serror:%s %s\n' "$C_ERR" "$A_FAIL" "$C_RESET" "$C_ERR" "$C_RESET" "$*" >&2
}

# summary TITLE LINES... -- the closing card: a rule, the title with a check,
# then one dim line per fact.
summary() {
  local title="$1" line
  shift
  printf '\n'
  rule
  printf '  %s%s%s %s%s%s\n' "$C_OK" "$A_OK" "$C_RESET" "$C_BOLD" "$title" "$C_RESET"
  for line in "$@"; do
    printf '    %s%s%s\n' "$C_DIM" "$line" "$C_RESET"
  done
  rule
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

# node_version -- "26.12" (major.minor) from the node on PATH, or empty when absent.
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

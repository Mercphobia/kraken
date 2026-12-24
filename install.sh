#!/usr/bin/env bash
# allow-non-ascii: installer status glyphs (arrow, check, cross) and the
# block-letter wordmark, used only on a UTF-8 terminal; everything else falls
# back to ASCII.
# One line, from nothing to `kraken`:
#
#   curl -fsSL https://raw.githubusercontent.com/Mercphobia/kraken/main/install.sh | bash
#
# Clones (or updates) the repository under ~/kraken, then hands over to the
# platform installer (scripts/install-termux.sh on a phone, scripts/install-linux.sh
# elsewhere), which bootstraps .venv + the tools binary and links the `kraken`
# and `kraken-tui` commands.
#
#   install.sh [--tests] [--dir DIR] [--ref REF] [--repo URL] [--help]
set -euo pipefail

KRAKEN_DIR="${KRAKEN_DIR:-$HOME/kraken}"
KRAKEN_REPO_URL="${KRAKEN_REPO_URL:-https://github.com/Mercphobia/kraken.git}"
KRAKEN_REF="${KRAKEN_REF:-main}"
EXTRA=()

usage() {
  cat <<'USAGE'
One line: from nothing to the `kraken` and `kraken-tui` commands.

  curl -fsSL https://raw.githubusercontent.com/Mercphobia/kraken/main/install.sh | bash
  curl -fsSL .../install.sh | bash -s -- --tests

Options:
  --dir DIR     where the repository lives (default ~/kraken)
  --ref REF     branch or tag to check out (default main)
  --repo URL    clone from somewhere else (default the GitHub repo)
  --tests       run the Python and TUI suites after installing
  --help        this text
USAGE
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    -h | --help)
      usage
      exit 0
      ;;
    --tests) EXTRA+=(--tests) ;;
    --dir)
      [ "$#" -ge 2 ] || { printf 'error: --dir needs a value\n' >&2; exit 2; }
      KRAKEN_DIR="$2"
      shift
      ;;
    --dir=*) KRAKEN_DIR="${1#*=}" ;;
    --ref)
      [ "$#" -ge 2 ] || { printf 'error: --ref needs a value\n' >&2; exit 2; }
      KRAKEN_REF="$2"
      shift
      ;;
    --ref=*) KRAKEN_REF="${1#*=}" ;;
    --repo)
      [ "$#" -ge 2 ] || { printf 'error: --repo needs a value\n' >&2; exit 2; }
      KRAKEN_REPO_URL="$2"
      shift
      ;;
    --repo=*) KRAKEN_REPO_URL="${1#*=}" ;;
    *)
      printf 'error: unknown option %s (try --help)\n' "$1" >&2
      exit 2
      ;;
  esac
  shift
done

# --- look (a small copy of scripts/lib.sh, so this file works before the
# clone exists; the installer it hands over to uses the full library) --------
if [ -t 1 ] && [ -z "${NO_COLOR:-}" ] && [ "${TERM:-dumb}" != "dumb" ]; then
  C_RESET=$'\033[0m'
  C_BOLD=$'\033[1m'
  C_DIM=$'\033[2m'
  C_STEP=$'\033[1;35m'
  C_OK=$'\033[32m'
  C_WARN=$'\033[33m'
  C_ERR=$'\033[31m'
  C_ACC=$'\033[36m'
else
  C_RESET='' C_BOLD='' C_DIM='' C_STEP='' C_OK='' C_WARN='' C_ERR='' C_ACC=''
fi
_lang="${LC_ALL:-${LC_CTYPE:-${LANG:-}}}"
_lang="${_lang,,}"
_utf8=0
case "$_lang" in
  *utf-8* | *utf8*) _utf8=1 ;;
esac
A_ARROW="->"
A_OK="ok"
A_FAIL="x"
_art=0
if [ -t 1 ] && [ "$_utf8" = 1 ] && [ "${TERM:-dumb}" != "dumb" ]; then
  A_ARROW=$(printf '\342\206\222')
  A_OK=$(printf '\342\234\223')
  A_FAIL=$(printf '\342\234\227')
  _art=1
fi
step() { printf '\n%s%s %s%s\n' "$C_STEP" "$A_ARROW" "$*" "$C_RESET"; }
act() { printf '  %s%s%s %s\n' "$C_ACC" "$A_ARROW" "$C_RESET" "$*"; }
ok() { printf '  %s%s%s %s\n' "$C_OK" "$A_OK" "$C_RESET" "$*"; }
note() { printf '  %s%s%s\n' "$C_DIM" "$*" "$C_RESET"; }
warn() { printf '  %s%s%s %swarning:%s %s\n' "$C_WARN" "$A_FAIL" "$C_RESET" "$C_WARN" "$C_RESET" "$*" >&2; }
fail() {
  printf '  %s%s%s %serror:%s %s\n' "$C_ERR" "$A_FAIL" "$C_RESET" "$C_ERR" "$C_RESET" "$*" >&2
  exit 1
}

printf '\n'
if [ "$_art" = 1 ] && [ "${COLUMNS:-80}" -ge 62 ] 2>/dev/null; then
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
printf '  %sone-line installer%s  %s%s%s\n' "$C_BOLD" "$C_RESET" "$C_DIM" "${KRAKEN_REF} -> ${KRAKEN_DIR}" "$C_RESET"

step "platform"
act "Detecting platform..."
if [ -n "${TERMUX_VERSION:-}" ] || [ -d /data/data/com.termux ]; then
  OS="termux"
  ok "Termux on $(uname -m) (kernel $(uname -r | cut -d- -f1-2))"
else
  OS="linux"
  ok "Linux $(uname -m) (kernel $(uname -r))"
fi

# git is needed before anything can be cloned. Termux has pkg and needs no
# sudo; on Linux the packages stay the user's call.
if command -v git >/dev/null 2>&1; then
  ok "git $(git --version | awk '{print $3}')"
else
  [ "$OS" = "termux" ] || fail "git is missing: install it first (apt install git / dnf install git / pacman -S git)"
  act "Installing git with pkg..."
  pkg install -y git >/dev/null 2>&1 || fail "git is missing: run 'pkg install git' first"
  ok "git installed"
fi

step "source"
try_clone() {
  act "Cloning $KRAKEN_REPO_URL ($KRAKEN_REF) into $KRAKEN_DIR..."
  if git clone --quiet --depth 1 --branch "$KRAKEN_REF" "$KRAKEN_REPO_URL" "$KRAKEN_DIR" 2>/dev/null; then
    ok "cloned into $KRAKEN_DIR"
    return 0
  fi
  # A private GitHub repo over https fails without credentials: try gh, then
  # the ssh url before giving up with an instruction.
  if command -v gh >/dev/null 2>&1; then
    act "https clone refused, trying gh repo clone..."
    if gh repo clone "${KRAKEN_REPO_URL#https://github.com/}" "$KRAKEN_DIR" -- --depth 1 >/dev/null 2>&1; then
      ok "cloned with gh"
      return 0
    fi
  fi
  case "$KRAKEN_REPO_URL" in
    https://github.com/*/*)
      act "trying the ssh url..."
      if git clone --quiet --depth 1 --branch "$KRAKEN_REF" "git@github.com:${KRAKEN_REPO_URL#https://github.com/}" "$KRAKEN_DIR" 2>/dev/null; then
        ok "cloned over ssh"
        return 0
      fi
      ;;
  esac
  return 1
}

if [ -d "$KRAKEN_DIR/.git" ]; then
  act "Updating $KRAKEN_DIR..."
  git -C "$KRAKEN_DIR" fetch --quiet origin "$KRAKEN_REF" || true
  git -C "$KRAKEN_DIR" checkout --quiet "$KRAKEN_REF" || true
  if git -C "$KRAKEN_DIR" pull --ff-only --quiet; then
    ok "updated to $(git -C "$KRAKEN_DIR" rev-parse --short HEAD)"
  else
    note "$KRAKEN_DIR kept as is (could not fast-forward)"
  fi
else
  try_clone || fail "clone failed: $KRAKEN_REPO_URL ($KRAKEN_REF). Private repo? run 'gh auth login', set KRAKEN_TOKEN, or point KRAKEN_REPO_URL at a reachable copy."
fi

export KRAKEN_QUIET_BANNER=1
if [ "$OS" = "termux" ]; then
  step "install"
  exec bash "$KRAKEN_DIR/scripts/install-termux.sh" ${EXTRA[@]+"${EXTRA[@]}"}
else
  step "install"
  exec bash "$KRAKEN_DIR/scripts/install-linux.sh" ${EXTRA[@]+"${EXTRA[@]}"}
fi

#!/usr/bin/env bash
# Prepare a separate agent user for `isolation = "user"`.
#
# Prints every command it would run and asks before executing any of them.
# Nothing here uses sudo silently; the operator sees the exact commands first.
set -uo pipefail

agent="${KRAKEN_AGENT_USER:-kraken-agent}"
operator="${SUDO_USER:-${USER:-$(id -un)}}"

print_commands() {
  cat <<EOF
# 1. create the unprivileged agent account (no login shell, no sudo)
sudo useradd --system --create-home --shell /usr/sbin/nologin $agent

# 2. let the operator run tools as $agent without a password
echo '$operator ALL=($agent) NOPASSWD: ALL' | sudo tee /etc/sudoers.d/kraken-$agent
sudo chmod 0440 /etc/sudoers.d/kraken-$agent

# 3. make the workspace writable by both identities
sudo chgrp -R $agent "$workspace"
sudo chmod -R g+rwX "$workspace"

# 4. keep the engine home private to the operator
chmod 0700 "\${XDG_CONFIG_HOME:-\$HOME/.config}/kraken" 2>/dev/null || true
EOF
}

case "${1:-}" in
  -h|--help)
    cat <<'USAGE'
Prepare a separate `kraken-agent` user for user-mode isolation.

  scripts/setup-isolation.sh --print     print the commands, run nothing
  scripts/setup-isolation.sh [workspace] print, ask, then run on confirmation

The script never invokes sudo silently; it shows the commands first.
USAGE
    exit 0
    ;;
  --print)
    workspace="$(pwd)"
    print_commands
    exit 0
    ;;
esac

workspace="${1:-$(pwd)}"
echo "Commands for user-mode isolation (workspace: $workspace):"
print_commands
echo
if [ ! -t 0 ]; then
  echo "non-interactive shell: nothing was run (re-run with a TTY or copy the commands above)" >&2
  exit 0
fi
read -r -p "Run these commands now? [y/N] " answer
case "$answer" in
  y|Y|yes|YES)
    sudo useradd --system --create-home --shell /usr/sbin/nologin "$agent" || true
    printf '%s ALL=(%s) NOPASSWD: ALL\n' "$operator" "$agent" \
      | sudo tee "/etc/sudoers.d/kraken-$agent" >/dev/null
    sudo chmod 0440 "/etc/sudoers.d/kraken-$agent"
    sudo chgrp -R "$agent" "$workspace"
    sudo chmod -R g+rwX "$workspace"
    chmod 0700 "${XDG_CONFIG_HOME:-$HOME/.config}/kraken" 2>/dev/null || true
    echo "done: export KRAKEN_ISOLATION=user"
    ;;
  *)
    echo "cancelled: nothing was run"
    ;;
esac

---
name: bash-scripting
description: Bash: strict mode, quoting, getopts, shellcheck
---

# Bash scripting

## Skeleton

```bash
#!/usr/bin/env bash
set -euo pipefail
IFS=$'\n\t'
usage() { echo "usage: $0 [-n name] target" >&2; exit 2; }
while getopts ":n:h" opt; do
  case $opt in n) name=$OPTARG ;; h) usage ;; *) usage ;; esac
done
shift $((OPTIND - 1))
target=${1:?need a target}
```

## Rules

- Quote every expansion: `"$var"`, `"$(cmd)"`, `"${arr[@]}"`.
- `[[ ... ]]` over `[ ... ]`; `(( ))` for arithmetic.
- `trap 'rm -rf "$tmp"' EXIT`; `tmp=$(mktemp -d)` for temp files.
- Read lines: `while IFS= read -r line; do ...; done < file`.
- Fail loud: `: "${VAR:?must be set}"`; check `command -v jq`.
- Prefer `printf` over `echo` for data; `
` handling differs.
- Parallelism: `xargs -P "$(nproc)" -I{} cmd {}` or `wait -n`.

## Check

- `shellcheck script.sh` (fix every SC warning), `bash -n script.sh`.
- Run with `bash -x` when it misbehaves; `set -x` inside a section.

## Output

Script with usage, strict mode, shellcheck clean, exit codes documented.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.

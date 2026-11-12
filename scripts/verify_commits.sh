#!/usr/bin/env bash
# Fail if any commit being pushed lacks a valid signature.
#
# "Mostly signed" is unsigned. One --no-gpg-sign in the history is enough to
# make the signature meaningless, because after that the absence of a signature
# no longer tells you anything.
set -uo pipefail

cd "$(dirname "$0")/.."

if ! git rev-parse --git-dir >/dev/null 2>&1; then
  echo "  skipped: not a git repository"
  exit 0
fi

# Compare against the upstream branch when it exists; otherwise check the whole
# history, which is correct for a repository that has not been pushed yet.
if git rev-parse --verify --quiet origin/main >/dev/null 2>&1; then
  range="origin/main..HEAD"
else
  range="HEAD"
fi

mapfile -t commits < <(git rev-list --no-merges "$range" 2>/dev/null)

if [ "${#commits[@]}" -eq 0 ]; then
  echo "  ok: no commits to verify in $range"
  exit 0
fi

failed=0
for sha in "${commits[@]}"; do
  if git verify-commit "$sha" >/dev/null 2>&1; then
    printf '  ok   %s\n' "$(git log -1 --format='%h %s' "$sha")"
  else
    printf '  FAIL %s (unsigned or unverifiable)\n' \
      "$(git log -1 --format='%h %s' "$sha")"
    failed=1
  fi
done

if [ "$failed" -ne 0 ]; then
  cat <<'EOF'

Unsigned commits found. Configure signing before authoring:

  git config gpg.format ssh
  git config user.signingkey ~/.ssh/id_ed25519.pub
  git config gpg.ssh.allowedSignersFile ~/.ssh/allowed_signers
  git config commit.gpgsign true

An existing unsigned commit can be re-signed with:

  git rebase --exec 'git commit --amend --no-edit -S' <base>

See docs/17-commit-and-language.md.
EOF
  exit 1
fi

echo "  ok: ${#commits[@]} commit(s) signed"

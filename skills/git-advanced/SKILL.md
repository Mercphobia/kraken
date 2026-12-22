---
name: git-advanced
description: Git: rebase, bisect, worktree, reflog, hooks
---

# Git advanced

## Clean history

- Interactive rebase last n: `git rebase -i HEAD~n` (squash, reword,
  drop); `git commit --amend --no-edit`; after a rewrite,
  `git push --force-with-lease` on your branch only.
- Move a change to a new branch: `git switch -c new`, git reset
  `--hard`/`--soft` on the old one as needed.
- Cherry-pick a fix: `git cherry-pick <sha> -x`; revert a merge:
  `git revert -m 1 <merge-sha>`.

## Find and recover

- `git bisect start; git bisect bad; git bisect good <ref>` until
  "first bad commit"; `git bisect run ./test.sh` automates it.
- `git reflog` shows every HEAD move -- recover lost commits with
  `git reset --hard <sha>` / `git branch rescue <sha>`.
- `git log -S"string" -p` finds when a line appeared (pickaxe);
  `git blame -L 10,20 file` for who/when; `git show <sha>:path`.
- `git stash push -m "wip"; git stash pop`; `git worktree add ../wt
  branch` for a second checkout without cloning.

## Hooks and config

- `.git/hooks/pre-commit` (or `core.hooksPath` to a tracked dir);
  pre-push gate; `git config --get-regexp`; `git commit --fixup <sha>`
  + `rebase -i --autosquash`.

## Output

The commit graph, the recovered or reverted state, and the bisect
result.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.

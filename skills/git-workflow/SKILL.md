---
name: git-workflow
description: Branch, commit, open a PR, watch CI, merge
---

# Git workflow

## Steps

1. `git switch -c feat/<topic>` from an up-to-date `main`.
2. Small commits, imperative subject, body explains why (wrap at 72).
3. Run the repo's checks before pushing (`./gate.sh`, `pytest -q`,
   `npm test`); read the real output and fix until green.
4. `git push -u origin feat/<topic>`, open a PR with `gh pr create
   --fill`, then edit the body: what changed, why, how to test.
5. Watch CI: `gh pr checks --watch`; on failure read the job log
   (`gh run view <id> --log-failed`) instead of guessing.
6. Review your own diff: `git diff main...HEAD`.
7. Merge when green: `gh pr merge --squash --delete-branch`.

## If a rewrite is needed

- `git push --force-with-lease` on your own branch only.

## Output

PR link, CI state, merge commit.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `read`, `edit`.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.

---
name: refactor-legacy
description: Refactor legacy code: seams, tests, strangler, safe
---

# Refactoring legacy code

## Before touching anything

1. Get it running and reproduce the reported behavior with a real input
   (the "golden" case). Note the exact output.
2. If there are no tests: write characterization tests around the
   behavior you are about to change (input -> current output), even if
   the behavior looks wrong; pin it, then change it deliberately.

## Find the seam

- The smallest place to change: a function you can call in isolation, a
  repository interface, a module boundary. Extract a seam (parameterize
  the dependency: clock, http client, db) so tests do not need the world.
- Strangler fig for big rewrites: put the new implementation behind the
  same entry point, route a fraction of the calls to it (flag/percent),
  compare results, then flip.

## Move in small steps

- One refactor per commit: rename, extract function, inline var,
  replace conditional with lookup table. Run the tests after each.
- Pure moves first (no behavior change), behavior changes separately;
  never mix a rename with a fix -- the diff becomes unreviewable.
- Determine what is dead with usage search (`rg`) before deleting;
  delete in its own commit.

## Verify

- Run the full suite; diff the outputs of old vs new on a sample of
  real data (a shadow run).
- Add the missing test at the newly exposed seam so the next change is
  easier.

## Output

The characterization test, the step list, and the diff that proves the
behavior is the same (or intentionally different).

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `write`, `list`, `search`.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.

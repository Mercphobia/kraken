---
name: python-debug
description: Find and fix a Python bug: repro, pdb, bisect
---

# Python debugging

## Steps

1. Repro first: the smallest script or test that fails on the reported
   symptom and passes once fixed. No repro, no fix.
2. Read the traceback bottom-up: the last frame in your code is the site.
   `pytest -x --pdb` drops you there.
3. Inspect live: `breakpoint()`, then `p expr`, `n`, `s`, `u` (up),
   `w` (stack), `pp locals()`.
4. No debugger available: `faulthandler.dump_traceback_later(30)`.
5. Binary search a regression: `git bisect start`, `git bisect bad`,
   `git bisect good <ref>`.
6. Data-heavy bug: trim the input (remove half the items; if it still
   reproduces, keep that half).
7. Fix at the root, add a regression test, run the suite.

## Output

The repro command, the root cause in one sentence, the fix, the new test.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.

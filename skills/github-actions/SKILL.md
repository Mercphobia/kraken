---
name: github-actions
description: CI: workflow syntax, matrix, cache, OIDC, secrets
---

# GitHub Actions

## Workflow

```yaml
name: ci
on: [push, pull_request]
permissions: { contents: read }
jobs:
  test:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        python: ["3.11", "3.12"]
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: ${{ matrix.python }}
          cache: pip
      - run: pip install -e ".[dev]" && pytest -q
```

## Patterns

- Least privilege `permissions:` per workflow; pin actions by tag
  (`@v4`) or SHA for the serious ones.
- Cache: `actions/cache` or the setup-* `cache:` option; key includes
  the lockfile hash.
- Matrix: `fail-fast: false` to see all failures; `include`/`exclude`.
- Secrets: `${{ secrets.NAME }}` in env; never echo. OIDC to a cloud:
  `permissions: { id-token: write }` + `aws-actions/configure-aws-credentials`.
- Artifacts: `actions/upload-artifact` / `download-artifact` across jobs.
- Reusable: `workflow_call` workflows; compose steps with `needs:`.

## Big gotchas

- `pull_request_target` runs with secrets -- do not check out PR code
  after it. Expressions in `run:` are shell injection when the value is
  attacker-controlled: put it in `env:` and quote.

## Output

Green run with the job log link, and the failing step name in the PR.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `shell`, `read`, `write`.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.

---
name: security-review
description: Code review for security: OWASP, secrets, deps, SAST
---

# Security code review

## Pass 1 -- the quick wins

- Secrets: `gitleaks detect --source .` and `rg -i "(api[_-]?key|secret|
  token|password)\s*[:=]"` -- check git history too.
- Dependencies: `pip-audit` / `npm audit` / `cargo audit` / `osv-scanner`
  -- fix the critical/high first; check lockfile committed.
- SAST: `semgrep --config auto src/`, `bandit -r src` (Python),
  `gosec ./...`; treat high-confidence hits as bugs to prove.

## Pass 2 -- code paths

- Auth: every route guarded; object access checks ownership (IDOR) --
  look for a lookup by `id` without `user_id`.
- Input: parameterized SQL (no f-strings in queries), output encoding
  (templates auto-escape), shell calls with a list not a string,
  `os.path.join` + `resolve` vs traversal, SSRF allowlist.
- Uploads: extension + content check, stored outside webroot, random
  names; parse limits.
- Secrets at runtime from env/vault; logs without tokens.
- Crypto: bcrypt/argon2 for passwords, `secrets` module not `random`,
  TLS verify on.

## Pass 3 -- config

- Debug off in prod; CORS restricted; cookies `Secure; HttpOnly;
  SameSite`; CSP header; rate limits on auth.
- Error responses without stack traces.

## Output

Findings with file:line, the exploit input, severity, and the fix diff.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `shell`, `list`.
- Done means the Output section above is filled from real command output, not
  summarised.

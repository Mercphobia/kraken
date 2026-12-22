---
name: c2-frameworks
description: C2: beacon design, redirector, malleable profiles
---

# C2 operations

## Pick or build

- Sliver: `sliver-server`, `generate --mtls <ip> --os windows --format
  shellcode`, listeners with `mtls`, `wg`, `http`, `dns`.
- Havoc / Mythic: heavier; use for a full team server with multiple
  listeners.
- Minimal custom: HTTPS beacon, JSON body `{"id":..., "out":...}`,
  response `{"cmd":..., "args":...}`; sleep 60s with +/-30% jitter.

## Infrastructure

- Redirector: Caddy/nginx reverse proxy in front of the team server; the
  beacon talks to the redirector only, the team server is IP-allowlisted
  to the redirector.
- Domain: lookalike with a valid cert (Let's Encrypt), CDN in front for
  domain fronting where it still works.
- Kill switch: a path that returns 404 and a `stop` command in the
  implant.

## Profiles

- Malleable C2 (Cobalt-like syntax): set `http-get` uri, `Host`,
  `User-Agent`, `Accept`, server output transform (base64 + prepend), and
  `http-post` for output.
- DNS: encode chunks in subdomains, keep labels short, respond with TXT.

## Output

Listener list, beacon proof (first check-in), and the redirector chain.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.

---
name: ctf-workflow
description: CTF: triage the challenge, identify, exploit, flag
---

# CTF workflow

## Triage (first five minutes)

1. Read the prompt, the title, the attachments, the points.
2. `file` everything; `exiftool`, `binwalk -e`, `strings` for hidden bits.
3. Classify: web / pwn / rev / crypto / misc / forensics, then open the
   right tool.

## Quick probes per class

- web: `curl -sI`, `/robots.txt`, page source, cookies, params -- then
  the usual ten bugs (SQLi, SSTI, XSS, SSRF, upload, JWT).
- pwn: checksec, cyclic offset, ROP -- see the binary-exploit skill.
- rev: run it under `strace`, then `ltrace`; the flag check is usually a
  strcmp you can read.
- crypto: identify the scheme, look for small parameters (e=3, small n,
  same modulus), then apply the known formula.
- forensics: file type, metadata, slack space, archives inside archives,
  timestamps.

## Rules

- Keep `notes.md` with commands and their output as you go.
- Read the flag format first (README or prompt).
- Stuck: read the title again; it usually names the trick.

## Output

The flag and the shortest command path to it.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Done means the Output section above is filled from real command output, not
  summarised.

---
name: log-forensics
description: Find what happened in journals and web server logs
---

# Log forensics

## Where to look

- System: `journalctl -u <unit> --since "2 hours ago"`, `journalctl -b -1`.
- Auth: `/var/log/auth.log` or `journalctl -u ssh`: grep `Failed`,
  `Accepted`, and the source IP.
- Web: `/var/log/nginx/access.log`, `error.log`; apache equivalents.
- App: the session journals (`*.ndjson`) and app logs under the service dir.

## Method

1. Fix the time window first (UTC vs local); convert once.
2. Grep an anchor: the incident timestamp, the username, the IP, the
   request path, or the error string.
3. Correlate: same IP across auth + web + app logs; same session id.
4. Read around a hit, not just the hit: 20 lines before and after.
5. Count: `awk '{print $1}' access.log | sort | uniq -c | sort -rn | head`.

## Output

A timeline (time, source, event) and the evidence line for each step.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.

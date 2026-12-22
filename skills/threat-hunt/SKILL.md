---
name: threat-hunt
description: Hunt: hypothesis, IOC sweeps, Sigma, anomaly queries
---

# Threat hunting

## Build the hypothesis

- Start from a technique, not a tool: "who would use `schtasks` from a
  service account at 03:00?" Map to ATT&CK; write the expected telemetry.
- One hypothesis = one query = one expected benign baseline; anything
  off-baseline is a lead.

## Telemetry to sweep

- Process: cmdline + parent (Sysmon 1), script block logging (4104),
  module load (7), DNS (22), network (3).
- Auth: 4624/4625/4648, 4768/4769 (Kerberos), 4688 (create process).
- Cloud: CloudTrail `AssumeRole`, `GetObject`, `CreateAccessKey`;
  Entra ID sign-in logs from a new ASN.
- Linux: auditd execve, `journalctl -u sshd`, cron edits, `authorized_keys`.

## Queries

- IOC sweep: loop the IP/hash/domain list against the last 30 days
  (`search` in splunk/elastic or `grep` over exported logs).
- Anomaly: outbound bytes z-score per host; rare parent-child pairs;
  first-seen binary path; DNS to newly registered domains.
- Sigma: `sigma convert -t splunk rules/` to generate queries from a
  rule; write the rule first if it does not exist.
- Sequence: `A then B within 5m` (e.g. `certutil -urlcache` then a
  new service) as the high-signal query.

## Output

Hypothesis, query, hits, verdict per hit (true/false positive, why),
and the new detection rule it produced.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `write`, `list`, `search`.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.

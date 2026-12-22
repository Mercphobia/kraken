---
name: forensics-ir
description: IR: triage, volatile evidence, timeline, containment
---

# Incident response and forensics

## Order of volatility (capture first)

1. Memory: `winpmem_mini_x64.exe mem.raw` or LiME (`insmod lime.ko
   "path=/tmp/mem.lime format=lime"`); `avml` on Linux.
2. Network: `ss -tnp`, `netstat -ano`, `lsof -i`, ARP table, established
   connections to rare IPs.
3. Processes: `ps auxf` / `Get-Process | fl *`, loaded modules, handles.
4. Disk: image (`dd if=/dev/sda of=/mnt/disk.img bs=1M` or FTK Imager)
   before touching evidence.

## Triage questions

- What ran, under which user, from where? (process tree, parent, hash)
- Persistence: Run keys, scheduled tasks, services, cron, authorized
  keys, systemd units, launch agents.
- Lateral: logon events (4624/4625, 4648), `last`, `wtmp`, SMB shares.
- Exfil: DNS queries, egress firewall logs, large uploads.

## Analysis

- Memory (Volatility 3): `vol -f mem.raw windows.pslist`, `pstree`,
  `cmdline`, `netscan`, `dlllist`, `malfind`, `hashdump`; Linux:
  `linux.pslist`, `linux.bash`.
- Timeline: parse `$MFT`/bodyfile with `plaso` (`log2timeline.py`),
  and journal from `evtx` -> `evtx_dump.py`, merge into one timeline.
- Malware: `file`, `strings`, YARA scan (`yara rules.yar sample`),
  sandbox detonation for behavior.

## Containment / eradication

- Isolate the host (EDR network contain), disable the account, rotate
  credentials that touched it; kill persistence, patch the entry point,
  then reimage where root is suspected.

## Output

A timeline (time, host, event, evidence) and the containment actions.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.

---
name: anti-forensics
description: Log wipe, timestomp, shred, stego, hiding traces
---

# Anti-forensics

## Logs

- Linux: `journalctl --rotate && journalctl --vacuum-time=1s`; truncate
  files in `/var/log` (`truncate -s0 auth.log`), remove your own lines
  from `wtmp`/`lastlog` with `utmpdump` or `logtamper`.
- Windows: `wevtutil cl System`, `wevtutil cl Security`; clear PowerShell
  history file; `wevtutil qe Security /c:1 /f:text`.
- Web: edit nginx/apache access.log lines; grep out your IP/UA.

## Time

- change timestamps: `touch -t 202401010000 file`; on Windows
  `SetFileTime` or PowerShell `(Get-Item f).LastWriteTime = ...`.
- USN journal / prefetch: deletion of the journal ends the record.

## Wipe

- Linux: `shred -n 3 -z file`; whole disk: `cryptsetup` or `shred` on
  the block device; `wipefs -a`.
- Windows: `cipher /w:C:`; `sdelete -z` for free space.
- SSD caveat: TRIM/wear leveling leaves copies unseen by the OS --
  encryption from the first use (BitLocker/LUKS) is what makes a wipe
  reliable.

## Hiding in plain sight

- Steganography: `steghide embed -cf cover.jpg -ef secret.txt`, extract
  `steghide extract -sf img.jpg`; `zsteg` for PNG LSB (with `-b1`).
- Alternate data streams: `echo data > file:hidden` (NTFS); `type
  file:hidden`.
- Encrypted container: VeraCrypt file volume; LUKS on a loop device.
- Plausible deniability: VeraCrypt hidden volume; Tails persistent
  volume with a passphrase.

## Output

What was cleared, and the before/after evidence that it is gone.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.

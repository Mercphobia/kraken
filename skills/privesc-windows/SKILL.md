---
name: privesc-windows
description: Windows PE: tokens, Potato, services, Unquoted path
---

# Windows privilege escalation

## Enumerate

- `whoami /all`, `whoami /priv`, `net user`, `net localgroup administrators`
- `systeminfo`, `wmic qfe list` (missing patches), `wmic service list brief`
- Unquoted service paths: `wmic service get name,pathname | findstr /v
  /i "C:\\Windows"` -- a path with spaces and no quotes at a writable dir.
- AlwaysInstallElevated: both HKLM/HKCU `...\Installer` keys = 1.
- Credentials: `cmdkey /list`, `reg query HKLM /f password /t REG_SZ /s`,
  `dir /s *pass* *cred* *.config` in user dirs.
- Automated: `winPEAS.exe`, `Seatbelt.exe -group=all`.

## Exploit

- Token privileges: `SeImpersonate` / `SeAssignPrimaryToken` ->
  PrintSpoofer / GodPotato / JuicyPotato: `PrintSpoofer.exe -i -c cmd`.
- `SeBackupPrivilege`: copy SAM/SYSTEM with reg save and dump hashes.
- Writable service binary or config: overwrite the exe (or binPath), then
  `sc start <svc>`.
- Unquoted path: put `C:\Program.exe` where the path has a space and is
  writable; restart the service.
- DLL hijack: a missing DLL the service loads from a writable dir.
- Kernel/OS exploit: match build to MS16-*, CVE-2020-0787, etc.

## Output

The vector, the command that produced `nt authority\system`, and proof.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.

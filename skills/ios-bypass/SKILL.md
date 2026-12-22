---
name: ios-bypass
description: iOS: Frida, keychain dump, jailbreak detection bypass
---

# iOS testing

## Setup (jailbroken or bootlooped device)

- `frida-server` on device (same arch as the app), then
  `frida -U -f <bundle id> -l hook.js`.
- `objection -g <bundle> explore`: `ios keychain dump`, `ios nsuserdefaults
  get`, `ios hooking list classes`.

## Common hooks

- Jailbreak detection: hook `FileManager.fileExists(atPath:)` returning
  false for `/Applications/Cydia.app`, `/bin/bash`, `ssh`; hook
  `UIApplication.canOpenURL` for `cydia://`.
- SSL pinning: `objection -g <bundle> explore` -> `ios sslpinning
  disable`, or hook `SecTrustEvaluate` / the NSURLSession delegate
  `didReceiveChallenge` to call the completion with the server trust.
- Biometric: hook `LAContext.evaluatePolicy` completion -> true.
- Jailbreak check by `sysctl`: hook `sysctl` and clear `CTL_KERN/KERN_PROC`
  flags.

## Keychain / data

- `ios keychain dump` via objection (all `kSecClass` items, access
  groups visible).
- App container: `find /var/containers/Bundle/Application -name "*.plist"`
  for defaults; SQLite in Documents.
- Decrypt App Store binary: `frida-ios-dump -l` to pull a decrypted IPA.

## Output

The bypass (script), dumped secrets, and the API calls you unlocked.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `list`, `delegate`.
- Done means the Output section above is filled from real command output, not
  summarised.

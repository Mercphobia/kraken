---
name: android-app-re
description: APK decompile, Frida hooks, SSL pinning bypass
---

# Android app reverse engineering

## Static

1. `apktool d app.apk -o out` for resources and manifest: exported
   activities, deep links, cleartext traffic, permissions.
2. `jadx -d src app.apk` for decompiled Java/Kotlin. Grep for `http`,
   `api_key`, `Bearer`, `Firebase`, `password`.
3. Native libs: `unzip -o app.apk 'lib/*' -d libs`, then Ghidra or r2 on
   the relevant `.so`. Flutter: `libflutter.so` strings, and `libapp.so`
   with blutter.
4. Assets: `strings -n 6 res/raw/* assets/*` for keys and endpoints.

## Dynamic (rooted device or emulator)

- `adb install app.apk`; watch logs:
  `adb logcat | grep -i -E "http|token|auth|exception"`.
- Frida server on device, then `frida -U -f pkg -l hook.js`.
  - SSL pinning: hook `TrustManagerImpl.checkTrustedRecursive` or OkHttp
    `CertificatePinner.check`, or `objection -g pkg explore` ->
    `android sslpinning disable`.
  - Root detection: hook `RootBeer.isRooted` / `isRootedWithBusyBox`.
  - Crypto: hook `Cipher.doFinal`, `MessageDigest.getInstance` to dump
    plaintext and keys.
- Intercept after bypass: mitmproxy + CA installed as a system cert
  (root needed: `/system/etc/security/cacerts/` or a Magisk module).

## Output

Endpoints, auth scheme, hook scripts, and a working request.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.

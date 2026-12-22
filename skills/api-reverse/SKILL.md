---
name: api-reverse
description: Capture an app's private API, map it, rebuild a client
---

# API reverse engineering

Goal: call the app's own API from a script without the UI.

## Steps

1. Intercept. Fastest with mitmproxy: `mitmproxy --mode regular@8080`,
   point the device proxy at it, install the CA cert.
   Android emulator: `adb shell settings put global http_proxy 10.0.2.2:8080`.
2. Find the auth: bearer token, session cookie, signature header
   (`x-sign`, `x-timestamp`), device id.
3. Map endpoints as: method, path, query, body shape, response shape,
   required headers. Keep a table as you go.
4. Reproduce the smallest request in curl, then in Python (httpx).
   Strip headers one at a time to see which are actually required.
5. If requests are signed: find the signing function in the JS bundle or
   APK, reimplement it, check whether the body is part of the hash.
6. Pinning: if TLS fails, bypass on the device with Frida or
   `objection -g pkg explore` -> `android sslpinning disable`.
7. Rate limits: watch for 429 + Retry-After; add backoff, not threads.
8. Automate the flow end to end, then re-run it with an empty cookie jar
   to be sure no session state leaked in.

## Output

A working client script plus the parameter table.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Done means the Output section above is filled from real command output, not
  summarised.

---
name: exchange-proxyshell
description: Exchange: ProxyShell/ProxyLogon chain to webshell
---

# Exchange ProxyShell / ProxyLogon

## Fingerprint

- `curl -sk https://mail/autodiscover/autodiscover.json?@x/x=1` leaks the
  Exchange build; `/owa/auth/logon.aspx` and `/ecp/` confirm Exchange;
  the `X-OWA-Version` header names the version.

## ProxyLogon (CVE-2021-26855 + 27065)

1. SSRF: `/autodiscover/autodiscover.json?@evil/x` with `X-FEServer` to
   reach the backend as the front-end; or the ECP cookie path.
2. Drop a webshell through the ECP file write/upload path, then hit it
   under `/owa/auth/` to execute.
3. ViewState deserialization when the build needs it: `ysoserial.net`
   MachineKey path.

## ProxyShell (CVE-2021-34473, 34523, 31207)

1. SSRF -> call `/powershell` as SYSTEM through the autodiscover SSRF.
2. Upload an `.aspx` through the mailbox export or MAPI path into a
   web-served directory.
3. Request the uploaded path from a browser -> webshell.

## OWA and ECP

- Password spray on OWA: POST to `/owa/auth.owa` with
  `destination=https://mail/owa&flags=4&username=u&password=p`.
- ECP with the same session; then mailbox rules to forward or hide mail.

## Output

Build, the chain step that worked, the webshell URL, and shell proof.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `shell`, `write`, `browser`.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.

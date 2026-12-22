---
name: opsec-anon
description: Tails/Whonix/Qubes, Tor, Monero, burner identity, VPN
---

# OPSEC and anonymity

## Workstation

- Tails (live USB, amnesic, Tor by default) for anything that must not
  persist; Whonix (gateway + workstation VMs, all traffic forced
  through Tor) for long sessions; Qubes for compartmentalization
  (disposable VMs per task).
- Never mix identities across VMs: one VM = one persona.

## Network

- Tor: SOCKS5 127.0.0.1:9050 (`tor` service); `torsocks curl`;
  `proxychains4` with `socks5 127.0.0.1 9050`.
- VPN chain: VPN -> Tor (`torsocks` after VPN), never Tor -> VPN.
- DNS: DoH/DoT to a resolver that is not your ISP; check for leaks with
  `dnsleaktest`.
- Kill switch: iptables default DROP for non-Tor traffic (Whonix does
  this for you).

## Money

- Monero (XMR) for anything that must not be traceable: local node
  (`monerod`) + wallet GUI; convert via a no-KYC exchange (Bisq,
  Haveno, atomic swap) -- fiat on-ramp is the weak point, buy P2P cash.
- Bitcoin: assume public. CoinJoin (Wasabi/Samourai) only slightly
  improves it; do not reuse addresses.

## Identity

- Burner email: a provider signup over Tor, unique per persona; phone:
  eSIM with cash-paid number, or SMS pool.
- Persona: consistent writing style, separate browser profile, no
  cross-links (never log into a real account from the burned profile).
- Metadata: strip EXIF (`exiftool -all= file`), check images for
  device fingerprints before posting.

## Output

The setup (VM, network chain, identities), the leak checks that passed,
and the one weak link you know of.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Done means the Output section above is filled from real command output, not
  summarised.

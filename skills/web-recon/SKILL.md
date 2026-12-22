---
name: web-recon
description: Recon a web target: subdomains, ports, paths, stack
---

# Web recon

Goal: know the target's surface before touching a single input.

## Steps

1. Resolve the root: `dig +short target.com`, `whois target.com`, then
   `curl -sI https://target.com` to see the server banner.
2. Subdomains: `subfinder -d target.com -silent`, then
   `httpx -l subs.txt -status-code -title -tech-detect -silent` to keep
   only live hosts.
3. Certificates: query crt.sh for names the wordlist missed; check for a
   dangling CNAME on each (`dig CNAME name`) -- a dead CNAME is takeover.
4. Ports on the primary hosts: `nmap -sV -T4 -p- host`, or `masscan` first
   for speed, then nmap on what is open.
5. Paths: `ffuf -u https://host/FUZZ -w wordlist -mc 200,301,302,401,403
   -fs <baseline-size>`. A 200 with the same size as the baseline is noise.
6. Tech: check `/robots.txt`, `/sitemap.xml`, `.git/HEAD`,
   `/.well-known/security.txt`; read response headers and cookies.
7. JavaScript: pull every .js the pages load, grep for `api`, `token`,
   `http`, `key`; collect endpoints before fuzzing them.

## Output

A table: host, port, technology, paths worth testing, and one note per
finding saying why it matters.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Done means the Output section above is filled from real command output, not
  summarised.

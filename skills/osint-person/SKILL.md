---
name: osint-person
description: OSINT a handle, email, or domain from public data
---

# OSINT (public sources)

## Order of attack

1. Username: GitHub (users + code search), GitLab, X, Reddit, Steam,
   keybase. `curl -s "https://api.github.com/search/users?q=<u>"`.
2. Email: gravatar hash (md5 of the lowercase address), then `holehe` if
   installed. A password reset flow only for accounts you own.
3. Domain: `whois`, `dig any`, `crt.sh/?q=%25.<domain>`, Wayback CDX for
   old paths and contact addresses.
4. Links: dump the person's page (`lynx -dump`), collect the outbound
   URLs, look at shared shortlinks.
5. Correlate: one finding per source with a timestamp. The same handle in
   two places is a link; the same display name is not.

## Output

A source table (claim, source URL, date) and a confidence level per link.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Done means the Output section above is filled from real command output, not
  summarised.

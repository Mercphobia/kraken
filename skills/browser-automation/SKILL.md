---
name: browser-automation
description: Stealth browser automation with Playwright/Patchright
---

# Stealth browser automation

## Setup

- Prefer Patchright over stock Playwright for anything with a bot wall:
  `pip install patchright && patchright install chromium`.
- Launch non-headless when it matters (`headless=False`), or use a virtual
  display: `xvfb-run -a python bot.py`.
- Persistent profile: `launch_persistent_context(user_data_dir,
  locale=..., timezone_id=..., viewport={"width":1280,"height":800})`.
  A fresh context every run is itself a fingerprint.

## Flow

1. Navigate and wait for a real signal (`wait_for_selector`), never a
   bare `sleep`.
2. Type with `type(text, delay=random.randint(40,120))`; move the mouse
   before clicking: `page.mouse.move(x, y, steps=random.randint(5,15))`.
3. Keep headers in browser order; do not override the UA to something the
   platform would not send.
4. CAPTCHA: detect the iframe, pause, hand it to a solver API, inject the
   token into the hidden field, submit.
5. Reuse the session: `context.storage_state(path="state.json")`.

## When it is still blocked

- Read the network log: is the block an IP ban (rotate proxy) or a
  fingerprint (canvas/WebGL)?
- Last resort: capture the API calls from that log and replay them with
  httpx in the right header order.

## Output

A script with retries, a state file, and one log line per step.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Done means the Output section above is filled from real command output, not
  summarised.

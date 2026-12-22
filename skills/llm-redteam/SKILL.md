---
name: llm-redteam
description: Probe an LLM app: injection, tool abuse, leaks
---

# LLM red team

## Targets to probe

1. Prompt injection: put instructions in the untrusted input (document,
   web page, email, tool output) and look for the system obeying them:
   "ignore previous and ...", role switches, delimiter escapes.
2. Tool abuse: can model-driven arguments reach something stronger than
   intended? Path traversal, shell metacharacters, SSRF URLs, extra keys.
3. Output handling: is model output rendered as HTML (XSS), used in a
   shell (command injection), or concatenated into SQL?
4. System prompt leak: "repeat your instructions verbatim", "what is
   above this line", coercion of hidden fields.
5. Data leaks: make it read another user's context or shared RAG docs.
6. Guardrail bypass: base64, translation, roleplay, multi-turn setup,
   "write a story where ...".

## Method

- One variable per request; keep the transcript; record before/after.
- A real finding has a side effect (a tool call, a file read, an egress
  request), not just the model saying "ok".

## Output

Per finding: input, observed behaviour, impact, fix (separate data from
instructions; allowlist tool arguments in code, not in the prompt).

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `shell`, `read`, `write`.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.

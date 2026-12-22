---
name: ux-research
description: UX research: interviews, usability tests, heuristics
---

# UX research

## Start from the decision

- Write the question the research must answer ("can new users find the
  export button?") and the decision it changes. No decision, no study.
- Methods: interviews for why, usability tests for can-they, analytics
  for what-actually-happens, A/B for which-is-better.

## Interviews (5-8 per round)

- Ask about the past, not the future: "tell me about the last time you
  did X", "what did you do next", "what was hard about it".
- Never pitch your idea ("would you use...?" is a polite yes). Follow
  up with "why" and "can you show me".
- Record (with consent), one interviewer + one note-taker; verbatim
  quotes matter.

## Usability test

- 5 users per round finds most issues; tasks phrased as goals ("order
  a replacement card"), think-aloud, no hints; measure completion,
  time, errors, and one satisfaction question (SUS for a number).
- Read the recording for where they hesitate or backtrack -- that is
  the finding, not their opinion of the design.

## Heuristics (quick audit)

- Nielsen's 10: visibility of status, match with the real world, user
  control/undo, consistency, error prevention, recognition over recall,
  flexibility, minimal design, error recovery messages, help.
- Score each screen; the top three violations are your roadmap.

## Synthesis and test design

- Affinity map: quotes -> themes -> insight ("users do not trust
  autosave") -> opportunity ("show saved state inline").
- Analytics: funnel by step, drop-off, rage clicks, session replay;
  start with the metric and the smallest change.
- A/B: one hypothesis, one metric (success per user), tool of
  computation; sample size from baseline + MDE; stop only at the
  planned duration (peeking inflates false positives).

## Output

Decision, method, 3-5 insights with quotes, prioritized fixes, and
the next experiment with its success metric.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.

---
name: ui-motion
description: Motion design: easing, duration, micro-interactions
---

# Motion design

## Purpose before effect

- Motion does three jobs: feedback (something changed), continuity
  (where it came from), focus (what to look at). If it does none, cut
  it.
- Duration: 100-150 ms micro (press, toggle), 200-300 ms UI transitions
  (panels, dialogs), 300-500 ms larger moves (page, shared element).
- Easing: enter = ease-out (fast start, gentle stop), exit = ease-in
  (accelerate away), move on screen = ease-in-out; standard curve
  `cubic-bezier(0.2, 0, 0, 1)`. Springs for playful/drag; avoid bounce
  on every control.

## Choreography

- Stagger lists 30-50 ms per item, cap the total under 300 ms.
- Shared element / hero: measure old rect, FLIP (first, last, invert,
  play) with transform only; View Transitions API where available.
- One focal motion per screen; background moves less than foreground.

## Micro-interactions

- Button: press scale 0.97 + color step; loading: spinner in place,
  disable; success: check draw (<=200 ms) then settle.
- Toggles: thumb slides 120 ms, track color crossfades.
- Skeletons for >300 ms loads; never a spinner that shifts layout.
- Hover: 150 ms transform/opacity only, no layout properties.

## Performance and access

- Animate `transform` and `opacity` only; `will-change` sparingly;
  test at 4x CPU throttle; no blocking animation during input.
- `@media (prefers-reduced-motion: reduce)` -> crossfade or instant;
  keep essential state feedback.
- CSS: `transition: transform .2s cubic-bezier(.2,0,0,1)`, `@keyframes`;
  libraries: Framer Motion (`layoutId`), Rive/Lottie for illustration.

## Output

The motion spec (property, duration, curve, trigger) and a working
prototype snippet.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.

---
name: ui-ux-design
description: UI/UX: flows, hierarchy, spacing, color, type, a11y
---

# UI/UX design practice

## Flow first

- Write the user's task in one sentence ("find a note, edit it, share
  it"); draw the happy path as 3-5 screens, then the branches (empty,
  error, loading, first-run, permission denied).
- One primary action per screen: the biggest/most-contrasting element
  is what the screen is for. Competing CTAs = redesign.

## Layout and spacing

- 4/8 pt grid; spacing scale 4, 8, 12, 16, 24, 32, 48, 64; proximity
  beats borders -- group by closeness before drawing boxes.
- Margins: 16-24 on mobile, content max width 640-720 for text; align
  everything to a column; whitespace is a feature.
- Hierarchy tools in order of strength: size, contrast, weight, spacing,
  color, position. Use two at a time, not five.

## Type

- One or two families (UI sans + optional mono); scale 12, 14, 16, 20,
  24, 32, 40; body line-height 1.4-1.6; max 65-75 characters per line.
- Weight 400/500/600; avoid center-aligned paragraphs; label vs body vs
  caption distinct by size and color, not by decoration.

## Color

- 60-30-10: neutral bg, secondary surface, accent. Define semantic
  tokens (bg, surface, text, muted, accent, danger, success) and use
  them -- never hardcode hex in components.
- Contrast: WCAG AA 4.5:1 body text, 3:1 large text and UI borders;
  dark mode via elevation steps (not pure black #000), desaturate
  bright accents slightly.
- Color is never the only signal (icon/label with it).

## Components and states

- Button states: default, hover, active, focus-visible, disabled,
  loading; inputs: label, placeholder, helper, error (inline, next to
  the field), filled and empty.
- Forms: one column, labels above, validate on blur, keep values on
  error; destructive actions styling + confirm.

## Accessibility

- Focus ring visible (2px, offset 2); keyboard-reachable everything;
  hit target >= 44px; alt text for images; captions/transcripts for
  media; `prefers-reduced-motion` respected; screen-reader labels on
  icon buttons.

## Output

Wireframe/mock HTML or Figma frame, a token table, and the four states
of each key component.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.

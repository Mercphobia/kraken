---
name: design-system
description: Design tokens, components, variants, Figma handoff
---

# Design systems

## Tokens

- Three layers: primitive (`blue-600 = #2563eb`), semantic (`color-bg
  -surface`, `text-muted`, `radius-md`), component (`button-bg-primary`).
  Components reference semantic only; semantic references primitives.
- Format: CSS variables or JSON (`{"color":{"bg":{"surface":
  {"$value":"#111","$type":"color"}}}}`), generated into tailwind
  config / Swift / Kotlin / Compose constants from one source.
- Modes: light/dark (and compact/comfortable) as token sets; test both.

## Components

- API = variants x sizes x tones, not bespoke per screen: `<Button
  variant="primary|ghost|danger" size="sm|md|lg" loading />`.
- Every component ships: anatomy (parts), states (hover/focus/active/
  disabled/loading/error), usage do/don't, accessibility notes
  (role, keyboard, aria), and a code example.
- Slots/children for composition over a `variant` explosion; max one or
  two boolean props before switching to variants.

## In Figma

- Variables for tokens + modes; auto-layout everywhere; component
  properties for variants; nest with instances only; libraries published
  per product; name in `Category/Component/Variant` so dev search works.
- Handoff: annotated frame with measurements and token names, or link
  the code component (Storybook) as the truth.

## Code side

- Tailwind: `theme.extend` maps the semantic tokens (CSS vars inside);
  shadcn-style primitives (Radix) for behaviour; Storybook stories per
  state; visual regression (Playwright screenshots) on components.
- Version the system (semver); deprecate with a codemod note.

## Output

Token table, component inventory with states, and a live styleguide
page rendering each component.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.

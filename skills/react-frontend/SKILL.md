---
name: react-frontend
description: React UI: components, state, tailwind, build, test
---

# React frontend

## Scaffold

- Vite: `npm create vite@latest app -- --template react-ts`; Tailwind:
  `npm i -D tailwindcss postcss autoprefixer && npx tailwindcss init -p`,
  content globs, `@tailwind` directives.
- Or Next.js: `npx create-next-app@latest app --ts --tailwind --app`.

## Components

- Function components + hooks; derive state, never mirror props.
- Stable list keys (ids, not index); `memo` only after profiling.
- Forms: controlled inputs, one submit handler, zod validation.
- Data: fetch in an effect with abort, or `@tanstack/react-query` for
  cache + retries + loading/error states.

## Design system

- shadcn/ui (`npx shadcn@latest add button card dialog`), Radix
  primitives; Tailwind tokens as CSS variables; dark mode with the
  `dark:` variant on `<html>`.

## Test and build

- Vitest + Testing Library: `render`, `userEvent.click`, assert by
  role/text.
- `npm run build`; check bundle size with `npx vite-bundle-visualizer`.

## Output

Rendered screens from a real server, tests green, build ok.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `list`, `fetch`.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Done means the Output section above is filled from real command output, not
  summarised.

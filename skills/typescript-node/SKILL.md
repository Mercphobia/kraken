---
name: typescript-node
description: Node+TypeScript: tsconfig, npm, esbuild, tests
---

# TypeScript and Node

## Setup

```
npm init -y
npm i -D typescript tsx vitest @types/node
npx tsc --init --module NodeNext --moduleResolution NodeNext \
  --target ES2022 --strict --outDir dist --rootDir src
```

`package.json`: `"type": "module"`, scripts `dev` (tsx watch),
`build` (tsc), `test` (vitest run), `start` (node dist/main.js).

## Patterns

- ESM: import paths carry `.js` after tsc output.
- `strict: true`; `unknown` + narrowing instead of `any`.
- Validate at the boundary: `z.object({...}).parse(body)`.
- Env: read once in a config module; never log secrets.

## Tests

- vitest: `expect`, `vi.fn()`, `describe.each` tables.
- No deps: `node --test tests/*.test.ts` (Node 22+).

## Build and run

- Bundle: `npx esbuild src/main.ts --bundle --platform=node
  --outfile=dist/main.cjs`; `node dist/main.cjs`.
- `npm audit --omit=dev`; commit `package-lock.json`.

## Output

`npm test` green, build runs, entry script in package.json.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.

---
name: nextjs-app
description: Next.js App Router: routes, RSC, actions, auth, deploy
---

# Next.js App Router

## Structure

- `app/layout.tsx`, `app/page.tsx`, `app/(group)/` route groups,
  `app/api/route.ts` handlers, `app/actions.ts` server actions.
- Server Components by default; `"use client"` only where hooks or
  browser APIs live.

## Data

- Fetch in RSC: `fetch(url, { next: { revalidate: 60 } })`; query the DB
  directly on the server.
- Server Action: `async function save(fd: FormData) { "use server"; ... }`
  plus `revalidatePath("/")`; validate with zod.
- Handler: `export async function POST(req: Request)`; `await req.json()`;
  `Response.json(...)`.
- Dynamic routes: `params` is a Promise in Next 15: `const { slug } =
  await params`.

## Env and auth

- `NEXT_PUBLIC_*` reaches the browser; everything else is server-only.
- Auth.js (`next-auth`): `auth()` in server code; `middleware.ts` guards
  routes and the RSC checks again.

## Build and deploy

- `npm run build` locally first; `next lint`. Vercel: `vercel --prod`
  with env per project; container: `docker build` + `next start`.
- Common bugs: `cookies()`/`headers()` await in 15; `useSearchParams`
  needs a Suspense boundary.

## Output

Dev server up, a working route + action, build clean.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `fetch`, `browser`.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Done means the Output section above is filled from real command output, not
  summarised.

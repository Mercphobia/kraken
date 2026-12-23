---
name: oauth-oidc-app
description: Add OAuth2/OIDC login to an app: PKCE, callback, sessions
---

# OAuth2 / OIDC login for an app

## Flow (authorization code + PKCE, the only one for web and mobile)

1. Build the authorize URL: client_id, redirect_uri, response_type=code,
   scope=openid email profile, state (random, stored in the session/cookie),
   code_challenge (S256 of a random verifier) and code_challenge_method=S256.
2. Redirect the user there. On callback, reject a missing or mismatched `state`.
3. Exchange `code` + `code_verifier` at the token endpoint (POST form:
   grant_type=authorization_code, client_id, client_secret only for confidential
   clients, redirect_uri).
4. Verify the `id_token` (JWT): signature via the provider's JWKS (fetch
   `/.well-known/jwks.json`, cache keys), `iss`, `aud` == client_id, `exp`,
   `nonce` if you sent one.
5. Create your own session cookie (HttpOnly, Secure, SameSite=Lax) and store the
   refresh token server-side; never put tokens in localStorage.

## Provider quirks

- Google: `https://accounts.google.com/.well-known/openid-configuration`.
  GitHub is OAuth2 only (no id_token): exchange code, then `GET /user` and
  `GET /user/emails` for the verified primary email.
- Microsoft/Entra: tenant-scoped endpoints, `offline_access` for refresh tokens.
- Device flow (CLI/headless): `POST /device/code`, show user_code, poll the
  token endpoint with `urn:ietf:params:oauth:grant-type:device_code`.

## Common bugs

- redirect_uri must match the registered value byte for byte (no trailing slash
  differences, scheme http vs https).
- State or PKCE verifier kept in memory instead of the session -> fails behind
  multiple workers; sign a short-lived cookie instead.
- Accepting an id_token from a different `aud` or without signature verification.
- Open redirect on the `return_to` parameter: allow only relative paths.

## Output

A login route pair (authorize + callback), a logout route, the scopes requested,
a screenshot or curl trace of the redirect chain, and one wrong-login test.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Done means the Output section above is filled from real command output, not
  summarised.

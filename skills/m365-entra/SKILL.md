---
name: m365-entra
description: M365/Entra ID: device-code phish, tokens, Graph, PIM
---

# Microsoft 365 and Entra ID

## Tenant discovery

- `https://login.microsoftonline.com/<domain>/v2.0/.well-known/openid-configuration`
  gives the tenant id; `autodiscover.<domain>/autodiscover/autodiscover.xml`
  confirms Exchange; `getuserrealm.srf` says managed or federated.
- `msoid` / `lyncdiscover` / `enterpriseregistration` CNAMEs show the tenant.

## Token acquisition paths

- Device code phish: request the `devicecode` scope with MSAL (or
  `token-tactics`), send the `user_code` link; poll for the token. Works
  with MFA because the user completes it themselves.
- RoadTools: `roadrecon auth -u user@dom -p pass` (or `--device-code`),
  then `roadrecon gather` and `roadrecon gui`: consent grants, roles,
  devices, service principals.
- Illicit consent: an app registration with `Mail.Read`,
  `offline_access` and a consent page; the victim consents, you get a
  refresh token.

## Graph

- With a token: `/v1.0/me`, `/users`, `/applications`,
  `/roleManagement/directory/roleAssignments`.
- Mail `/me/messages`, files `/me/drive/root/children`, Teams
  `/me/chats`.
- Writes: `AADInternals` / RoadTools for adding a user, assigning a role,
  or adding a credential to an app.

## Escalate

- PIM: `roadrecon` lists eligible role assignments; activate the one the
  compromised user can.
- An app holding `Application.ReadWrite.All` can add a secret to another
  app that has Graph permissions and use it as that app.
- Conditional Access holes: legacy auth (IMAP/SMTP AUTH) or a device-code
  flow that bypasses MFA requirements.

## Output

Tenant id, token scopes, the object you read or changed, and the proof.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Done means the Output section above is filled from real command output, not
  summarised.

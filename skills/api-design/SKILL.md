---
name: api-design
description: REST/GraphQL design: versioning, errors, pagination
---

# API design

## Resources

- Nouns as paths: `/v1/orders`, `/v1/orders/{id}/items`; verbs only for
  actions without a resource (`POST /v1/orders/{id}/cancel`).
- Methods: GET read (safe, cacheable), POST create, PUT replace, PATCH
  partial, DELETE remove; status: 201 + Location, 204, 404, 409 for
  conflicts, 422 for validation, 429 with Retry-After.

## Shapes

- One error envelope: `{"error": {"code": "not_found", "message": "...",
  "details": {...}}}`; `code` machine-readable and stable.
- Lists: `{"items": [...], "next_cursor": "..."}`; cursor not offset;
  filter/sort as query params documented and allowlisted.
- Idempotency: `Idempotency-Key` header on POST for payment-like calls;
  store key -> response for 24h.
- Timestamps in ISO 8601 UTC; money as integer minor units or decimal
  strings -- never floats.

## Versioning

- Path `/v1/`; additive changes only in a version; breaking change =
  new version with a deprecation window and `Sunset` header.

## GraphQL

- Disable introspection in prod where not needed; depth + cost limit;
  persisted queries for public traffic; `DataLoader` for N+1.

## Docs

- OpenAPI from code (FastAPI) or hand-written `openapi.yaml`; examples
  with real status codes; a Postman/curl collection.

## Output

The spec, one working call per verb, and the error shape shown.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Done means the Output section above is filled from real command output, not
  summarised.

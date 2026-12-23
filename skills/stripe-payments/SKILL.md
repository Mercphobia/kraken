---
name: stripe-payments
description: Stripe: checkout, webhooks, test cards, subscriptions
---

# Stripe integration

## The pieces

- Checkout: create a Checkout Session server-side
  (`stripe.checkout.sessions.create(mode="payment"|"subscription",
  line_items=[...], success_url, cancel_url, customer_email)`) and redirect to
  the returned `url`. Never build the price on the client.
- Entitlement: the source of truth is the webhook, not the success redirect.
  The redirect is a UX hint; the browser can close before it fires.
- Billing portal: `stripe.billing_portal.sessions.create(customer=cus_...,
  return_url=...)` for cancel / change plan. Avoid building invoices yourself.

## Webhook handler

1. Read the RAW body, verify `Stripe-Signature` with the endpoint secret
   (`stripe.Webhook.construct_event(payload, sig, secret)`), reject on failure
   with 400.
2. Handle at least `checkout.session.completed`,
   `customer.subscription.updated`, `customer.subscription.deleted`,
   `invoice.payment_failed`. Update local state idempotently (event `id` stored
   as processed).
3. Return 2xx fast; do slow work in a queue. Stripe retries for 3 days.

## Test card / CLI

- `stripe listen --forward-to localhost:8000/webhooks/stripe` gives a temporary
  signing secret for local runs.
- Cards: 4242 4242 4242 4242 any future expiry / any CVC; 4000 0025 0000 3155
  requires 3DS; 4000 0000 0000 9995 declined.
- Use `stripe trigger checkout.session.completed` to fire events without a UI.

## Pitfalls

- Webhook endpoint behind a framework body parser that rewrites JSON -> signature
  check fails; take the raw bytes.
- Using one endpoint for live and test secrets; compare with the dashboard.
- Trusting `amount_total` from the client; recompute prices from your own IDs.
- Not handling `customer.subscription.updated` -> users keep access after
  cancelling.

## Output

Working checkout + webhook routes, the list of handled events, the test card
used, and the webhook log lines showing signature verification and the local
state change.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `list`, `browser`.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Done means the Output section above is filled from real command output, not
  summarised.

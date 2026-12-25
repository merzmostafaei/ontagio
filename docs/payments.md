# Payments

**Nothing real exists.** There is no payment provider, no account, no contract, no key, no card data and no invoice. Ontagio has never
contacted a payment provider. What exists is a mock, marked PRUEBA / TEST on every page. Decisions: `docs/decisions.md`, S11.

## See it

`./run.sh demo`, sign in, open **Planes**, choose a plan, type the password, then **Pagado** or **Fallido** on the pretend payment page. The link
"simular el próximo pago" plays the next month; it is gone once the subscription is cancelled. On another test installation: `"billing": {"mode": "test"}` in `config/ontagio.local.json`.
In that mode every customer account can switch plans without paying. Never use it with real customers.

| Setting (group `billing`) | Meaning |
|---|---|
| `mode` | `off` (default), `test`, or `live` (refuses to start: not built) |
| `plans` | `[{"id": "basico", "cents": 500}, ...]`: all three, in the order of the page, whole cents a month without tax |
| `currency`, `tax` | `EUR`; the text about taxes, `{"es": "...", "en": "..."}` |
| `webhook_secret` | empty: a random one at every start. Otherwise 32 characters or more. Never in git |

## How it works

1. A person with role `customer` chooses a plan. Ontagio writes down the checkout (company, plan, amount, currency) and sends the person to the provider's page.
2. The provider takes the payment there. Ontagio never sees a card.
3. The provider sends a signed message to `POST /billing/webhook`. Only this can change the plan, and only if it matches the checkout.
4. Failed payments switch nothing off. Cancelling counts at the end of the paid period; then the provider sends `subscription.ended`.
5. Messages may arrive in any order. All are kept, and the state is worked out from all of them in the order of their own times.

The message (at most 64 KiB):

    Ontagio-Signature: t=<seconds since 1970>,v1=<hex HMAC-SHA256 of "<t>.<raw body>" with the secret>

    {"id": "evt_...", "type": "payment.succeeded" | "payment.failed" | "subscription.ended", "created": <seconds>,
     "data": {"object": {"checkout": "chk_...", "org": 1, "plan": "aepd", "amount": 14900, "currency": "EUR", "period_end": <seconds>}}}

200: received (also when repeated, of an unknown kind, or without effect). 400: signature, age (5 minutes) or form is wrong. 413: too big. 404: payments are off.
The signature follows what Stripe documents for its own webhooks (docs.stripe.com/webhooks, manual verification, read on 2026-12-25).

## Before a real provider: to do by people

These are questions, not legal or tax advice.

- **Owner:** choose the provider; open the account in the company's name (identity and bank checks); read contract and fees; decide who may see it, with two-step sign-in.
- **Data protection:** is the provider a processor, a controller of its own, or both? Data processing agreement (GDPR Art. 28), transfers outside the EU, the privacy notice, the list of processors, and how long payment records are kept.
- **Terms:** general terms for companies: what each plan really contains, price, duration, renewal, cancellation, late payment, liability. Are consumers or self-employed people clients too? Then also right of withdrawal, prices with tax, and an order button that says that it costs money. A lawyer has to look at it.
- **Tax adviser, Spain:** VAT for clients in Spain, the EU (reverse charge, VAT number check) and outside; who issues the invoice, the provider's tool or Ontagio's bookkeeping; numbering and corrective invoices; whether and from when the invoicing software falls under **VeriFactu** (Real Decreto 1007/2023 and its later changes), or under the electronic invoice between companies; how long to keep invoices. The history in Ontagio is **not** an invoice.
- **Content:** DORA deadlines do not exist. Do not sell that plan before they do, or say it in the contract.

## Before a real provider: to build

1. A class with the same three methods as `Mock` in `server/ontagio/billing.py`: `start(checkout)` returns the address of the provider's page, `cancel(checkout)`, `read(raw, header)` translates a checked message. Send our amount and `ref`; never take a price from the browser. Allow `live` in `check()` only then.
2. The key and the webhook secret in the settings file or the environment, never in git. Several `v1` signatures in one message are already accepted, which is enough to change a secret without a gap. Another header name (`HEADER`).
3. **The order of messages.** Stripe says that `created` must not be used for the order: it has whole seconds and messages come in any order. Ask the provider for the present state of the subscription instead, and use that. The mock has exact times, so `settle()` can sort by them.
4. Calls to the provider outside the database transaction (today `cancel` is inside, which is fine only because the mock does nothing), with a time limit, an idempotency key and an answer for "unknown result".
5. A subscription's end when a company is deactivated; giving money back; a warning to the staff for `mismatch`, `unknown_checkout` and `second_payment`; a daily comparison with the provider.
6. Closing earlier checkouts at the provider when a new one starts.
7. The path is already open in the proxy (`deploy/server/Caddyfile`). Take `/billing/test` out there. If the provider publishes its addresses, allow only those.
8. Tests with the provider's own test account, by the owner's decision, before any real payment.

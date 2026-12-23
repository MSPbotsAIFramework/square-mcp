# T-725 Square: generated tools (all classes), default off

- 308 spec-generated tools: read 21, restricted_read 121, write 62, high_risk 104. All carry `_meta.requiresExplicitGrant: true`;
  without header `x-mspbots-explicit-tools: 1` they are neither listed nor callable (same answer as an unknown tool). No other switch.
- Tools returning a secret in plain text (`square_obtain_token`, `square_update_webhook_subscription_signature_key`,
  `square_create_webhook_subscription`) say so first; the secret appears only in their answer.
- Withheld everywhere else: tokens, card numbers, wage/pay rates, unit cost, vendor cost records, custom attribute values;
  searches cannot filter or sort by them.
- Changes sent once, redirects not followed. Unknown result (5xx, timeout, disconnect, 3xx, empty or non-JSON) => "may have been carried out, check first", `retryable: false`; 429 => not carried out, retryable.
- Cut answers keep the cursor (`cursor`) so the next page can be read.

## Changes to old tools
- `SquareClient.post` (used by search/batch tools and `square_create_refund`) no longer follows redirects and raises on a 3xx or non-JSON body.
- `square_create_refund`: on 5xx, timeout, disconnect or an answer without `refund.id` it now says the result is unknown (may have been carried out; check first, `retryable: false`) instead of a retryable `upstream_error`. 429 says not carried out.

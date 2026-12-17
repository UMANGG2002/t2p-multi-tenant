# 0013: Signing webhook

**Status:** accepted

Proposals go out through an outside signing tool, which calls back when a client signs or
declines.

## Decision

### Sending

`POST /proposals/{id}/send` moves a proposal `draft → sent`. It is **refused with 409 while any
review item is open**: a proposal must not reach a client with a question unanswered. Once
`sent`, the proposal's lines and reviews can no longer be changed (editing returns 409), so what
the client signs is fixed. Sending an already-`sent` proposal is a no-op, so a double click does
not error.

### The webhook

`POST /webhooks/esign/{firm_id}` takes `{proposal_id, event: signed|declined, timestamp}` with an
`X-Signature` header holding an HMAC-SHA256 of the **raw body** under the firm's webhook secret.

- **No API key.** The signature *is* the authentication. The firm id is in the path.
- **Verified over raw bytes**, never a re-serialised copy: parsing and re-dumping JSON changes
  whitespace and key order, so the HMAC would never match a genuine request. The check is
  constant-time (`hmac.compare_digest`), and a `sha256=` prefix is tolerated.
- **Idempotent.** Each event is recorded in `signing_events`, unique on
  `(firm_id, provider_event_id)`. A replay (providers retry) is recorded and applied once; the
  second delivery returns `applied: false`. When the provider sends no event id, a stable one is
  derived from the signed body, so a byte-identical replay still collides.
- **One uniform rejection.** A missing/bad signature and an unknown firm both return the same
  401, so probing the endpoint reveals nothing about which firms exist.
- **Final states are final.** A new event is applied only to a `sent` proposal; a second,
  different event (a `declined` after a `signed`) is refused rather than flipping the status.

### Cross-firm safety

The firm id from the path becomes the transaction's scope (`tenant_tx(engine, firm_id)`), so
**row-level security** confines every read and write to that firm. A correctly signed event from
firm A that names firm B's proposal cannot see it — the proposal is simply not there, and nothing
changes (404). This is enforced by the database, not by a check in code that could be forgotten:
removing the explicit `firm_id` filter from the query leaves the isolation intact because RLS
still hides the other firm's rows. The secret itself is bound to the firm id as AEAD associated
data, so one firm's secret can never be decrypted for another.

## Trade-offs

| Choice | Cost | Why |
|---|---|---|
| Idempotency on a provider event id, body-derived when absent | A provider that resends with a new id and new timestamp would be applied twice | Matches how real providers retry (same id); the body-derived fallback covers the rest |
| A second different event is a 409, not a silent update | A genuine "signed then actually declined" needs a person | A client cannot un-sign by a later webhook; status changes stay auditable |
| One 401 for bad-signature and unknown-firm | Slightly less helpful to a legitimate misconfigured caller | The endpoint is public; it must not confirm which firms exist |
| Firm scope from the path, enforced by RLS | The path is attacker-controlled, so the signature must gate everything | Defense in depth: even a coding slip cannot cross firms |

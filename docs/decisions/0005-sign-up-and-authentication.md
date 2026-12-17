# 0005: Sign-up, API keys and webhook secrets

**Status:** accepted

## Decision

### Sign-up

`POST /firms {name, contact_email}` is public. It creates the firm, one API key and one webhook
secret in a single transaction, and returns both credentials **once**. Firm names follow the
same text rules as service names (`src/t2p/domain/text.py`); emails are validated by
`email-validator`. Two firms may share a name: identity is the firm id, never the name.

### API keys: stored as a hash only

- Format `t2p_` + 43 URL-safe characters (256 random bits). The prefix makes leaked keys easy
  to spot in logs and for secret scanners.
- Stored as **SHA-256**. Slow hashes such as bcrypt protect guessable passwords; a 256-bit
  random key cannot be guessed, so a slow hash would only add latency to every request.
- The first 12 characters are stored as `key_prefix` so a firm can tell keys apart.
- Requests send `Authorization: Bearer <key>`. The key's hash is looked up inside
  `api_key_lookup_tx`, where row-level security shows only the matching row (see 0004).
  `revoked_at` disables a key.
- **Every failure looks identical**: missing header, wrong scheme, malformed, unknown or
  revoked key all return the same 401 body with `WWW-Authenticate: Bearer`, so a caller learns
  nothing about which keys exist.

### Webhook secrets: encrypted, not hashed

Verifying a webhook means computing an HMAC with the secret itself, so it cannot be stored as
a hash. It is encrypted with **AES-256-GCM** under `SECRET_ENCRYPTION_KEY` (from the
environment, never the database). The firm id is the associated data: a ciphertext copied onto
another firm's row fails to decrypt instead of verifying that firm's webhooks. A leading version
byte leaves room to rotate the encryption key.

### Errors

Every error is `application/problem+json` (RFC 9457) with a stable `code`, and request
validation lists every field problem at once.

### A safety net over every route

`tests/integration/api/test_route_security.py` reads the app's routes and fails if:

- any route not in the reviewed `PUBLIC_ROUTES` list answers without a key;
- any route with a path parameter has no cross-firm 404 case in `CROSS_FIRM_CASES`.

Routes are read from the OpenAPI schema, which reports full paths even inside included
routers. FastAPI's own route list does not (it wraps included routers), which the stale-entry
check caught while this was being built. As a result, API routes must stay in the schema.

## Trade-offs

| Choice | Cost | Why acceptable |
|---|---|---|
| No rate limit on `POST /firms` | Sign-up could be scripted | Belongs in the gateway in front of the API; noted as left out |
| One key per firm at sign-up, no rotation endpoint yet | A leaked key needs a database update | The schema supports many keys and revocation; an endpoint is a small addition |
| Development default for `SECRET_ENCRYPTION_KEY` | Unsafe if deployed unchanged | The default decodes to "t2p-development-only-not-secret!", and `.env.example` shows how to generate a real one |
| Timestamps in UTC on every connection | None | Reports group by month; that must not depend on the server's timezone |

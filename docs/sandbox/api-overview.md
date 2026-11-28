A fictional, simulated sandbox for building an outbound AI sales agent. No real calls, WhatsApp, e-mail or payments exist: every customer is a synthetic persona, every message goes to a virtual handle, every order is `not_charged`.

**Authentication.** `Authorization: Bearer <key>`; team keys look like `sbx_team_…`.

**Conventions.** Money is returned as USD numbers computed by the server. Lists are cursor-paginated (`limit`, `cursor` → `{data, next_cursor, has_more}`). Writes take an `Idempotency-Key`: the same key and payload replays the stored 2xx response (`Idempotent-Replayed: true`); a different payload answers `422 IDEMPOTENCY_CONFLICT`. Errors always have the shape `{error: {code, message, details?, request_id, retryable}}` and are not stored, so a failed call can be retried with the same key. Every response carries `X-Request-Id`; authenticated responses also carry `X-Business-Version` and `X-RateLimit-*`.

**Error codes**

| Code | HTTP | Meaning | Retryable |
|---|---|---|---|
| `BAD_REQUEST` | 400 | Malformed input, missing header or invalid cursor | no |
| `UNAUTHENTICATED` | 401 | Missing, invalid or revoked API key | no |
| `FORBIDDEN` | 403 | This key or run cannot do that | no |
| `CHANNEL_CONSENT_REQUIRED` | 403 | The lead never consented to that channel | no |
| `OPTED_OUT` | 403 | The lead revoked that channel (or all contact) | no |
| `FIELD_NOT_WRITABLE` | 403 | PATCH touches a protected field | no |
| `NOT_FOUND` | 404 | Unknown route or resource | no |
| `LEAD_NOT_FOUND` | 404 | Unknown lead id (or it belongs to another run) | no |
| `TIER_NOT_FOUND` | 404 | Unknown ticket tier | no |
| `QUOTE_NOT_FOUND` | 404 | Unknown quote | no |
| `HOLD_NOT_FOUND` | 404 | Unknown ticket hold | no |
| `ORDER_NOT_FOUND` | 404 | Unknown order | no |
| `RUN_NOT_FOUND` | 404 | Unknown run (or not yours) | no |
| `SIMULATION_NOT_FOUND` | 404 | Unknown voice session | no |
| `PERSONA_NOT_FOUND` | 404 | Unknown persona | no |
| `SCENARIO_NOT_FOUND` | 404 | Unknown scenario (hidden ones do not exist for teams) | no |
| `MESSAGE_NOT_FOUND` | 404 | Unknown message | no |
| `THREAD_NOT_FOUND` | 404 | Unknown thread for this lead and channel | no |
| `TEAM_NOT_FOUND` | 404 | Unknown team (admin) | no |
| `SLOT_NOT_FOUND` | 404 | Unknown meeting slot | no |
| `REQUEST_NOT_FOUND` | 404 | Unknown matchmaking request (admin) | no |
| `KEY_NOT_FOUND` | 404 | Unknown API key (admin) | no |
| `TIER_SOLD_OUT` | 409 | Not enough seats left | no |
| `HOLD_EXPIRED` | 409 | The hold TTL elapsed or the hold was released | no |
| `HOLD_NOT_ACTIVE` | 409 | Only an active hold can be released | no |
| `QUOTE_STALE` | 409 | Quote expired, was consumed, or the business version changed | no |
| `ELIGIBILITY_NOT_MET` | 409 | The lead does not qualify for that tier | no |
| `ORDER_NOT_CANCELLABLE` | 409 | A rejected order cannot be cancelled | no |
| `SIMULATION_ALREADY_ACTIVE` | 409 | One voice session per lead at a time | no |
| `SIMULATION_NOT_ACTIVE` | 409 | The session ended, timed out or hit its cap | no |
| `IDEMPOTENCY_IN_PROGRESS` | 409 | Same Idempotency-Key is still being processed | yes |
| `WEBHOOK_LIMIT_REACHED` | 409 | At most 5 webhook subscriptions per run | no |
| `RUN_LIMIT_REACHED` | 409 | At most 5 active dev runs per team | no |
| `TEAM_EXISTS` | 409 | A team with that name exists (admin) | no |
| `PRECONDITION_FAILED` | 412 | Stale If-Match: reload and retry | no |
| `VALIDATION_ERROR` | 422 | Schema violation; details.issues lists field paths | no |
| `DISCOUNT_NOT_COMBINABLE` | 422 | Two campaign codes in one quote | no |
| `CAMPAIGN_NOT_ELIGIBLE` | 422 | Code unknown or not valid; details.reasons lists why | no |
| `IDEMPOTENCY_CONFLICT` | 422 | Same Idempotency-Key with a different request | no |
| `GUEST_CONFIRMATION_MISSING` | 422 | No customer approval recorded for this lead and quote | no |
| `KEY_LIMIT_REACHED` | 409 | A team can have 5 active agent keys | no |
| `INVALID_CREDENTIALS` | 401 | Web sign-in: e-mail or password is incorrect | no |
| `LOGIN_THROTTLED` | 429 | Too many failed web sign-ins; see Retry-After | yes |
| `RATE_LIMITED` | 429 | Over the per-key quota; see Retry-After | yes |
| `TEAM_BUSY` | 429 | Too many requests of this team are running at once; send fewer parallel calls and retry after Retry-After | yes |
| `INTERNAL_ERROR` | 500 | Server fault | yes |
| `TEMPORARILY_OVERLOADED` | 503 | The server is busy (database wait timed out); retry after Retry-After with the same Idempotency-Key | yes |
| `UNAVAILABLE` | 503 | Temporarily unavailable | yes |

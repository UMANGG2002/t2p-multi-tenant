# 0007: Model gateway

**Status:** accepted

## Context

The reviewers run the evaluation with their own key, possibly with a different provider, so
the provider must be configuration only. Model calls time out, return bad JSON and hit rate
limits; the brief asks to retry what is worth retrying and send everything else to the failed
list, never into a proposal.

## Decision

### One gateway, three layers

| Layer | File | Responsibility |
|---|---|---|
| `ModelGateway` | `llm/gateway.py` | Retries, backoff, deadline, concurrency cap, shared rate-limit pause, output-mode fallback. Same on every provider. |
| `PydanticAIBackend` | `llm/pydantic_ai_backend.py` | Exactly one attempt through Pydantic AI; maps its errors to our `FailureKind`. |
| `build_gateway` | `llm/factory.py` | Reads settings and picks the provider. The only place a provider is chosen. |

The rest of the application sees only `gateway.call(StructuredCall(instructions, user_content,
output_type))`, which returns a validated Pydantic object or raises `ModelCallError`.

### Provider is configuration

`LLM_MODEL=provider:model` covers every provider Pydantic AI supports, with the key in that
provider's usual variable. `openai-compatible:<model>` plus `LLM_BASE_URL` covers anything that
speaks the OpenAI API. `test` gives offline placeholder answers. A missing or broken
configuration does not stop the API starting; each model call fails with `not_configured` and a
message naming what to set. `python -m t2p.tools.llm_check` tries the configured model once and
explains any failure.

### What is retried

| Kind | Retried? | Notes |
|---|---|---|
| `rate_limited` | yes | waits at least the provider's `Retry-After`, and pauses every caller in the process |
| `timeout`, `unavailable` | yes | exponential backoff with full jitter |
| `invalid_output` | yes, at most 2 attempts | Pydantic AI also shows the model its validation error once inside each attempt |
| `unsupported` | no, but `auto` mode retries once with the schema in the prompt instead of tool calling | |
| `authentication`, `quota_exhausted`, `model_not_found`, `not_configured` | no | will fail every request the same way, so a batch should stop |
| `request_rejected`, `content_filtered` | no | this request will not succeed unchanged |

No retry starts if its wait would pass the call's deadline (`LLM_DEADLINE_SECONDS`).

**Provider SDK retries are switched off** (`max_retries=0`) so retrying happens in one place,
with one policy, on every provider. Otherwise an SDK's own retries would multiply ours and
ignore the shared pause.

**Errors are classified from Pydantic AI's own categories** (`ModelRateLimitError`,
`ModelAuthenticationError`...), which it derives for every provider. Plain HTTP errors fall back
to their status code. An exception that is not a model failure (a bug in our code) is never
classified, so it surfaces as itself instead of being retried.

### Why Pydantic AI, not LiteLLM or LangGraph

Recorded in 0001. In short: one Python API across providers, output validated against our
Pydantic models, and a dependency with no history of being published with malicious code.

## Found while building

- The library prints a banner and checks for updates over the network on first use. Both are
  turned off (`PYDANTIC_AI_NO_BANNER`, `PYDANTIC_AI_NO_VERSION_CHECK`) in the package, the
  Docker image and the tests.
- A rate limit on a caller's last allowed attempt was not shared with other callers, so the
  next request hit the limit again. The pause is now recorded before deciding whether to retry.

## Consequences

- Upgrading Pydantic AI touches only `llm/`.
- Tests never call a real model: a scripted backend plays back outputs and failures, with a fake
  clock so retry waits take no time.

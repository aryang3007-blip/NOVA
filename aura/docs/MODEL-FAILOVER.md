# Model failover: one key, many models

NOVA's failover exists so that **a free-tier API key is enough to get work done.**
This document explains the order in which NOVA tries backends and why that order
is what it is.

## The problem it solves

A free Gemini key gives you a *pool* of models with separate quotas. The newest
models are almost always congested; older ones are usually calm. So "model
`gemini-3.8-flash` returned 429" does **not** mean "Gemini is down" — it means
*that one model* is busy.

The original chain contained exactly one model per provider
(`VISION_DEFAULTS[id] || p.defaultModel`). On a 429 it moved to the *next
provider*. For a user holding a single key that meant:

```
gemini:gemini-3.8-flash   → 429
groq:   (no key)          → skipped
openrouter: (no key)      → skipped
⇒ "All 3 backends failed"
```

...while six unused Gemini models sat there with quota to spare.

## The order NOVA now walks

1. **The tier you configured.** Unchanged.
2. **Sibling models on the same key.** On an overload, a quota hit, or a dead
   model ID, NOVA splices up to `MAX_SIBLING_MODELS` (3) not-yet-tried models
   from the *same* provider directly after the failing tier. Same key, same tier
   number, flagged `sibling: true` so the trace says so.
3. **The next provider**, only once that key's models are exhausted.

Staying on the same key is both cheaper and faster than re-authenticating
somewhere else, and it is the only thing that helps a one-key setup.

## Two different kinds of "no"

These were previously conflated, which produced misleading advice.

| Kind | Meaning | What NOVA does |
| --- | --- | --- |
| `overload` (503-class) | Model is busy right now | Short penalty, walk siblings |
| `quota` (429) | Key/model out of quota | Walk siblings; if it is the *only* tier, one patient wait-and-retry |
| `gone` (404) | The model ID does not exist | Record it for 24h, walk the provider's live models |
| `auth` | The key itself is bad | Skip that key's remaining tiers |

**Dead-model memory.** A 404 records `provider:model` under the `modelDead`
config key for `DEAD_MODEL_TTL_MS` (24h). `providerModels()` filters those out,
so a retired ID costs one round trip *ever*, not one per request. The entry
expires so that a re-listed model gets another chance.

**Do not add `429` back to `OVERLOAD_RX`.** It used to be matched there first,
which meant a rate limit was classified `overload` and silently lost its
retry path.

## The advice text is conditional

`task-agent.js` used to print *"Rate limit still in force after retries — wait a
minute"* whenever the string `429` appeared anywhere in the failover report, even
when the actual cause was a 404. Now, if any failure in the report mentions 404,
NOVA instead explains that a configured model ID no longer exists and that it has
been skipped for a day. The completed-step count is preserved either way — a
failover never re-runs work that already succeeded.

## Testing

`tests/test-failover-models.mjs` covers the same-key sibling walk, dead-ID
recording and expiry, quota-vs-overload classification, cross-provider fallback
once a key is exhausted, catalogue staleness, and the conditional advice text.
It is registered in `tests/run-all.sh`.

## Keeping the catalogue honest

Model IDs rot. `js/ai/providers.js` currently ships:

- **Gemini** — newest-first through `gemini-3.8-flash`.
- **Groq** — `meta-llama/llama-3.3-70b-versatile` (the 4-scout previews were
  retired and began 404ing).
- **OpenRouter** — `anthropic/claude-sonnet-4` (the 3.5 Sonnet ID was delisted).

When a provider retires a model, the fix is a one-line catalogue change. The
dead-model memory will keep you running in the meantime.

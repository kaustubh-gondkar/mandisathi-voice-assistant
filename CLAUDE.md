# Mandi Price Voice Assistant — Architecture Rules

## Stack

- Python 3.11+, FastAPI, Pydantic v2, pydantic-settings, httpx (async), cachetools, edge-tts, openai SDK (pointed at https://openrouter.ai/api/v1), pytest, pytest-asyncio, respx.

## Non-Negotiable Engineering Rules

1. Strict separation of concerns: routes -> services -> external clients. Zero business logic inside route handlers.
2. NEVER let the LLM perform arithmetic, sorting, or unit conversions. Pure Python computes min/max/modal per quintal, per-kg conversion (modal / 100), and best nearby mandi selection.
3. Agmarknet API quirks:
   - Always request `format=json` and `limit=100`.
   - Strip trailing/leading whitespace from `market`, `district`, `state`, and `commodity`.
   - Parse price strings safely to `float`; skip malformed rows instead of crashing.
   - Retry transient 5xx/timeouts (max 2 retries with exponential backoff, 10s timeout).
   - Cache normalized responses in-memory using `cachetools.TTLCache` keyed by `(district, commodity)`.
4. Handle zero-record days gracefully (e.g., Sunday/holiday mandi closures): fallback to district-only fetch if commodity filter returns empty, or return a clear structured "no arrivals reported today" status.
5. Every external API call (OpenRouter, Agmarknet, edge-tts) must be mockable via dependency injection for offline pytest runs.
6. After every code change, run `pytest -v` and fix failures before reporting completion.
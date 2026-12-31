# MandiSathi — Mandi Price Voice Assistant

MandiSathi answers Hindi, Marathi, Hinglish, and English crop-price questions using Agmarknet market data. It returns deterministic district-level price comparisons and can synthesize a spoken response.

## Architecture

```text
Browser (app/static/index.html)
        │ POST /api/v1/query
        ▼
FastAPI routes (app/api/routes.py)
        │
        ▼
QueryService (app/services/query.py)
   ├── LLMService: extracts intent and narrates already-computed prices
   ├── AgmarknetClient: fetches, normalizes, paginates, and caches market rows
   ├── pricing: selects mandi and calculates per-quintal/per-kg prices in Python
   └── TTSService: optionally synthesizes localized speech
```

Routes are thin HTTP adapters; business logic lives in services. The LLM does not calculate, sort, or convert prices. Agmarknet is queried with a commodity filter first; if that yields no matching rows, the client fetches district pages and locally matches inconsistent commodity labels. Empty results return `status: "no_data"` with a localized spoken message. Queries missing a crop or district return `status: "needs_clarification"` without calling Agmarknet. Responses are cached in-memory by normalized district and commodity.

External dependencies are injectable: Agmarknet uses an injected `httpx.AsyncClient`, the OpenRouter client can be injected into `LLMService`, and the edge-tts communicator can be injected into `TTSService`. The test suite mocks external requests and does not need API credentials.

## Requirements and configuration

- Python 3.11 or newer
- An Agmarknet/data.gov.in API key (`AGMARKNET_API_KEY`)
- An OpenRouter API key (`OPENROUTER_API_KEY`)

Create a local `.env` file (it is ignored by git):

```dotenv
AGMARKNET_API_KEY=your-data-gov-in-key
OPENROUTER_API_KEY=your-openrouter-key
# Optional overrides:
# AGMARKNET_URL=https://api.data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070
# OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
# OPENROUTER_MODEL=openai/gpt-6-luna
```

Do not commit `.env` or put credentials in source code. The API does not log request query strings or external exception details.

## Run locally

From the repository root, create and activate a virtual environment, then install the app and test dependencies:

```bash
python -m venv .venv
# macOS / Linux
source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -e ".[test]"
uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000/> for the voice UI. Health and cache statistics are available at <http://127.0.0.1:8000/health>.

## API examples

Check health:

```bash
curl http://127.0.0.1:8000/health
```

Ask for a price (set `include_audio` to `false` for a smaller JSON response):

```bash
curl -X POST http://127.0.0.1:8000/api/v1/query \
  -H 'Content-Type: application/json' \
  -d '{"text":"Nashik mein pyaaz ka aaj kya bhav hai?","include_audio":false,"language_hint":"hi-IN"}'
```

A query without a district, such as `pyaaz ka bhav kya hai?`, returns a clarification prompt. If no arrivals are reported for the requested district and crop, the endpoint returns HTTP 200 with `status: "no_data"`.

Synthesize a response as MP3:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/tts \
  -H 'Content-Type: application/json' \
  -d '{"text":"आज मंडी में प्याज़ का भाव उपलब्ध है।","language":"hi"}' \
  --output reply.mp3
```

## Testing & Evals

Run offline unit and API tests (mocked, no live API calls):
```bash
pytest -v
```

Run live LLM evals against OpenRouter (uses `OPENROUTER_API_KEY` from `.env`):
```bash
python -m evals.run_evals
```

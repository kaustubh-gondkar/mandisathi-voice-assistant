"""Offline API, middleware and in-memory speech tests."""

import base64
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from app.api.routes import get_llm, get_tts
from app.core.config import Settings
from app.main import create_app
from app.models.schemas import ParsedQuery
from app.services.llm import LLMService
from app.services.tts import TTSGenerationError, TTSService, VOICES


URL = "https://api.data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070"
AUDIO = b"\xff\xfb\x90MP3 bytes"
REPLY = "Onions in Kalvan are 1501 rupees per quintal and 15.01 per kg."


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        agmarknet_url=URL,
        agmarknet_api_key="secret-market-key",
        openrouter_api_key="secret-llm-key",
    )


@pytest.fixture
def onion_payload() -> dict:
    return json.loads(
        (Path(__file__).parent / "fixtures" / "nashik_onion.json").read_text(
            encoding="utf-8"
        )
    )


@pytest.fixture
def llm() -> AsyncMock:
    service = AsyncMock()
    service.extract_intent.return_value = ParsedQuery(
        commodity_raw="pyaaz", district="Nashik", market_hint="APMC Kalvan",
        reply_language="hi",
    )
    service.compose_voice_reply.return_value = REPLY
    return service


@pytest.fixture
def tts() -> AsyncMock:
    service = AsyncMock()
    service.synthesize.return_value = AUDIO
    return service


@pytest.fixture
def api(settings: Settings, llm: AsyncMock, tts: AsyncMock):
    application = create_app(settings)
    application.dependency_overrides[get_llm] = lambda: llm
    application.dependency_overrides[get_tts] = lambda: tts
    return application


def test_homepage_and_api_routes_are_available(api) -> None:
    with TestClient(api) as client:
        homepage = client.get("/")
        health = client.get("/health")
    assert homepage.status_code == 200
    assert "text/html" in homepage.headers["content-type"]
    assert 'id="query-form"' in homepage.text
    assert 'id="comparison"' in homepage.text
    assert 'value="mr-IN"' in homepage.text
    assert "webkitSpeechRecognition" in homepage.text
    assert health.status_code == 200


@respx.mock
def test_health_query_and_cached_prices(api, llm, tts, onion_payload, caplog) -> None:
    route = respx.get(URL).mock(return_value=httpx.Response(200, json=onion_payload))
    with TestClient(api) as client, caplog.at_level(logging.INFO, logger="app.requests"):
        health = client.get("/health", headers={"X-Request-ID": "my-request-123"})
        assert health.status_code == 200
        assert health.headers["X-Request-ID"] == "my-request-123"
        assert health.json() == {
            "status": "ok",
            "cache": {"size": 0, "max_size": 256, "ttl_seconds": 300, "hits": 0, "misses": 0},
        }
        first = client.post("/api/v1/query", json={"text": "onion prices in Nashik", "include_audio": True})
        second = client.post("/api/v1/query", json={"text": "onion prices in Nashik", "include_audio": False})
        cache = client.get("/health").json()["cache"]

    assert first.status_code == second.status_code == 200
    data = first.json()
    assert data["status"] == "ok"
    assert data["query"]["commodity_raw"] == "pyaaz"
    assert data["comparison"]["commodity"] == "Onion"
    assert data["comparison"]["requested_mandi"]["market"] == "APMC Kalvan"
    assert data["comparison"]["best_nearby_mandi"]["market"] == "APMC Devala"
    assert data["comparison"]["modal_price"] == 1501
    assert data["comparison"]["modal_price_per_kg"] == 15.01
    assert [record["modal_price_per_kg"] for record in data["comparison"]["records"]] == [
        15.01, 18.0, 17.0, 16.0
    ]
    assert data["comparison"]["records"][0]["variety"] is None
    assert data["message"] == REPLY
    assert base64.b64decode(data["audio_base64"]) == AUDIO
    assert data["audio_error"] is None
    assert second.json()["audio_base64"] is None
    assert cache["size"] == 1 and cache["hits"] == 1 and cache["misses"] == 1
    assert route.call_count == 1
    assert llm.extract_intent.await_count == 2
    assert llm.compose_voice_reply.await_count == 2
    tts.synthesize.assert_awaited_once_with(REPLY, "hi")
    assert any("method=POST path=/api/v1/query latency_ms=" in record.message
               and "status_code=200" in record.message for record in caplog.records)
    assert "secret-market-key" not in caplog.text
    assert "secret-llm-key" not in caplog.text


@respx.mock
async def test_audio_failure_keeps_text_and_prices(api, tts, onion_payload) -> None:
    respx.get(URL).mock(return_value=httpx.Response(200, json=onion_payload))
    tts.synthesize.side_effect = TTSGenerationError("speech service failed")
    async with api.router.lifespan_context(api):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=api), base_url="http://test"
        ) as client:
            response = await client.post("/api/v1/query", json={"text": "onion prices"})
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok" and data["message"] == REPLY
    assert data["comparison"]["modal_price_per_kg"] == 15.01
    assert data["audio_base64"] is None
    assert "आवाज़ उपलब्ध नहीं" in data["audio_error"]


@respx.mock
def test_no_arrivals_and_district_fallback(api, llm, tts) -> None:
    requests = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"records": []})

    respx.get(URL).mock(side_effect=respond)
    with TestClient(api) as client:
        result = client.post("/api/v1/query", json={"text": "onions in Nashik", "include_audio": False})
    data = result.json()
    assert result.status_code == 200
    assert data["status"] == "no_data" and data["comparison"] is None
    assert "आवक दर्ज नहीं" in data["message"]
    assert len(requests) == 2
    assert "filters[commodity]" not in requests[-1].url.params
    llm.compose_voice_reply.assert_not_awaited()
    tts.synthesize.assert_not_awaited()


@respx.mock
@pytest.mark.parametrize("records,expected_status", [(True, "ok"), (False, "no_data")])
def test_marathi_voice_query_end_to_end(
    api, settings, tts, onion_payload, records: bool, expected_status: str
) -> None:
    model = MagicMock()
    intent = json.dumps({
        "commodity_raw": "कांद्याचा", "commodity": "Onion", "district": "नाशिक",
        "state": "महाराष्ट्र", "market_hint": None, "reply_language": "mr",
    }, ensure_ascii=False)
    marathi_reply = "नाशिक जिल्ह्यात कांद्याचा भाव १८०० रुपये प्रति क्विंटल आहे."
    model.chat.completions.create = AsyncMock(side_effect=[
        SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=intent))]),
        *([SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=marathi_reply))])] if records else []),
    ])
    api.dependency_overrides[get_llm] = lambda: LLMService(settings, client=model)
    route = respx.get(URL).mock(return_value=httpx.Response(200, json=onion_payload if records else {"records": []}))
    with TestClient(api) as client:
        response = client.post("/api/v1/query", json={
            "text": "नाशिक मध्ये आज कांद्याचा भाव काय आहे", "language_hint": "mr-IN"
        })
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == expected_status
    assert data["query"]["commodity_raw"] == "कांद्याचा"
    assert data["query"]["commodity"] == "Onion"
    assert data["query"]["district"] == "Nashik"
    assert data["query"]["state"] == "Maharashtra"
    assert data["query"]["reply_language"] == "mr"
    assert ("कांद्याचा" if records else "आवक नोंदवली गेली नाही") in data["message"]
    if records:
        assert data["comparison"]["commodity"] == "Onion"
        assert route.calls[0].request.url.params["filters[commodity]"] == "Onion"
    else:
        assert data["comparison"] is None
        assert route.call_count == 2
    tts.synthesize.assert_awaited_once_with(data["message"], "mr")
    assert base64.b64decode(data["audio_base64"]) == AUDIO


@respx.mock
@pytest.mark.parametrize("text", [
    "Nashik mein pyaaz ka bhav kya hai?", "नाशिक में प्याज का भाव क्या है?",
])
def test_hindi_and_hinglish_api_replies_stay_hindi(api, settings, onion_payload, tts, text) -> None:
    model = MagicMock()
    intent = json.dumps({
        "commodity_raw": "प्याज" if "प्याज" in text else "pyaaz",
        "district": "नाशिक", "state": "महाराष्ट्र", "market_hint": None,
        "reply_language": "en", "needs_clarification": False,
    }, ensure_ascii=False)
    model.chat.completions.create = AsyncMock(side_effect=[
        SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=part))])
        for part in (intent, "Onion prices are 1800 rupees per quintal.",
                     "नाशिक में प्याज का भाव १८०० रुपये प्रति क्विंटल है।")
    ])
    api.dependency_overrides[get_llm] = lambda: LLMService(settings, client=model)
    respx.get(URL).mock(return_value=httpx.Response(200, json=onion_payload))
    with TestClient(api) as client:
        response = client.post("/api/v1/query", json={"text": text, "language_hint": "hi-IN"})
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok" and data["query"]["reply_language"] == "hi"
    assert data["query"]["commodity"] == "Onion"
    assert "प्याज का भाव" in data["message"]
    assert model.chat.completions.create.await_count == 3
    tts.synthesize.assert_awaited_once_with(data["message"], "hi")


@pytest.mark.parametrize("language_hint,reply_language,expected", [
    ("hi-IN", "hi", "फसल और ज़िले"),
    ("mr-IN", "mr", "पीक आणि जिल्ह्याचे"),
    ("en-IN", "en", "commodity and district"),
])
def test_clarification_messages_follow_language(api, llm, language_hint, reply_language, expected) -> None:
    llm.extract_intent.return_value = ParsedQuery(reply_language=reply_language)
    with TestClient(api) as client:
        result = client.post("/api/v1/query", json={"text": "price?", "language_hint": language_hint})
    assert expected in result.json()["message"]
    llm.extract_intent.assert_awaited_once_with("price?", language_hint)


def test_clarification_skips_data_fetch(api, llm, tts) -> None:
    llm.extract_intent.return_value = ParsedQuery(commodity_raw="onion", reply_language="en")
    with TestClient(api) as client:
        response = client.post("/api/v1/query", json={"text": "onions?", "include_audio": False})
    assert response.status_code == 200
    assert response.json()["status"] == "needs_clarification"
    assert response.json()["comparison"] is None
    assert "district or mandi" in response.json()["message"]
    llm.compose_voice_reply.assert_not_awaited()
    tts.synthesize.assert_not_awaited()


def test_pyaaz_without_city_returns_spoken_location_followup(api, llm, tts) -> None:
    llm.extract_intent.return_value = ParsedQuery(
        commodity_raw="pyaaz", reply_language="hi"
    )
    with TestClient(api) as client:
        response = client.post(
            "/api/v1/query", json={"text": "pyaaz ka bhav kya hai?"}
        )

    data = response.json()
    assert response.status_code == 200
    assert data["status"] == "needs_clarification"
    assert "किस ज़िले या मंडी" in data["message"]
    assert base64.b64decode(data["audio_base64"]) == AUDIO
    llm.compose_voice_reply.assert_not_awaited()
    tts.synthesize.assert_awaited_once_with(data["message"], "hi")


def test_tts_replay_and_validation(api, tts) -> None:
    with TestClient(api) as client:
        response = client.post("/api/v1/tts", json={"text": "Replay", "language": "mr"})
        invalid_language = client.post("/api/v1/tts", json={"text": "Replay", "language": "fr"})
        blank_query = client.post("/api/v1/query", json={"text": "  "})
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/mpeg"
    assert response.content == AUDIO
    tts.synthesize.assert_awaited_once_with("Replay", "mr")
    assert invalid_language.status_code == blank_query.status_code == 422


@pytest.mark.parametrize("language,expected", [
    ("en", "Audio unavailable."), ("hi", "आवाज़ उपलब्ध नहीं है।"),
    ("mr", "आवाज उपलब्ध नाही."),
])
def test_tts_replay_failure_returns_503(api, tts, language, expected) -> None:
    tts.synthesize.side_effect = TTSGenerationError("private provider message")
    with TestClient(api) as client:
        response = client.post("/api/v1/tts", json={"text": "Replay", "language": language})
    assert response.status_code == 503
    assert response.json() == {"detail": expected}


def test_llm_provider_errors_are_sanitized(api, settings, caplog) -> None:
    model = MagicMock()
    model.chat.completions.create = AsyncMock(
        side_effect=RuntimeError("provider failed with secret-llm-key")
    )
    api.dependency_overrides[get_llm] = lambda: LLMService(settings, client=model)
    with TestClient(api) as client, caplog.at_level(logging.INFO):
        response = client.post("/api/v1/query", json={"text": "onion prices in Nashik"})

    assert response.status_code == 502
    assert response.json() == {
        "detail": "Language service is unavailable. Please try again later."
    }
    assert "secret-llm-key" not in response.text
    assert "secret-llm-key" not in caplog.text


@respx.mock
def test_agmarknet_error_returns_502(api) -> None:
    respx.get(URL).mock(return_value=httpx.Response(403))
    with TestClient(api) as client:
        response = client.post("/api/v1/query", json={"text": "onions"})
    assert response.status_code == 502
    assert "403" in response.json()["detail"]


@respx.mock
@pytest.mark.parametrize("reply_language,expected", [
    ("hi", "मंडी भाव अभी उपलब्ध नहीं"),
    ("mr", "मंडीचे भाव सध्या उपलब्ध नाहीत"),
    ("en", "Market prices are unavailable"),
])
def test_market_errors_are_localized(api, llm, reply_language, expected) -> None:
    llm.extract_intent.return_value = ParsedQuery(
        commodity_raw="Onion", district="Nashik", reply_language=reply_language
    )
    respx.get(URL).mock(return_value=httpx.Response(403))
    with TestClient(api) as client:
        response = client.post("/api/v1/query", json={"text": "onion"})
    assert response.status_code == 502
    assert expected in response.json()["detail"]
    assert response.json()["detail"].endswith("(403)")


def test_request_id_rejects_log_injection(api, caplog) -> None:
    with TestClient(api) as client, caplog.at_level(logging.INFO, logger="app.requests"):
        response = client.get("/health", headers={"X-Request-ID": "bad\nstatus_code=200"})
    assert response.status_code == 200
    assert response.headers["X-Request-ID"] != "bad\nstatus_code=200"
    assert len(response.headers["X-Request-ID"]) == 32
    assert any("method=GET path=/health" in record.message for record in caplog.records)


@pytest.mark.parametrize("language", ["hi", "mr", "en"])
async def test_tts_collects_mp3_in_memory_with_language_voices(language) -> None:
    calls = []

    class FakeCommunicate:
        def __init__(self, *, text, voice):
            calls.append((text, voice))

        async def stream(self):
            yield {"type": "WordBoundary", "text": "hi"}
            yield {"type": "audio", "data": AUDIO[:4]}
            yield {"type": "audio", "data": AUDIO[4:]}

    service = TTSService(communicate_factory=FakeCommunicate)
    assert await service.synthesize("Speak", language) == AUDIO
    assert calls == [("Speak", VOICES[language])]


async def test_tts_wraps_external_failure_and_empty_stream() -> None:
    class BrokenCommunicate:
        def __init__(self, **kwargs):
            pass

        async def stream(self):
            raise RuntimeError("network failure")
            yield  # pragma: no cover

    class EmptyCommunicate(BrokenCommunicate):
        async def stream(self):
            yield {"type": "WordBoundary"}

    with pytest.raises(TTSGenerationError, match="Speech synthesis failed"):
        await TTSService(BrokenCommunicate).synthesize("hello", "en")
    with pytest.raises(TTSGenerationError, match="no audio"):
        await TTSService(EmptyCommunicate).synthesize("hello", "en")

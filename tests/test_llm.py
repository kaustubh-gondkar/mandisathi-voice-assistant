"""Offline OpenRouter intent and voice-reply tests."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.config import Settings
from app.models.schemas import MandiComparison, MandiRecord, ParsedQuery
from app.services.llm import LLMService
from app.services.pricing import compare_prices


@pytest.fixture
def client() -> MagicMock:
    mock = MagicMock()
    mock.chat.completions.create = AsyncMock()
    return mock


@pytest.fixture
def service(client: MagicMock) -> LLMService:
    return LLMService(
        settings=Settings(
            _env_file=None,
            openrouter_api_key="test-key",
            openrouter_model="openai/gpt-6-luna",
        ),
        client=client,
    )


def respond(client: MagicMock, content: str) -> None:
    client.chat.completions.create.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )


@pytest.mark.parametrize(
    ("user_text", "fields", "commodity", "language"),
    [
        (
            "aaj Nashik mandi mein pyaaz ka bhav kya hai?",
            {
                "commodity_raw": "pyaaz",
                "district": "Nashik",
                "market_hint": "Nashik",
                "state": None,
                "reply_language": "hi",
                "needs_clarification": False,
            },
            "pyaaz",
            "hi",
        ),
        (
            "आज नाशिक मंडी मध्ये कांद्याचा भाव काय आहे?",
            {
                "commodity_raw": "कांदा",
                "district": "नाशिक",
                "market_hint": "नाशिक",
                "state": None,
                "reply_language": "mr",
                "needs_clarification": False,
            },
            "कांदा",
            "mr",
        ),
    ],
)
async def test_extracts_hinglish_and_marathi(
    service: LLMService,
    client: MagicMock,
    user_text: str,
    fields: dict,
    commodity: str,
    language: str,
) -> None:
    respond(client, json.dumps(fields, ensure_ascii=False))
    query = await service.extract_intent(user_text)

    assert query.commodity_raw == commodity
    assert query.commodity == "Onion"
    assert query.district == "Nashik"
    assert query.market_hint == query.mandi == fields["market_hint"]
    assert query.state == "Maharashtra"
    assert query.reply_language == query.language == language
    assert query.needs_clarification is False
    kwargs = client.chat.completions.create.await_args.kwargs
    assert kwargs["model"] == "openai/gpt-6-luna"
    assert kwargs["response_format"] == {"type": "json_object"}
    assert kwargs["messages"][-1] == {"role": "user", "content": user_text}
    assert "commodity_raw" in kwargs["messages"][0]["content"]
    assert "needs_clarification" in kwargs["messages"][0]["content"]


@pytest.mark.parametrize(
    ("district", "state", "expected_state"),
    [
        ("Satara", None, "Maharashtra"),
        ("Jaipur", "Rajasthan", "Rajasthan"),
        ("Jaipur", None, None),
    ],
)
async def test_state_default_only_for_maharashtra_districts(
    service: LLMService,
    client: MagicMock,
    district: str,
    state: str | None,
    expected_state: str | None,
) -> None:
    respond(
        client,
        json.dumps(
            {
                "commodity_raw": "onion",
                "district": district,
                "market_hint": None,
                "state": state,
                "reply_language": "en",
                "needs_clarification": False,
            }
        ),
    )
    assert (await service.extract_intent(f"onion prices in {district}")).state == expected_state


@pytest.mark.parametrize(
    ("commodity_raw", "district"),
    [("pyaaz", None), (None, "Nashik")],
)
async def test_missing_commodity_or_location_requires_clarification(
    service: LLMService,
    client: MagicMock,
    commodity_raw: str | None,
    district: str | None,
) -> None:
    respond(
        client,
        json.dumps(
            {
                "commodity_raw": commodity_raw,
                "district": district,
                "market_hint": None,
                "state": None,
                "reply_language": "hi",
                "needs_clarification": False,  # never trust the model on missing fields
            }
        ),
    )
    text = "pyaaz ka bhav kya hai?" if district is None else "Onion price in Nashik?"
    query = await service.extract_intent(text)

    assert query.needs_clarification is True
    assert query.district == district
    with pytest.raises(ValueError, match="commodity and district"):
        compare_prices(query, [])


async def test_extracted_district_must_be_present_in_user_query(
    service: LLMService, client: MagicMock
) -> None:
    respond(
        client,
        json.dumps(
            {
                "commodity_raw": "pyaaz",
                "district": "Nashik",
                "state": "Maharashtra",
                "market_hint": None,
                "reply_language": "hi",
            }
        ),
    )
    query = await service.extract_intent("pyaaz ka bhav kya hai?")

    assert query.district is None
    assert query.needs_clarification is True


def test_client_uses_openrouter_settings() -> None:
    settings = Settings(
        _env_file=None,
        openrouter_api_key="test-key",
        openrouter_base_url="https://openrouter.ai/api/v1",
        openrouter_model="openai/gpt-6-luna",
    )
    with patch("app.services.llm.AsyncOpenAI") as constructor:
        service = LLMService(settings)
    constructor.assert_called_once_with(
        api_key="test-key", base_url="https://openrouter.ai/api/v1"
    )
    assert service.settings.openrouter_model == "openai/gpt-6-luna"


@pytest.fixture
def comparison() -> MandiComparison:
    payload = json.loads(
        (Path(__file__).parent / "fixtures" / "nashik_onion.json").read_text(
            encoding="utf-8"
        )
    )
    records = [MandiRecord.model_validate(row) for row in payload["records"]]
    query = ParsedQuery(district="Nashik", commodity="pyaaz", mandi="APMC Kalvan")
    result = compare_prices(query, records)
    assert result.comparison is not None
    return result.comparison


async def test_voice_reply_uses_only_computed_comparison(
    service: LLMService, client: MagicMock, comparison: MandiComparison
) -> None:
    text = (
        "नाशिक के एपीएमसी कलवण में 29/12/2026 को प्याज़ का भाव "
        "1501 रुपये प्रति क्विंटल, यानी 15.01 रुपये प्रति किलो है। "
        "ज़िले में सबसे ज़्यादा भाव एपीएमसी देवला मंडी में है।"
    )
    respond(client, text)
    query = ParsedQuery(
        district="Nashik", commodity_raw="pyaaz", reply_language="hi"
    )
    assert await service.compose_voice_reply(query, comparison) == text

    kwargs = client.chat.completions.create.await_args.kwargs
    assert kwargs["model"] == "openai/gpt-6-luna"
    assert kwargs["messages"][-1]["role"] == "user"
    assert json.loads(kwargs["messages"][-1]["content"]) == comparison.model_dump(
        mode="json"
    )
    assert "pyaaz" not in kwargs["messages"][-1]["content"]
    system = kwargs["messages"][0]["content"]
    for required in (
        "hi", "modal_price_per_kg", "arrival_date", "best_nearby_mandi",
        "2–3", "no markdown", "Never calculate",
    ):
        assert required.lower() in system.lower()
    assert comparison.requested_mandi.market == "APMC Kalvan"
    assert comparison.best_nearby_mandi.market == "APMC Devala"
    assert comparison.modal_price_per_kg == 15.01


async def test_marathi_voice_reply_for_best_mandi(
    service: LLMService, client: MagicMock, comparison: MandiComparison
) -> None:
    query = ParsedQuery(district="Nashik", commodity_raw="कांदा", reply_language="mr")
    result = compare_prices(query, comparison.records)
    assert result.comparison is not None
    assert result.comparison.requested_mandi is None
    assert result.comparison.modal_price == 1800
    assert result.comparison.modal_price_per_kg == 18
    text = (
        "२९/१२/२०२६ रोजी नाशिक जिल्ह्यात एपीएमसी देवळा मंडीत कांद्याचा भाव "
        "१८०० रुपये प्रति क्विंटल आणि १८ रुपये प्रति किलो होता। "
        "जिल्ह्यात सर्वाधिक भाव याच मंडीत मिळाला।"
    )
    respond(client, text)
    assert await service.compose_voice_reply(query, result.comparison) == text
    kwargs = client.chat.completions.create.await_args.kwargs
    assert "mr" in kwargs["messages"][0]["content"]
    assert json.loads(kwargs["messages"][-1]["content"])["modal_price_per_kg"] == 18


@pytest.mark.parametrize("text,raw,language_hint,expected", [
    ("नाशिक मध्ये आज कांद्याचा भाव काय आहे", "कांद्याचा", "hi-IN", "mr"),
    ("Nashik mein pyaaz ka bhav kya hai?", "pyaaz", None, "hi"),
    ("Nashik onion bhav", "onion", "hi-IN", "hi"),
    ("नाशिक में सोयाबीन का भाव क्या है", "soyabean", "hi-IN", "hi"),
    ("Onion Nashik", "onion", "mr-IN", "mr"),
    ("What is the onion price in Nashik?", "onion", "hi-IN", "en"),
])
async def test_language_selection_and_canonical_extraction(
    service: LLMService, client: MagicMock, text: str, raw: str,
    language_hint: str | None, expected: str,
) -> None:
    respond(client, json.dumps({
        "commodity_raw": raw, "commodity": "incorrect model label", "district": "नाशिक",
        "state": "महाराष्ट्र", "market_hint": None, "reply_language": "en"
    }, ensure_ascii=False))
    query = await service.extract_intent(text, language_hint)
    canonical = "Soyabean" if raw == "soyabean" else "Onion"
    assert query.commodity == canonical
    assert query.district == "Nashik" and query.state == "Maharashtra"
    assert query.reply_language == expected
    assert query.model_dump()["commodity"] == canonical
    assert "canonical Agmarknet English" in client.chat.completions.create.await_args.kwargs["messages"][0]["content"]


async def test_english_model_reply_is_retried_then_localized(
    service: LLMService, client: MagicMock, comparison: MandiComparison,
) -> None:
    respond(client, "Onion is 1501 rupees per quintal in Kalvan.")
    query = ParsedQuery(district="Nashik", commodity_raw="pyaaz", reply_language="hi")
    reply = await service.compose_voice_reply(query, comparison)
    assert "रुपये प्रति क्विंटल" in reply
    assert "15.01" in reply
    assert client.chat.completions.create.await_count == 2
    prompt = client.chat.completions.create.await_args.kwargs["messages"][0]["content"]
    assert "Rewrite entirely in Hindi" in prompt
    assert "English names and keys" in prompt


async def test_wrong_language_reply_retried_into_hindi(
    service: LLMService, client: MagicMock, comparison: MandiComparison,
) -> None:
    client.chat.completions.create.side_effect = [
        SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="Onions are 1501 rupees."))]),
        SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="प्याज़ का भाव १५०१ रुपये है।"))]),
    ]
    query = ParsedQuery(district="Nashik", commodity_raw="pyaaz", reply_language="hi")
    assert "प्याज़" in await service.compose_voice_reply(query, comparison)


async def test_mixed_english_and_devanagari_is_not_accepted(
    service: LLMService, client: MagicMock, comparison: MandiComparison,
) -> None:
    respond(client, "Onion price is 1501 rupees per quintal. धन्यवाद।")
    query = ParsedQuery(district="Nashik", commodity_raw="pyaaz", reply_language="hi")
    reply = await service.compose_voice_reply(query, comparison)
    assert "रुपये प्रति क्विंटल" in reply
    assert "Onion price" not in reply


async def test_voice_reply_rejects_markdown_and_emojis(
    service: LLMService, client: MagicMock, comparison: MandiComparison
) -> None:
    query = ParsedQuery(district="Nashik", commodity="Onion", language="mr")
    for text in ("- कांद्याचा भाव 1501 रुपये आहे।", "*भाव* 1501 आहे।", "भाव 😊"):
        respond(client, text)
        with pytest.raises(ValueError, match="non-spoken formatting"):
            await service.compose_voice_reply(query, comparison)

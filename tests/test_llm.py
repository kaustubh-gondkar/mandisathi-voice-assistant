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


@pytest.mark.parametrize(
    ("text", "commodity_raw", "model_district", "canonical_district", "language", "commodity"),
    [
        ("आज अहल्यानगर में प्याज का भाव क्या है", "प्याज", None, "Ahilyanagar", "hi", "Onion"),
        ("आज अहिल्यानगर मंडई मध्ये पालकाचा भाव काय आहे", "पालकाचा", "अहिल्यानगर", "Ahilyanagar", "mr", "Spinach"),
        ("आज ठाणे मंडई मध्ये भेंडीचा भाव काय आहे", "भेंडीचा", None, "Thane", "mr", "Bhindi(Ladies Finger)"),
    ],
)
async def test_raw_text_recovers_maharashtra_district_and_commodity(
    service: LLMService,
    client: MagicMock,
    text: str,
    commodity_raw: str,
    model_district: str | None,
    canonical_district: str,
    language: str,
    commodity: str,
) -> None:
    respond(client, json.dumps({
        "commodity_raw": commodity_raw,
        "district": model_district,
        "market_hint": None,
        "state": None,
        "reply_language": language,
        "needs_clarification": True,
    }, ensure_ascii=False))

    query = await service.extract_intent(text)

    assert query.district == canonical_district
    assert query.state == "Maharashtra"
    assert query.commodity == commodity
    assert query.needs_clarification is False
    prompt = client.chat.completions.create.await_args.kwargs["messages"][0]["content"]
    assert "standard English Agmarknet spellings" in prompt
    assert "अहमदनगर → Ahilyanagar" in prompt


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
        "आज Nashik में प्याज़ का भाव 1501 रुपये क्विंटल, यानी 15.01 रुपये किलो है। "
        "सबसे अच्छा भाव APMC Devala मंडी में 1800 रुपये क्विंटल मिल रहा है।"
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
        "hi", "modal_price_per_kg", "best_nearby_mandi", "1–2",
        "35 words", "simple everyday spoken", "per_unit_or_bunch",
        "no markdown", "Never calculate",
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
        "नाशिकमध्ये कांद्याचा भाव १८०० रुपये क्विंटल, म्हणजे १८ रुपये किलो आहे. "
        "सर्वात चांगला भाव APMC Devala मंडीत १८०० रुपये क्विंटल मिळतो."
    )
    respond(client, text)
    assert await service.compose_voice_reply(query, result.comparison) == text
    kwargs = client.chat.completions.create.await_args.kwargs
    assert "mr" in kwargs["messages"][0]["content"]
    assert json.loads(kwargs["messages"][-1]["content"])["modal_price_per_kg"] == 18


async def test_spinach_modal_seven_is_spoken_per_bunch_without_conversion(
    service: LLMService, client: MagicMock
) -> None:
    spinach = MandiRecord(
        market="APMC Nashik", district="Nashik", state="Maharashtra",
        commodity="Spinach", variety="Local", min_price=5, max_price=10,
        modal_price=7, arrival_date="30/12/2026",
    )
    query = ParsedQuery(district="Nashik", commodity_raw="पालकाचा", reply_language="hi")
    result = compare_prices(query, [spinach])
    assert result.comparison is not None
    respond(client, "Spinach is 0.07 rupees per kg.")

    reply = await service.compose_voice_reply(query, result.comparison)

    assert "7 रुपये प्रति गड्डी/नग" in reply
    assert "0.07" not in reply
    assert "किलो" not in reply
    assert client.chat.completions.create.await_count == 2
    first_prompt = client.chat.completions.create.await_args_list[0].kwargs["messages"][0]["content"]
    assert "per_unit_or_bunch" in first_prompt
    payload = json.loads(client.chat.completions.create.await_args_list[0].kwargs["messages"][-1]["content"])
    assert payload["price_unit"] == "per_unit_or_bunch"
    assert payload["modal_price_per_kg"] is None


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
    assert "standard English Agmarknet spellings" in client.chat.completions.create.await_args.kwargs["messages"][0]["content"]


async def test_overlong_voice_reply_retries_then_uses_concise_fallback(
    service: LLMService, client: MagicMock, comparison: MandiComparison,
) -> None:
    respond(client, "आज नाशिक में प्याज़ का भाव 1501 रुपये है। " + "यह मंडी का भाव है। " * 12)
    query = ParsedQuery(district="Nashik", commodity_raw="pyaaz", reply_language="hi")

    reply = await service.compose_voice_reply(query, comparison)

    assert len(reply.split()) < 35
    assert reply.count("।") <= 2
    assert client.chat.completions.create.await_count == 2
    retry_prompt = client.chat.completions.create.await_args.kwargs["messages"][0]["content"]
    assert "too long or had too many sentences" in retry_prompt


async def test_overlong_english_fallback_stays_in_english(
    service: LLMService, client: MagicMock, comparison: MandiComparison,
) -> None:
    respond(client, "The onion price is 1501 rupees per quintal today. " * 8)
    query = ParsedQuery(district="Nashik", commodity_raw="onion", reply_language="en")

    reply = await service.compose_voice_reply(query, comparison)

    assert len(reply.split()) < 35
    assert "rupees per quintal" in reply
    assert not any(0x0900 <= ord(char) <= 0x097F for char in reply)


async def test_english_model_reply_is_retried_then_localized(
    service: LLMService, client: MagicMock, comparison: MandiComparison,
) -> None:
    respond(client, "Onion is 1501 rupees per quintal in Kalvan.")
    query = ParsedQuery(district="Nashik", commodity_raw="pyaaz", reply_language="hi")
    reply = await service.compose_voice_reply(query, comparison)
    assert "रुपये क्विंटल" in reply
    assert "15.01" in reply
    assert client.chat.completions.create.await_count == 2
    prompt = client.chat.completions.create.await_args.kwargs["messages"][0]["content"]
    assert "Rewrite entirely in Hindi" in prompt
    assert "proper market" in prompt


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
    assert "रुपये क्विंटल" in reply
    assert "Onion price" not in reply


async def test_voice_reply_rejects_markdown_and_emojis(
    service: LLMService, client: MagicMock, comparison: MandiComparison
) -> None:
    query = ParsedQuery(district="Nashik", commodity="Onion", language="mr")
    for text in ("- कांद्याचा भाव 1501 रुपये आहे।", "*भाव* 1501 आहे।", "भाव 😊"):
        respond(client, text)
        with pytest.raises(ValueError, match="non-spoken formatting"):
            await service.compose_voice_reply(query, comparison)

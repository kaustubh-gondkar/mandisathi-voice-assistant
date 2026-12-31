"""OpenRouter language tasks: extract intent and narrate precomputed prices only."""

import re

from openai import AsyncOpenAI

from app.core.config import Settings
from app.core.exceptions import LLMServiceError
from app.models.schemas import MandiComparison, MandiRecord, ParsedQuery
from app.services.normalizer import (
    district_from_text,
    district_is_mentioned,
    is_maharashtra_district,
    normalize_district,
    normalize_state,
)


_INTENT_INSTRUCTIONS = """Extract a mandi price request into a JSON object with exactly these keys:
commodity_raw, commodity, district, market_hint, state, reply_language, needs_clarification.
Keep commodity_raw in the user's own words (e.g. कांद्याचा); commodity must be the
canonical Agmarknet English label (e.g. Onion, Potato, Tomato, Soyabean).
Always translate district and state names to standard English Agmarknet spellings,
even when the user speaks Hindi or Marathi in Devanagari. Examples: अहिल्यानगर,
अहल्यानगर, अहमदनगर → Ahilyanagar; ठाणे → Thane; नाशिक → Nashik; पुणे → Pune;
महाराष्ट्र → Maharashtra. Apply this to all 36 Maharashtra districts and their
historical/local spellings. Use the district name (not a market name) for district;
put a named mandi in market_hint. Use null for any missing commodity, district, market
hint or state. Do not invent a missing commodity or district. Always set state to
Maharashtra for a Maharashtra district. Set needs_clarification to true when commodity
or district is missing, otherwise false. Set reply_language to hi for Hindi/Hinglish
(including Latin-script Hinglish), mr for Marathi, or en for English. Return JSON only."""

_LANGUAGE_NAMES = {"hi": "Hindi (hi, Devanagari)", "mr": "Marathi (mr, Devanagari)", "en": "English (en)"}

_REPLY_INSTRUCTIONS = """Write strictly 1–2 short, natural sentences under 35 words total in {language}.
Use simple everyday spoken words; avoid formal or bookish wording, introductions,
explanations, and unnecessary details. Write all narration in {language}; preserve
proper market names and exact precomputed numbers. Use only the MandiComparison JSON.
The selected mandi is requested_mandi when present, otherwise best_nearby_mandi. Check
price_unit before speaking: when it is per_unit_or_bunch, say the raw modal_price as a
per-bunch/unit price (Hindi/Marathi: रुपये प्रति गड्डी/नग); never say per quintal or per kg.
Otherwise, say modal_price per quintal and modal_price_per_kg per kg using those exact
numbers. Then name best_nearby_mandi.market as the best nearby mandi and state its raw
modal_price with the unit indicated by its own price_unit. If selected and best are the
same mandi, name it once and do not repeat its rate. Do not mention dates, min/max prices,
variety, or other details. Never calculate, convert, round, sort, infer prices, or invent
facts. Return plain spoken text only: no markdown, bullets, asterisks, or emojis."""

_MARKDOWN_BULLET = re.compile(r"(?m)^\s*(?:[-•]|\d+[.)])\s")
_EMOJI = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
_DEVANAGARI = re.compile(r"[\u0900-\u097f]")
_MARATHI = re.compile(r"मध्ये|काय|आहे|कांद[ा्य]|बटाट[ा्य]|टोमॅटो|सोयाबीन(?:चा|चे|ची)|\b(?:madhe|kay|aahe|kanda|batata)\b", re.I)
_HINDI = re.compile(r"\b(?:mein|mai|kya|hai|ka|ki|ke|bhav|pyaaz|pyaz|aloo|aaj)\b|में|क्या|है|प्याज|प्याज़|आलू", re.I)
_ENGLISH = re.compile(r"\b(?:what is|how much|price of|prices in|tell me the price)\b", re.I)
_ENGLISH_NARRATION = re.compile(r"\b(?:is|are|was|were|the|rupees|per|price|today|highest)\b", re.I)
_SENTENCE_BOUNDARY = re.compile(r"(?<=[!?।॥])\s+|(?<=\.)\s+(?=[A-Z\u0900-\u097f])")


def _is_concise_reply(text: str) -> bool:
    sentences = [part for part in _SENTENCE_BOUNDARY.split(text.strip()) if part.strip()]
    return len(text.split()) < 35 and 1 <= len(sentences) <= 2


def select_language(text: str, extracted: str, language_hint: str | None = None) -> str:
    """Prefer clear language signals; use the UI hint for short or ambiguous text."""
    if _MARATHI.search(text):
        return "mr"
    if _HINDI.search(text):
        return "hi"
    if _ENGLISH.search(text):
        return "en"
    return language_hint[:2] if language_hint else extracted


def _spoken_number(value: float | None) -> str:
    if value is None:
        return ""
    return str(int(value)) if value.is_integer() else str(value)


def _spoken_rate(record: MandiRecord, language: str) -> str:
    modal = _spoken_number(record.modal_price)
    if record.price_unit == "per_unit_or_bunch":
        if language == "en":
            return f"{modal} rupees per bunch/unit"
        return f"{modal} रुपये प्रति गड्डी/नग"
    per_kg = _spoken_number(record.modal_price_per_kg)
    if language == "hi":
        return f"{modal} रुपये क्विंटल, यानी {per_kg} रुपये किलो"
    if language == "mr":
        return f"{modal} रुपये क्विंटल, म्हणजे {per_kg} रुपये किलो"
    return f"{modal} rupees per quintal, or {per_kg} rupees per kg"


def _spoken_fallback(query: ParsedQuery, comparison: MandiComparison) -> str:
    """Keep fallback TTS localized, concise, and faithful to the price unit."""
    selected = comparison.requested_mandi or comparison.best_nearby_mandi
    best = comparison.best_nearby_mandi
    selected_rate = _spoken_rate(selected, query.reply_language)
    best_rate = _spoken_rate(best, query.reply_language)
    same_best = (
        selected.market == best.market
        and selected.modal_price == best.modal_price
        and selected.price_unit == best.price_unit
    )
    if query.reply_language == "hi":
        if same_best:
            return f"आज {selected.market} मंडी में सबसे अच्छा भाव {selected_rate} है।"
        return (
            f"आज {selected.market} मंडी में भाव {selected_rate} है। सबसे अच्छा भाव "
            f"{best.market} मंडी में {best_rate} मिल रहा है।"
        )
    if query.reply_language == "en":
        if same_best:
            return f"Best rate is {selected_rate} at {selected.market}."
        return (
            f"At {selected.market}, the rate is {selected_rate}. Best rate is "
            f"{best_rate} at {best.market}."
        )
    if same_best:
        return f"आज {selected.market} मंडीत सगळ्यात चांगला भाव {selected_rate} आहे."
    return (
        f"आज {selected.market} मंडीत भाव {selected_rate} आहे. सर्वात चांगला भाव "
        f"{best.market} मंडीत {best_rate} मिळतो."
    )


class LLMService:
    """An injectable async OpenRouter client; the caller owns an injected client."""

    def __init__(
        self, settings: Settings | None = None, *, client: AsyncOpenAI | None = None
    ) -> None:
        self.settings = settings or Settings()
        self.client = client if client is not None else AsyncOpenAI(
            api_key=self.settings.openrouter_api_key,
            base_url=self.settings.openrouter_base_url,
        )

    async def extract_intent(self, user_text: str, language_hint: str | None = None) -> ParsedQuery:
        """Parse user language into fields, without requesting any market prices."""
        instructions = _INTENT_INSTRUCTIONS
        if language_hint:
            instructions += f"\nUI language hint: {language_hint}. Use it when the text is ambiguous."
        try:
            completion = await self.client.chat.completions.create(
                model=self.settings.openrouter_model,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": instructions},
                    {"role": "user", "content": user_text},
                ],
            )
        except Exception as exc:
            raise LLMServiceError("Intent provider request failed") from exc
        content = completion.choices[0].message.content
        if not isinstance(content, str) or not content.strip():
            raise ValueError("OpenRouter returned an empty intent")

        query = ParsedQuery.model_validate_json(content)
        query.reply_language = select_language(user_text, query.reply_language, language_hint)

        district = query.district
        market_hint = query.market_hint
        if district and not district_is_mentioned(user_text, district):
            # Discard an inferred location; recover only a district actually spoken.
            district = district_from_text(user_text)
            market_hint = None
        elif not district or _DEVANAGARI.search(district):
            district = district_from_text(user_text) or district

        if district:
            district = normalize_district(district)
            if not district_is_mentioned(user_text, district):
                district = None

        if district:
            state = normalize_state(query.state) if query.state else None
            if is_maharashtra_district(district):
                state = "Maharashtra"
            query = query.model_copy(
                update={
                    "district": district,
                    "state": state,
                    "market_hint": market_hint,
                    "needs_clarification": not bool(query.commodity_raw),
                }
            )
        else:
            query = query.model_copy(
                update={
                    "district": None,
                    "state": None,
                    "market_hint": None,
                    "needs_clarification": True,
                }
            )
        return query

    async def compose_voice_reply(
        self, query: ParsedQuery, comparison: MandiComparison
    ) -> str:
        """Narrate the supplied comparison, never the raw user request or prices."""
        language = _LANGUAGE_NAMES[query.reply_language]
        instructions = _REPLY_INSTRUCTIONS.format(language=language)
        for attempt in range(2):
            try:
                completion = await self.client.chat.completions.create(
                    model=self.settings.openrouter_model,
                    messages=[
                        {"role": "system", "content": instructions},
                        {"role": "user", "content": comparison.model_dump_json()},
                    ],
                )
            except Exception as exc:
                raise LLMServiceError("Voice provider request failed") from exc
            content = completion.choices[0].message.content
            if not isinstance(content, str) or not content.strip():
                raise ValueError("OpenRouter returned an empty voice reply")
            reply = content.strip()
            if (
                _MARKDOWN_BULLET.search(reply)
                or _EMOJI.search(reply)
                or any(mark in reply for mark in ("*", "`", "#"))
            ):
                raise ValueError("OpenRouter returned non-spoken formatting")
            localized = query.reply_language == "en" or (
                _DEVANAGARI.search(reply) and not _ENGLISH_NARRATION.search(reply)
            )
            if localized and _is_concise_reply(reply):
                return reply
            if not localized:
                instructions += f"\nYour previous reply was in English. Rewrite entirely in {language}."
            else:
                instructions += "\nYour previous reply was too long or had too many sentences. Rewrite in 1–2 sentences under 35 words."
        return _spoken_fallback(query, comparison)

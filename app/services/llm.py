"""OpenRouter language tasks: extract intent and narrate precomputed prices only."""

import re

from openai import AsyncOpenAI

from app.core.config import Settings
from app.core.exceptions import LLMServiceError
from app.models.schemas import MandiComparison, ParsedQuery
from app.services.normalizer import district_is_mentioned, normalize_district


_INTENT_INSTRUCTIONS = """Extract a mandi price request into a JSON object with exactly these keys:
commodity_raw, commodity, district, market_hint, state, reply_language, needs_clarification.
Keep commodity_raw in the user's own words (e.g. कांद्याचा); commodity must be the
canonical Agmarknet English label (e.g. Onion, Potato, Tomato, Soyabean).
District and state must always use canonical English Agmarknet spellings, including
नाशिक → Nashik and महाराष्ट्र → Maharashtra. Use the district name (not a market
name) for district; put a named mandi in market_hint. Use null for any missing
commodity, district, market hint or state. Do not invent a missing commodity or
district. Default state to Maharashtra for Maharashtra districts when no other state
is specified. Set needs_clarification to true when commodity or district is missing,
otherwise false. Set reply_language to hi for Hindi/Hinglish (including Latin-script
Hinglish), mr for Marathi, or en for English. Return JSON only."""

_LANGUAGE_NAMES = {"hi": "Hindi (hi, Devanagari)", "mr": "Marathi (mr, Devanagari)", "en": "English (en)"}

_REPLY_INSTRUCTIONS = """Write a warm, concise spoken reply of 2–3 sentences in {language}.
The response language is mandatory: write ALL explanatory sentences in {language},
including when the MandiComparison JSON contains English names and keys. Never switch
to English narration for hi or mr; only proper market names and numeric prices may
remain in their original form. Do not translate the price data or market names.
Your only price data is the MandiComparison JSON in the user message. The selected
mandi is requested_mandi if present, otherwise best_nearby_mandi. Quote the selected
mandi's modal_price in rupees per quintal and modal_price_per_kg in rupees per kg,
using those exact precomputed numbers. Mention its arrival_date, and name the
highest-paying mandi in the district from best_nearby_mandi.market. If the selected
mandi differs from the best, do not describe its rate as the best mandi's rate.
Never calculate, convert, round, sort or infer prices; never invent missing facts.
Return plain spoken text only: no markdown, bullets, asterisks or emojis."""

# Default state only for identifiable Maharashtra districts, not arbitrary locations.
_KNOWN_MH_DISTRICTS = frozenset(
    {
        "Ahmednagar", "Ahilyanagar", "Akola", "Amravati", "Aurangabad",
        "Beed", "Bhandara",
        "Buldhana", "Chandrapur", "Chhatrapati Sambhajinagar", "Dharashiv",
        "Dhule", "Gadchiroli", "Gondia", "Hingoli", "Jalgaon", "Jalna",
        "Kolhapur", "Latur", "Mumbai", "Mumbai City", "Mumbai Suburban",
        "Nagpur", "Nanded", "Nandurbar", "Nashik", "Osmanabad", "Palghar",
        "Parbhani", "Pune", "Raigad", "Ratnagiri", "Sangli", "Satara",
        "Sindhudurg", "Solapur", "Thane", "Wardha", "Washim", "Yavatmal",
    }
)
_MARKDOWN_BULLET = re.compile(r"(?m)^\s*(?:[-•]|\d+[.)])\s")
_EMOJI = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
_DEVANAGARI = re.compile(r"[\u0900-\u097f]")
_MARATHI = re.compile(r"मध्ये|काय|आहे|कांद[ा्य]|बटाट[ा्य]|टोमॅटो|सोयाबीन(?:चा|चे|ची)|\b(?:madhe|kay|aahe|kanda|batata)\b", re.I)
_HINDI = re.compile(r"\b(?:mein|mai|kya|hai|ka|ki|ke|bhav|pyaaz|pyaz|aloo|aaj)\b|में|क्या|है|प्याज|प्याज़|आलू", re.I)
_ENGLISH = re.compile(r"\b(?:what is|how much|price of|prices in|tell me the price)\b", re.I)
_ENGLISH_NARRATION = re.compile(r"\b(?:is|are|was|were|the|rupees|per|price|today|highest)\b", re.I)


def select_language(text: str, extracted: str, language_hint: str | None = None) -> str:
    """Prefer clear language signals; use the UI hint for short or ambiguous text."""
    if _MARATHI.search(text):
        return "mr"
    if _HINDI.search(text):
        return "hi"
    if _ENGLISH.search(text):
        return "en"
    return language_hint[:2] if language_hint else extracted


def _spoken_fallback(query: ParsedQuery, comparison: MandiComparison) -> str:
    """Keep an English-only model response from becoming non-English TTS."""
    selected = comparison.requested_mandi or comparison.best_nearby_mandi
    date = f"{selected.arrival_date} " if selected.arrival_date else ""
    best = comparison.best_nearby_mandi.market
    if query.reply_language == "hi":
        return (f"{date}{selected.market} में भाव {selected.modal_price} रुपये प्रति क्विंटल और "
                f"{selected.modal_price_per_kg} रुपये प्रति किलो है। ज़िले में सबसे ज़्यादा भाव {best} में है।")
    return (f"{date}{selected.market} येथे भाव {selected.modal_price} रुपये प्रति क्विंटल आणि "
            f"{selected.modal_price_per_kg} रुपये प्रति किलो आहे. जिल्ह्यात सर्वाधिक भाव {best} येथे आहे.")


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
        if query.district and not district_is_mentioned(user_text, query.district):
            # Do not use a location the model inferred but the farmer did not say.
            query = query.model_copy(
                update={
                    "district": None,
                    "state": None,
                    "market_hint": None,
                    "needs_clarification": True,
                }
            )
        if query.district:
            district = normalize_district(query.district)
            state = query.state or (
                "Maharashtra" if district in _KNOWN_MH_DISTRICTS else None
            )
            query = query.model_copy(update={"district": district, "state": state})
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
            if query.reply_language == "en" or (
                _DEVANAGARI.search(reply) and not _ENGLISH_NARRATION.search(reply)
            ):
                return reply
            instructions += f"\nYour previous reply was in English. Rewrite entirely in {language}."
        return _spoken_fallback(query, comparison)

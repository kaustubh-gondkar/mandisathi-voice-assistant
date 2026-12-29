"""OpenRouter language tasks: extract intent and narrate precomputed prices only."""

import re

from openai import AsyncOpenAI

from app.core.config import Settings
from app.models.schemas import MandiComparison, ParsedQuery
from app.services.normalizer import normalize_district


_INTENT_INSTRUCTIONS = """Extract a mandi price request into a JSON object with exactly these keys:
commodity_raw, district, market_hint, state, reply_language, needs_clarification.
Keep commodity_raw in the user's own words, without translating or normalizing it.
Use the district name (not a market name) for district; put a named mandi in market_hint.
Use null for any missing commodity, district, market hint or state. Do not invent a
missing commodity or district. Default state to Maharashtra for Maharashtra districts
when no other state is specified. Set needs_clarification to true when commodity or
district is missing, otherwise false. Set reply_language to hi for Hindi/Hinglish,
mr for Marathi, or en for English, matching the user's language. Return JSON only."""

_REPLY_INSTRUCTIONS = """Write a warm, concise spoken reply of 2–3 sentences in {language}.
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

    async def extract_intent(self, user_text: str) -> ParsedQuery:
        """Parse user language into fields, without requesting any market prices."""
        completion = await self.client.chat.completions.create(
            model=self.settings.openrouter_model,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": _INTENT_INSTRUCTIONS},
                {"role": "user", "content": user_text},
            ],
        )
        content = completion.choices[0].message.content
        if not isinstance(content, str) or not content.strip():
            raise ValueError("OpenRouter returned an empty intent")

        query = ParsedQuery.model_validate_json(content)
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
        completion = await self.client.chat.completions.create(
            model=self.settings.openrouter_model,
            messages=[
                {
                    "role": "system",
                    "content": _REPLY_INSTRUCTIONS.format(language=query.reply_language),
                },
                {"role": "user", "content": comparison.model_dump_json()},
            ],
        )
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
        return reply

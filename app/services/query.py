"""Orchestrate intent, market data, deterministic pricing, narration and optional audio."""

import base64
import logging

from app.core.exceptions import AgmarknetError, QueryAgmarknetError
from app.models.schemas import QueryResponse
from app.services.agmarknet import AgmarknetClient
from app.services.llm import LLMService
from app.services.messages import localized_message
from app.services.pricing import compare_prices
from app.services.tts import TTSGenerationError, TTSService


logger = logging.getLogger(__name__)


class QueryService:
    def __init__(
        self, llm: LLMService, agmarknet: AgmarknetClient, tts: TTSService
    ) -> None:
        self.llm = llm
        self.agmarknet = agmarknet
        self.tts = tts

    async def run(
        self, text: str, include_audio: bool = True, language_hint: str | None = None
    ) -> QueryResponse:
        query = await self.llm.extract_intent(text, language_hint)
        if query.needs_clarification:
            result = QueryResponse(
                status="needs_clarification",
                query=query,
                message=localized_message(
                    "needs_location"
                    if query.commodity and not query.district
                    else "needs_clarification",
                    query.reply_language,
                ),
            )
        else:
            try:
                records = await self.agmarknet.fetch_records(query.district, query.commodity)
            except AgmarknetError as exc:
                raise QueryAgmarknetError(str(exc), query.reply_language) from exc
            result = compare_prices(query, records)
            if result.comparison is not None:
                result.message = await self.llm.compose_voice_reply(query, result.comparison)

        if include_audio and result.message:
            try:
                audio = await self.tts.synthesize(result.message, query.reply_language)
                result.audio_base64 = base64.b64encode(audio).decode("ascii")
            except TTSGenerationError:
                # Avoid logging third-party exception details, which may contain secrets.
                logger.warning("Speech synthesis unavailable for query")
                result.audio_error = localized_message("audio_unavailable", query.reply_language)
        return result

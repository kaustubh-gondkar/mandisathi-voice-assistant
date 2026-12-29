"""Orchestrate intent, market data, deterministic pricing, narration and optional audio."""

import base64
import logging

from app.models.schemas import QueryResponse
from app.services.agmarknet import AgmarknetClient
from app.services.llm import LLMService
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

    async def run(self, text: str, include_audio: bool = True) -> QueryResponse:
        query = await self.llm.extract_intent(text)
        if query.needs_clarification:
            result = QueryResponse(
                status="needs_clarification",
                query=query,
                message="Please specify a commodity and district to check mandi prices.",
            )
        else:
            records = await self.agmarknet.fetch_records(query.district, query.commodity_raw)
            result = compare_prices(query, records)
            if result.comparison is not None:
                result.message = await self.llm.compose_voice_reply(query, result.comparison)

        if include_audio and result.message:
            try:
                audio = await self.tts.synthesize(result.message, query.reply_language)
                result.audio_base64 = base64.b64encode(audio).decode("ascii")
            except TTSGenerationError:
                logger.warning("Speech synthesis unavailable for query", exc_info=True)
                result.audio_error = "Audio unavailable; text and price data are still available."
        return result

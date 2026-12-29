"""Thin HTTP adapters for health, query and speech replay."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.models.schemas import QueryRequest, QueryResponse, TTSRequest
from app.services.agmarknet import AgmarknetClient
from app.services.llm import LLMService
from app.services.query import QueryService
from app.services.tts import LocalizedTTSError, TTSGenerationError, TTSService


router = APIRouter()


def get_agmarknet(request: Request) -> AgmarknetClient:
    return request.app.state.agmarknet


def get_llm(request: Request) -> LLMService:
    return request.app.state.llm


def get_tts(request: Request) -> TTSService:
    return request.app.state.tts


def get_query_service(
    llm: Annotated[LLMService, Depends(get_llm)],
    agmarknet: Annotated[AgmarknetClient, Depends(get_agmarknet)],
    tts: Annotated[TTSService, Depends(get_tts)],
) -> QueryService:
    return QueryService(llm, agmarknet, tts)


@router.get("/health")
async def health(agmarknet: Annotated[AgmarknetClient, Depends(get_agmarknet)]) -> dict:
    return {"status": "ok", "cache": agmarknet.cache_stats()}


@router.post("/api/v1/query", response_model=QueryResponse)
async def query(
    body: QueryRequest, service: Annotated[QueryService, Depends(get_query_service)]
) -> QueryResponse:
    return await service.run(body.text, body.include_audio, body.language_hint)


@router.post("/api/v1/tts")
async def tts(
    body: TTSRequest, service: Annotated[TTSService, Depends(get_tts)]
) -> StreamingResponse:
    try:
        audio = await service.synthesize(body.text, body.language)
    except TTSGenerationError as exc:
        raise LocalizedTTSError(body.language) from exc
    return StreamingResponse(iter([audio]), media_type="audio/mpeg")

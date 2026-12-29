"""FastAPI application with request-scoped dependency overrides and shared clients."""

from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api.routes import router
from app.core.config import Settings
from app.core.exceptions import AgmarknetError
from app.core.logging import RequestIDMiddleware
from app.services.agmarknet import AgmarknetClient
from app.services.llm import LLMService
from app.services.tts import TTSGenerationError, TTSService


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI):
        config = settings or Settings()
        async with httpx.AsyncClient() as http_client:
            application.state.agmarknet = AgmarknetClient(http_client, config)
            application.state.llm = LLMService(config)
            application.state.tts = TTSService()
            yield

    application = FastAPI(lifespan=lifespan)
    application.add_middleware(RequestIDMiddleware)
    application.include_router(router)

    @application.exception_handler(AgmarknetError)
    async def agmarknet_error(request: Request, exc: AgmarknetError) -> JSONResponse:
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    @application.exception_handler(TTSGenerationError)
    async def tts_error(request: Request, exc: TTSGenerationError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": "Audio unavailable."})

    return application


app = create_app()

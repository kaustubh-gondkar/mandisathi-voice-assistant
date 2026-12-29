"""FastAPI application with request-scoped dependency overrides and shared clients."""

from contextlib import asynccontextmanager
from pathlib import Path
import re

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import router
from app.core.config import Settings
from app.core.exceptions import AgmarknetError, LLMServiceError, QueryAgmarknetError
from app.core.logging import RequestIDMiddleware
from app.services.agmarknet import AgmarknetClient
from app.services.llm import LLMService
from app.services.messages import localized_message
from app.services.tts import LocalizedTTSError, TTSGenerationError, TTSService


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
    application.mount(
        "/", StaticFiles(directory=Path(__file__).resolve().parent / "static", html=True), name="ui"
    )

    @application.exception_handler(AgmarknetError)
    async def agmarknet_error(request: Request, exc: AgmarknetError) -> JSONResponse:
        if isinstance(exc, QueryAgmarknetError):
            code = re.search(r"HTTP (\d{3})", str(exc))
            detail = localized_message("market_error", exc.language)
            if code:
                detail += f" ({code.group(1)})"
        else:
            detail = str(exc)
        return JSONResponse(status_code=502, content={"detail": detail})

    @application.exception_handler(LLMServiceError)
    async def llm_error(request: Request, exc: LLMServiceError) -> JSONResponse:
        return JSONResponse(
            status_code=502,
            content={"detail": "Language service is unavailable. Please try again later."},
        )

    @application.exception_handler(TTSGenerationError)
    async def tts_error(request: Request, exc: TTSGenerationError) -> JSONResponse:
        language = exc.language if isinstance(exc, LocalizedTTSError) else "en"
        return JSONResponse(status_code=503, content={"detail": localized_message("tts_error", language)})

    return application


app = create_app()

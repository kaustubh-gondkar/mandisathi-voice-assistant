"""Request correlation and structured access logs."""

import logging
import re
from time import perf_counter
from uuid import uuid4

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request


logger = logging.getLogger("app.requests")
_SAFE_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,128}\Z")


class RequestIDMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        incoming = request.headers.get("X-Request-ID", "")
        request_id = incoming if _SAFE_REQUEST_ID.fullmatch(incoming) else uuid4().hex
        request.state.request_id = request_id
        start = perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            logger.info(
                "request_id=%s method=%s path=%s latency_ms=%.2f status_code=%d",
                request_id,
                request.method,
                request.url.path,
                (perf_counter() - start) * 1000,
                status_code,
            )

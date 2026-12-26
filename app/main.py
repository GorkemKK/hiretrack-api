from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.applications.router import router as applications_router
from app.applications.router import stats_router
from app.auth.router import router as auth_router
from app.core.config import Settings, settings
from app.core.logging import configure_logging


class _BodyTooLargeError(Exception):
    """Raised when a streamed HTTP request body exceeds MAX_REQUEST_BODY_BYTES."""


class MaxBodySizeMiddleware:
    """Enforce a maximum HTTP request body size for both sized and chunked payloads."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        content_length_values = headers.getlist("content-length")
        if len(content_length_values) > 1:
            response = JSONResponse(
                status_code=400,
                content={"detail": "Invalid Content-Length header"},
            )
            await response(scope, receive, send)
            return
        if len(content_length_values) == 1:
            content_length_raw = content_length_values[0]
            if not (content_length_raw.isascii() and content_length_raw.isdigit()):
                response = JSONResponse(
                    status_code=400,
                    content={"detail": "Invalid Content-Length header"},
                )
                await response(scope, receive, send)
                return
            content_length = int(content_length_raw)
            if content_length > self.max_bytes:
                response = JSONResponse(
                    status_code=413,
                    content={"detail": "Request body too large"},
                )
                await response(scope, receive, send)
                return

        bytes_received = 0
        too_large = False
        response_started = False

        async def limited_receive() -> Message:
            nonlocal bytes_received, too_large
            message = await receive()
            if message["type"] == "http.request":
                bytes_received += len(message.get("body", b""))
                if bytes_received > self.max_bytes:
                    too_large = True
                    raise _BodyTooLargeError
            return message

        async def tracked_send(message: Message) -> None:
            nonlocal response_started
            if too_large and not response_started:
                return
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracked_send)
        except _BodyTooLargeError:
            pass

        if too_large and not response_started:
            response = JSONResponse(
                status_code=413,
                content={"detail": "Request body too large"},
            )
            await response(scope, receive, send)


class SecurityHeadersMiddleware:
    """Attach baseline HTTP security headers to every response."""

    def __init__(self, app: ASGIApp, env: str) -> None:
        self.app = app
        self.is_prod = env == "prod"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Frame-Options"] = "DENY"
                headers["Referrer-Policy"] = "no-referrer"
                headers["Cache-Control"] = "no-store"
                headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
                if self.is_prod:
                    headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
                    headers["Content-Security-Policy"] = (
                        "default-src 'none'; frame-ancestors 'none'"
                    )
            await send(message)

        await self.app(scope, receive, send_with_headers)


class HardenedFastAPI(FastAPI):
    """FastAPI subclass that wraps SecurityHeadersMiddleware outside ServerErrorMiddleware."""

    def __init__(self, *args: Any, security_env: str = "dev", **kwargs: Any) -> None:
        self._security_env = security_env
        super().__init__(*args, **kwargs)

    def build_middleware_stack(self) -> ASGIApp:
        stack = super().build_middleware_stack()
        return SecurityHeadersMiddleware(stack, env=self._security_env)


def create_app(app_settings: Settings = settings) -> FastAPI:
    """Build and configure the FastAPI application instance."""
    configure_logging(app_settings.LOG_LEVEL)
    docs_enabled = app_settings.ENV != "prod"

    application = HardenedFastAPI(
        title="Job Tracker API",
        version="0.1.0",
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
        security_env=app_settings.ENV,
    )

    application.add_middleware(
        MaxBodySizeMiddleware,
        max_bytes=app_settings.MAX_REQUEST_BODY_BYTES,
    )
    application.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=app_settings.ALLOWED_HOSTS,
    )

    @application.exception_handler(HTTPException)
    async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail},
            headers=exc.headers,
        )

    @application.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        sanitized_errors = [
            {key: error[key] for key in ("type", "loc", "msg") if key in error}
            for error in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={"detail": jsonable_encoder(sanitized_errors)},
        )

    @application.get("/health", tags=["health"])
    async def health_check() -> dict[str, str]:
        return {"status": "ok"}

    application.include_router(auth_router)
    application.include_router(applications_router)
    application.include_router(stats_router)

    return application


app = create_app()

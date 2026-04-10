"""
ASGI middleware stack.

Responsibilities:
1. Correlation ID — inject a unique request ID into structlog context + response header
2. Security headers — HSTS, X-Content-Type-Options, X-Frame-Options, etc.
3. CORS — strict allowlist from config

Ref (HSTS): https://cheatsheetseries.owasp.org/cheatsheets/HTTP_Strict_Transport_Security_Cheat_Sheet.html
Ref (Security Headers): https://owasp.org/www-project-secure-headers/
"""

import uuid

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from app.core.config import Settings


class CorrelationIdMiddleware(BaseHTTPMiddleware):
    """
    Generates a correlation ID per request.
    - Binds it to structlog context (appears in every log line for this request)
    - Returns it in X-Correlation-ID response header (client can quote it in bug reports)
    """

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        correlation_id = request.headers.get("X-Correlation-ID", str(uuid.uuid4()))

        # Bind to structlog context for this request's async scope
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            correlation_id=correlation_id,
            method=request.method,
            path=request.url.path,
        )

        response = await call_next(request)
        response.headers["X-Correlation-ID"] = correlation_id
        return response


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """
    Inject security headers on every response.
    TLS termination assumed at reverse proxy (nginx, Cloudflare, etc.).
    """

    def __init__(self, app: FastAPI, settings: Settings) -> None:  # type: ignore[override]
        super().__init__(app)
        self.hsts_max_age = settings.hsts_max_age

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)

        # Ref: https://owasp.org/www-project-secure-headers/
        response.headers["Strict-Transport-Security"] = (
            f"max-age={self.hsts_max_age}; includeSubDomains"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"

        path = request.url.path

        # Swagger UI (/docs, /openapi.json) needs inline scripts/styles to render.
        # Relax CSP for docs routes in dev; API routes get strict CSP.
        if path.startswith("/docs") or path.startswith("/openapi"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
                "img-src 'self' data: https://fastapi.tiangolo.com"
            )
        else:
            response.headers["Content-Security-Policy"] = "default-src 'none'"

        # Cache-Control: no-store on auth and photo endpoints
        # Prevents browsers/proxies from caching sensitive responses
        if "/auth/" in path or "/photos/" in path:
            response.headers["Cache-Control"] = "no-store"

        return response


def setup_middleware(app: FastAPI, settings: Settings) -> None:
    """Register all middleware in correct order (outermost first)."""

    # 1. Correlation ID (outermost — runs first on request, last on response)
    app.add_middleware(CorrelationIdMiddleware)

    # 2. Security headers
    app.add_middleware(SecurityHeadersMiddleware, settings=settings)

    # 3. CORS — strict allowlist from config
    # Ref: https://fastapi.tiangolo.com/tutorial/cors/
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,  # Needed for cookie-based auth if we add it later
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Correlation-ID"],
    )

"""RFC 7807 problem+json errors with stable ``code`` values (clients translate codes, not text)."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .log import request_id_var

logger = logging.getLogger(__name__)

PROBLEM_JSON = "application/problem+json"


class ProblemError(Exception):
    """Raise anywhere in a request to produce a problem+json response."""

    status: int = 500
    code: str = "INTERNAL_ERROR"
    title: str = "Internal error"

    def __init__(
        self,
        detail: str | None = None,
        *,
        code: str | None = None,
        title: str | None = None,
        status: int | None = None,
        extras: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(detail or title or self.title)
        self.detail = detail
        self.code = code or self.code
        self.title = title or self.title
        self.status = status or self.status
        self.extras = extras or {}
        self.headers = headers or {}


class Unauthenticated(ProblemError):
    status, code, title = 401, "UNAUTHENTICATED", "Authentication required"

    def __init__(self, detail: str | None = None, **kw: Any) -> None:
        kw.setdefault("headers", {"WWW-Authenticate": "Bearer"})
        super().__init__(detail, **kw)


class Forbidden(ProblemError):
    status, code, title = 403, "FORBIDDEN", "Forbidden"


class NotFound(ProblemError):
    status, code, title = 404, "NOT_FOUND", "Not found"


class Conflict(ProblemError):
    status, code, title = 409, "CONFLICT", "Conflict"


class ValidationFailed(ProblemError):
    status, code, title = 422, "VALIDATION_ERROR", "Validation failed"


def _type_uri(base: str, code: str) -> str:
    return f"{base}:{code.lower().replace('_', '-')}"


def problem_response(
    request: Request,
    *,
    type_base: str,
    status: int,
    code: str,
    title: str,
    detail: str | None = None,
    extras: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body: dict[str, Any] = {
        "type": _type_uri(type_base, code),
        "title": title,
        "status": status,
        "code": code,
        "instance": request.url.path,
    }
    if detail:
        body["detail"] = detail
    if extras:
        body["extras"] = extras
    request_id = request_id_var.get()
    if request_id:
        body["request_id"] = request_id
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON, headers=headers)


def install_error_handlers(app: FastAPI, type_base: str) -> None:
    @app.exception_handler(ProblemError)
    async def _problem(request: Request, exc: ProblemError) -> JSONResponse:
        return problem_response(
            request,
            type_base=type_base,
            status=exc.status,
            code=exc.code,
            title=exc.title,
            detail=exc.detail,
            extras=exc.extras,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Report location + message only; never echo submitted values (may contain secrets/PII).
        errors = [
            {"loc": [str(p) for p in e.get("loc", ())], "msg": e.get("msg", ""), "type": e.get("type", "")}
            for e in exc.errors()
        ]
        return problem_response(
            request,
            type_base=type_base,
            status=422,
            code="VALIDATION_ERROR",
            title="Validation failed",
            extras={"errors": errors},
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        known = {404: ("NOT_FOUND", "Not found"), 405: ("METHOD_NOT_ALLOWED", "Method not allowed")}
        code, title = known.get(exc.status_code, (f"HTTP_{exc.status_code}", "HTTP error"))
        return problem_response(
            request,
            type_base=type_base,
            status=exc.status_code,
            code=code,
            title=title,
            headers=dict(exc.headers) if exc.headers else None,
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled error", extra={"path": request.url.path})
        # Internal details are never returned to clients.
        return problem_response(
            request,
            type_base=type_base,
            status=500,
            code="INTERNAL_ERROR",
            title="Internal error",
        )

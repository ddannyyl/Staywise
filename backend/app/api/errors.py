"""Stable API errors and bounded JSON bodies."""

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import Field
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Receive, Scope, Send

from app.schemas.common import Schema
from app.services.shortlist import ServiceError


class ValidationIssue(Schema):
    field: str
    code: str
    message: str


class ErrorDetail(Schema):
    code: str
    message: str
    fields: list[str] = Field(default_factory=list)
    recovery: list[str] = Field(default_factory=list)
    issues: list[ValidationIssue] = Field(default_factory=list)


class ErrorResponse(Schema):
    error: ErrorDetail
    revision: int | None = None


def error_response(status: int, code: str, message: str, *, revision: int | None = None, **details) -> JSONResponse:
    payload = ErrorResponse(revision=revision, error=ErrorDetail(code=code, message=message, **details))
    return JSONResponse(payload.model_dump(exclude_none=True, exclude_defaults=True), status_code=status)


def safe_text(value: str) -> str:
    return value.encode("utf-8", errors="replace").decode("utf-8")


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def on_http_error(request: Request, error: StarletteHTTPException):
        if error.status_code == 400:
            return error_response(400, "MALFORMED_JSON", "Send a valid JSON request body.")
        return await http_exception_handler(request, error)

    @app.exception_handler(ServiceError)
    async def on_service_error(_request: Request, error: ServiceError) -> JSONResponse:
        return error_response(
            error.status, error.code, error.message, revision=error.revision,
            fields=list(error.fields), recovery=list(error.recovery),
        )

    @app.exception_handler(RequestValidationError)
    async def on_validation_error(_request: Request, error: RequestValidationError) -> JSONResponse:
        if any(issue["type"] == "json_invalid" for issue in error.errors()):
            return error_response(400, "MALFORMED_JSON", "Send a valid JSON request body.")
        issues = [
            ValidationIssue(
                field=safe_text(".".join(str(part) for part in issue["loc"] if part not in ("body", "path", "query"))),
                code=issue["type"], message=safe_text(issue["msg"].removeprefix("Value error, ")),
            )
            for issue in error.errors()
        ]
        fields = list(dict.fromkeys(issue.field for issue in issues if issue.field))
        return error_response(
            422, "VALIDATION_ERROR", "Check the supplied fields.", fields=fields, issues=issues,
        )


class BodyLimitMiddleware:
    """Limit bodies before FastAPI buffers them, including without Content-Length."""

    limit = 1024 * 1024

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in ("POST", "PUT", "PATCH"):
            await self.app(scope, receive, send)
            return
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > self.limit:
                response = error_response(413, "BODY_TOO_LARGE", "Request body exceeds 1 MiB.")
                await response(scope, receive, send)
                return
            body.extend(chunk)
            if not message.get("more_body", False):
                break

        delivered = False

        async def receive_body():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, receive_body, send)

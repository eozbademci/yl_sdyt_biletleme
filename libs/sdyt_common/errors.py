"""RFC 7807 (application/problem+json) hata formatı. common.yaml'daki Problem şemasıyla aynıdır."""
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .correlation import correlation_id

PROBLEM_JSON = "application/problem+json; charset=utf-8"
ERROR_BASE = "https://sdyt.local/errors/"

_TITLES = {
    400: "Doğrulama hatası",
    401: "Kimlik doğrulanamadı",
    403: "Yetkisiz işlem",
    404: "Kaynak bulunamadı",
    405: "Metot desteklenmiyor",
    409: "Çakışma",
    500: "Sunucu hatası",
    503: "Servis kullanılamıyor",
}
_CODES = {
    400: "validation",
    401: "unauthorized",
    403: "forbidden",
    404: "not-found",
    405: "method-not-allowed",
    409: "conflict",
    500: "internal",
    503: "service-unavailable",
}

log = logging.getLogger("errors")

class UTF8JSONResponse(JSONResponse):
    media_type = "application/json; charset=utf-8"

class ApiError(Exception):
    """İş kuralı hataları için: raise ApiError(409, "Bu e-posta zaten kayıtlı")."""

    def __init__(self, status: int, detail: str | None = None, code: str | None = None,
                 headers: dict | None = None):
        self.status = status
        self.detail = detail
        self.code = code
        self.headers = headers


def problem(request: Request, status: int, detail: str | None = None,
            code: str | None = None, errors: list | None = None,
            headers: dict | None = None) -> JSONResponse:
    body = {
        "type": ERROR_BASE + (code or _CODES.get(status, "error")),
        "title": _TITLES.get(status, "Hata"),
        "status": status,
        "instance": request.url.path,
        "correlationId": correlation_id.get(),
    }
    if detail:
        body["detail"] = detail
    if errors:
        body["errors"] = errors
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON, headers=headers)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError):
        return problem(request, exc.status, exc.detail, exc.code, headers=exc.headers)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException):
        detail = exc.detail if isinstance(exc.detail, str) else None
        return problem(request, exc.status_code, detail, headers=getattr(exc, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError):
        errors = []
        for e in exc.errors():
            loc = [str(p) for p in e["loc"] if p not in ("body", "query", "path", "header")]
            errors.append({"field": ".".join(loc) or "body", "message": e["msg"]})
        return problem(request, 400, "İstek doğrulanamadı", errors=errors)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):
        log.exception("unhandled error")
        return problem(request, 500, "Beklenmeyen bir hata oluştu")

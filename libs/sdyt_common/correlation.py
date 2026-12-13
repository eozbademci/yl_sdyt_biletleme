import logging
import time
import uuid
from contextvars import ContextVar

HEADER = "X-Correlation-ID"
correlation_id: ContextVar[str] = ContextVar("correlation_id", default="-")

log = logging.getLogger("http")


class CorrelationIdMiddleware:
    """Gelen X-Correlation-ID'yi okur (yoksa üretir), log bağlamına koyar ve cevaba ekler."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = dict(scope["headers"]).get(HEADER.lower().encode(), b"").decode()
        cid = incoming if 0 < len(incoming) <= 128 else str(uuid.uuid4())
        token = correlation_id.set(cid)
        started = time.perf_counter()
        status = 500

        async def send_wrapper(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message["headers"] = list(message.get("headers", [])) + [
                    (HEADER.lower().encode(), cid.encode())
                ]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            if scope["path"] != "/health":
                log.info(
                    "request completed",
                    extra={"fields": {
                        "method": scope["method"],
                        "path": scope["path"],
                        "status": status,
                        "durationMs": round((time.perf_counter() - started) * 1000, 1),
                    }},
                )
            correlation_id.reset(token)

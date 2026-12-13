"""Olay kaynağı eşlemesi (event source mapping): kuyruktaki olayları serverless fonksiyona iletir.

AWS'de bu işi Lambda'nın kendi kuyruk tetikleyicisi yapar; yerelde aynı görevi bu küçük
süreç üstlenir. İş mantığı içermez: mesajı alır, fonksiyonu HTTP ile çağırır.
"""
import json
import logging
import os
import threading
import time
import urllib.request

from sdyt_common.correlation import correlation_id
from sdyt_common.logging_setup import setup_logging
from sdyt_common.messaging import Consumer

FUNCTION_URL = os.environ["FUNCTION_URL"]

setup_logging(os.environ.get("SERVICE_NAME", "function-trigger"))
log = logging.getLogger("trigger")


def invoke(routing_key: str):
    def handler(payload: dict) -> None:
        body = json.dumps({
            "routingKey": routing_key,
            "correlationId": correlation_id.get(),
            "payload": payload,
        }).encode()
        request = urllib.request.Request(FUNCTION_URL, data=body,
                                         headers={"Content-Type": "application/json"})
        for attempt in range(1, 6):
            try:
                with urllib.request.urlopen(request, timeout=10) as response:
                    result = json.load(response)
                break
            except OSError as exc:  # fonksiyon henüz hazır değilse kısa aralıklarla tekrar dene
                if attempt == 5:
                    raise
                log.warning("function not reachable, retrying",
                            extra={"fields": {"attempt": attempt, "error": str(exc)}})
                time.sleep(2)
        log.info("function invoked", extra={"fields": {
            "routingKey": routing_key, "ticketId": payload.get("ticketId"),
            "delivered": result.get("delivered")}})
    return handler


if __name__ == "__main__":
    Consumer("notification.events", {
        key: invoke(key) for key in ("ticket.confirmed", "ticket.cancelled", "ticket.refunded")
    }).start()
    threading.Event().wait()

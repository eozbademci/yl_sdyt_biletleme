"""Serverless fonksiyon: bilet bildirimi (AWS Lambda handler'ı).

Durumsuzdur, veritabanı yoktur; her çağrıda bir olayı alır, bildirim metnini üretir ve
(simüle) e-posta gönderimini loglar. Yerelde AWS Lambda Runtime Interface Emulator ile
çalışır; aynı kod değişiklik yapılmadan AWS Lambda'ya yüklenebilir.

Girdi (function-trigger tarafından gönderilir):
    {"routingKey": "ticket.confirmed", "correlationId": "...", "payload": {...bilet...}}
"""
import json
from datetime import datetime, timezone

TEMPLATES = {
    "ticket.confirmed": (
        "Biletiniz onaylandı",
        "#{ticketId} numaralı biletiniz onaylandı. Tutar: {price} TL. İyi eğlenceler!",
    ),
    "ticket.cancelled": (
        "Bilet talebiniz tamamlanamadı",
        "#{ticketId} numaralı bilet talebiniz iptal edildi (neden: {failureReason}). "
        "Ayrılan kontenjan geri verildi, hesabınızdan ücret alınmadı.",
    ),
    "ticket.refunded": (
        "Biletiniz iade edildi",
        "#{ticketId} numaralı biletiniz iptal edildi ve {price} TL iade edildi.",
    ),
}


def handler(event, context):
    routing_key = event.get("routingKey", "")
    payload = event.get("payload", {})
    correlation_id = event.get("correlationId", "-")

    if routing_key not in TEMPLATES:
        result = {"delivered": False, "reason": f"Bilinmeyen olay: {routing_key}"}
    else:
        subject, body = TEMPLATES[routing_key]
        result = {
            "delivered": True,
            "channel": "email (simüle)",
            "to": payload.get("email") or f"user-{payload.get('userId')}",
            "subject": subject,
            "body": body.format(
                ticketId=payload.get("ticketId"),
                price=payload.get("price"),
                failureReason=payload.get("failureReason") or "-",
            ),
        }

    # Diğer servislerle aynı tek satır JSON log formatı (merkezi loglamada aynı ID ile bulunur).
    print(json.dumps({
        "ts": datetime.now(timezone.utc).isoformat(),
        "level": "INFO",
        "service": "notify-function",
        "correlationId": correlation_id,
        "logger": "function",
        "msg": "notification sent" if result["delivered"] else "notification skipped",
        "routingKey": routing_key,
        "ticketId": payload.get("ticketId"),
        "to": result.get("to"),
        "subject": result.get("subject"),
    }, ensure_ascii=False), flush=True)
    return result

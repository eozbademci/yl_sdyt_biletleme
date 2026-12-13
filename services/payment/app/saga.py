"""Saga'nın Payment servisi tarafı: simüle tahsilat ve iade."""
import logging
import time

from sqlalchemy import select

from sdyt_common.messaging import Consumer, publish

from .db import SessionLocal
from .models import Payment, Settings

log = logging.getLogger("saga")


def get_settings(db) -> Settings:
    settings = db.get(Settings, 1)
    if settings is None:
        settings = Settings(id=1, force_failure=False, processing_delay_ms=1500)
        db.add(settings)
        db.commit()
    return settings


def _publish_result(payment: Payment) -> None:
    base = {"ticketId": payment.ticket_id, "paymentId": payment.id}
    if payment.status == "FAILED":
        publish("payment.failed", {**base, "reason": payment.failure_reason or "PAYMENT_DECLINED"})
    else:
        publish("payment.succeeded", base)


def on_process_payment(msg: dict) -> None:
    ticket_id = msg["ticketId"]
    with SessionLocal() as db:
        existing = db.scalar(select(Payment).where(Payment.ticket_id == ticket_id))
        if existing is not None:
            # Aynı komut tekrar geldi: ikinci kez tahsilat yapma, ilk sonucu tekrar bildir.
            _publish_result(existing)
            return
        settings = get_settings(db)
        force_failure, delay_ms = settings.force_failure, settings.processing_delay_ms

    time.sleep(delay_ms / 1000)  # gerçek ödeme sağlayıcısının gecikmesini taklit eder

    card_last4 = str(msg.get("cardLast4", ""))[-4:]
    declined = force_failure or card_last4 == "0000"
    with SessionLocal() as db:
        payment = Payment(
            ticket_id=ticket_id, user_id=msg["userId"], amount=msg["amount"],
            currency=msg.get("currency", "TRY"), card_last4=card_last4,
            status="FAILED" if declined else "SUCCEEDED",
            failure_reason="PAYMENT_DECLINED" if declined else None,
        )
        db.add(payment)
        db.commit()
        log.info("payment processed", extra={"fields": {
            "ticketId": ticket_id, "paymentId": payment.id, "status": payment.status}})
        _publish_result(payment)


def on_refund_payment(msg: dict) -> None:
    ticket_id = msg["ticketId"]
    payment_id = None
    with SessionLocal() as db:
        payment = db.scalar(select(Payment).where(Payment.ticket_id == ticket_id).with_for_update())
        if payment is not None:
            payment_id = payment.id
            if payment.status == "SUCCEEDED":
                payment.status = "REFUNDED"
                db.commit()
                log.info("payment refunded", extra={"fields": {
                    "ticketId": ticket_id, "paymentId": payment.id}})
    # İade edilecek ödeme yoksa da saga'nın ilerlemesi için cevap verilir.
    publish("payment.refunded", {"ticketId": ticket_id, "paymentId": payment_id})


def start_consumer() -> None:
    Consumer("payment.commands", {
        "process.payment": on_process_payment,
        "refund.payment": on_refund_payment,
    }).start()

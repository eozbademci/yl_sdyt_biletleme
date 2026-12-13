"""Satın alma ve iptal saga'larının orkestratörü.

Satın alma:
    PENDING --reserve.seat--> (seat.reserved) SEAT_RESERVED --process.payment-->
        payment.succeeded -> CONFIRMED
        payment.failed    -> release.seat (TELAFİ) -> seat.released -> CANCELLED
    seat.rejected -> CANCELLED (kontenjan hiç ayrılmadığı için telafi gerekmez)

İptal / etkinlik iptali (CONFIRMED bilet):
    refund.payment -> payment.refunded -> release.seat -> seat.released -> REFUNDED

Her handler önce biletin beklenen durumda olup olmadığına bakar; mesaj tekrar gelirse
ya da sırası bozulursa hiçbir şey yapmadan döner (idempotent).
"""
import logging
from datetime import datetime, timezone

from sqlalchemy import select

from sdyt_common.messaging import Consumer, publish

from .db import SessionLocal
from .models import Ticket, TicketHistory

log = logging.getLogger("saga")


def add_history(ticket: Ticket, reason: str) -> None:
    ticket.history.append(TicketHistory(status=ticket.status, reason=reason))
    ticket.updated_at = datetime.now(timezone.utc)


def transition(ticket: Ticket, status: str, reason: str) -> None:
    log.info("ticket status changed", extra={"fields": {
        "ticketId": ticket.id, "from": ticket.status, "to": status}})
    ticket.status = status
    add_history(ticket, reason)


def _notification(ticket: Ticket) -> dict:
    return {"ticketId": ticket.id, "eventId": ticket.event_id, "userId": ticket.user_id,
            "email": ticket.user_email, "status": ticket.status,
            "failureReason": ticket.failure_reason, "price": float(ticket.price)}


def _locked(db, ticket_id: int) -> Ticket | None:
    return db.get(Ticket, ticket_id, with_for_update=True)


# ---------- Satın alma ----------

def on_seat_reserved(msg: dict) -> None:
    with SessionLocal() as db:
        ticket = _locked(db, msg["ticketId"])
        if ticket is None or ticket.status != "PENDING":
            return
        transition(ticket, "SEAT_RESERVED", "Kontenjan ayrıldı, ödeme bekleniyor")
        db.commit()
        publish("process.payment", {
            "ticketId": ticket.id, "eventId": ticket.event_id, "userId": ticket.user_id,
            "amount": float(ticket.price), "currency": "TRY", "cardLast4": ticket.card_last4,
        })


def on_seat_rejected(msg: dict) -> None:
    with SessionLocal() as db:
        ticket = _locked(db, msg["ticketId"])
        if ticket is None or ticket.status != "PENDING":
            return
        ticket.failure_reason = msg.get("reason") or "SEAT_UNAVAILABLE"
        transition(ticket, "CANCELLED", "Kontenjan ayrılamadı")
        db.commit()
        publish("ticket.cancelled", _notification(ticket))


def on_payment_succeeded(msg: dict) -> None:
    with SessionLocal() as db:
        ticket = _locked(db, msg["ticketId"])
        if ticket is None or ticket.status != "SEAT_RESERVED" or ticket.failure_reason:
            return
        transition(ticket, "CONFIRMED", "Ödeme alındı, bilet onaylandı")
        db.commit()
        publish("ticket.confirmed", _notification(ticket))


def on_payment_failed(msg: dict) -> None:
    """Telafinin başladığı yer: ödeme alınamadı, ayrılan kontenjan geri verilecek."""
    with SessionLocal() as db:
        ticket = _locked(db, msg["ticketId"])
        if ticket is None or ticket.status != "SEAT_RESERVED" or ticket.failure_reason:
            return
        ticket.failure_reason = msg.get("reason") or "PAYMENT_DECLINED"
        add_history(ticket, "Ödeme reddedildi, telafi başlatıldı: kontenjan iade ediliyor")
        db.commit()
        log.info("compensation started", extra={"fields": {"ticketId": ticket.id}})
        publish("release.seat", {"ticketId": ticket.id, "eventId": ticket.event_id})


def on_seat_released(msg: dict) -> None:
    with SessionLocal() as db:
        ticket = _locked(db, msg["ticketId"])
        if ticket is None:
            return
        if ticket.status == "SEAT_RESERVED" and ticket.failure_reason:
            transition(ticket, "CANCELLED", "Ödeme reddedildi, kontenjan iade edildi")
            db.commit()
            log.info("compensation completed", extra={"fields": {"ticketId": ticket.id}})
            publish("ticket.cancelled", _notification(ticket))
        elif ticket.status == "CONFIRMED" and ticket.refund_requested:
            transition(ticket, "REFUNDED", "Ödeme ve kontenjan iade edildi")
            db.commit()
            publish("ticket.refunded", _notification(ticket))


# ---------- İptal / iade ----------

def start_refund(ticket: Ticket, reason: str) -> None:
    """Çağıran taraf commit eder ve ardından refund.payment yayınlar."""
    ticket.refund_requested = True
    add_history(ticket, reason)


def on_payment_refunded(msg: dict) -> None:
    with SessionLocal() as db:
        ticket = _locked(db, msg["ticketId"])
        if ticket is None or ticket.status != "CONFIRMED" or not ticket.refund_requested:
            return
        add_history(ticket, "Ödeme iade edildi, kontenjan iade ediliyor")
        db.commit()
        publish("release.seat", {"ticketId": ticket.id, "eventId": ticket.event_id})


def on_event_cancelled(msg: dict) -> None:
    with SessionLocal() as db:
        tickets = db.scalars(
            select(Ticket)
            .where(Ticket.event_id == msg["eventId"], Ticket.status == "CONFIRMED",
                   Ticket.refund_requested.is_(False))
            .with_for_update()
        ).all()
        for ticket in tickets:
            start_refund(ticket, "Etkinlik iptal edildi, iade başlatıldı")
        db.commit()
        log.info("event cancelled, refunds started", extra={"fields": {
            "eventId": msg["eventId"], "ticketCount": len(tickets)}})
        for ticket in tickets:
            publish("refund.payment", {"ticketId": ticket.id, "eventId": ticket.event_id})


def start_consumer() -> None:
    Consumer("ticket.saga", {
        "seat.reserved": on_seat_reserved,
        "seat.rejected": on_seat_rejected,
        "seat.released": on_seat_released,
        "payment.succeeded": on_payment_succeeded,
        "payment.failed": on_payment_failed,
        "payment.refunded": on_payment_refunded,
        "event.cancelled": on_event_cancelled,
    }).start()

"""Saga'nın Event servisi tarafı: kontenjan ayırma ve telafi (kontenjanı geri verme)."""
import logging

from sqlalchemy import update

from sdyt_common.messaging import Consumer, publish

from .db import SessionLocal
from .models import Event, Reservation

log = logging.getLogger("saga")


def on_reserve_seat(msg: dict) -> None:
    ticket_id, event_id = msg["ticketId"], msg["eventId"]
    with SessionLocal() as db:
        existing = db.get(Reservation, ticket_id)
        if existing is not None:
            # Aynı komut tekrar geldi: kontenjanı ikinci kez düşürme, aynı cevabı ver.
            if existing.status == "ACTIVE":
                publish("seat.reserved", {"ticketId": ticket_id, "eventId": event_id})
            else:
                publish("seat.rejected", {"ticketId": ticket_id, "eventId": event_id,
                                          "reason": "SEAT_UNAVAILABLE"})
            return

        # Tek atomik UPDATE: eşzamanlı iki istek son koltuğu aynı anda alamaz.
        result = db.execute(
            update(Event)
            .where(Event.id == event_id, Event.status == "ACTIVE",
                   Event.reserved_seats < Event.capacity)
            .values(reserved_seats=Event.reserved_seats + 1)
        )
        if result.rowcount == 1:
            db.add(Reservation(ticket_id=ticket_id, event_id=event_id))
            db.commit()
            log.info("seat reserved", extra={"fields": {"ticketId": ticket_id, "eventId": event_id}})
            publish("seat.reserved", {"ticketId": ticket_id, "eventId": event_id})
            return

        db.rollback()
        event = db.get(Event, event_id)
        if event is None:
            reason = "EVENT_NOT_FOUND"
        elif event.status != "ACTIVE":
            reason = "EVENT_NOT_ACTIVE"
        else:
            reason = "SEAT_UNAVAILABLE"
        log.info("seat rejected", extra={"fields": {"ticketId": ticket_id, "eventId": event_id,
                                                    "reason": reason}})
        publish("seat.rejected", {"ticketId": ticket_id, "eventId": event_id, "reason": reason})


def on_release_seat(msg: dict) -> None:
    """Telafi adımı. Rezervasyon zaten geri verilmişse hiçbir şey değişmez (idempotent)."""
    ticket_id, event_id = msg["ticketId"], msg["eventId"]
    with SessionLocal() as db:
        reservation = db.get(Reservation, ticket_id, with_for_update=True)
        if reservation is not None and reservation.status == "ACTIVE":
            reservation.status = "RELEASED"
            db.execute(
                update(Event)
                .where(Event.id == reservation.event_id, Event.reserved_seats > 0)
                .values(reserved_seats=Event.reserved_seats - 1)
            )
            db.commit()
            log.info("seat released", extra={"fields": {"ticketId": ticket_id, "eventId": event_id}})
    publish("seat.released", {"ticketId": ticket_id, "eventId": event_id})


def start_consumer() -> None:
    Consumer("event.commands", {
        "reserve.seat": on_reserve_seat,
        "release.seat": on_release_seat,
    }).start()

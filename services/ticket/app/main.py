import json
import logging
import urllib.error
import urllib.request
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, Query, Response
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from sdyt_common.correlation import HEADER as CORRELATION_HEADER
from sdyt_common.correlation import CorrelationIdMiddleware, correlation_id
from sdyt_common.errors import ApiError, UTF8JSONResponse, install_error_handlers
from sdyt_common.logging_setup import setup_logging
from sdyt_common.messaging import publish
from sdyt_common.security import Principal, current_user, require_role

from . import config
from .db import database, get_db
from .models import Ticket, TicketHistory
from .saga import start_consumer, start_refund, transition
from .schemas import PurchaseRequest, TicketOut, TicketStatus

setup_logging(config.SERVICE_NAME)
log = logging.getLogger("ticket")


@asynccontextmanager
async def lifespan(_: FastAPI):
    database.wait()
    database.create_all()
    start_consumer()
    yield


app = FastAPI(title="Ticket Service", version="1.0.0", lifespan=lifespan,
              default_response_class=UTF8JSONResponse)
app.add_middleware(CorrelationIdMiddleware)
install_error_handlers(app)


def fetch_event(event_id: int) -> dict:
    """Senkron çağrı: kullanıcıya hemen 404/409 dönebilmek için etkinlik Event servisinden sorulur.

    Korelasyon ID'si başlıkta taşınır; iki servisin logları aynı ID ile eşleşir.
    """
    request = urllib.request.Request(
        f"{config.EVENT_SERVICE_URL}/api/v1/events/{event_id}",
        headers={CORRELATION_HEADER: correlation_id.get(), "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=3) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise ApiError(404, "Etkinlik bulunamadı")
        log.error("event service error", extra={"fields": {"status": exc.code}})
        raise ApiError(503, "Etkinlik servisi şu anda yanıt veremiyor")
    except (urllib.error.URLError, TimeoutError) as exc:
        log.error("event service unreachable", extra={"fields": {"error": str(exc)}})
        raise ApiError(503, "Etkinlik servisine ulaşılamıyor")


def _owned_ticket(db: Session, ticket_id: int, user: Principal, lock: bool = False) -> Ticket:
    ticket = db.get(Ticket, ticket_id, with_for_update=lock)
    # Başkasının bileti 403 değil 404 döner: biletin var olduğu bilgisi sızdırılmaz.
    if ticket is None or (user.role != "ADMIN" and ticket.user_id != user.id):
        raise ApiError(404, "Bilet bulunamadı")
    return ticket


@app.get("/health", include_in_schema=False)
def health(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.post("/api/v1/tickets", status_code=202, response_model=TicketOut, tags=["tickets"])
def purchase_ticket(body: PurchaseRequest, response: Response,
                    idempotency_key: str | None = Header(None, alias="Idempotency-Key", max_length=100),
                    user: Principal = Depends(require_role("STUDENT")),
                    db: Session = Depends(get_db)):
    def find_existing() -> Ticket | None:
        return db.scalar(select(Ticket).where(Ticket.user_id == user.id,
                                              Ticket.idempotency_key == idempotency_key))

    if idempotency_key:
        existing = find_existing()
        if existing is not None:
            log.info("idempotent replay", extra={"fields": {"ticketId": existing.id}})
            response.headers["Location"] = f"/api/v1/tickets/{existing.id}"
            return existing

    event = fetch_event(body.event_id)
    if event["status"] != "ACTIVE":
        raise ApiError(409, "Etkinlik satışa açık değil", code="event-not-active")
    if event["remainingCapacity"] <= 0:
        # Hızlı ön kontrol. Kesin karar saga'da, Event servisindeki atomik güncellemeyle verilir.
        raise ApiError(409, "Etkinliğin kontenjanı dolu", code="sold-out")

    ticket = Ticket(user_id=user.id, user_email=user.email, event_id=body.event_id,
                    price=event["price"], card_last4=body.card.number[-4:],
                    idempotency_key=idempotency_key or None)
    ticket.history.append(TicketHistory(status="PENDING", reason="Satın alma talebi alındı"))
    db.add(ticket)
    try:
        db.commit()
    except IntegrityError:
        # Aynı Idempotency-Key ile eşzamanlı ikinci istek: ilk bileti döndür.
        db.rollback()
        existing = find_existing()
        if existing is None:
            raise
        response.headers["Location"] = f"/api/v1/tickets/{existing.id}"
        return existing

    log.info("purchase saga started", extra={"fields": {"ticketId": ticket.id, "eventId": ticket.event_id}})
    try:
        publish("reserve.seat", {"ticketId": ticket.id, "eventId": ticket.event_id, "userId": user.id})
    except Exception:
        log.exception("saga could not be started")
        ticket.failure_reason = "MESSAGING_UNAVAILABLE"
        transition(ticket, "CANCELLED", "Mesaj kuyruğuna ulaşılamadı")
        db.commit()
        raise ApiError(503, "Satın alma şu anda başlatılamıyor, lütfen tekrar deneyin")

    response.headers["Location"] = f"/api/v1/tickets/{ticket.id}"
    return ticket


@app.get("/api/v1/tickets", response_model=list[TicketOut], tags=["tickets"])
def list_tickets(status: TicketStatus | None = None,
                 event_id: int | None = Query(None, alias="eventId"),
                 user: Principal = Depends(current_user), db: Session = Depends(get_db)):
    query = select(Ticket)
    if user.role != "ADMIN":
        query = query.where(Ticket.user_id == user.id)
    if status is not None:
        query = query.where(Ticket.status == status)
    if event_id is not None:
        query = query.where(Ticket.event_id == event_id)
    return db.scalars(query.order_by(Ticket.id.desc())).all()


@app.get("/api/v1/tickets/{ticket_id}", response_model=TicketOut, tags=["tickets"])
def get_ticket(ticket_id: int, user: Principal = Depends(current_user), db: Session = Depends(get_db)):
    return _owned_ticket(db, ticket_id, user)


@app.post("/api/v1/tickets/{ticket_id}/cancel", status_code=202, response_model=TicketOut, tags=["tickets"])
def cancel_ticket(ticket_id: int, user: Principal = Depends(current_user), db: Session = Depends(get_db)):
    ticket = _owned_ticket(db, ticket_id, user, lock=True)
    if ticket.user_id != user.id:
        raise ApiError(403, "Bileti yalnızca sahibi iptal edebilir")
    if ticket.status != "CONFIRMED":
        raise ApiError(409, f"Yalnızca CONFIRMED bilet iptal edilebilir (mevcut durum: {ticket.status})",
                       code="ticket-not-cancellable")
    if ticket.refund_requested:
        raise ApiError(409, "Bu bilet için iade süreci zaten başlatılmış", code="refund-in-progress")
    start_refund(ticket, "İptal talebi alındı, iade başlatıldı")
    db.commit()
    publish("refund.payment", {"ticketId": ticket.id, "eventId": ticket.event_id})
    return ticket


@app.post("/api/v1/tickets/{ticket_id}/check-in", response_model=TicketOut, tags=["tickets"])
def check_in(ticket_id: int, user: Principal = Depends(require_role("ADMIN")),
             db: Session = Depends(get_db)):
    ticket = _owned_ticket(db, ticket_id, user, lock=True)
    if ticket.status != "CONFIRMED" or ticket.refund_requested:
        raise ApiError(409, f"Yalnızca CONFIRMED bilet kullanılabilir (mevcut durum: {ticket.status})",
                       code="ticket-not-usable")
    transition(ticket, "USED", "Etkinlik girişinde kullanıldı")
    db.commit()
    return ticket

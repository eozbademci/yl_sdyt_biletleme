import logging
import math
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from fastapi import Depends, FastAPI, Query, Response
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from sdyt_common.correlation import CorrelationIdMiddleware
from sdyt_common.errors import ApiError, UTF8JSONResponse, install_error_handlers
from sdyt_common.logging_setup import setup_logging
from sdyt_common.messaging import publish
from sdyt_common.security import Principal, require_role

from . import config
from .db import SessionLocal, database, get_db
from .models import Event
from .saga import start_consumer
from .schemas import EventCreate, EventPage, EventStatus, EventV1, EventV2

setup_logging(config.SERVICE_NAME)
log = logging.getLogger("event")


def seed_demo_events() -> None:
    """İlk açılışta arayüz boş görünmesin diye örnek etkinlikler ekler."""
    with SessionLocal() as db:
        if db.scalar(select(func.count()).select_from(Event)) > 0:
            return
        now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        db.add_all([
            Event(title="Yapay Zekâ Söyleşisi", description="Üretken yapay zekâ ve yazılım mühendisliği.",
                  location="Konferans Salonu A", starts_at=now + timedelta(days=7), capacity=100, price=50),
            Event(title="Bahar Şenliği Konseri", description="Açık hava konseri.",
                  location="Stadyum", starts_at=now + timedelta(days=21), capacity=500, price=120),
            Event(title="Kariyer Atölyesi (son 2 yer)", description="Kontenjanın dolmasını denemek için küçük etkinlik.",
                  location="Derslik T3-306", starts_at=now + timedelta(days=3), capacity=2, price=0),
        ])
        db.commit()
        log.info("demo events seeded")


@asynccontextmanager
async def lifespan(_: FastAPI):
    database.wait()
    database.create_all()
    if config.SEED_DEMO_EVENTS:
        seed_demo_events()
    start_consumer()
    yield


app = FastAPI(title="Event Service", version="2.0.0", lifespan=lifespan,
              default_response_class=UTF8JSONResponse)
app.add_middleware(CorrelationIdMiddleware)
install_error_handlers(app)


def _get_or_404(db: Session, event_id: int, lock: bool = False) -> Event:
    event = db.get(Event, event_id, with_for_update=lock)
    if event is None:
        raise ApiError(404, "Etkinlik bulunamadı")
    return event


@app.get("/health", include_in_schema=False)
def health(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


# ---------- v1 ----------

@app.get("/api/v1/events", response_model=list[EventV1], tags=["events"], deprecated=True)
def list_events_v1(db: Session = Depends(get_db)):
    """v1: sayfalama yok, kontenjan bilgisi yok. Geriye dönük uyumluluk için tutulur."""
    return db.scalars(select(Event).order_by(Event.starts_at, Event.id)).all()


@app.post("/api/v1/events", status_code=201, response_model=EventV2, tags=["events"])
def create_event(body: EventCreate, response: Response,
                 _: Principal = Depends(require_role("ADMIN")), db: Session = Depends(get_db)):
    event = Event(**body.model_dump())
    db.add(event)
    db.commit()
    log.info("event created", extra={"fields": {"eventId": event.id}})
    response.headers["Location"] = f"/api/v1/events/{event.id}"
    return event


@app.get("/api/v1/events/{event_id}", response_model=EventV2, tags=["events"])
def get_event(event_id: int, db: Session = Depends(get_db)):
    return _get_or_404(db, event_id)


@app.put("/api/v1/events/{event_id}", response_model=EventV2, tags=["events"])
def update_event(event_id: int, body: EventCreate,
                 _: Principal = Depends(require_role("ADMIN")), db: Session = Depends(get_db)):
    event = _get_or_404(db, event_id, lock=True)
    if event.status != "ACTIVE":
        raise ApiError(409, "Yalnızca ACTIVE etkinlik güncellenebilir", code="event-not-active")
    if body.capacity < event.reserved_seats:
        raise ApiError(409, f"Kapasite, ayrılmış koltuk sayısının ({event.reserved_seats}) altına düşürülemez",
                       code="capacity-below-reserved")
    for field, value in body.model_dump().items():
        setattr(event, field, value)
    db.commit()
    log.info("event updated", extra={"fields": {"eventId": event.id}})
    return event


@app.post("/api/v1/events/{event_id}/cancel", response_model=EventV2, tags=["events"])
def cancel_event(event_id: int, _: Principal = Depends(require_role("ADMIN")),
                 db: Session = Depends(get_db)):
    event = _get_or_404(db, event_id, lock=True)
    if event.status != "ACTIVE":
        raise ApiError(409, "Etkinlik zaten ACTIVE değil", code="event-not-active")
    event.status = "CANCELLED"
    db.commit()
    log.info("event cancelled", extra={"fields": {"eventId": event.id}})
    # Ticket servisi bu olayı dinler ve onaylı biletleri iade sürecine alır.
    publish("event.cancelled", {"eventId": event.id})
    return event


# ---------- v2 ----------

@app.get("/api/v2/events", response_model=EventPage, tags=["events"])
def list_events_v2(page: int = Query(1, ge=1), size: int = Query(10, ge=1, le=100),
                   status: EventStatus | None = None, db: Session = Depends(get_db)):
    """v2: sayfalama, durum filtresi ve kalan kontenjan."""
    query = select(Event)
    count = select(func.count()).select_from(Event)
    if status is not None:
        query = query.where(Event.status == status)
        count = count.where(Event.status == status)
    total = db.scalar(count)
    items = db.scalars(
        query.order_by(Event.starts_at, Event.id).offset((page - 1) * size).limit(size)
    ).all()
    return EventPage(items=items, page=page, size=size, total_items=total,
                     total_pages=math.ceil(total / size))

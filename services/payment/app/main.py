import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Query
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from sdyt_common.correlation import CorrelationIdMiddleware
from sdyt_common.errors import ApiError, UTF8JSONResponse, install_error_handlers
from sdyt_common.logging_setup import setup_logging
from sdyt_common.security import Principal, require_role

from . import config
from .db import SessionLocal, database, get_db
from .models import Payment
from .saga import get_settings, start_consumer
from .schemas import PaymentOut, PaymentSettings, PaymentStatus

setup_logging(config.SERVICE_NAME)
log = logging.getLogger("payment")


@asynccontextmanager
async def lifespan(_: FastAPI):
    database.wait()
    database.create_all()
    with SessionLocal() as db:
        get_settings(db)
    start_consumer()
    yield


app = FastAPI(title="Payment Service", version="1.0.0", lifespan=lifespan,
              default_response_class=UTF8JSONResponse)
app.add_middleware(CorrelationIdMiddleware)
install_error_handlers(app)

admin_only = require_role("ADMIN")


@app.get("/health", include_in_schema=False)
def health(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.get("/api/v1/payments", response_model=list[PaymentOut], tags=["payments"])
def list_payments(status: PaymentStatus | None = None,
                  ticket_id: int | None = Query(None, alias="ticketId"),
                  _: Principal = Depends(admin_only), db: Session = Depends(get_db)):
    query = select(Payment)
    if status is not None:
        query = query.where(Payment.status == status)
    if ticket_id is not None:
        query = query.where(Payment.ticket_id == ticket_id)
    return db.scalars(query.order_by(Payment.id.desc())).all()


@app.get("/api/v1/payments/{payment_id}", response_model=PaymentOut, tags=["payments"])
def get_payment(payment_id: int, _: Principal = Depends(admin_only), db: Session = Depends(get_db)):
    payment = db.get(Payment, payment_id)
    if payment is None:
        raise ApiError(404, "Ödeme bulunamadı")
    return payment


@app.get("/api/v1/payment-settings", response_model=PaymentSettings, tags=["settings"])
def read_settings(_: Principal = Depends(admin_only), db: Session = Depends(get_db)):
    return get_settings(db)


@app.put("/api/v1/payment-settings", response_model=PaymentSettings, tags=["settings"])
def update_settings(body: PaymentSettings, _: Principal = Depends(admin_only),
                    db: Session = Depends(get_db)):
    settings = get_settings(db)
    settings.force_failure = body.force_failure
    settings.processing_delay_ms = body.processing_delay_ms
    db.commit()
    log.info("payment settings updated", extra={"fields": {
        "forceFailure": settings.force_failure, "processingDelayMs": settings.processing_delay_ms}})
    return settings

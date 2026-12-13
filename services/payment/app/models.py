from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Bilet başına tek ödeme: aynı komut tekrar gelirse ikinci kez tahsilat yapılmaz.
    ticket_id: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    currency: Mapped[str] = mapped_column(String(3), default="TRY")
    status: Mapped[str] = mapped_column(String(20))  # SUCCEEDED | FAILED | REFUNDED
    card_last4: Mapped[str] = mapped_column(String(4), default="")
    failure_reason: Mapped[str | None] = mapped_column(String(50), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Settings(Base):
    """Tek satırlık simülasyon ayarı (id=1)."""

    __tablename__ = "settings"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    force_failure: Mapped[bool] = mapped_column(Boolean, default=False)
    processing_delay_ms: Mapped[int] = mapped_column(Integer, default=1500)

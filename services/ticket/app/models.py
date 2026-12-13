from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Ticket(Base):
    __tablename__ = "tickets"
    __table_args__ = (UniqueConstraint("user_id", "idempotency_key", name="uq_ticket_idempotency"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    user_email: Mapped[str] = mapped_column(String(254), default="")
    event_id: Mapped[int] = mapped_column(Integer, index=True)
    # PENDING | SEAT_RESERVED | CONFIRMED | CANCELLED | USED | REFUNDED
    status: Mapped[str] = mapped_column(String(20), default="PENDING", index=True)
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    failure_reason: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # Tam kart numarası saklanmaz; yalnızca son 4 hane tutulur.
    card_last4: Mapped[str] = mapped_column(String(4), default="")
    idempotency_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # İptal/iade saga'sı sürerken true olur; bilet REFUNDED olana kadar CONFIRMED kalır.
    refund_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    history: Mapped[list["TicketHistory"]] = relationship(
        back_populates="ticket", order_by="TicketHistory.id", lazy="selectin",
        cascade="all, delete-orphan")


class TicketHistory(Base):
    """Bilet durum geçmişi: arayüz saga'nın hangi adımda olduğunu buradan gösterir."""

    __tablename__ = "ticket_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"), index=True)
    status: Mapped[str] = mapped_column(String(20))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    reason: Mapped[str | None] = mapped_column(String(200), nullable=True)

    ticket: Mapped[Ticket] = relationship(back_populates="history")

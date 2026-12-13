from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import DateTime, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Event(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    location: Mapped[str] = mapped_column(String(200))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    capacity: Mapped[int] = mapped_column(Integer)
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE")
    # Kontenjanın tek sahibi Event servisidir; yalnızca saga komutlarıyla değişir.
    reserved_seats: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    @property
    def remaining_capacity(self) -> int:
        return max(self.capacity - self.reserved_seats, 0)


class Reservation(Base):
    """Bilet başına tek kayıt: aynı komut iki kez gelse de kontenjan bir kez düşer/artar."""

    __tablename__ = "reservations"

    ticket_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    event_id: Mapped[int] = mapped_column(Integer, index=True)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE")  # ACTIVE | RELEASED
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

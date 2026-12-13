"""ticket.yaml'daki şemaların karşılığı. JSON alanları camelCase."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

TicketStatus = Literal["PENDING", "SEAT_RESERVED", "CONFIRMED", "CANCELLED", "USED", "REFUNDED"]


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


class SimulatedCard(CamelModel):
    number: str = Field(pattern=r"^[0-9]{16}$")
    holder: str = Field(min_length=2, max_length=100)


class PurchaseRequest(CamelModel):
    event_id: int = Field(ge=1)
    card: SimulatedCard


class StatusChange(CamelModel):
    status: TicketStatus
    at: datetime
    reason: str | None = None


class TicketOut(CamelModel):
    id: int
    user_id: int
    event_id: int
    status: TicketStatus
    price: float
    failure_reason: str | None = None
    history: list[StatusChange] = []
    created_at: datetime
    updated_at: datetime

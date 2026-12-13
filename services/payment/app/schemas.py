"""payment.yaml'daki şemaların karşılığı. JSON alanları camelCase."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

PaymentStatus = Literal["SUCCEEDED", "FAILED", "REFUNDED"]


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


class PaymentOut(CamelModel):
    id: int
    ticket_id: int
    user_id: int
    amount: float
    currency: str
    status: PaymentStatus
    card_last4: str = ""
    failure_reason: str | None = None
    created_at: datetime


class PaymentSettings(CamelModel):
    force_failure: bool
    processing_delay_ms: int = Field(default=1500, ge=0, le=10000)

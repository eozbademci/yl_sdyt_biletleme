"""event.yaml'daki şemaların karşılığı. JSON alanları camelCase."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

EventStatus = Literal["ACTIVE", "CANCELLED", "COMPLETED"]


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


class EventCreate(CamelModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=5000)
    location: str = Field(min_length=1, max_length=200)
    starts_at: datetime
    capacity: int = Field(ge=1, le=100000)
    price: float = Field(ge=0, le=1000000)


class EventV1(CamelModel):
    id: int
    title: str
    location: str
    starts_at: datetime
    capacity: int
    price: float


class EventV2(EventV1):
    description: str = ""
    status: EventStatus
    reserved_seats: int
    remaining_capacity: int


class EventPage(CamelModel):
    items: list[EventV2]
    page: int
    size: int
    total_items: int
    total_pages: int

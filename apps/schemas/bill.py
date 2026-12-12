from datetime import datetime
from pydantic import BaseModel, ConfigDict

from apps.schemas.ticket import TicketResponse
from apps.core.zones import Zone
from apps.core.tariffs import currency


class BillResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    tickets: list[TicketResponse]
    total: int
    currency: str = currency


class ClosedTicketResponse(TicketResponse):
    """A ticket as stored in a closed bill. Bills closed before tickets had
    zones (PR #21) keep them as they were: zones is None means unknown, not
    empty. A closed bill is a record, so it is not rewritten."""

    zones: list[Zone] | None = None  # type: ignore[assignment]


class ClosedBillResponse(BillResponse):
    tickets: list[ClosedTicketResponse]  # type: ignore[assignment]
    id: int
    year: int
    month: int
    closed_at: datetime
    paid_at: datetime | None


class PaymentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    url: str

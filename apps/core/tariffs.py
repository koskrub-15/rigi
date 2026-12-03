from datetime import timedelta
from apps.core.enums import TicketType

from collections import namedtuple

DayTicketPrices = namedtuple(
    "DayTicketPrices", ["one_zone", "extra_zone_fee", "all_zones"]
)

MAX_TRIP_DURATION = timedelta(hours=3)

tariffs: dict[TicketType, int] = {
    TicketType.SINGLE_TICKET: 3,  # price for one zone trip, for more zones, price is gradually increased
    TicketType.WEEKLY_TICKET: 25,
}

# tickets priced by the set of zones they cover
zone_tariffs: dict[TicketType, DayTicketPrices] = {
    TicketType.DAY_TICKET: DayTicketPrices(8, 4, 20),
}


def get_day_ticket_price(zones: int) -> int:
    day_ticket = zone_tariffs[TicketType.DAY_TICKET]
    return min(
        day_ticket.one_zone + day_ticket.extra_zone_fee * (zones - 1),
        day_ticket.all_zones,
    )


currency = "eur"

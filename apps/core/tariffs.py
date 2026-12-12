from datetime import timedelta
from apps.core.enums import TicketType

from collections import namedtuple

TicketPricesType = namedtuple(
    "TicketPricesType", ["one_zone", "extra_zone_fee", "all_zones"]
)

MAX_TRIP_DURATION = timedelta(hours=3)

tariffs: dict[TicketType, int] = {
    TicketType.SINGLE_TICKET: 3,  # price for one zone trip, for more zones, price is gradually increased
}

# tickets priced by the set of zones they cover
zone_tariffs: dict[TicketType, TicketPricesType] = {
    TicketType.DAY_TICKET: TicketPricesType(8, 4, 20),
    TicketType.WEEKLY_TICKET: TicketPricesType(25, 12, 60),
    TicketType.MONTHLY_TICKET: TicketPricesType(80, 40, 200),
}


def get_ticket_price(type: TicketType, zones: int) -> int:
    ticket_tariff = zone_tariffs[type]
    return min(
        ticket_tariff.one_zone + ticket_tariff.extra_zone_fee * (zones - 1),
        ticket_tariff.all_zones,
    )


currency = "eur"

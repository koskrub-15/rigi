from apps.core.tariffs import get_ticket_price, tariffs
from apps.core.enums import TicketType
from apps.core.zones import ZONES_GRAPH
from apps.schemas.ticket import TicketResponse
from apps.schemas.trip import TripResponse
from datetime import date, datetime, time, timedelta
from collections import defaultdict
from itertools import combinations


def optimizer(trips: list[TripResponse]) -> list[TicketResponse]:
    """Return the cheapest set of tickets covering the trips, sorted by valid_from.

    Walks the table from fill_table backwards: start at i = len(days), read
    choice[i] = (type, k, zones), buy that ticket and jump to i = k, until i == 0.

    A day or weekly ticket is one ticket that starts at midnight of days[k]:
    for a weekly ticket that is the first day it covers. Every trip of
    days[i - 1] whose path leaves the ticket's zones gets a single, priced by
    its zones. A "single" choice carries no zones, so all its trips get one.

    O(n log n) in trips: grouping trips by day is linear, the final sort is not.
    """
    list_of_tickets = []
    table = fill_table(trips=trips)
    i = len(table[0])

    trips_by_day: defaultdict[date, list[TripResponse]] = defaultdict(list)

    for trip in trips:
        trips_by_day[trip.start.date()].append(trip)

    while i > 0:
        type, where_to_past, combination = table[2][i]
        valid = (
            datetime.combine(table[0][where_to_past], time.min)
            if type in (TicketType.DAY_TICKET, TicketType.WEEKLY_TICKET)
            else None
        )
        if valid:
            price = (
                get_ticket_price(TicketType.DAY_TICKET, len(combination))
                if type == TicketType.DAY_TICKET
                else tariffs[type]
            )
            list_of_tickets.append(
                TicketResponse(
                    type=type,
                    valid_from=valid,
                    price=price,
                    zones=sorted(combination),
                )
            )
        day = table[0][i - 1]
        for trip in trips_by_day[day]:
            if not set(trip.path) <= combination:
                list_of_tickets.append(
                    TicketResponse(
                        type=TicketType.SINGLE_TICKET,
                        valid_from=trip.start,
                        price=get_price_of_single_ticket(trip=trip),
                        zones=trip.path,
                    )
                )

        i = where_to_past
    list_of_tickets.sort(key=get_valid_from)
    return list_of_tickets


def min_cost(trips: list[TripResponse]) -> int:
    table = fill_table(trips=trips)
    return table[1][len(table[0])]


def fill_table(
    trips: list[TripResponse],
) -> tuple[list[date], dict[int, int], dict[int, tuple[TicketType, int, frozenset]]]:
    """Dynamic programming over travel days; returns (days, best, choice).

    days      -- sorted travel dates without repeats; days[i - 1] is "day i".
    best[i]   -- cheapest cost of covering days 1..i; best[0] = 0.
    choice[i] -- (ticket type, k, zones): the last ticket covers days k+1..i,
                 the rest costs best[k]. Single and day tickets give k = i - 1;
                 a weekly ticket gives k = j, the number of days before its
                 7-day window. zones is the set the ticket covers: empty for
                 singles, the cheapest set for a day ticket, all for a weekly.

    A day ticket's cost includes the singles for trips its zones miss, so on
    a day it is the cheapest of 63 non-empty zone sets.

    On equal cost the later candidate wins, as it overwrites the same buffer key:
    weekly beats day, day beats single.

    j only grows: days increase, so the window edge increases too, and a day
    that fell out of one window stays out of every later one. It stops at i - 1
    at the latest, since days[i - 1] is always inside its own window. So j moves
    at most len(days) times in total. Each day also tries 63 zone sets against
    its trips, so the table is filled in O(63 * n).
    """
    buffer: dict[int, tuple[TicketType, int, frozenset]] = {}
    best: dict[int, int] = {}
    choice: dict[int, tuple[TicketType, int, frozenset]] = {}
    best[0] = 0
    dates_of_trips = sorted([el.start.date() for el in trips])
    # Keep only unique dates while preserving order
    days = list(dict.fromkeys(dates_of_trips))

    singles_prices: defaultdict[date, int] = defaultdict(int)
    all_combinations = generate_all_zone_combinations(TicketType.DAY_TICKET)

    trips_by_day: defaultdict[date, list[TripResponse]] = defaultdict(list)

    for trip in trips:
        day = trip.start.date()
        singles_prices[day] += get_price_of_single_ticket(trip=trip)
        trips_by_day[day].append(trip)

    j = 0
    for i in range(1, len(days) + 1):
        buffer[singles_prices[days[i - 1]] + best[i - 1]] = (
            TicketType.SINGLE_TICKET,
            i - 1,
            frozenset(),
        )
        min_price, min_combination = get_best_combination_with_day_ticket(
            all_combinations=all_combinations,
            trips=trips_by_day[days[i - 1]],
        )
        buffer[min_price + best[i - 1]] = (
            TicketType.DAY_TICKET,
            i - 1,
            min_combination,
        )
        edge = days[i - 1] - timedelta(days=6)
        while days[j] < edge:
            j += 1

        buffer[tariffs[TicketType.WEEKLY_TICKET] + best[j]] = (
            TicketType.WEEKLY_TICKET,
            j,
            frozenset(ZONES_GRAPH.keys()),
        )
        best[i] = min(buffer.keys())
        choice[i] = buffer[best[i]]
        buffer.clear()
    return (days, best, choice)


def get_price_of_single_ticket(trip: TripResponse) -> int:
    return tariffs[TicketType.SINGLE_TICKET] * trip.zones


def get_best_combination_with_day_ticket(
    trips: list[TripResponse], all_combinations: dict[frozenset, int]
) -> tuple[int, frozenset]:
    """Return (cost, zones) of the cheapest day ticket for one day's trips.

    cost is the ticket's price plus a single for every trip whose path is not
    inside zones: a trip is covered only by a ticket holding its whole path.
    """
    sum_prices: dict[frozenset, int] = {}
    for combination, price in all_combinations.items():
        sum_prices[combination] = price
        for trip in trips:
            if not set(trip.path) <= combination:
                sum_prices[combination] += get_price_of_single_ticket(trip=trip)
    min_key, min_value = min(sum_prices.items(), key=lambda item: item[1])
    return (min_value, min_key)


def get_best_combination_with_day_ticket_helper(
    trips: list[TripResponse],
    covered: frozenset,
    all_combinations: dict[frozenset, int],
) -> tuple[int, frozenset | None]:
    trips = [trip for trip in trips if not set(trip.path) <= covered]
    if len(trips) == 0:
        return (0, None)
    else:
        singles_prices = sum([get_price_of_single_ticket(trip=trip) for trip in trips])
        day_ticket_price, day_ticket_combination = get_best_combination_with_day_ticket(
            all_combinations=all_combinations, trips=trips
        )
        if day_ticket_price < singles_prices:
            return (day_ticket_price, day_ticket_combination)
        else:
            return (singles_prices, None)


def generate_all_zone_combinations(type: TicketType) -> dict[frozenset, int]:
    """Map every non-empty set of zones to its price for the selected ticket type."""
    all_tickets: dict[frozenset, int] = {}
    for r in range(1, len(ZONES_GRAPH) + 1):
        for subset in combinations(ZONES_GRAPH, r):
            all_tickets[frozenset(subset)] = get_ticket_price(type, len(subset))
    return all_tickets


def get_valid_from(ticket: TicketResponse) -> datetime:
    return ticket.valid_from


def total_price(tickets: list[TicketResponse]) -> int:
    return sum(ticket.price for ticket in tickets)

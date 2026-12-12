from apps.core.tariffs import get_ticket_price, tariffs
from apps.core.enums import TicketType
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

    A monthly ticket, if one pays off, is chosen first by
    get_best_combination_with_monthly_ticket; the table walked is then the one
    for the trips outside its zones, and the monthly starts on the 1st.

    O(n log n) in trips: grouping trips by day is linear, the final sort is not.
    """
    list_of_tickets = []

    _, monthly_zones, outside_trips, table = get_best_combination_with_monthly_ticket(
        trips=trips
    )
    i = len(table[0])

    trips_by_day: defaultdict[date, list[TripResponse]] = defaultdict(list)
    outside_zones: set[str] = set()

    for trip in outside_trips:
        trips_by_day[trip.start.date()].append(trip)
        outside_zones.update(trip.path)

    # the same zone sets fill_table saw for these trips, so ties resolve the same
    day_all_combinations = generate_all_zone_combinations(
        TicketType.DAY_TICKET, zones=outside_zones
    )

    if monthly_zones:
        list_of_tickets.append(
            TicketResponse(
                type=TicketType.MONTHLY_TICKET,
                valid_from=datetime.combine(trips[0].start.date(), time.min).replace(
                    day=1
                ),
                price=get_ticket_price(TicketType.MONTHLY_TICKET, len(monthly_zones)),
                zones=sorted(monthly_zones),
            )
        )
    while i > 0:
        type, where_to_past, combination = table[2][i]
        if type in (TicketType.DAY_TICKET, TicketType.WEEKLY_TICKET):
            list_of_tickets.append(
                TicketResponse(
                    type=type,
                    valid_from=datetime.combine(table[0][where_to_past], time.min),
                    price=get_ticket_price(type, len(combination)),
                    zones=sorted(combination),
                )
            )

        # days this choice pays for: the whole window for a weekly, else one day
        span = (
            table[0][where_to_past:i]
            if type == TicketType.WEEKLY_TICKET
            else [table[0][i - 1]]
        )
        for day in span:
            day_combination = None
            if type == TicketType.WEEKLY_TICKET:
                price, day_combination = get_best_combination_with_day_ticket_helper(
                    trips=trips_by_day[day],
                    covered=combination,
                    all_combinations=day_all_combinations,
                )
                if day_combination is not None:
                    list_of_tickets.append(
                        TicketResponse(
                            type=TicketType.DAY_TICKET,
                            valid_from=datetime.combine(day, time.min),
                            price=get_ticket_price(
                                TicketType.DAY_TICKET, len(day_combination)
                            ),
                            zones=sorted(day_combination),
                        )
                    )
            for trip in trips_by_day[day]:
                # a trip needs its whole path inside ONE ticket: W or S, not W | S
                trip_path = set(trip.path)
                if trip_path <= combination:
                    continue
                if day_combination is not None and trip_path <= day_combination:
                    continue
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
    return get_best_combination_with_monthly_ticket(trips=trips)[0]


Table = tuple[list[date], dict[int, int], dict[int, tuple[TicketType, int, frozenset]]]


def get_best_combination_with_monthly_ticket(
    trips: list[TripResponse],
) -> tuple[int, frozenset, list[TripResponse], Table]:
    """Return (cost, zones, outside trips, table) of the cheapest month.

    A monthly ticket on zones M covers every trip whose path lies inside M for
    the whole month, so the rest is the ordinary problem on the trips left:
    cost = price(M) + best of fill_table(outside trips). zones is empty when no
    monthly ticket is bought; that option comes first, so on equal cost the
    month goes without one. Trips are those of one calendar month.

    Runs fill_table once per non-empty set of the zones in the trips, plus once
    without a monthly ticket: 2^k runs for k zones.
    """
    zones: set[str] = set()
    for trip in trips:
        zones.update(trip.path)

    without_monthly = fill_table(trips=trips)
    candidates: list[tuple[int, frozenset, list[TripResponse], Table]] = [
        (
            without_monthly[1][len(without_monthly[0])],
            frozenset(),
            trips,
            without_monthly,
        )
    ]
    for combination, price in generate_all_zone_combinations(
        TicketType.MONTHLY_TICKET, zones=zones
    ).items():
        # a list, not filter(): fill_table walks the trips more than once
        outside_trips = [trip for trip in trips if not set(trip.path) <= combination]
        table = fill_table(trips=outside_trips)
        candidates.append(
            (table[1][len(table[0])] + price, combination, outside_trips, table)
        )

    return min(candidates, key=lambda item: item[0])


def fill_table(
    trips: list[TripResponse],
) -> tuple[list[date], dict[int, int], dict[int, tuple[TicketType, int, frozenset]]]:
    """Dynamic programming over travel days; returns (days, best, choice).

    days      -- sorted travel dates without repeats; days[i - 1] is "day i".
    best[i]   -- cheapest cost of covering days 1..i; best[0] = 0.
    choice[i] -- (ticket type, k, zones): the last ticket pays for days k+1..i,
                 the rest costs best[k]. Single and day tickets give k = i - 1;
                 a weekly ticket gives any k = m with j <= m < i, where j is
                 the number of days before the 7-day window of day i. zones is
                 the set the ticket covers: empty for singles, the cheapest set
                 for a day or weekly ticket.

    A day ticket's cost includes the singles for trips its zones miss, so on
    a day it is the cheapest of the non-empty sets of the zones
    in the trips (63 at most). A weekly's cost adds,
    for every day it pays for, the singles or day ticket the trips outside its
    zones need.

    Every day is paid by exactly one choice, but two weeklies may overlap in
    time: a weekly {C, E} for Monday and a weekly {B..F} from Tuesday can be
    cheaper than one weekly for both. So a weekly need not take its whole
    window, and every start m from j to i - 1 is tried.

    On equal cost the later candidate wins, as it overwrites the same buffer key:
    weekly beats day, day beats single.

    j only grows: days increase, so the window edge increases too, and a day
    that fell out of one window stays out of every later one. It stops at i - 1
    at the latest, since days[i - 1] is always inside its own window. Up to 7
    starts per day, each trying 63 weekly sets over up to 7 days: O(63 * 49 * n),
    with day costs memoized by the trips a weekly set leaves out.
    """
    buffer: dict[int, tuple[TicketType, int, frozenset]] = {}
    best: dict[int, int] = {}
    choice: dict[int, tuple[TicketType, int, frozenset]] = {}
    best[0] = 0
    dates_of_trips = sorted([el.start.date() for el in trips])
    # Keep only unique dates while preserving order
    days = list(dict.fromkeys(dates_of_trips))

    singles_prices: defaultdict[date, int] = defaultdict(int)
    day_costs: dict[tuple[date, tuple[int, ...]], int] = {}

    trips_by_day: defaultdict[date, list[TripResponse]] = defaultdict(list)

    all_used_zones: set[str] = set()

    for trip in trips:
        day = trip.start.date()
        singles_prices[day] += get_price_of_single_ticket(trip=trip)
        trips_by_day[day].append(trip)
        all_used_zones.update(trip.path)

    j = 0

    day_all_combinations = generate_all_zone_combinations(
        TicketType.DAY_TICKET, zones=all_used_zones
    )
    weekly_all_combinations = generate_all_zone_combinations(
        TicketType.WEEKLY_TICKET, zones=all_used_zones
    )

    for i in range(1, len(days) + 1):
        buffer[singles_prices[days[i - 1]] + best[i - 1]] = (
            TicketType.SINGLE_TICKET,
            i - 1,
            frozenset(),
        )
        min_price, min_combination = get_best_combination_with_day_ticket(
            all_combinations=day_all_combinations,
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

        # a weekly starting on days[m] pays for days m..i-1; any m from j on:
        # shorter windows matter once weeklies differ by zones, see docstring.
        # m goes down so that on equal cost the longest window, written last, wins
        for m in range(i - 1, j - 1, -1):
            window = {day: trips_by_day[day] for day in days[m:i]}
            min_price, min_combination = get_best_combination_with_weekly_ticket(
                trips=window,
                all_combinations=weekly_all_combinations,
                day_all_combinations=day_all_combinations,
                day_costs=day_costs,
            )
            buffer[min_price + best[m]] = (
                TicketType.WEEKLY_TICKET,
                m,
                min_combination,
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


def get_best_combination_with_weekly_ticket(
    trips: dict[date, list[TripResponse]],
    all_combinations: dict[frozenset, int],
    day_all_combinations: dict[frozenset, int],
    day_costs: dict[tuple[date, tuple[int, ...]], int] | None = None,
) -> tuple[int, frozenset]:
    """Return (cost, zones) of the cheapest weekly ticket for one week's trips.

    day_costs memoizes the cost of a day by the trips the weekly set leaves
    uncovered: a day lies in up to seven windows, and of the 63 sets most
    leave the same trips out, so the 63-set day search runs a few times per
    day instead of 63 * 7.
    """
    if day_costs is None:
        day_costs = {}
    sum_prices: dict[frozenset, int] = {}
    for combination, price in all_combinations.items():
        sum_prices[combination] = price
        day_tickets_price = 0
        for day, trips_on_day in trips.items():
            uncovered = tuple(
                index
                for index, trip in enumerate(trips_on_day)
                if not set(trip.path) <= combination
            )
            key = (day, uncovered)
            if key not in day_costs:
                day_costs[key] = get_best_combination_with_day_ticket_helper(
                    trips=trips_on_day,
                    covered=combination,
                    all_combinations=day_all_combinations,
                )[0]
            day_tickets_price += day_costs[key]
        sum_prices[combination] += day_tickets_price

    min_key, min_value = min(sum_prices.items(), key=lambda item: item[1])
    return (min_value, min_key)


def generate_all_zone_combinations(
    type: TicketType, zones: set[str]
) -> dict[frozenset, int]:
    """Map every non-empty set of the given zones to its price for the ticket type.

    Zones are sorted first: a set of strings iterates in a different order on
    every run, and on equal price min() keeps the first set it meets.
    """
    all_tickets: dict[frozenset, int] = {}
    for r in range(1, len(zones) + 1):
        for subset in combinations(sorted(zones), r):
            all_tickets[frozenset(subset)] = get_ticket_price(type, len(subset))
    return all_tickets


def get_valid_from(ticket: TicketResponse) -> datetime:
    return ticket.valid_from


def total_price(tickets: list[TicketResponse]) -> int:
    return sum(ticket.price for ticket in tickets)

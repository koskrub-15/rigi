import calendar
import random
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from functools import cache
from itertools import combinations

from apps.core.enums import TicketType
from apps.core.tariffs import TicketPricesType, tariffs, zone_tariffs
from apps.core.zones import ZONES_GRAPH
from apps.schemas.ticket import TicketResponse
from apps.schemas.trip import TripResponse
from apps.services.optimizer import (
    fill_table,
    generate_all_zone_combinations,
    get_best_combination_with_day_ticket_helper,
    get_best_combination_with_weekly_ticket,
    min_cost,
    optimizer,
    total_price,
)
from apps.services.trips import bfs_zones


def trip(day: int, hh: int, zones: int = 1) -> TripResponse:
    # the optimizer ignores from/to, it only looks at zones
    path = ["A", "B", "D", "F"][:zones]
    return TripResponse(
        start=datetime(2026, 10, day, hh, 0),
        end=datetime(2026, 10, day, hh, 30),
        from_zone="A",
        to_zone=path[-1],
        zones=zones,
        path=path,
    )


def weekly_example_trips() -> dict[date, list[TripResponse]]:
    trips = [trip(day, hour) for day in range(1, 6) for hour in (8, 12)]
    trips.append(
        TripResponse(
            start=datetime(2026, 10, 6, 8),
            end=datetime(2026, 10, 6, 8, 30),
            from_zone="E",
            to_zone="F",
            zones=2,
            path=["E", "F"],
        )
    )
    trips_by_day: defaultdict[date, list[TripResponse]] = defaultdict(list)
    for one_trip in trips:
        trips_by_day[one_trip.start.date()].append(one_trip)
    return dict(trips_by_day)


def test_one_single_ticket_per_trip():
    trips = [trip(13, 8), trip(14, 8), trip(15, 18)]

    tickets = optimizer(trips)

    assert len(tickets) == 3
    assert all(t.type == TicketType.SINGLE_TICKET for t in tickets)
    assert [t.valid_from for t in tickets] == [t.start for t in trips]
    assert sum(t.price for t in tickets) == 9


def test_single_ticket_price_is_per_zone():
    tickets = optimizer([trip(13, 8, zones=2)])

    assert [(t.type, t.price) for t in tickets] == [(TicketType.SINGLE_TICKET, 6)]


def test_day_ticket_keeps_single_for_uncovered_trip():
    trips = [
        trip(13, 8),
        trip(13, 12),
        trip(13, 16),
        TripResponse(
            start=datetime(2026, 10, 13, 18),
            end=datetime(2026, 10, 13, 18, 30),
            from_zone="E",
            to_zone="F",
            zones=2,
            path=["E", "F"],
        ),
    ]

    tickets = optimizer(trips)

    assert min_cost(trips) == 14
    assert sum(ticket.price for ticket in tickets) == 14
    assert [(ticket.type, ticket.price, ticket.zones) for ticket in tickets] == [
        (TicketType.DAY_TICKET, 8, ["A"]),
        (TicketType.SINGLE_TICKET, 6, ["E", "F"]),
    ]


def test_day_ticket_helper_returns_zero_when_no_trips_remain():
    assert get_best_combination_with_day_ticket_helper(
        [],
        frozenset(),
        generate_all_zone_combinations(TicketType.DAY_TICKET, zones=set(ZONES_GRAPH)),
    ) == (0, None)


def test_day_ticket_helper_returns_zero_when_weekly_zones_cover_the_day():
    assert get_best_combination_with_day_ticket_helper(
        [trip(13, 8)],
        frozenset({"A"}),
        generate_all_zone_combinations(TicketType.DAY_TICKET, zones=set(ZONES_GRAPH)),
    ) == (0, None)


def test_day_ticket_helper_uses_singles_when_they_are_cheaper():
    assert get_best_combination_with_day_ticket_helper(
        [trip(13, 8), trip(13, 12)],
        frozenset({"B"}),
        generate_all_zone_combinations(TicketType.DAY_TICKET, zones=set(ZONES_GRAPH)),
    ) == (6, None)


def test_day_ticket_helper_uses_singles_for_uncovered_ef_trip():
    ef_trip = TripResponse(
        start=datetime(2026, 10, 13, 8),
        end=datetime(2026, 10, 13, 8, 30),
        from_zone="E",
        to_zone="F",
        zones=2,
        path=["E", "F"],
    )

    assert get_best_combination_with_day_ticket_helper(
        [ef_trip],
        frozenset({"A"}),
        generate_all_zone_combinations(TicketType.DAY_TICKET, zones=set(ZONES_GRAPH)),
    ) == (6, None)


def test_day_ticket_helper_combines_trips_on_the_same_day():
    price, day_zones = get_best_combination_with_day_ticket_helper(
        [trip(13, 8), trip(13, 12), trip(13, 18)],
        frozenset(),
        generate_all_zone_combinations(TicketType.DAY_TICKET, zones=set(ZONES_GRAPH)),
    )

    assert price == 8
    assert day_zones == frozenset({"A"})


def test_weekly_ticket_helper_prices_zone_sets_for_briefing_example():
    trips_by_day = weekly_example_trips()
    weekly_prices = generate_all_zone_combinations(
        TicketType.WEEKLY_TICKET, zones=set(ZONES_GRAPH)
    )
    day_prices = generate_all_zone_combinations(
        TicketType.DAY_TICKET, zones=set(ZONES_GRAPH)
    )
    candidates = {
        frozenset({"A"}): 31,
        frozenset({"A", "E", "F"}): 49,
        frozenset({"B"}): 61,
    }

    for zones, expected_price in candidates.items():
        price, selected_zones = get_best_combination_with_weekly_ticket(
            trips=trips_by_day,
            all_combinations={zones: weekly_prices[zones]},
            day_all_combinations=day_prices,
        )

        assert (price, selected_zones) == (expected_price, zones)

    price, selected_zones = get_best_combination_with_weekly_ticket(
        trips=trips_by_day,
        all_combinations=weekly_prices,
        day_all_combinations=day_prices,
    )

    assert (price, selected_zones) == (31, frozenset({"A"}))


def test_weekly_ticket_uses_day_prices_for_trips_outside_weekly_zones():
    weekly_zones = frozenset({"B"})
    trips_by_day = {date(2026, 10, 13): [trip(13, 8), trip(13, 12), trip(13, 18)]}
    weekly_prices = generate_all_zone_combinations(
        TicketType.WEEKLY_TICKET, zones=set(ZONES_GRAPH)
    )
    day_prices = generate_all_zone_combinations(
        TicketType.DAY_TICKET, zones=set(ZONES_GRAPH)
    )

    price, selected_zones = get_best_combination_with_weekly_ticket(
        trips=trips_by_day,
        all_combinations={weekly_zones: weekly_prices[weekly_zones]},
        day_all_combinations=day_prices,
    )

    assert (price, selected_zones) == (25 + 8, weekly_zones)


def ef_trip(day: int, hh: int) -> TripResponse:
    return TripResponse(
        start=datetime(2026, 10, day, hh),
        end=datetime(2026, 10, day, hh, 30),
        from_zone="E",
        to_zone="F",
        zones=2,
        path=["E", "F"],
    )


def test_optimizer_buys_weekly_on_one_zone_and_single_outside_it():
    """Briefing example: 31 = weekly {A} 25 + single E -> F 6, not 49, not 36."""
    trips = [one for day_trips in weekly_example_trips().values() for one in day_trips]

    tickets = optimizer(trips)

    assert [(t.type, t.price, t.zones) for t in tickets] == [
        (TicketType.WEEKLY_TICKET, 25, ["A"]),
        (TicketType.SINGLE_TICKET, 6, ["E", "F"]),
    ]
    assert total_price(tickets) == min_cost(trips) == 31


def test_optimizer_buys_day_ticket_inside_weekly_window():
    """Day 6 has A and three E -> F: weekly {A} covers A, a day {E, F} (12)
    beats three singles (18), and the A trip gets no single."""
    trips = [trip(day, hour) for day in range(1, 7) for hour in (8, 12)]
    trips += [ef_trip(6, 14), ef_trip(6, 16), ef_trip(6, 18)]

    tickets = optimizer(trips)

    assert [(t.type, t.price, t.zones) for t in tickets] == [
        (TicketType.WEEKLY_TICKET, 25, ["A"]),
        (TicketType.DAY_TICKET, 12, ["E", "F"]),
    ]
    assert total_price(tickets) == min_cost(trips) == 37


def a_every_day_of_october() -> list[TripResponse]:
    return [trip(day, hour) for day in range(1, 32) for hour in (8, 17)]


def test_optimizer_buys_monthly_when_it_is_cheaper():
    """Two A trips every day: 4 weeklies + 3 days of singles = 118 > monthly 80."""
    trips = a_every_day_of_october()

    tickets = optimizer(trips)

    assert [(t.type, t.price, t.zones, t.valid_from) for t in tickets] == [
        (TicketType.MONTHLY_TICKET, 80, ["A"], datetime(2026, 10, 1))
    ]
    assert min_cost(trips) == 80


def test_optimizer_buys_single_outside_monthly_zones():
    trips = a_every_day_of_october() + [ef_trip(15, 12)]

    tickets = optimizer(trips)

    assert [(t.type, t.price, t.zones) for t in tickets] == [
        (TicketType.MONTHLY_TICKET, 80, ["A"]),
        (TicketType.SINGLE_TICKET, 6, ["E", "F"]),
    ]
    assert total_price(tickets) == min_cost(trips) == 86


def test_monthly_starts_on_the_first_even_without_trips_that_day():
    trips = [trip(day, hour) for day in range(10, 32) for hour in (8, 17)]

    tickets = optimizer(trips)

    assert tickets[0].type == TicketType.MONTHLY_TICKET
    assert tickets[0].valid_from == datetime(2026, 10, 1)


def test_monthly_is_not_bought_on_equal_cost(monkeypatch):
    monkeypatch.setitem(
        zone_tariffs, TicketType.MONTHLY_TICKET, TicketPricesType(118, 0, 118)
    )
    trips = a_every_day_of_october()

    tickets = optimizer(trips)

    assert TicketType.MONTHLY_TICKET not in {t.type for t in tickets}
    assert total_price(tickets) == min_cost(trips) == 118


def test_no_trips_no_tickets():
    assert optimizer([]) == []


def test_min_cost_weekly_ticket():
    trips = [trip(day, hour) for day in range(13, 17) for hour in (8, 12, 16, 20)]

    assert min_cost(trips) == 25


def test_min_cost_no_trips():
    assert min_cost([]) == 0


def test_min_cost_one_trip():
    assert min_cost([trip(13, 8)]) == 3


def test_min_cost_three_trips_in_one_day():
    trips = [trip(13, 8), trip(13, 12), trip(13, 18)]

    assert min_cost(trips) == 8


def test_min_cost_trips_seven_days_apart():
    trips = [trip(1, 8), trip(8, 8)]

    assert min_cost(trips) == 6


def test_min_cost_order_of_trips_does_not_matter():
    trips = [trip(1, 8), trip(1, 12), trip(2, 8), trip(5, 18), trip(9, 8)]

    assert min_cost(list(reversed(trips))) == min_cost(trips)


def test_min_cost_two_trips_with_same_start():
    """Regression: single prices were keyed by trip.start and overwrote each other."""
    assert min_cost([trip(13, 8), trip(13, 8)]) == 6


def test_min_cost_single_price_grows_with_zones():
    assert min_cost([trip(13, 8, zones=2)]) == 6


def test_min_cost_three_zones_uses_single_ticket():
    assert min_cost([trip(13, 8, zones=3)]) == 9


def test_min_cost_mixed_zones_in_one_day():
    # 3 + 3 = 6 < 8: singles, even with two trips
    assert min_cost([trip(13, 8), trip(13, 18)]) == 6
    # 3 + 6 = 9 < 12: singles are cheaper than a day ticket for two zones
    assert min_cost([trip(13, 8), trip(13, 18, zones=2)]) == 9


# --- which tickets exactly ---


def test_example_from_briefing():
    # day 1: three trips -> day ticket (8 < 9); days 10 and 11: one each -> singles
    trips = [trip(1, 8), trip(1, 12), trip(1, 18), trip(10, 8), trip(11, 8)]

    tickets = optimizer(trips)

    assert [t.type for t in tickets] == [
        TicketType.DAY_TICKET,
        TicketType.SINGLE_TICKET,
        TicketType.SINGLE_TICKET,
    ]
    assert tickets[0].valid_from == datetime(2026, 10, 1)  # midnight
    assert sum(t.price for t in tickets) == 14


def test_weekly_starts_at_first_day_of_window():
    trips = [trip(day, hour) for day in range(13, 17) for hour in (8, 12, 16, 20)]

    tickets = optimizer(trips)

    assert [t.type for t in tickets] == [TicketType.WEEKLY_TICKET]
    assert tickets[0].valid_from == datetime(2026, 10, 13)


def test_optimizer_uses_weekly_ticket_for_last_seven_days():
    trips = [
        trip(day, 8, zones) for day, zones in enumerate([1, 2, 2, 2, 2, 2, 2, 2], 1)
    ]

    tickets = optimizer(trips)

    assert [(t.type, t.valid_from) for t in tickets] == [
        (TicketType.SINGLE_TICKET, datetime(2026, 10, 1, 8)),
        (TicketType.WEEKLY_TICKET, datetime(2026, 10, 2)),
    ]


def test_optimizer_uses_weekly_ticket_for_first_seven_days():
    trips = [
        trip(day, 8, zones) for day, zones in enumerate([2, 2, 2, 2, 2, 2, 2, 1], 1)
    ]

    tickets = optimizer(trips)

    assert [(t.type, t.valid_from) for t in tickets] == [
        (TicketType.WEEKLY_TICKET, datetime(2026, 10, 1)),
        (TicketType.SINGLE_TICKET, datetime(2026, 10, 8, 8)),
    ]


def test_tickets_are_sorted_by_time():
    """Singles within one day are in order too: 8:00, then 12:00."""
    trips = [trip(1, 8), trip(1, 12), trip(9, 9)]

    tickets = optimizer(trips)

    assert [t.valid_from for t in tickets] == [
        datetime(2026, 10, 1, 8),
        datetime(2026, 10, 1, 12),
        datetime(2026, 10, 9, 9),
    ]


def test_tickets_are_sorted_even_if_trips_are_not():
    trips = [trip(9, 9), trip(1, 12), trip(1, 8)]

    tickets = optimizer(trips)

    assert [t.valid_from for t in tickets] == sorted(t.valid_from for t in tickets)


# --- properties on random inputs ---


def random_trip(rng: random.Random) -> TripResponse:
    """A trip between two random zones along the real BFS path, so paths of
    trips on one day can be disjoint ({A} and {E, F}), not only nested."""
    start = datetime(2026, 10, rng.randint(1, 21), rng.randint(6, 22))
    from_zone, to_zone = rng.choice(list(ZONES_GRAPH)), rng.choice(list(ZONES_GRAPH))
    path = bfs_zones(graph=ZONES_GRAPH, start_zone=from_zone, end_zone=to_zone)
    return TripResponse(
        start=start,
        end=start + timedelta(minutes=30),
        from_zone=from_zone,
        to_zone=to_zone,
        zones=len(path),
        path=path,
    )


def random_trips(rng: random.Random) -> list[TripResponse]:
    trips = [random_trip(rng) for _ in range(rng.randint(0, 12))]
    rng.shuffle(trips)
    return trips


def random_month_trips(rng: random.Random) -> list[TripResponse]:
    year = rng.randint(2020, 2035)
    month = rng.randint(1, 12)
    days_in_month = calendar.monthrange(year, month)[1]
    trips = []
    for _ in range(rng.randint(0, 100)):
        start = datetime(
            year,
            month,
            rng.randint(1, days_in_month),
            rng.randrange(24),
            rng.randrange(60),
        )
        zones = rng.randint(1, 4)
        path = ["A", "B", "D", "F"][:zones]
        trips.append(
            TripResponse(
                start=start,
                end=start + timedelta(minutes=30),
                from_zone="A",
                to_zone=path[-1],
                zones=zones,
                path=path,
            )
        )
    rng.shuffle(trips)
    return trips


def reference_fill_table(
    trips: list[TripResponse],
) -> tuple[list[date], dict[int, int], dict[int, tuple[TicketType, int]]]:
    buffer = {}
    best = {0: 0}
    choice = {}
    dates_of_trips = sorted([trip.start.date() for trip in trips])
    days = list(dict.fromkeys(dates_of_trips))
    singles_prices: defaultdict[date, int] = defaultdict(int)

    for trip in trips:
        singles_prices[trip.start.date()] += (
            tariffs[TicketType.SINGLE_TICKET] * trip.zones
        )

    for i in range(1, len(days) + 1):
        j = 0
        buffer[singles_prices[days[i - 1]] + best[i - 1]] = (
            TicketType.SINGLE_TICKET,
            i - 1,
        )
        buffer[zone_tariffs[TicketType.DAY_TICKET].all_zones + best[i - 1]] = (
            TicketType.DAY_TICKET,
            i - 1,
        )
        for day in days:
            if days[i - 1] - timedelta(days=6) > day:
                j += 1
        buffer[zone_tariffs[TicketType.WEEKLY_TICKET].all_zones + best[j]] = (
            TicketType.WEEKLY_TICKET,
            j,
        )
        best[i] = min(buffer.keys())
        choice[i] = buffer[best[i]]
        buffer.clear()
    return days, best, choice


def reference_optimizer(trips: list[TripResponse]) -> list[TicketResponse]:
    list_of_tickets = []
    table = reference_fill_table(trips)
    i = len(table[0])
    while i > 0:
        ticket_type, where_to_past = table[2][i]
        valid = (
            datetime.combine(table[0][where_to_past], time.min)
            if ticket_type in (TicketType.DAY_TICKET, TicketType.WEEKLY_TICKET)
            else None
        )
        if valid:
            price = (
                zone_tariffs[TicketType.DAY_TICKET].all_zones
                if ticket_type == TicketType.DAY_TICKET
                else zone_tariffs[ticket_type].all_zones
            )
            list_of_tickets.append(
                TicketResponse(
                    type=ticket_type,
                    valid_from=valid,
                    price=price,
                    zones=list(ZONES_GRAPH),
                )
            )
        else:
            for trip in trips:
                if trip.start.date() == table[0][i - 1]:
                    list_of_tickets.append(
                        TicketResponse(
                            type=TicketType.SINGLE_TICKET,
                            valid_from=trip.start,
                            price=tariffs[TicketType.SINGLE_TICKET] * trip.zones,
                            zones=trip.path,
                        )
                    )

        i = where_to_past

    list_of_tickets.sort(key=lambda ticket: ticket.valid_from)
    return list_of_tickets


def brute_force_cost(trips: list[TripResponse]) -> int:
    """Reference: no monthly ticket, or a monthly on any of the 63 zone sets
    (not only the zones in the trips) plus the search below for the trips
    outside it."""
    prices = zone_tariffs[TicketType.MONTHLY_TICKET]
    options = [brute_force_cost_without_monthly(trips)]
    for size in range(1, len(ZONES_GRAPH) + 1):
        for combination in combinations(ZONES_GRAPH, size):
            outside = [t for t in trips if not set(t.path) <= set(combination)]
            options.append(
                min(
                    prices.one_zone + prices.extra_zone_fee * (size - 1),
                    prices.all_zones,
                )
                + brute_force_cost_without_monthly(outside)
            )
    return min(options)


def brute_force_cost_without_monthly(trips: list[TripResponse]) -> int:
    """Reference: exhaustive search.

    The earliest unpaid day is paid on its own (singles or a day ticket on any
    zone set) or by a weekly ticket on any zone set that STARTS on that day and
    pays for any run of the following days within its 7 days: the rest may go
    to a later weekly that overlaps it in time. Every day a weekly pays for
    covers the trips the weekly misses, again by singles or a day ticket.
    """
    single = tariffs[TicketType.SINGLE_TICKET]
    trips_by_day: defaultdict[date, list[TripResponse]] = defaultdict(list)
    for t in trips:
        trips_by_day[t.start.date()].append(t)
    days = sorted(trips_by_day)

    zone_sets = [
        frozenset(combination)
        for size in range(1, len(ZONES_GRAPH) + 1)
        for combination in combinations(ZONES_GRAPH, size)
    ]

    def price(ticket_type: TicketType, zones: frozenset) -> int:
        prices = zone_tariffs[ticket_type]
        return min(
            prices.one_zone + prices.extra_zone_fee * (len(zones) - 1),
            prices.all_zones,
        )

    def singles(day_trips: list[TripResponse]) -> int:
        return sum(single * t.zones for t in day_trips)

    # memo by the trips left over, only to keep the search fast
    leftover_cost: dict[tuple[date, tuple[int, ...]], int] = {}

    def day_cost(day: date, weekly_zones: frozenset) -> int:
        day_trips = trips_by_day[day]
        left = tuple(
            index
            for index, t in enumerate(day_trips)
            if not set(t.path) <= weekly_zones
        )
        if (day, left) not in leftover_cost:
            rest = [day_trips[index] for index in left]
            leftover_cost[(day, left)] = min(
                [singles(rest)]
                + [
                    price(TicketType.DAY_TICKET, zones)
                    + singles([t for t in rest if not set(t.path) <= zones])
                    for zones in zone_sets
                ]
            )
        return leftover_cost[(day, left)]

    @cache
    def cost_from(k: int) -> int:
        if k == len(days):
            return 0
        day = days[k]
        options = [day_cost(day, frozenset()) + cost_from(k + 1)]
        after = k
        while after < len(days) and days[after] <= day + timedelta(days=6):
            after += 1
            paid = days[k:after]
            options += [
                price(TicketType.WEEKLY_TICKET, zones)
                + sum(day_cost(d, zones) for d in paid)
                + cost_from(after)
                for zones in zone_sets
            ]
        return min(options)

    return cost_from(0)


def is_covered(one_trip: TripResponse, tickets: list[TicketResponse]) -> bool:
    day = one_trip.start.date()
    for t in tickets:
        start = t.valid_from.date()
        if t.type == TicketType.SINGLE_TICKET and t.valid_from == one_trip.start:
            return True
        if not set(one_trip.path) <= set(t.zones):
            continue
        if t.type == TicketType.DAY_TICKET and start == day:
            return True
        if t.type == TicketType.WEEKLY_TICKET and start <= day <= start + timedelta(
            days=6
        ):
            return True
        if t.type == TicketType.MONTHLY_TICKET and (start.year, start.month) == (
            day.year,
            day.month,
        ):
            return True
    return False


def test_min_cost_matches_brute_force():
    rng = random.Random(0)
    # every case runs the DP once per monthly zone set: up to 64 times
    for _ in range(300):
        trips = random_trips(rng)
        assert min_cost(trips) == brute_force_cost(trips)


def test_tickets_cost_exactly_min_cost():
    rng = random.Random(1)
    # every case runs the DP once per monthly zone set: up to 64 times
    for _ in range(300):
        trips = random_trips(rng)
        assert sum(t.price for t in optimizer(trips)) == min_cost(trips)


def test_every_trip_is_covered():
    rng = random.Random(2)
    # every case runs the DP once per monthly zone set: up to 64 times
    for _ in range(300):
        trips = random_trips(rng)
        tickets = optimizer(trips)
        assert all(is_covered(t, tickets) for t in trips)


def test_fill_table_matches_reference_for_empty_and_single_day_inputs(monkeypatch):
    day_price = zone_tariffs[TicketType.DAY_TICKET].all_zones
    monkeypatch.setitem(
        zone_tariffs, TicketType.DAY_TICKET, TicketPricesType(day_price, 0, day_price)
    )
    trips_by_case = [
        [],
        [trip(13, 8)],
        [trip(13, 8, zones=2), trip(13, 12), trip(13, 18, zones=2)],
    ]

    for trips in trips_by_case:
        assert fill_table(trips)[:2] == reference_fill_table(trips)[:2]


def test_fill_table_matches_reference_at_six_day_weekly_boundary(monkeypatch):
    monkeypatch.setitem(tariffs, TicketType.SINGLE_TICKET, 3)
    monkeypatch.setitem(zone_tariffs, TicketType.DAY_TICKET, TicketPricesType(8, 0, 8))
    monkeypatch.setitem(
        zone_tariffs, TicketType.WEEKLY_TICKET, TicketPricesType(4, 0, 4)
    )
    trips = [trip(1, 8), trip(7, 8)]

    assert fill_table(trips)[:2] == reference_fill_table(trips)[:2], trips


def test_fill_table_matches_reference_for_thousands_of_random_months(monkeypatch):
    rng = random.Random(3)
    for _ in range(3000):
        monkeypatch.setitem(tariffs, TicketType.SINGLE_TICKET, rng.randint(1, 10))
        day_price = rng.randint(1, 40)
        monkeypatch.setitem(
            zone_tariffs,
            TicketType.DAY_TICKET,
            TicketPricesType(day_price, 0, day_price),
        )
        weekly_price = rng.randint(1, 120)
        monkeypatch.setitem(
            zone_tariffs,
            TicketType.WEEKLY_TICKET,
            TicketPricesType(weekly_price, 0, weekly_price),
        )
        trips = random_month_trips(rng)

        assert fill_table(trips)[:2] == reference_fill_table(trips)[:2]


def test_optimizer_matches_reference_for_thousands_of_random_months(monkeypatch):
    rng = random.Random(4)
    for _ in range(3000):
        monkeypatch.setitem(tariffs, TicketType.SINGLE_TICKET, rng.randint(1, 10))
        day_price = rng.randint(1, 40)
        monkeypatch.setitem(
            zone_tariffs,
            TicketType.DAY_TICKET,
            TicketPricesType(day_price, 0, day_price),
        )
        weekly_price = rng.randint(1, 120)
        monkeypatch.setitem(
            zone_tariffs,
            TicketType.WEEKLY_TICKET,
            TicketPricesType(weekly_price, 0, weekly_price),
        )
        monkeypatch.setitem(
            zone_tariffs,
            TicketType.MONTHLY_TICKET,
            TicketPricesType(10**9, 0, 10**9),
        )
        trips = random_month_trips(rng)

        actual = optimizer(trips)
        expected = reference_optimizer(trips)
        assert [
            (ticket.type, ticket.valid_from, ticket.price) for ticket in actual
        ] == [(ticket.type, ticket.valid_from, ticket.price) for ticket in expected], (
            trips
        )


def test_optimizer_matches_brute_force_with_random_tariffs(monkeypatch):
    rng = random.Random(42)
    for _ in range(500):
        monkeypatch.setitem(tariffs, TicketType.SINGLE_TICKET, rng.randint(1, 10))
        monkeypatch.setitem(
            zone_tariffs,
            TicketType.DAY_TICKET,
            TicketPricesType(
                rng.randint(1, 20), rng.randint(0, 10), rng.randint(1, 60)
            ),
        )
        monkeypatch.setitem(
            zone_tariffs,
            TicketType.WEEKLY_TICKET,
            TicketPricesType(
                rng.randint(1, 60), rng.randint(0, 20), rng.randint(1, 120)
            ),
        )
        monkeypatch.setitem(
            zone_tariffs,
            TicketType.MONTHLY_TICKET,
            TicketPricesType(
                rng.randint(1, 120), rng.randint(0, 40), rng.randint(1, 240)
            ),
        )
        trips = random_trips(rng)

        assert min_cost(trips) == brute_force_cost(trips)
        assert total_price(optimizer(trips)) == min_cost(trips)

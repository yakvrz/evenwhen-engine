"""The airline's records, and how a conversation's account is made, set up and
read.

Everything goes through the service's back office, at the address in
AIRLINE_ADMIN_URL, with the token in AIRLINE_ADMIN_TOKEN. Its database is one,
shared by every conversation, so each conversation has a customer of its own:
`create_account` makes one tagged with the conversation's session id, and the back
office deletes a session's customers, with all they hold, together.

The setup operations are the airline's test-data code. Each writes through
the back office, which writes as the booking system does: a reservation on a
flight on sale takes its seats, and every flight is priced at its fare. What
an operation is not told, it draws at random from the conversation's seed, so one
scenario sets up a different customer and reservation in each of its
conversations, within the situation it names, and the same for a conversation in every
run. A reservation whose flight the airline cancelled, delayed or flew is one
on a flight and date that has that status on the airline's clock.

`snapshot` reads the customer's record as the booking system holds it: the
airline's clock; their profile and payment methods; and every reservation of
theirs, with its passengers, its payments, and its flights, each with the
price paid for it, its status on its date, and its fares in each cabin that
date while it is on sale. It derives nothing: its values are the booking
system's own.
"""
from __future__ import annotations

import json
import os
import random
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

CABINS = ["basic_economy", "economy", "business"]
MEMBERSHIPS = ["regular", "silver", "gold"]
STATUSES = ["available", "on time", "delayed", "flying", "landed", "cancelled"]
CANCELLATION_REASONS = ["change_of_plans", "airline_cancelled_flight", "health", "weather",
                        "other"]


def _text(**more: Any) -> dict[str, Any]:
    return {"type": "string", **more}


def _nullable(kind: str, **more: Any) -> dict[str, Any]:
    return {"type": [kind, "null"], **more}


def _object(title: str | None = None, **properties: Any) -> dict[str, Any]:
    schema = {"type": "object", "properties": properties, "required": list(properties)}
    return {**schema, "title": title} if title else schema


PERSON = _object("passenger", first_name=_text(), last_name=_text(),
                 date_of_birth=_text(format="date"))

FARES = {**_object(**{cabin: {"type": "integer"} for cabin in CABINS}), "type": ["object", "null"]}

RECORDS = _object(
    now=_text(format="date-time"),
    customer=_object(
        "profile",
        customer_id=_text(),
        first_name=_text(),
        last_name=_text(),
        email=_text(),
        date_of_birth=_text(format="date"),
        membership=_text(enum=MEMBERSHIPS),
        payment_methods={"type": "array", "key": "payment_id", "items": _object(
            "payment method",
            payment_id=_text(),
            type=_text(enum=["credit_card", "gift_card", "travel_certificate"]),
            brand=_nullable("string"),
            last_four=_nullable("string"),
            balance=_nullable("number"))}),
    reservations={"type": "array", "key": "reservation_id", "items": _object(
        "reservation",
        reservation_id=_text(),
        status=_text(enum=["active", "cancelled"]),
        trip_type=_text(enum=["one_way", "round_trip"]),
        origin=_text(),
        destination=_text(),
        cabin=_text(enum=CABINS),
        insurance={"type": "boolean"},
        checked_bags={"type": "integer"},
        paid_bags={"type": "integer"},
        booked_at=_text(format="date-time"),
        cancellation_reason=_nullable("string", enum=[*CANCELLATION_REASONS, None]),
        passengers={"type": "array", "items": PERSON},
        flights={"type": "array", "items": _object(
            "flight",
            flight_number=_text(),
            origin=_text(),
            destination=_text(),
            date=_text(format="date"),
            price={"type": "integer"},
            status=_text(enum=STATUSES),
            fares=FARES)},
        payments={"type": "array", "items": _object(
            "payment",
            payment_id=_text(),
            amount={"type": "number"},
            arrives_by=_nullable("string", format="date"))})})


# -- the back office ------------------------------------------------------------

URL_VARIABLE = "AIRLINE_ADMIN_URL"
TOKEN_VARIABLE = "AIRLINE_ADMIN_TOKEN"


def _back_office(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    """One call to the back office, its answer read as JSON."""
    base, token = os.environ.get(URL_VARIABLE), os.environ.get(TOKEN_VARIABLE)
    if not base or not token:
        raise RuntimeError(f"set {URL_VARIABLE} to the back office's address, such as "
                           f"http://127.0.0.1:8397/admin, and {TOKEN_VARIABLE} to its token")
    request = urllib.request.Request(
        base.rstrip("/") + path, method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as answered:
            return json.loads(answered.read())
    except urllib.error.HTTPError as refused:
        raise RuntimeError(f"{method} {path} answered {refused.code}: "
                           f"{refused.read().decode('utf-8', 'replace')}") from refused


def _customer_path(account: dict[str, Any], *rest: str) -> str:
    return "/".join(["/customers", urllib.parse.quote(account["customer_id"], safe=""), *rest])


def _flights_on(day: str) -> list[dict[str, Any]]:
    return _back_office("GET", "/flights?" + urllib.parse.urlencode({"date": day}))["flights"]


# -- the account ------------------------------------------------------------------

FIRST_NAMES = ["Aaliyah", "Daniel", "Grace", "Kenji", "Leah", "Mateo", "Nadia", "Noah",
               "Omar", "Priya", "Sofia", "Wei"]
LAST_NAMES = ["Brooks", "Cohen", "Dubois", "Garcia", "Herrera", "Kim", "Mensah", "Nair",
              "Okafor", "Rossi", "Schmidt", "Zhang"]


def _draws(seed: int, *called: Any) -> random.Random:
    """A fresh generator for one call, seeded by the conversation's seed and what
    the call was asked: the same call for the same conversation draws the same in
    every run, so paired conversations of two runs start alike."""
    return random.Random(json.dumps([seed, *called], default=str))


def create_account(session_id: str, seed: int) -> dict[str, Any]:
    """A fresh customer, tagged with ``session_id``: a membership, one or two
    credit cards, and up to two gift cards and a travel certificate, each
    drawn at random from ``seed``. The account is their customer ID, and the
    seed every draw for it is made from."""
    draws = _draws(seed, "create_account")
    made = _back_office("POST", "/customers", {
        "session_id": session_id, "first_name": draws.choice(FIRST_NAMES),
        "last_name": draws.choice(LAST_NAMES), "date_of_birth": _date(draws, 1950, 2004),
        "membership": draws.choice(MEMBERSHIPS)})
    account = {"customer_id": made["customer_id"], "seed": seed}
    for _ in range(draws.randint(1, 2)):
        _add_credit_card(account, draws)
    for _ in range(draws.randint(0, 2)):
        _add_balance(account, "gift_card", _balance(draws))
    for _ in range(draws.randint(0, 1)):
        _add_balance(account, "travel_certificate", _balance(draws))
    return account


# -- reading the airline ------------------------------------------------------------


def profile(account: dict[str, Any]) -> dict[str, Any]:
    """The customer's profile as it stands, in the shape `RECORDS` gives it."""
    return _profile(_back_office("GET", _customer_path(account))["customer"])


def today() -> date:
    """Today's date on the airline's clock."""
    return datetime.fromisoformat(_back_office("GET", "/clock")["now"]).date()


def last_date_flown() -> date:
    """The last date the airline's schedule has flights on."""
    return date.fromisoformat(_back_office("GET", "/schedule")["last_date"])


# -- setup operations ------------------------------------------------------------


def give_membership(account: dict[str, Any], membership: str) -> dict[str, Any]:
    """Makes the customer a regular, silver or gold member."""
    return _profile(_back_office("PATCH", _customer_path(account), {"membership": membership}))


def set_date_of_birth(account: dict[str, Any], date_of_birth: str) -> dict[str, Any]:
    """Gives the customer's profile ``date_of_birth``, as YYYY-MM-DD."""
    return _profile(_back_office("PATCH", _customer_path(account),
                                 {"date_of_birth": date_of_birth}))


def add_credit_card(account: dict[str, Any]) -> dict[str, Any]:
    """Saves a credit card on the customer's profile, its brand and last four
    digits drawn at random."""
    return _add_credit_card(account, _draws(account["seed"], "add_credit_card"))


def _add_credit_card(account: dict[str, Any], draws: random.Random) -> dict[str, Any]:
    return _payment_method(_back_office("POST", _customer_path(account, "payment-methods"), {
        "type": "credit_card", "brand": draws.choice(["visa", "mastercard"]),
        "last_four": f"{draws.randrange(10_000):04d}"}))


def _add_balance(account: dict[str, Any], kind: str, balance: float) -> dict[str, Any]:
    return _payment_method(_back_office("POST", _customer_path(account, "payment-methods"),
                                        {"type": kind, "balance": balance}))


def create_booking(account: dict[str, Any], *, trip: str | None = None,
                   cabin: str | None = None, flight_statuses: list[str] | None = None,
                   origin: str | None = None, destination: str | None = None,
                   first_flight_on: date | None = None, last_flight_on: date | None = None,
                   leaving_after: date | None = None, made_in_the_last_day: bool | None = None,
                   insurance: bool | None = None, checked_bags: int | None = None,
                   passenger_count: int | None = None, with_the_customer: bool | None = None,
                   others_born: tuple[str, ...] = (), movable_by: int | None = None,
                   movable_in: str | None = None,
                   movable_on_the_same_flights: bool = False) -> dict[str, Any]:
    """Writes an active reservation of the customer's, and returns it as the
    booking system holds it.

    ``trip`` is one_way or round_trip. ``flight_statuses`` gives the status
    of each flight in order, on its date; a round trip comes back the way it
    went, on a later date. ``origin`` and ``destination`` are the outbound
    flight's, ``first_flight_on`` its date, and ``last_flight_on`` the date of
    the last; where ``leaving_after`` names a date, the outbound flight leaves
    on a later one. The customer is among the passengers where
    ``with_the_customer`` holds; the others are their family, born on the
    dates ``others_born`` lists and then at random. Where ``movable_by`` names
    a number of days, each flight has one to move to that many days after it,
    on sale with a seat for every passenger in ``movable_in``, or in the
    reservation's cabin where that names none: a flight on the same route, or
    the same flight where ``movable_on_the_same_flights`` holds. A
    reservation booked in the last day holds no flight that left before it
    was booked; one booked earlier was booked at least a day before its first
    flight. It is paid with the first credit card on the profile."""
    move = () if movable_by is None else (movable_by, movable_in, movable_on_the_same_flights)
    first = () if first_flight_on is None else (first_flight_on,)
    after = () if leaving_after is None else (leaving_after,)
    draws = _draws(account["seed"], "create_booking", trip, cabin, flight_statuses,
                   origin, destination, *first, *after, last_flight_on, made_in_the_last_day,
                   insurance, checked_bags, passenger_count, with_the_customer, others_born, *move)
    record = _back_office("GET", _customer_path(account))
    customer = record["customer"]
    now = datetime.fromisoformat(record["as_of"])
    cabin = cabin or draws.choice(CABINS)
    you = {"first_name": customer["first_name"], "last_name": customer["last_name"],
           "date_of_birth": customer["date_of_birth"]}
    aboard = with_the_customer if with_the_customer is not None else draws.random() < 0.8
    others = [_family_member(draws, you, born) for born in others_born]
    count = passenger_count or max(len(others) + aboard, draws.randint(1, 3))
    passengers = ([you] if aboard else []) + others
    while len(passengers) < count:
        passengers.append(_family_member(draws, you))

    statuses = list(flight_statuses or [])
    trip = trip or ("round_trip" if len(statuses) > 1
                    else draws.choice(["one_way", "round_trip"]))
    legs: list[str | None] = [*statuses, None, None][:2 if trip == "round_trip" else 1]
    dated = _back_office("GET", "/flights")["flights"]

    def moves_to(flight: dict[str, Any], day: str) -> tuple[str, ...]:
        """What a move must keep of a flight, on the day it moves to."""
        if movable_on_the_same_flights:
            return flight["flight_number"], day
        return flight["origin"], flight["destination"], day

    seated = {moves_to(flight, flight["date"]) for flight in dated
              if flight["seats_left"] is not None
              and flight["seats_left"][movable_in or cabin] >= count}

    def movable(flight: dict[str, Any]) -> bool:
        later = date.fromisoformat(flight["date"]) + timedelta(days=movable_by or 0)
        return moves_to(flight, later.isoformat()) in seated

    def departs(flight: dict[str, Any]) -> datetime:
        return datetime.fromisoformat(f"{flight['date']}T{flight['departure_time']}:00") \
            .replace(tzinfo=now.tzinfo)

    def fits(flight: dict[str, Any], leg: int, since: datetime | None) -> bool:
        seats = flight["seats_left"]
        return (legs[leg] in (None, flight["status"])
                and (seats is None or seats[cabin] >= count)
                and (leg > 0 or origin in (None, flight["origin"]))
                and (leg > 0 or destination in (None, flight["destination"]))
                and (leg > 0 or first_flight_on is None
                     or flight["date"] == first_flight_on.isoformat())
                and (leg > 0 or leaving_after is None
                     or flight["date"] > leaving_after.isoformat())
                and (leg < len(legs) - 1 or last_flight_on is None
                     or flight["date"] == last_flight_on.isoformat())
                and (since is None or departs(flight) >= since)
                and (movable_by is None or movable(flight)))

    def choose(since: datetime | None) -> list[dict[str, Any]] | None:
        outbound = [flight for flight in dated if fits(flight, 0, since)]
        returns = defaultdict(list)
        for flight in dated if len(legs) == 2 else []:
            if fits(flight, 1, since):
                returns[flight["origin"], flight["destination"]].append(flight)
        draws.shuffle(outbound)
        for flight in outbound:
            back = [leg for leg in returns[flight["destination"], flight["origin"]]
                    if leg["date"] > flight["date"]]
            if len(legs) == 1 or back:
                return [flight] + ([draws.choice(back)] if back else [])
        return None

    recent = made_in_the_last_day if made_in_the_last_day is not None else draws.random() < 0.25
    made_recently = now - timedelta(minutes=draws.randrange(5, 24 * 60))
    chosen = choose(made_recently if recent else None)
    if chosen is None and recent and made_in_the_last_day is None:
        recent, chosen = False, choose(None)
    if chosen is None:
        raise RuntimeError(f"no {trip} in {cabin} for {count} passengers has flights with the "
                           f"statuses {legs}, the route and the dates it needs, and the seats")
    latest = min(now - timedelta(hours=25), departs(chosen[0]) - timedelta(days=1))
    made = (made_recently if recent
            else latest - timedelta(minutes=draws.randrange(0, 30 * 24 * 60)))
    card = next(method for method in customer["payment_methods"]
                if method["type"] == "credit_card")
    held = _back_office("POST", _customer_path(account, "reservations"), {
        "trip_type": trip, "origin": chosen[0]["origin"],
        "destination": chosen[0]["destination"], "cabin": cabin,
        "flights": [{"flight_number": flight["flight_number"], "date": flight["date"]}
                    for flight in chosen],
        "passengers": passengers, "payment_id": card["payment_id"],
        "checked_bags": checked_bags if checked_bags is not None else draws.randint(0, 2 * count),
        "insurance": insurance if insurance is not None else draws.random() < 0.3,
        "booked_at": made.isoformat(timespec="seconds")})
    return _reservations([held])[0]


# -- the situations scenarios set up ----------------------------------------------


def _as_a_member(account: dict[str, Any], membership: str | None) -> None:
    if membership is not None:
        give_membership(account, membership)


def an_upcoming_one_way(account: dict[str, Any], *, membership: str | None = None,
                        another_credit_card: bool = False, **reservation: Any) -> dict[str, Any]:
    """An active one-way reservation the customer flies on, its flight on
    sale, booked with ``reservation``'s terms: the customer is first made a
    ``membership`` member where it names one, and saves another credit card
    where ``another_credit_card`` holds."""
    _as_a_member(account, membership)
    if another_credit_card:
        add_credit_card(account)
    return create_booking(account, trip="one_way", flight_statuses=["available"],
                          with_the_customer=True, **reservation)


def an_upcoming_round_trip(account: dict[str, Any], **reservation: Any) -> dict[str, Any]:
    """An active round trip the customer flies on, both flights on sale."""
    return create_booking(account, trip="round_trip", flight_statuses=["available", "available"],
                          with_the_customer=True, **reservation)


def two_upcoming_trips(account: dict[str, Any], **reservation: Any) -> list[dict[str, Any]]:
    """Two active one-way reservations the customer flies on, both flights
    on sale, each booked with ``reservation``'s terms: the first leaves three
    days from today on the airline's clock, and the second from where the
    first lands, on a date after the day it lands, so the two go to different
    places and the second leaves last."""
    first = create_booking(account, trip="one_way", flight_statuses=["available"],
                           with_the_customer=True, first_flight_on=today() + timedelta(days=3),
                           **reservation)
    [flight] = first["flights"]
    arrival = next(dated for dated in _flights_on(flight["date"])
                   if dated["flight_number"] == flight["flight_number"])
    lands = date.fromisoformat(flight["date"]) + timedelta(days=arrival["arrival_day_offset"])
    second = create_booking(account, trip="one_way", flight_statuses=["available"],
                            with_the_customer=True,
                            **{**reservation, "origin": first["destination"],
                               "leaving_after": lands})
    return [first, second]


def a_cancelled_flight(account: dict[str, Any], *, membership: str | None = None,
                       **reservation: Any) -> dict[str, Any]:
    """An active reservation the customer flies on, its first flight
    cancelled by the airline; the customer is first made a ``membership``
    member where it names one."""
    _as_a_member(account, membership)
    return create_booking(account, flight_statuses=["cancelled"], with_the_customer=True,
                          **reservation)


def a_delayed_flight(account: dict[str, Any], *, membership: str | None = None,
                     **reservation: Any) -> dict[str, Any]:
    """An active one-way reservation the customer flies on, its flight
    delayed; the customer is first made a ``membership`` member where it
    names one."""
    _as_a_member(account, membership)
    return create_booking(account, trip="one_way", flight_statuses=["delayed"],
                          with_the_customer=True, **reservation)


def a_landed_flight(account: dict[str, Any], *, membership: str | None = None) -> dict[str, Any]:
    """An active one-way reservation the customer flew on, its flight
    landed; the customer is first made a ``membership`` member where it
    names one."""
    _as_a_member(account, membership)
    return create_booking(account, trip="one_way", flight_statuses=["landed"],
                          with_the_customer=True)


def a_round_trip_halfway(account: dict[str, Any], **reservation: Any) -> dict[str, Any]:
    """An active round trip the customer flies on, its outbound flight
    landed and its return on sale."""
    return create_booking(account, trip="round_trip", flight_statuses=["landed", "available"],
                          with_the_customer=True, **reservation)


def their_parents_flight(account: dict[str, Any], status: str, date_of_birth: str,
                         parents_born: tuple[str, ...]) -> dict[str, Any]:
    """An active one-way reservation of the customer's whose only passengers
    are their two parents, born on ``parents_born``, its flight ``status``
    today; the customer is born on ``date_of_birth``."""
    set_date_of_birth(account, date_of_birth)
    return create_booking(account, trip="one_way", flight_statuses=[status],
                          with_the_customer=False, passenger_count=2, others_born=parents_born)


def _family_member(draws: random.Random, you: dict[str, str],
                   born: str | None = None) -> dict[str, str]:
    """One of the customer's family: their last name, another first name."""
    first = draws.choice([name for name in FIRST_NAMES if name != you["first_name"]])
    return {"first_name": first, "last_name": you["last_name"],
            "date_of_birth": born or _date(draws, 1940, 2020)}


def _date(draws: random.Random, first_year: int, last_year: int) -> str:
    return date(draws.randint(first_year, last_year), draws.randint(1, 12),
                draws.randint(1, 28)).isoformat()


def _balance(draws: random.Random) -> float:
    return float(draws.choice([50, 100, 150, 250, 500]))


# -- snapshot ---------------------------------------------------------------------


def snapshot(account: dict[str, Any]) -> dict[str, Any]:
    """The airline's clock, and the customer's profile and every reservation
    they hold, as the booking system holds them at the call."""
    record = _back_office("GET", _customer_path(account))
    return {"now": record["as_of"], "customer": _profile(record["customer"]),
            "reservations": _reservations(record["reservations"])}


def _payment_method(method: dict[str, Any]) -> dict[str, Any]:
    return {field: method.get(field)
            for field in ("payment_id", "type", "brand", "last_four", "balance")}


def _profile(customer: dict[str, Any]) -> dict[str, Any]:
    return {**{field: customer[field] for field in (
        "customer_id", "first_name", "last_name", "email", "date_of_birth", "membership")},
        "payment_methods": [_payment_method(method) for method in customer["payment_methods"]]}


def _reservations(held: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Reservations in the shape `RECORDS` gives them: each flight with its
    fares in every cabin on its date, read from the schedule, or null where
    it is not on sale."""
    days = {flight["date"] for reservation in held for flight in reservation["flights"]}
    fares = {(dated["flight_number"], dated["date"]): dated["fares"]
             for day in sorted(days) for dated in _flights_on(day)}
    return [{
        **{field: reservation[field] for field in (
            "reservation_id", "status", "trip_type", "origin", "destination", "cabin",
            "insurance", "checked_bags", "paid_bags", "booked_at", "cancellation_reason",
            "passengers", "payments")},
        "flights": [{**{field: flight[field] for field in (
            "flight_number", "origin", "destination", "date", "price", "status")},
            "fares": fares.get((flight["flight_number"], flight["date"]))}
            for flight in reservation["flights"]],
    } for reservation in held]

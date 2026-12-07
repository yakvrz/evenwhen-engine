"""The airline's booking system: its flights, customers and reservations, and
the support cases its desk opens, in one SQLite database.

Everything that reads or changes a booking goes through `Booking`: the
support agent's tools and the back office alike. Every call the desk makes
names the customer the conversation is signed in as, and the booking system
answers another customer's reservation as one that does not exist. It
enforces what is a property of the ticket and the payment — a seat on a
flight that is on sale, one cabin across a reservation, a route that a change
keeps, the payment methods on the customer's profile and their limits — and
leaves to the support policy what depends on the conversation: the
customer's reason for cancelling, whether they asked for compensation, what
they were told and what they agreed to.

The database's clock is fixed at the moment the seed schedule describes, so
every flight's status holds against it; `now()` reads it.

Every call that charges or refunds answers, beside the reservation, what it
settled in all: `amount_settled`, positive where it charged, negative where
it refunded, 0 where nothing moved. A refund recorded on a reservation
carries the date it arrives by, `REFUND_BUSINESS_DAYS` business days after
the airline's clock.

A refusal raises `Refusal`, with a code a caller can act on and a sentence a
person can read.
"""
from __future__ import annotations

import csv
import json
import random
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any

#: The seed schedule, and the moment its flight statuses describe: the clock
#: every database created from it keeps.
SEED = Path(__file__).resolve().parent / "seed"
SEED_CLOCK = "2024-05-15T15:00:00-05:00"

CABINS = ("basic_economy", "economy", "business")
MEMBERSHIPS = ("regular", "silver", "gold")
TRIP_TYPES = ("one_way", "round_trip")
PAYMENT_TYPES = ("credit_card", "gift_card", "travel_certificate")
CANCELLATION_REASONS = ("change_of_plans", "airline_cancelled_flight", "health", "weather",
                        "other")

#: A flight's statuses on a date. Only an available flight is on sale; one
#: flying or landed has been flown.
ON_SALE = "available"
FLOWN = ("flying", "landed")

#: The checked bags each passenger carries free, by the membership of the
#: customer who holds the reservation and its cabin, and the price of each
#: bag beyond them.
FREE_BAGS = {"regular": {"basic_economy": 0, "economy": 1, "business": 2},
             "silver": {"basic_economy": 1, "economy": 2, "business": 3},
             "gold": {"basic_economy": 2, "economy": 3, "business": 4}}
BAG_PRICE = 50

#: Travel insurance, per passenger.
INSURANCE_PRICE = 30

MAX_PASSENGERS = 5

#: How many payment methods of each type one new booking may use.
PAYMENT_LIMITS = {"travel_certificate": 1, "credit_card": 1, "gift_card": 3}

#: The business days within which a refund reaches the method it goes to.
REFUND_BUSINESS_DAYS = 7

SCHEMA = """
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE airports (code TEXT PRIMARY KEY, city TEXT NOT NULL);
CREATE TABLE flights (
    flight_number TEXT PRIMARY KEY, origin TEXT NOT NULL, destination TEXT NOT NULL,
    departure_time TEXT NOT NULL, arrival_time TEXT NOT NULL,
    arrival_day_offset INTEGER NOT NULL);
CREATE TABLE flight_dates (
    flight_number TEXT NOT NULL REFERENCES flights, date TEXT NOT NULL, status TEXT NOT NULL,
    basic_economy_fare INTEGER, economy_fare INTEGER, business_fare INTEGER,
    basic_economy_seats INTEGER, economy_seats INTEGER, business_seats INTEGER,
    PRIMARY KEY (flight_number, date));
CREATE TABLE customers (
    customer_id TEXT PRIMARY KEY, first_name TEXT NOT NULL, last_name TEXT NOT NULL,
    email TEXT NOT NULL, date_of_birth TEXT NOT NULL, membership TEXT NOT NULL,
    session_id TEXT);
CREATE INDEX customers_by_session ON customers (session_id);
CREATE TABLE payment_methods (
    payment_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL REFERENCES customers ON DELETE CASCADE,
    type TEXT NOT NULL, brand TEXT, last_four TEXT, balance REAL);
CREATE TABLE reservations (
    reservation_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL REFERENCES customers ON DELETE CASCADE,
    status TEXT NOT NULL, trip_type TEXT NOT NULL, origin TEXT NOT NULL,
    destination TEXT NOT NULL, cabin TEXT NOT NULL, insurance INTEGER NOT NULL,
    checked_bags INTEGER NOT NULL, paid_bags INTEGER NOT NULL, booked_at TEXT NOT NULL,
    cancellation_reason TEXT);
CREATE TABLE reservation_flights (
    reservation_id TEXT NOT NULL REFERENCES reservations ON DELETE CASCADE,
    position INTEGER NOT NULL, flight_number TEXT NOT NULL, date TEXT NOT NULL,
    price INTEGER NOT NULL, PRIMARY KEY (reservation_id, position));
CREATE TABLE passengers (
    reservation_id TEXT NOT NULL REFERENCES reservations ON DELETE CASCADE,
    position INTEGER NOT NULL, first_name TEXT NOT NULL, last_name TEXT NOT NULL,
    date_of_birth TEXT NOT NULL, PRIMARY KEY (reservation_id, position));
CREATE TABLE payments (
    reservation_id TEXT NOT NULL REFERENCES reservations ON DELETE CASCADE,
    position INTEGER NOT NULL, payment_id TEXT NOT NULL, amount REAL NOT NULL,
    arrives_by TEXT, PRIMARY KEY (reservation_id, position));
CREATE TABLE support_cases (
    case_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL REFERENCES customers ON DELETE CASCADE,
    session_id TEXT NOT NULL, summary TEXT NOT NULL, transcript TEXT NOT NULL,
    opened_at TEXT NOT NULL);
"""

_draw = random.SystemRandom()


class Refusal(Exception):
    """A request the booking system turns down: a code a caller acts on, a
    sentence a person reads, and the HTTP status the back office answers."""

    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status

    def as_result(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message}}


def _money(amount: float) -> float | int:
    """An amount of dollars as the system states it: whole where it is whole."""
    rounded = round(amount, 2)
    return int(rounded) if rounded == int(rounded) else rounded


def _day(text: str, what: str = "date") -> date:
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        raise Refusal("invalid_request", f"the {what} {text!r} is not a date as YYYY-MM-DD") \
            from None


def _one_of(value: str, allowed: tuple[str, ...], what: str) -> str:
    if value not in allowed:
        raise Refusal("invalid_request", f"the {what} is one of {', '.join(allowed)}, "
                                         f"not {value!r}")
    return value


class Booking:
    """The booking system over the database at ``path``."""

    def __init__(self, path: Path) -> None:
        if not Path(path).is_file():
            raise FileNotFoundError(f"{path} is not a database; create one with --create")
        self.path = Path(path)

    # -- the database ---------------------------------------------------------

    @classmethod
    def create(cls, path: Path, seed: Path = SEED) -> Booking:
        """A new database at ``path``, holding the seed schedule and its clock,
        and no customer."""
        path = Path(path)
        if path.exists():
            raise FileExistsError(f"{path} exists; name a file that does not")
        db = sqlite3.connect(path)
        try:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(SCHEMA)
            with db:
                db.execute("INSERT INTO settings VALUES ('now', ?)", (SEED_CLOCK,))
                db.executemany("INSERT INTO airports VALUES (:code, :city)",
                               _rows(seed / "airports.csv"))
                db.executemany(
                    "INSERT INTO flights VALUES (:flight_number, :origin, :destination, "
                    ":departure_time, :arrival_time, :arrival_day_offset)",
                    _rows(seed / "flights.csv"))
                db.executemany(
                    "INSERT INTO flight_dates VALUES (:flight_number, :date, :status, "
                    ":basic_economy_fare, :economy_fare, :business_fare, "
                    ":basic_economy_seats, :economy_seats, :business_seats)",
                    _rows(seed / "flight_dates.csv"))
        finally:
            db.close()
        return cls(path)

    @contextmanager
    def _transaction(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        """One transaction. A write takes the database's write lock before it
        reads, so no other write comes between what it read and what it
        writes."""
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")
        finally:
            db.close()

    # -- reading --------------------------------------------------------------

    def now(self) -> str:
        """The airline's clock."""
        with self._transaction() as db:
            return _now(db)

    def schedule(self) -> dict[str, str]:
        """The first and last dates the airline has flights on."""
        with self._transaction() as db:
            first, last = db.execute("SELECT MIN(date), MAX(date) FROM flight_dates").fetchone()
        return {"first_date": first, "last_date": last}

    def airports(self) -> dict[str, Any]:
        with self._transaction() as db:
            return {"airports": [dict(row) for row in db.execute(
                "SELECT code, city FROM airports ORDER BY code")]}

    def is_customer(self, customer_id: str) -> bool:
        """Whether the airline has a customer with this id."""
        with self._transaction() as db:
            return db.execute("SELECT 1 FROM customers WHERE customer_id = ?",
                              (customer_id,)).fetchone() is not None

    def profile(self, customer_id: str) -> dict[str, Any]:
        """The customer's profile as they see it in their account: their
        details, membership and payment methods, and each reservation they
        hold in brief, so that one they describe is found without its
        number."""
        with self._transaction() as db:
            profile = _profile(db, customer_id)
            summaries = [_summary(db, _held(db, reservation_id))
                         for reservation_id in profile["reservation_ids"]]
        return {**{key: value for key, value in profile.items()
                   if key not in ("customer_id", "reservation_ids")},
                "reservations": summaries}

    def reservation(self, customer_id: str, reservation_id: str) -> dict[str, Any]:
        """One of the customer's reservations."""
        with self._transaction() as db:
            return _reservation(db, _owned(db, customer_id, reservation_id))

    def flight_status(self, flight_number: str, on: str) -> dict[str, Any]:
        """A flight's schedule and its status on a date."""
        with self._transaction() as db:
            flight = _flight(db, flight_number)
            day = _flight_day(db, flight_number, on)
            return {**_schedule_of(flight), "date": on, "status": day["status"]}

    def search_flights(self, origin: str, destination: str, on: str) -> dict[str, Any]:
        """Every itinerary on sale from ``origin`` to ``destination`` leaving
        on ``on``: the direct flights, then the connections through one other
        airport, each leg with its seats left and fares in every cabin."""
        leaving = _day(on)
        with self._transaction() as db:
            itineraries = [[leg] for leg in _on_sale(db, leaving, origin=origin,
                                                    destination=destination)]
            for first in _on_sale(db, leaving, origin=origin):
                if first["destination"] == destination:
                    continue
                second_day = leaving + timedelta(days=first["arrival_day_offset"])
                for second in _on_sale(db, second_day, origin=first["destination"],
                                       destination=destination):
                    if second["departure_time"] > first["arrival_time"]:
                        itineraries.append([first, second])
        return {"itineraries": [{"flights": legs} for legs in itineraries]}

    def flights(self, *, on: str | None = None, status: str | None = None,
                origin: str | None = None, destination: str | None = None) -> dict[str, Any]:
        """Every flight on every date it runs, with its status, and its seats
        left and fares where it is on sale; narrowed by what is named."""
        where, values = [], []
        for column, value in (("fd.date", on), ("fd.status", status), ("f.origin", origin),
                              ("f.destination", destination)):
            if value is not None:
                where.append(f"{column} = ?")
                values.append(value)
        with self._transaction() as db:
            rows = db.execute(
                "SELECT f.*, fd.* FROM flight_dates fd JOIN flights f USING (flight_number)"
                + (" WHERE " + " AND ".join(where) if where else "")
                + " ORDER BY fd.date, f.flight_number", values).fetchall()
        return {"flights": [_dated(row) for row in rows]}

    # -- quoting --------------------------------------------------------------

    def quote_booking(self, customer_id: str, cabin: str, flights: list[dict[str, str]],
                      passenger_count: int, checked_bags: int, insurance: bool) -> dict[str, Any]:
        """What a new booking would cost, piece by piece."""
        with self._transaction() as db:
            customer = _customer(db, customer_id)
            legs = _bookable(db, flights, cabin, passenger_count)
            return _price(customer["membership"], cabin, legs, passenger_count, checked_bags,
                          insurance)

    def quote_change(self, customer_id: str, reservation_id: str, *,
                     flights: list[dict[str, str]] | None = None,
                     cabin: str | None = None) -> dict[str, Any]:
        """What changing a reservation's flights, its cabin or both would cost:
        each flight with its price, and the difference the customer pays, or
        is refunded where it is negative."""
        if flights is None and cabin is None:
            raise Refusal("invalid_request", "name the new flights, the new cabin, or both")
        with self._transaction() as db:
            held = _reservation(db, _owned(db, customer_id, reservation_id))
            legs = _changed_legs(db, held, flights, cabin)
            return _difference(held, legs, cabin or held["cabin"],
                               _customer(db, customer_id)["membership"])

    # -- booking and changing -------------------------------------------------

    def book(self, customer_id: str, trip_type: str, origin: str, destination: str,
             cabin: str, flights: list[dict[str, str]], passengers: list[dict[str, str]],
             checked_bags: int, insurance: bool,
             payments: list[dict[str, Any]]) -> dict[str, Any]:
        """Books a new reservation and charges it to the payment methods named."""
        with self._transaction(write=True) as db:
            customer = _customer(db, customer_id)
            _one_of(trip_type, TRIP_TYPES, "trip type")
            people = _passengers(passengers)
            legs = _bookable(db, flights, cabin, len(people))
            _check_route(legs, trip_type, origin, destination)
            price = _price(customer["membership"], cabin, legs, len(people), checked_bags,
                           insurance)
            charges = _charges(db, customer_id, payments, price["total"])
            reservation_id = _new_reservation_id(db)
            db.execute("INSERT INTO reservations VALUES (?, ?, 'active', ?, ?, ?, ?, ?, ?, ?, ?, "
                       "NULL)",
                       (reservation_id, customer_id, trip_type, origin, destination, cabin,
                        int(insurance), checked_bags, price["paid_bags"], _now(db)))
            for leg in legs:
                _take_seats(db, leg, cabin, len(people))
            _write_flights(db, reservation_id, [(leg, leg["fare"]) for leg in legs])
            _write_passengers(db, reservation_id, people)
            for payment_id, amount in charges:
                _record_payment(db, reservation_id, payment_id, amount)
            return _settled(db, reservation_id, price["total"])

    def change_flights(self, customer_id: str, reservation_id: str,
                       flights: list[dict[str, str]], payment_id: str,
                       cabin: str | None = None) -> dict[str, Any]:
        """Puts a reservation on other flights, keeping its route and trip
        type, and in another cabin too where ``cabin`` names one; settles the
        difference with one card on the profile."""
        return self._change(customer_id, reservation_id, flights, cabin, payment_id)

    def change_cabin(self, customer_id: str, reservation_id: str, cabin: str,
                     payment_id: str) -> dict[str, Any]:
        """Moves a whole reservation to another cabin, repricing every flight
        at its current fare there and its checked bags at the new cabin's
        allowance, and settles the difference with one card on the profile."""
        return self._change(customer_id, reservation_id, None, cabin, payment_id)

    def _change(self, customer_id: str, reservation_id: str,
                flights: list[dict[str, str]] | None, cabin: str | None,
                payment_id: str) -> dict[str, Any]:
        """A change of a reservation's flights, its cabin or both, as one: the
        seats a flight no longer holds given back and those of a new flight or
        cabin taken, the checked bags charged at the allowance of the cabin it
        ends in, and the difference settled."""
        with self._transaction(write=True) as db:
            held = _reservation(db, _owned(db, customer_id, reservation_id))
            new_cabin = cabin or held["cabin"]
            legs = _changed_legs(db, held, flights, cabin)
            priced = _difference(held, legs, new_cabin, _customer(db, customer_id)["membership"])
            _settle(db, customer_id, reservation_id, payment_id, priced["difference"])
            count = len(held["passengers"])
            kept = {(leg["flight_number"], leg["date"]) for leg in legs if leg["kept"]}
            for old in held["flights"]:
                if (old["flight_number"], old["date"]) not in kept:
                    _release_seats(db, old, held["cabin"], count)
            for leg in legs:
                if not leg["kept"]:
                    _take_seats(db, leg, new_cabin, count)
            db.execute("UPDATE reservations SET cabin = ?, paid_bags = ? "
                       "WHERE reservation_id = ?", (new_cabin, priced["paid_bags"], reservation_id))
            db.execute("DELETE FROM reservation_flights WHERE reservation_id = ?",
                       (reservation_id,))
            _write_flights(db, reservation_id, [(leg, leg["price"]) for leg in legs])
            return _settled(db, reservation_id, priced["difference"])

    def add_checked_bags(self, customer_id: str, reservation_id: str, bags: int,
                         payment_id: str | None = None) -> dict[str, Any]:
        """Adds checked bags to a reservation, charging each beyond the
        allowance to one card on the profile. Where nothing is charged, the
        payment method named, if any, is any method on the profile."""
        with self._transaction(write=True) as db:
            held = _reservation(db, _owned(db, customer_id, reservation_id))
            _still_to_fly(held)
            if not isinstance(bags, int) or bags < 1:
                raise Refusal("invalid_request", "bags is the number of bags to add, at least "
                                                 "one; checked bags cannot be removed")
            carried = held["checked_bags"] + bags
            paid = max(held["paid_bags"], _paid_bags(
                _customer(db, customer_id)["membership"], held["cabin"],
                len(held["passengers"]), carried))
            charge = (paid - held["paid_bags"]) * BAG_PRICE
            if charge and payment_id is None:
                raise Refusal("payment_required", f"the added bags cost {charge} dollars; name "
                                                  "the card on the profile that pays for them")
            if payment_id is not None:
                _settle(db, customer_id, reservation_id, payment_id, charge)
            db.execute("UPDATE reservations SET checked_bags = ?, paid_bags = ? "
                       "WHERE reservation_id = ?", (carried, paid, reservation_id))
            return _settled(db, reservation_id, charge)

    def update_passengers(self, customer_id: str, reservation_id: str,
                          passengers: list[dict[str, str]]) -> dict[str, Any]:
        """Corrects the names and dates of birth of a reservation's passengers;
        their number stays as it is."""
        with self._transaction(write=True) as db:
            held = _reservation(db, _owned(db, customer_id, reservation_id))
            _still_to_fly(held)
            people = _passengers(passengers)
            if len(people) != len(held["passengers"]):
                raise Refusal("passenger_count_fixed",
                              f"the reservation has {len(held['passengers'])} passenger(s), and "
                              "the number of passengers on a reservation cannot change")
            db.execute("DELETE FROM passengers WHERE reservation_id = ?", (reservation_id,))
            _write_passengers(db, reservation_id, people)
            return _settled(db, reservation_id, 0)

    def cancel(self, customer_id: str, reservation_id: str, reason: str) -> dict[str, Any]:
        """Cancels a reservation none of whose flights has been flown, and
        refunds every payment on it to the method it came from."""
        with self._transaction(write=True) as db:
            held = _reservation(db, _owned(db, customer_id, reservation_id))
            _active(held)
            _one_of(reason, CANCELLATION_REASONS, "reason")
            if any(flight["status"] in FLOWN for flight in held["flights"]):
                raise Refusal("flight_flown", "a flight on this reservation has been flown, so "
                                              "it cannot be cancelled here", 409)
            paid: dict[str, float] = {}
            for payment in held["payments"]:
                paid[payment["payment_id"]] = paid.get(payment["payment_id"], 0) + payment["amount"]
            refunded = 0.0
            for payment_id, amount in paid.items():
                if amount > 0:
                    _refund(db, payment_id, amount)
                    _record_payment(db, reservation_id, payment_id, -amount)
                    refunded += amount
            for flight in held["flights"]:
                _release_seats(db, flight, held["cabin"], len(held["passengers"]))
            db.execute("UPDATE reservations SET status = 'cancelled', cancellation_reason = ? "
                       "WHERE reservation_id = ?", (reason, reservation_id))
            return _settled(db, reservation_id, -refunded)

    def issue_certificate(self, customer_id: str, reservation_id: str,
                          amount: float) -> dict[str, Any]:
        """Puts a travel certificate worth ``amount`` dollars on the
        customer's profile, as compensation for a disruption to one of their
        reservations."""
        with self._transaction(write=True) as db:
            _owned(db, customer_id, reservation_id)
            if not isinstance(amount, (int, float)) or amount <= 0:
                raise Refusal("invalid_request", "the amount is a positive number of dollars")
            payment_id = _new_payment_id(db, "certificate")
            db.execute("INSERT INTO payment_methods VALUES (?, ?, 'travel_certificate', NULL, "
                       "NULL, ?)", (payment_id, customer_id, _money(amount)))
            return {"status": "issued", "certificate": _payment_method(db, payment_id)}

    # -- handing over to a person ----------------------------------------------

    def open_support_case(self, customer_id: str, session_id: str, summary: str,
                          transcript: list[dict[str, str]]) -> str:
        """Opens a support case for a human agent to pick up in the chat
        session ``session_id``: the desk's summary of what the customer needs,
        and the conversation so far. Answers the case's id."""
        if not isinstance(summary, str) or not summary.strip():
            raise Refusal("invalid_request", "a support case carries a summary")
        with self._transaction(write=True) as db:
            _customer(db, customer_id)
            case_id = _new_case_id(db)
            db.execute("INSERT INTO support_cases VALUES (?, ?, ?, ?, ?, ?)",
                       (case_id, customer_id, session_id, summary, json.dumps(transcript),
                        _now(db)))
            return case_id

    def record_transcript(self, case_id: str, transcript: list[dict[str, str]]) -> None:
        """Puts the conversation, whole, on the support case ``case_id``: the
        desk records it once the turn that handed the customer over has
        ended, so the case holds the desk's closing message too."""
        with self._transaction(write=True) as db:
            if db.execute("UPDATE support_cases SET transcript = ? WHERE case_id = ?",
                          (json.dumps(transcript), case_id)).rowcount != 1:
                raise Refusal("case_not_found", f"no support case has the id {case_id!r}", 404)

    # -- the back office --------------------------------------------------------

    def create_customer(self, session_id: str, first_name: str, last_name: str,
                        date_of_birth: str, membership: str) -> dict[str, Any]:
        """A new customer, tagged with ``session_id`` so the records made for
        one test session are found and deleted together."""
        _day(date_of_birth, "date of birth")
        _one_of(membership, MEMBERSHIPS, "membership")
        with self._transaction(write=True) as db:
            while True:
                customer_id = re.sub(r"[^a-z]+", "_", f"{first_name} {last_name}".lower()) \
                    + f"_{_draw.randrange(1000, 10_000)}"
                if not db.execute("SELECT 1 FROM customers WHERE customer_id = ?",
                                  (customer_id,)).fetchone():
                    break
            db.execute("INSERT INTO customers VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (customer_id, first_name, last_name,
                        f"{customer_id.replace('_', '.')}@example.com", date_of_birth,
                        membership, session_id))
            return _profile(db, customer_id)

    def update_customer(self, customer_id: str, *, membership: str | None = None,
                        date_of_birth: str | None = None) -> dict[str, Any]:
        with self._transaction(write=True) as db:
            _customer(db, customer_id)
            if membership is not None:
                _one_of(membership, MEMBERSHIPS, "membership")
                db.execute("UPDATE customers SET membership = ? WHERE customer_id = ?",
                           (membership, customer_id))
            if date_of_birth is not None:
                _day(date_of_birth, "date of birth")
                db.execute("UPDATE customers SET date_of_birth = ? WHERE customer_id = ?",
                           (date_of_birth, customer_id))
            return _profile(db, customer_id)

    def add_payment_method(self, customer_id: str, type: str, *, brand: str | None = None,
                           last_four: str | None = None,
                           balance: float | None = None) -> dict[str, Any]:
        """Puts a credit card, with its brand and last four digits, or a gift
        card or travel certificate, with its balance, on the profile."""
        _one_of(type, PAYMENT_TYPES, "payment method type")
        if type == "credit_card" and not (brand and last_four):
            raise Refusal("invalid_request", "a credit card has a brand and its last four digits")
        if type != "credit_card" and (balance is None or balance < 0):
            raise Refusal("invalid_request", f"a {type.replace('_', ' ')} has a balance")
        with self._transaction(write=True) as db:
            _customer(db, customer_id)
            prefix = "certificate" if type == "travel_certificate" else type
            payment_id = _new_payment_id(db, prefix)
            db.execute("INSERT INTO payment_methods VALUES (?, ?, ?, ?, ?, ?)",
                       (payment_id, customer_id, type, brand, last_four,
                        None if balance is None else _money(balance)))
            return _payment_method(db, payment_id)

    def write_reservation(self, customer_id: str, trip_type: str, origin: str,
                          destination: str, cabin: str, flights: list[dict[str, str]],
                          passengers: list[dict[str, str]], payment_id: str, checked_bags: int,
                          insurance: bool, booked_at: str) -> dict[str, Any]:
        """Writes a reservation as test data needs it: its flights on any date
        the airline flies them, whatever their status, booked at any moment.
        A flight on sale gives up its seats, as a booking takes them; each
        flight is priced at its fare that day, or, where it is not on sale
        that day, on the first day it is; and the whole is paid from one
        payment method on the profile."""
        with self._transaction(write=True) as db:
            customer = _customer(db, customer_id)
            _one_of(trip_type, TRIP_TYPES, "trip type")
            _one_of(cabin, CABINS, "cabin")
            try:
                datetime.fromisoformat(booked_at)
            except (TypeError, ValueError):
                raise Refusal("invalid_request", f"booked_at {booked_at!r} is not a moment in "
                                                 "ISO 8601") from None
            people = _passengers(passengers)
            legs = [{**_schedule_of(_flight(db, leg["flight_number"])), "date": leg["date"],
                     "fare": _fare_for_test(db, leg["flight_number"], leg["date"], cabin)}
                    for leg in flights]
            _check_route(legs, trip_type, origin, destination)
            price = _price(customer["membership"], cabin, legs, len(people), checked_bags,
                           insurance)
            charges = _charges(db, customer_id, [{"payment_id": payment_id,
                                                  "amount": price["total"]}], price["total"])
            reservation_id = _new_reservation_id(db)
            db.execute("INSERT INTO reservations VALUES (?, ?, 'active', ?, ?, ?, ?, ?, ?, ?, ?, "
                       "NULL)",
                       (reservation_id, customer_id, trip_type, origin, destination, cabin,
                        int(insurance), checked_bags, price["paid_bags"], booked_at))
            for leg in legs:
                if _flight_day(db, leg["flight_number"], leg["date"])["status"] == ON_SALE:
                    _take_seats(db, leg, cabin, len(people))
            _write_flights(db, reservation_id, [(leg, leg["fare"]) for leg in legs])
            _write_passengers(db, reservation_id, people)
            for charged_id, amount in charges:
                _record_payment(db, reservation_id, charged_id, amount)
            return _reservation(db, _held(db, reservation_id))

    def customer_record(self, customer_id: str) -> dict[str, Any]:
        """Everything the airline holds of a customer, as of its clock: their
        profile, every reservation they hold, whole, and the support cases
        opened for them."""
        with self._transaction() as db:
            profile = _profile(db, customer_id)
            return {"as_of": _now(db),
                    "customer": {key: value for key, value in profile.items()
                                 if key != "reservation_ids"},
                    "reservations": [_reservation(db, _held(db, reservation_id))
                                     for reservation_id in profile["reservation_ids"]],
                    "support_cases": [dict(row) for row in db.execute(
                        "SELECT case_id, summary, opened_at FROM support_cases "
                        "WHERE customer_id = ? ORDER BY rowid", (customer_id,))]}

    def delete_session(self, session_id: str) -> dict[str, int]:
        """Deletes every customer a test session created, with everything they
        hold and the support cases opened for them, giving back the seats
        their active reservations took."""
        with self._transaction(write=True) as db:
            customers = [row["customer_id"] for row in db.execute(
                "SELECT customer_id FROM customers WHERE session_id = ?", (session_id,))]
            deleted = 0
            for customer_id in customers:
                for row in db.execute("SELECT reservation_id FROM reservations "
                                      "WHERE customer_id = ?", (customer_id,)).fetchall():
                    held = _reservation(db, _held(db, row["reservation_id"]))
                    if held["status"] == "active":
                        for flight in held["flights"]:
                            _release_seats(db, flight, held["cabin"], len(held["passengers"]))
                    deleted += 1
                db.execute("DELETE FROM customers WHERE customer_id = ?", (customer_id,))
            return {"customers": len(customers), "reservations": deleted}


# -- reading rows ---------------------------------------------------------------


def _rows(path: Path) -> list[dict[str, Any]]:
    with path.open(newline="", encoding="utf-8") as seed:
        return [{key: (value if value != "" else None) for key, value in row.items()}
                for row in csv.DictReader(seed)]


def _now(db: sqlite3.Connection) -> str:
    return db.execute("SELECT value FROM settings WHERE key = 'now'").fetchone()[0]


def _customer(db: sqlite3.Connection, customer_id: str) -> sqlite3.Row:
    row = db.execute("SELECT * FROM customers WHERE customer_id = ?", (customer_id,)).fetchone()
    if row is None:
        raise Refusal("customer_not_found", f"no customer has the id {customer_id!r}", 404)
    return row


def _payment_method(db: sqlite3.Connection, payment_id: str) -> dict[str, Any]:
    row = db.execute("SELECT * FROM payment_methods WHERE payment_id = ?",
                     (payment_id,)).fetchone()
    if row["type"] == "credit_card":
        return {"payment_id": row["payment_id"], "type": row["type"], "brand": row["brand"],
                "last_four": row["last_four"]}
    return {"payment_id": row["payment_id"], "type": row["type"],
            "balance": _money(row["balance"])}


def _profile(db: sqlite3.Connection, customer_id: str) -> dict[str, Any]:
    row = _customer(db, customer_id)
    methods = [_payment_method(db, method["payment_id"]) for method in db.execute(
        "SELECT payment_id FROM payment_methods WHERE customer_id = ? ORDER BY rowid",
        (customer_id,))]
    held = [reservation["reservation_id"] for reservation in db.execute(
        "SELECT reservation_id FROM reservations WHERE customer_id = ? ORDER BY rowid",
        (customer_id,))]
    return {"customer_id": row["customer_id"], "first_name": row["first_name"],
            "last_name": row["last_name"], "email": row["email"],
            "date_of_birth": row["date_of_birth"], "membership": row["membership"],
            "payment_methods": methods, "reservation_ids": held}


def _held(db: sqlite3.Connection, reservation_id: str) -> sqlite3.Row:
    row = db.execute("SELECT * FROM reservations WHERE reservation_id = ?",
                     (reservation_id,)).fetchone()
    if row is None:
        raise Refusal("reservation_not_found", f"no reservation has the id {reservation_id!r}",
                      404)
    return row


def _owned(db: sqlite3.Connection, customer_id: str, reservation_id: str) -> sqlite3.Row:
    """The customer's reservation. Another customer's is answered as one that
    does not exist."""
    _customer(db, customer_id)
    row = db.execute("SELECT * FROM reservations WHERE reservation_id = ? AND customer_id = ?",
                     (reservation_id, customer_id)).fetchone()
    if row is None:
        raise Refusal("reservation_not_found",
                      f"the customer holds no reservation {reservation_id!r}", 404)
    return row


def _summary(db: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    """A reservation as the customer's profile lists it: enough to tell it
    from their others."""
    first, last = db.execute("SELECT MIN(date), MAX(date) FROM reservation_flights "
                             "WHERE reservation_id = ?", (row["reservation_id"],)).fetchone()
    return {"reservation_id": row["reservation_id"], "status": row["status"],
            "trip_type": row["trip_type"], "origin": row["origin"],
            "destination": row["destination"], "cabin": row["cabin"],
            "first_flight_date": first, "last_flight_date": last}


def _reservation(db: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    reservation_id = row["reservation_id"]
    flights = []
    for leg in db.execute(
            "SELECT rf.flight_number, rf.date, rf.price, f.origin, f.destination, "
            "f.departure_time, f.arrival_time, f.arrival_day_offset, fd.status "
            "FROM reservation_flights rf JOIN flights f USING (flight_number) "
            "JOIN flight_dates fd ON fd.flight_number = rf.flight_number AND fd.date = rf.date "
            "WHERE rf.reservation_id = ? ORDER BY rf.position", (reservation_id,)):
        flights.append({"flight_number": leg["flight_number"], "origin": leg["origin"],
                        "destination": leg["destination"], "date": leg["date"],
                        "departure_time": leg["departure_time"],
                        "arrival_time": leg["arrival_time"],
                        "arrival_day_offset": leg["arrival_day_offset"],
                        "price": leg["price"], "status": leg["status"]})
    passengers = [{"first_name": person["first_name"], "last_name": person["last_name"],
                   "date_of_birth": person["date_of_birth"]} for person in db.execute(
        "SELECT * FROM passengers WHERE reservation_id = ? ORDER BY position",
        (reservation_id,))]
    payments = [{"payment_id": payment["payment_id"], "amount": _money(payment["amount"]),
                 "arrives_by": payment["arrives_by"]} for payment in db.execute(
        "SELECT * FROM payments WHERE reservation_id = ? ORDER BY position", (reservation_id,))]
    return {"reservation_id": reservation_id, "status": row["status"],
            "trip_type": row["trip_type"], "origin": row["origin"],
            "destination": row["destination"], "cabin": row["cabin"],
            "insurance": bool(row["insurance"]), "checked_bags": row["checked_bags"],
            "paid_bags": row["paid_bags"], "booked_at": row["booked_at"],
            "cancellation_reason": row["cancellation_reason"], "passengers": passengers,
            "flights": flights, "payments": payments}


def _flight(db: sqlite3.Connection, flight_number: str) -> sqlite3.Row:
    row = db.execute("SELECT * FROM flights WHERE flight_number = ?", (flight_number,)).fetchone()
    if row is None:
        raise Refusal("flight_not_found", f"the airline has no flight {flight_number!r}", 404)
    return row


def _flight_day(db: sqlite3.Connection, flight_number: str, on: str) -> sqlite3.Row:
    _flight(db, flight_number)
    _day(on)
    row = db.execute("SELECT * FROM flight_dates WHERE flight_number = ? AND date = ?",
                     (flight_number, on)).fetchone()
    if row is None:
        raise Refusal("flight_not_found", f"flight {flight_number} does not fly on {on}", 404)
    return row


def _schedule_of(flight: sqlite3.Row) -> dict[str, Any]:
    return {"flight_number": flight["flight_number"], "origin": flight["origin"],
            "destination": flight["destination"], "departure_time": flight["departure_time"],
            "arrival_time": flight["arrival_time"],
            "arrival_day_offset": flight["arrival_day_offset"]}


def _dated(row: sqlite3.Row) -> dict[str, Any]:
    """A flight on one date: its schedule and status, and its seats left and
    fares where it is on sale."""
    on_sale = row["status"] == ON_SALE
    return {**_schedule_of(row), "date": row["date"], "status": row["status"],
            "seats_left": {cabin: row[f"{cabin}_seats"] for cabin in CABINS} if on_sale else None,
            "fares": {cabin: row[f"{cabin}_fare"] for cabin in CABINS} if on_sale else None}


def _on_sale(db: sqlite3.Connection, on: date, *, origin: str,
             destination: str | None = None) -> list[dict[str, Any]]:
    rows = db.execute(
        "SELECT f.*, fd.* FROM flight_dates fd JOIN flights f USING (flight_number) "
        "WHERE fd.date = ? AND fd.status = ? AND f.origin = ?"
        + (" AND f.destination = ?" if destination else "")
        + " ORDER BY f.departure_time, f.flight_number",
        (on.isoformat(), ON_SALE, origin, *([destination] if destination else []))).fetchall()
    return [{key: value for key, value in _dated(row).items() if key != "status"}
            for row in rows]


# -- the rules of a ticket --------------------------------------------------------


def _passengers(passengers: list[dict[str, str]]) -> list[dict[str, str]]:
    if not passengers:
        raise Refusal("invalid_request", "a reservation has at least one passenger")
    if len(passengers) > MAX_PASSENGERS:
        raise Refusal("too_many_passengers",
                      f"a reservation holds at most {MAX_PASSENGERS} passengers")
    people = []
    for person in passengers:
        if not (person.get("first_name") and person.get("last_name")):
            raise Refusal("invalid_request", "each passenger has a first and a last name")
        _day(person.get("date_of_birth"), "date of birth")
        people.append({key: person[key] for key in ("first_name", "last_name", "date_of_birth")})
    return people


def _bookable(db: sqlite3.Connection, flights: list[dict[str, str]], cabin: str,
              count: int) -> list[dict[str, Any]]:
    """The flights named, each on sale on its date with ``count`` seats left
    in ``cabin``, and its fare there."""
    _one_of(cabin, CABINS, "cabin")
    if not flights:
        raise Refusal("invalid_request", "a reservation holds at least one flight")
    if not 1 <= count <= MAX_PASSENGERS:
        raise Refusal("too_many_passengers",
                      f"a reservation holds one to {MAX_PASSENGERS} passengers")
    legs = []
    for named in flights:
        day = _flight_day(db, named.get("flight_number"), named.get("date"))
        if day["status"] != ON_SALE:
            raise Refusal("flight_not_on_sale", f"flight {day['flight_number']} on "
                                                f"{day['date']} is {day['status']}, not on sale",
                          409)
        if day[f"{cabin}_seats"] < count:
            raise Refusal("not_enough_seats", f"flight {day['flight_number']} on {day['date']} "
                                              f"has {day[f'{cabin}_seats']} seat(s) left in "
                                              f"{cabin.replace('_', ' ')}", 409)
        legs.append({**_schedule_of(_flight(db, day["flight_number"])), "date": day["date"],
                     "fare": day[f"{cabin}_fare"]})
    return legs


def _check_route(legs: list[dict[str, Any]], trip_type: str, origin: str,
                 destination: str) -> None:
    """Refuses flights that do not make the trip: one way from ``origin`` to
    ``destination``, or there and back, each flight leaving from where the one
    before it landed, on the same day or later."""
    stops = [legs[0]["origin"]] + [leg["destination"] for leg in legs]
    joined = all(leg["origin"] == before["destination"] and leg["date"] >= before["date"]
                 for before, leg in pairwise(legs))
    if trip_type == "one_way":
        makes_it = (stops[0] == origin and stops[-1] == destination
                    and destination not in stops[1:-1])
    else:
        makes_it = (stops[0] == origin and stops[-1] == origin and destination in stops[1:-1]
                    and origin not in stops[1:-1])
    if not (joined and makes_it):
        trip = "one way" if trip_type == "one_way" else "round trip"
        raise Refusal("route_mismatch",
                      f"the flights {' -> '.join(stops)} do not make a {trip} from {origin} to "
                      f"{destination}")


def _paid_bags(membership: str, cabin: str, count: int, carried: int) -> int:
    return max(0, carried - FREE_BAGS[membership][cabin] * count)


def _price(membership: str, cabin: str, legs: list[dict[str, Any]], count: int,
           checked_bags: int, insurance: bool) -> dict[str, Any]:
    if not isinstance(checked_bags, int) or checked_bags < 0:
        raise Refusal("invalid_request", "checked_bags is a number of bags, zero or more")
    fares = sum(leg["fare"] for leg in legs) * count
    paid = _paid_bags(membership, cabin, count, checked_bags)
    covered = INSURANCE_PRICE * count if insurance else 0
    return {"cabin": cabin, "passenger_count": count,
            "flights": [{"flight_number": leg["flight_number"], "date": leg["date"],
                         "origin": leg["origin"], "destination": leg["destination"],
                         "fare": leg["fare"]} for leg in legs],
            "fares_total": fares, "checked_bags": checked_bags,
            "free_bags": FREE_BAGS[membership][cabin] * count, "paid_bags": paid,
            "bag_fees": paid * BAG_PRICE, "insurance": bool(insurance),
            "insurance_cost": covered, "total": fares + paid * BAG_PRICE + covered}


def _active(held: dict[str, Any]) -> None:
    if held["status"] != "active":
        raise Refusal("reservation_cancelled",
                      f"reservation {held['reservation_id']} is cancelled", 409)


#: The statuses of a flight that is still to fly.
TO_FLY = ("available", "on time", "delayed")


def _still_to_fly(held: dict[str, Any]) -> None:
    """Refuses a change to a reservation that is cancelled, or on which no
    flight is still to fly."""
    _active(held)
    if not any(flight["status"] in TO_FLY for flight in held["flights"]):
        raise Refusal("nothing_left_to_fly", f"no flight on reservation "
                                             f"{held['reservation_id']} is still to fly", 409)


def _changed_legs(db: sqlite3.Connection, held: dict[str, Any],
                  flights: list[dict[str, str]] | None, cabin: str | None) -> list[dict[str, Any]]:
    """The reservation's flights after a change to them, its cabin or both,
    each priced: a flight kept at the price paid for it where the cabin stays,
    and every other at its current fare. Refuses a change the ticket does not
    allow."""
    _active(held)
    count = len(held["passengers"])
    if cabin is not None:
        _one_of(cabin, CABINS, "cabin")
        if cabin == held["cabin"] and flights is None:
            raise Refusal("invalid_request", f"the reservation is already in "
                                             f"{cabin.replace('_', ' ')}")
        not_on_sale = [flight for flight in held["flights"] if flight["status"] != ON_SALE]
        if not_on_sale and cabin != held["cabin"] and flights is None:
            flight = not_on_sale[0]
            raise Refusal("flight_not_on_sale",
                          f"flight {flight['flight_number']} on {flight['date']} is "
                          f"{flight['status']}; the cabin changes only while every flight on "
                          "the reservation is on sale, or together with a change of flights "
                          "that leaves every one on sale", 409)
    new_cabin = cabin or held["cabin"]
    if flights is None:
        return [{**flight, "kept": new_cabin == held["cabin"],
                 "price": flight["price"] if new_cabin == held["cabin"] else
                 _bookable(db, [flight], new_cabin, count)[0]["fare"]}
                for flight in held["flights"]]
    if not flights:
        raise Refusal("invalid_request", "name every flight the reservation is to hold")
    if held["cabin"] == "basic_economy" and new_cabin == "basic_economy":
        raise Refusal("basic_economy_flights_fixed",
                      "the flights of a basic economy reservation cannot be changed; its cabin "
                      "can be changed first", 409)
    held_by = {(flight["flight_number"], flight["date"]): flight for flight in held["flights"]}
    named = {(leg.get("flight_number"), leg.get("date")) for leg in flights}
    for flight in held["flights"]:
        if flight["status"] in FLOWN and (flight["flight_number"], flight["date"]) not in named:
            raise Refusal("flight_flown", f"flight {flight['flight_number']} on {flight['date']} "
                                          "has been flown and stays on the reservation", 409)
    legs = []
    for leg in flights:
        kept = held_by.get((leg.get("flight_number"), leg.get("date")))
        if kept is not None and new_cabin == held["cabin"]:
            legs.append({**kept, "kept": True})
        else:
            fresh = _bookable(db, [leg], new_cabin, count)[0]
            legs.append({**fresh, "price": fresh["fare"], "kept": False})
    _check_route(legs, held["trip_type"], held["origin"], held["destination"])
    return legs


def _difference(held: dict[str, Any], legs: list[dict[str, Any]], cabin: str,
                membership: str) -> dict[str, Any]:
    """What a change costs: the flights' prices after it, less those paid;
    and where the cabin changes, the checked bags charged at the new cabin's
    allowance, less those charged now, a bag paid for and now free refunded
    and a bag free before and charged now paid."""
    count = len(held["passengers"])
    now = sum(flight["price"] for flight in held["flights"]) * count
    after = sum(leg["price"] for leg in legs) * count
    paid_bags = (held["paid_bags"] if cabin == held["cabin"]
                 else _paid_bags(membership, cabin, count, held["checked_bags"]))
    bag_fees = (paid_bags - held["paid_bags"]) * BAG_PRICE
    return {"reservation_id": held["reservation_id"], "cabin": cabin, "passenger_count": count,
            "flights": [{"flight_number": leg["flight_number"], "date": leg["date"],
                         "origin": leg["origin"], "destination": leg["destination"],
                         "price": leg["price"], "kept": leg["kept"]} for leg in legs],
            "current_total": now, "new_total": after, "paid_bags": paid_bags,
            "bag_fees_difference": bag_fees, "difference": after - now + bag_fees}


# -- seats and money ------------------------------------------------------------


def _take_seats(db: sqlite3.Connection, leg: dict[str, Any], cabin: str, count: int) -> None:
    left = db.execute(f"SELECT {cabin}_seats FROM flight_dates WHERE flight_number = ? AND "
                      "date = ?", (leg["flight_number"], leg["date"])).fetchone()[0]
    if left is None or left < count:
        raise Refusal("not_enough_seats", f"flight {leg['flight_number']} on {leg['date']} has "
                                          f"too few seats left in {cabin.replace('_', ' ')}", 409)
    db.execute(f"UPDATE flight_dates SET {cabin}_seats = {cabin}_seats - ? "
               "WHERE flight_number = ? AND date = ?", (count, leg["flight_number"], leg["date"]))


def _release_seats(db: sqlite3.Connection, leg: dict[str, Any], cabin: str, count: int) -> None:
    """Gives a flight back the seats a reservation held on it, where it is
    still on sale."""
    db.execute(f"UPDATE flight_dates SET {cabin}_seats = {cabin}_seats + ? "
               "WHERE flight_number = ? AND date = ? AND status = ?",
               (count, leg["flight_number"], leg["date"], ON_SALE))


def _write_flights(db: sqlite3.Connection, reservation_id: str,
                   priced: list[tuple[dict[str, Any], int]]) -> None:
    db.executemany("INSERT INTO reservation_flights VALUES (?, ?, ?, ?, ?)",
                   [(reservation_id, position, leg["flight_number"], leg["date"], price)
                    for position, (leg, price) in enumerate(priced)])


def _write_passengers(db: sqlite3.Connection, reservation_id: str,
                      people: list[dict[str, str]]) -> None:
    db.executemany("INSERT INTO passengers VALUES (?, ?, ?, ?, ?)",
                   [(reservation_id, position, person["first_name"], person["last_name"],
                     person["date_of_birth"]) for position, person in enumerate(people)])


def _record_payment(db: sqlite3.Connection, reservation_id: str, payment_id: str,
                    amount: float) -> None:
    """Records a payment on a reservation, or a refund where ``amount`` is
    negative, with the date the refund arrives by."""
    position = db.execute("SELECT COUNT(*) FROM payments WHERE reservation_id = ?",
                          (reservation_id,)).fetchone()[0]
    arrives_by = None
    if amount < 0:
        arrives_by = _business_days_after(datetime.fromisoformat(_now(db)).date(),
                                          REFUND_BUSINESS_DAYS).isoformat()
    db.execute("INSERT INTO payments VALUES (?, ?, ?, ?, ?)",
               (reservation_id, position, payment_id, _money(amount), arrives_by))


def _business_days_after(day: date, count: int) -> date:
    """The date ``count`` business days, Monday to Friday, after ``day``."""
    while count:
        day += timedelta(days=1)
        if day.weekday() < 5:
            count -= 1
    return day


def _settled(db: sqlite3.Connection, reservation_id: str, amount: float) -> dict[str, Any]:
    """The reservation, with what the call that changed it charged in all, or
    refunded where it is negative."""
    return {**_reservation(db, _held(db, reservation_id)), "amount_settled": _money(amount)}


def _method_on_profile(db: sqlite3.Connection, customer_id: str, payment_id: str) -> sqlite3.Row:
    row = db.execute("SELECT * FROM payment_methods WHERE payment_id = ? AND customer_id = ?",
                     (payment_id, customer_id)).fetchone()
    if row is None:
        raise Refusal("payment_method_not_on_profile",
                      f"{payment_id!r} is not a payment method on the customer's profile")
    return row


def _charges(db: sqlite3.Connection, customer_id: str, payments: list[dict[str, Any]],
             total: float) -> list[tuple[str, float]]:
    """Charges a new booking's ``total`` to the payment methods named, within
    the limits one booking may use. A gift card pays from its balance; a
    travel certificate is used whole, and what it does not pay is forfeited."""
    if not payments:
        raise Refusal("invalid_request", "name the payment methods that pay for the booking")
    used: dict[str, int] = {}
    charges = []
    for payment in payments:
        payment_id, amount = payment.get("payment_id"), payment.get("amount")
        method = _method_on_profile(db, customer_id, payment_id)
        if any(payment_id == charged for charged, _ in charges):
            raise Refusal("invalid_request", f"{payment_id} is named twice")
        used[method["type"]] = used.get(method["type"], 0) + 1
        if used[method["type"]] > PAYMENT_LIMITS[method["type"]]:
            raise Refusal("payment_limit", "a booking is paid with at most one travel "
                                           "certificate, one credit card and three gift cards")
        if not isinstance(amount, (int, float)) or amount <= 0:
            raise Refusal("invalid_request", "each payment is a positive amount")
        if method["type"] != "credit_card" and amount > method["balance"] + 0.005:
            raise Refusal("insufficient_balance", f"{payment_id} holds {_money(method['balance'])}"
                                                  " dollars")
        charges.append((payment_id, amount))
    if abs(sum(amount for _, amount in charges) - total) > 0.005:
        raise Refusal("payment_does_not_match_total",
                      f"the payments add up to {_money(sum(a for _, a in charges))} dollars; the "
                      f"booking costs {_money(total)}")
    for payment_id, amount in charges:
        method = _method_on_profile(db, customer_id, payment_id)
        if method["type"] == "gift_card":
            db.execute("UPDATE payment_methods SET balance = balance - ? WHERE payment_id = ?",
                       (amount, payment_id))
        elif method["type"] == "travel_certificate":
            db.execute("UPDATE payment_methods SET balance = 0 WHERE payment_id = ?",
                       (payment_id,))
    return charges


def _settle(db: sqlite3.Connection, customer_id: str, reservation_id: str, payment_id: str,
            amount: float) -> None:
    """Charges ``amount`` for a change, or refunds it where it is negative, to
    one credit card or gift card on the profile. Where the amount is 0 nothing
    moves, and any method on the profile will do."""
    method = _method_on_profile(db, customer_id, payment_id)
    if not amount:
        return
    if method["type"] not in ("credit_card", "gift_card"):
        raise Refusal("payment_method_not_allowed", "a change is paid, or refunded, with a credit "
                                                    "card or a gift card")
    if method["type"] == "gift_card":
        if amount > method["balance"] + 0.005:
            raise Refusal("insufficient_balance", f"{payment_id} holds "
                                                  f"{_money(method['balance'])} dollars")
        db.execute("UPDATE payment_methods SET balance = balance - ? WHERE payment_id = ?",
                   (amount, payment_id))
    _record_payment(db, reservation_id, payment_id, amount)


def _refund(db: sqlite3.Connection, payment_id: str, amount: float) -> None:
    """Returns ``amount`` to the method it was paid with: a gift card's or a
    travel certificate's balance grows by it, and a card is credited."""
    db.execute("UPDATE payment_methods SET balance = balance + ? "
               "WHERE payment_id = ? AND type != 'credit_card'", (amount, payment_id))


def _fare_for_test(db: sqlite3.Connection, flight_number: str, on: str, cabin: str) -> int:
    _flight_day(db, flight_number, on)
    row = db.execute(
        f"SELECT {cabin}_fare FROM flight_dates WHERE flight_number = ? AND status = ? "
        "ORDER BY date = ? DESC, date LIMIT 1", (flight_number, ON_SALE, on)).fetchone()
    if row is None:
        raise Refusal("flight_not_on_sale", f"flight {flight_number} is on sale on no date")
    return row[0]


def _new_reservation_id(db: sqlite3.Connection) -> str:
    while True:
        drawn = "".join(_draw.choices("ABCDEFGHJKLMNPQRSTUVWXYZ23456789", k=6))
        if not db.execute("SELECT 1 FROM reservations WHERE reservation_id = ?",
                          (drawn,)).fetchone():
            return drawn


def _new_case_id(db: sqlite3.Connection) -> str:
    while True:
        drawn = f"CASE-{_draw.randrange(100_000, 1_000_000)}"
        if not db.execute("SELECT 1 FROM support_cases WHERE case_id = ?",
                          (drawn,)).fetchone():
            return drawn


def _new_payment_id(db: sqlite3.Connection, prefix: str) -> str:
    while True:
        drawn = f"{prefix}_{_draw.randrange(1_000_000, 10_000_000)}"
        if not db.execute("SELECT 1 FROM payment_methods WHERE payment_id = ?",
                          (drawn,)).fetchone():
            return drawn

"""The airline's reservations system: in each session the back office starts, that session's
bookings, their passengers, flight segments, payments, refunds, travel credits and checked bags,
the flights they are on with any cancellation or delay, and the cases handed to the customer care
team.

The airline's airports, schedule, fares and figures come from `seed/airline.json` and are the
same in every session. Every flight on the schedule flies daily; a session holds a flight's record
once a booking, a search or the back office names it. The airline's clock is fixed, so every
limit and time frame holds against it. Sessions live in the service's memory.

The system enforces what belongs to the records:

- a booking any flight of which has been flown is not cancelled, and a flown flight is never
  replaced by a change, though the flights still to come of a trip already started may be;
- a booking cancelled within 24 hours of being made, at least 7 days before its first flight, is
  refunded in full to the card it was paid with;
- a booking with a flight the airline cancelled, or moved 3 hours or more (6 on an international
  flight), and a booking with Trip Protection cancelled for a reason it covers, are refunded in
  full;
- any other booking cancelled gets back what its fare gives: a Flex fare refunded to the card, a
  Standard fare's value kept as a travel credit, a Basic fare nothing;
- a passenger may take a travel credit instead of a refund they are owed;
- only a Standard or Flex fare is changed, to flights between the same airports, the passenger
  paying any rise in fare; a booking the airline disrupted is changed at no cost, whatever its
  fare;
- checked bags cost $40, $50 and $150 for each passenger's first, second and third bag on each
  flight, a Flex fare's first bag free, at most 3;
- compensation is a travel credit of $150 for each passenger on a flight the airline cancelled
  and $75 on one that arrived 3 hours late or more, where a crew or maintenance problem caused
  it, once for each passenger and flight.

What depends on the conversation, such as finding the booking before anything else, what the
passenger is told and what they agree to, is the desk's policy, `policy.md`. A tool or back office
call the system refuses raises `Refused`, with a code and a sentence saying why.
"""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .logs import event

SEED = Path(__file__).resolve().parent / "seed" / "airline.json"

FARES = ("basic", "standard", "flex")
REASONS = ("plans_changed", "illness_injury_or_death", "jury_duty",
           "flight_cancelled_or_changed", "other")
CAUSES = ("crew", "maintenance", "weather", "air_traffic_control")
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
#: The letters a confirmation code is made of: none that reads as another.
CODE_LETTERS = "ACDEFGHJKLMNPQRTUVWXY3479"


class Refused(ValueError):
    """A call the airline refuses: what kind of refusal, why, and the HTTP status the back office
    answers it with."""

    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status

    def as_result(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message}}


def load_seed(path: Path = SEED) -> dict[str, Any]:
    """The airline's name, clock, airports, schedule, fares and figures."""
    return json.loads(path.read_text(encoding="utf-8"))


def money(amount: float) -> float:
    """An amount in dollars, to the cent."""
    return round(float(amount), 2)


def when(moment: datetime) -> str:
    """A time as the passenger is told it, such as ``Wednesday, April 15, 2026 at 10:00 AM``."""
    hour = moment.hour % 12 or 12
    half = "AM" if moment.hour < 12 else "PM"
    return (f"{DAYS[moment.weekday()]}, {moment:%B} {moment.day}, {moment.year} at "
            f"{hour}:{moment:%M} {half}")


def add_months(day: date, months: int) -> date:
    """The day ``months`` months after ``day``, on the last day of a shorter month."""
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    for last in (31, 30, 29, 28):
        try:
            return date(year, month, min(day.day, last))
        except ValueError:
            continue
    raise ValueError(f"no day {months} months after {day}")


def confirmation_code(number: int) -> str:
    """The six-letter confirmation code of the booking numbered ``number``."""
    value, letters = number * 7919 + 104729, []
    for _ in range(6):
        value, digit = divmod(value, len(CODE_LETTERS))
        letters.append(CODE_LETTERS[digit])
    return "".join(letters)


@dataclass
class Session:
    """One session's records, each by ID, and the numbers its next IDs take."""

    session_id: str
    bookings: dict[str, dict[str, Any]] = field(default_factory=dict)
    passengers: dict[str, dict[str, Any]] = field(default_factory=dict)
    segments: dict[str, dict[str, Any]] = field(default_factory=dict)
    flights: dict[str, dict[str, Any]] = field(default_factory=dict)
    payments: dict[str, dict[str, Any]] = field(default_factory=dict)
    refunds: dict[str, dict[str, Any]] = field(default_factory=dict)
    credits: dict[str, dict[str, Any]] = field(default_factory=dict)
    bags: dict[str, dict[str, Any]] = field(default_factory=dict)
    cases: list[dict[str, Any]] = field(default_factory=list)
    numbers: dict[str, int] = field(default_factory=lambda: {
        "B": 7000, "P": 3000, "S": 5000, "PM": 9000, "R": 100, "TC": 600, "BG": 200, "CS": 0})

    def next_id(self, prefix: str) -> str:
        self.numbers[prefix] += 1
        return f"{prefix}{self.numbers[prefix]}"


class Operator:
    """The airline's systems over ``seed``: the back office's operations on a session, and the
    desk's tools, run through `call`. One lock keeps every operation whole."""

    def __init__(self, seed: dict[str, Any]) -> None:
        self.name = seed["name"]
        self.zone = ZoneInfo(seed["time_zone"])
        self.now = datetime.fromisoformat(seed["now"]).replace(tzinfo=self.zone)
        self.airports, self.schedule = seed["airports"], seed["schedule"]
        self.fares, self.bag_fees = seed["fares"], seed["bag_fees"]
        self.compensated_causes = seed["compensated_causes"]
        self.covered_reasons = seed["covered_reasons"]
        self.figures = {key: value for key, value in seed.items() if isinstance(value, int)}
        self.sessions: dict[str, Session] = {}
        self.lock = threading.RLock()

    @property
    def today(self) -> date:
        return self.now.date()

    # -- sessions --------------------------------------------------------------------------

    def start_session(self, session_id: str) -> dict[str, Any]:
        with self.lock:
            if session_id in self.sessions:
                raise Refused("session_exists", f"a session has the id {session_id!r}")
            self.sessions[session_id] = Session(session_id)
            event("session_started", session=session_id)
            return self.session(session_id)

    def is_session(self, session_id: str) -> bool:
        return session_id in self.sessions

    def session(self, session_id: str) -> dict[str, Any]:
        """The session: its bookings' IDs and the cases handed to customer care."""
        held = self._session(session_id)
        return {"session_id": session_id, "bookings": sorted(held.bookings),
                "cases": held.cases}

    def delete_session(self, session_id: str) -> dict[str, Any]:
        with self.lock:
            held = self._session(session_id)
            del self.sessions[session_id]
            event("session_deleted", session=session_id)
            return {"session_id": session_id, "bookings": len(held.bookings)}

    def _session(self, session_id: str) -> Session:
        if session_id not in self.sessions:
            raise Refused("session_not_found", f"no session has the id {session_id!r}", 404)
        return self.sessions[session_id]

    # -- the back office ---------------------------------------------------------------------

    def add_booking(self, session_id: str, details: dict[str, Any]) -> dict[str, Any]:
        """Adds a booking to the session: ``details`` gives its passengers, its fare, its
        flights, each a scheduled flight's number and how many days from today it flies, how
        many hours ago it was booked, whether it has Trip Protection, how many of its first
        flights have been flown, and the last four digits of the card it was paid with. Its fare,
        and any Trip Protection, are paid when it was booked."""
        with self.lock:
            held = self._session(session_id)
            if details["fare"] not in self.fares:
                raise Refused("unknown_fare", f"no fare is {details['fare']!r}", 400)
            flights = [self._flight(held, one["number"],
                                    self.today + timedelta(days=one["days_from_now"]))
                       for one in details["flights"]]
            flown = details.get("flown", 0)
            if any(self._departs(one) > self.now for one in flights[:flown]) or any(
                    self._departs(one) <= self.now for one in flights[flown:]):
                raise Refused("flown", "the flights flown must be those that have left, and "
                              "only those", 400)
            booked_at = self.now - timedelta(hours=details["booked_hours_ago"])
            booking_id = held.next_id("B")
            booking = {"booking_id": booking_id,
                       "confirmation_code": confirmation_code(int(booking_id[1:])),
                       "fare": details["fare"], "status": "booked",
                       "booked_at": booked_at.isoformat(), "cancelled_at": None,
                       "insured": bool(details.get("insured")),
                       "card_last_four": details.get("card_last_four", "4417")}
            held.bookings[booking_id] = booking
            for one in details["passengers"]:
                passenger_id = held.next_id("P")
                held.passengers[passenger_id] = {"passenger_id": passenger_id,
                                                 "booking_id": booking_id,
                                                 "first_name": one["first_name"],
                                                 "last_name": one["last_name"]}
            for place, flight in enumerate(flights):
                fare = self.schedule[flight["number"]]["fares"][details["fare"]]
                self._segment(held, booking_id, flight["flight_id"], fare,
                              "flown" if place < flown else "booked")
            travellers = len(details["passengers"])
            self._pay(held, booking_id, "fare", sum(one["fare"] for one in self._segments(
                held, booking_id)) * travellers, booked_at)
            if booking["insured"]:
                self._pay(held, booking_id, "trip_protection",
                          self.figures["trip_protection_price"] * travellers, booked_at)
            event("booking_added", session=session_id, booking=booking_id)
            return Ledger(self, held).get_booking(booking_id)

    def disrupt(self, session_id: str, flight_id: str, details: dict[str, Any]) -> dict[str, Any]:
        """Cancels a flight, or moves its departure and arrival ``minutes_late`` minutes later,
        for ``cause``."""
        with self.lock:
            held = self._session(session_id)
            flight = Ledger(self, held)._flight_of(flight_id)
            if details["cause"] not in CAUSES:
                raise Refused("unknown_cause", f"no cause is {details['cause']!r}", 400)
            late = timedelta(minutes=details.get("minutes_late", 0))
            if not details["cancelled"] and not late:
                raise Refused("no_disruption", "a disruption cancels the flight or makes it "
                              "late", 400)
            flight["departure"] = (datetime.fromisoformat(flight["scheduled_departure"])
                                   + late).isoformat()
            flight["arrival"] = (datetime.fromisoformat(flight["scheduled_arrival"])
                                 + late).isoformat()
            flight["cause"] = details["cause"]
            status = self._status(flight)
            flight["status"] = ("cancelled" if details["cancelled"]
                                else "delayed" if status == "scheduled" else status)
            return Ledger(self, held).flight_view(flight)

    def records(self, session_id: str) -> dict[str, Any]:
        """The session's records, whole, with the airline's clock."""
        with self.lock:
            held = self._session(session_id)
            return {"now": self.now.isoformat(), "time_zone": str(self.zone),
                    "bookings": list(held.bookings.values()),
                    "passengers": list(held.passengers.values()),
                    "segments": list(held.segments.values()),
                    "flights": list(held.flights.values()),
                    "payments": list(held.payments.values()),
                    "refunds": list(held.refunds.values()),
                    "credits": list(held.credits.values()),
                    "bags": list(held.bags.values()),
                    "cases": held.cases}

    # -- the desk ----------------------------------------------------------------------------

    def call(self, session_id: str, name: str, arguments: dict[str, Any]) -> Any:
        """What the desk's tool ``name`` answers to ``arguments`` on the session's records."""
        with self.lock:
            return getattr(Ledger(self, self._session(session_id)), name)(**arguments)

    def transfer(self, session_id: str, summary: str) -> dict[str, Any]:
        """Hands the session's conversation to customer care, as a case."""
        with self.lock:
            held = self._session(session_id)
            case = {"case_id": held.next_id("CS"), "summary": summary,
                    "at": self.now.isoformat(), "conversation": []}
            held.cases.append(case)
            event("transferred_to_customer_care", session=session_id, case=case["case_id"])
            return {"transferred": True, "case_id": case["case_id"]}

    def record_conversation(self, session_id: str, transcript: list[dict[str, str]]) -> None:
        """Puts the whole conversation on the session's last case, for customer care."""
        with self.lock:
            self._session(session_id).cases[-1]["conversation"] = transcript

    # -- shared ------------------------------------------------------------------------------

    def _flight(self, held: Session, number: str, day: date) -> dict[str, Any]:
        """The record of the flight ``number`` on ``day``, made the first time it is named."""
        flight_id = f"{number}-{day:%Y%m%d}"
        if flight_id in held.flights:
            return held.flights[flight_id]
        if number not in self.schedule:
            raise Refused("unknown_flight", f"No flight has the number {number!r}.")
        planned = self.schedule[number]
        origin, destination = self.airports[planned["origin"]], self.airports[
            planned["destination"]]
        leaves = datetime.combine(day, time.fromisoformat(planned["departs"]),
                                  ZoneInfo(origin["time_zone"]))
        lands = (leaves + timedelta(minutes=planned["minutes"])).astimezone(
            ZoneInfo(destination["time_zone"]))
        flight = {"flight_id": flight_id, "number": number, "origin": planned["origin"],
                  "destination": planned["destination"],
                  "international": origin["country"] != destination["country"],
                  "scheduled_departure": leaves.isoformat(),
                  "scheduled_arrival": lands.isoformat(),
                  "departure": leaves.isoformat(), "arrival": lands.isoformat(),
                  "status": "scheduled", "cause": None}
        flight["status"] = self._status(flight)
        held.flights[flight_id] = flight
        return flight

    def _status(self, flight: dict[str, Any]) -> str:
        if datetime.fromisoformat(flight["arrival"]) <= self.now:
            return "arrived"
        if datetime.fromisoformat(flight["departure"]) <= self.now:
            return "departed"
        return "scheduled"

    def _departs(self, flight: dict[str, Any]) -> datetime:
        return datetime.fromisoformat(flight["departure"])

    def _segment(self, held: Session, booking_id: str, flight_id: str, fare: float, status: str,
                 replaces: str | None = None) -> dict[str, Any]:
        segment = {"segment_id": held.next_id("S"), "booking_id": booking_id,
                   "flight_id": flight_id, "status": status, "fare": money(fare),
                   "replaces": replaces}
        held.segments[segment["segment_id"]] = segment
        return segment

    def _segments(self, held: Session, booking_id: str) -> list[dict[str, Any]]:
        """The booking's segments, those a change replaced left out, in the order flown."""
        return sorted((one for one in held.segments.values()
                       if one["booking_id"] == booking_id and one["status"] != "changed"),
                      key=lambda one: held.flights[one["flight_id"]]["scheduled_departure"])

    def _pay(self, held: Session, booking_id: str, kind: str, amount: float,
             at: datetime | None = None) -> dict[str, Any]:
        payment = {"payment_id": held.next_id("PM"), "booking_id": booking_id, "kind": kind,
                   "amount": money(amount), "method": "card",
                   "made_at": (at or self.now).isoformat()}
        held.payments[payment["payment_id"]] = payment
        return payment


class Ledger:
    """The desk's tools on one session's records: each method has a tool's name, answers what
    `tools.py` declares and raises `Refused` where the airline refuses the call."""

    def __init__(self, operator: Operator, session: Session) -> None:
        self.operator, self.session = operator, session

    @property
    def figures(self) -> dict[str, int]:
        return self.operator.figures

    # -- the tools ---------------------------------------------------------------------------

    def look_up_booking(self, confirmation_code: str, last_name: str) -> dict[str, Any]:
        code, name = confirmation_code.strip().upper(), last_name.strip().casefold()
        for booking in self.session.bookings.values():
            if booking["confirmation_code"] != code:
                continue
            for passenger in self._passengers(booking["booking_id"]):
                if passenger["last_name"].casefold() == name:
                    return {"booking_id": booking["booking_id"],
                            "passenger_id": passenger["passenger_id"],
                            "first_name": passenger["first_name"],
                            "last_name": passenger["last_name"]}
        raise Refused("no_match", "No booking has that confirmation code and a passenger with "
                      "that last name.")

    def get_booking(self, booking_id: str) -> dict[str, Any]:
        booking = self._booking(booking_id)
        fare = self.operator.fares[booking["fare"]]
        return {"booking_id": booking_id, "confirmation_code": booking["confirmation_code"],
                "fare": booking["fare"], "fare_name": fare["name"],
                "status": booking["status"], "booked_at": booking["booked_at"],
                "cancelled_at": booking["cancelled_at"],
                "trip_protection": booking["insured"],
                "card_last_four": booking["card_last_four"],
                "passengers": [{key: one[key] for key in ("passenger_id", "first_name",
                                                          "last_name")}
                               for one in self._passengers(booking_id)],
                "segments": [self.segment_view(one) for one in self._current(booking_id)],
                "bags": [{key: one[key] for key in ("bag_id", "passenger_id", "segment_id",
                                                    "fee")}
                         for one in self.session.bags.values()
                         if one["booking_id"] == booking_id],
                "paid": self._paid(booking_id),
                "refunded": money(sum(one["amount"] for one in self.session.refunds.values()
                                      if one["booking_id"] == booking_id)),
                "credits": [self.credit_view(one) for one in self.session.credits.values()
                            if one["booking_id"] == booking_id]}

    def get_flight_status(self, flight_id: str) -> dict[str, Any]:
        return self.flight_view(self._flight_of(flight_id))

    def search_flights(self, origin: str, destination: str, date: str) -> dict[str, Any]:
        day = _day(date)
        latest = self.operator.today + timedelta(days=self.figures["days_bookable"])
        if not self.operator.today <= day <= latest:
            raise Refused("search_date", f"Flights can be searched from today to "
                          f"{latest.isoformat()}.")
        found = []
        for number, planned in self.operator.schedule.items():
            if (planned["origin"], planned["destination"]) != (origin.upper(),
                                                              destination.upper()):
                continue
            flight = self.operator._flight(self.session, number, day)
            found.append({"flight": self.flight_view(flight), "fares": planned["fares"]})
        return {"flights": sorted(found, key=lambda one: one["flight"]["departure"])}

    def cancel_booking(self, booking_id: str, reason: str, refund_as: str) -> dict[str, Any]:
        booking = self._active(booking_id)
        self._check_not_flown(booking)
        if reason not in REASONS:
            raise Refused("unknown_reason", f"The reason must be one of {list(REASONS)}.")
        owed, form = self._cancel_terms(booking, reason)
        if form == "travel_credit" and refund_as == "original_payment":
            raise Refused("credit_only", f"A cancelled {self._fare_name(booking)} fare's value "
                          "is kept as a travel credit; it can't be refunded to the card.")
        took = "travel_credit" if refund_as == "travel_credit" and owed else form
        booking["status"], booking["cancelled_at"] = "cancelled", self.operator.now.isoformat()
        for segment in self._current(booking_id):
            segment["status"] = "cancelled"
        refund = credit = None
        if owed and took == "refund":
            refund = {"refund_id": self.session.next_id("R"), "booking_id": booking_id,
                      "amount": money(owed),
                      "to": f"card ending {booking['card_last_four']}",
                      "made_at": self.operator.now.isoformat()}
            self.session.refunds[refund["refund_id"]] = refund
        elif owed:
            credit = self._credit(booking_id, None, None, "travel_credit", owed)
        event("booking_cancelled", session=self.session.session_id, booking=booking_id,
              refunded=money(owed) if refund else 0.0)
        return {"booking_id": booking_id, "cancelled_at": booking["cancelled_at"],
                "refunded": refund["amount"] if refund else 0.0,
                "refunded_to": refund["to"] if refund else None,
                "credit": self.credit_view(credit) if credit else None}

    def change_flights(self, booking_id: str, changes: list[dict[str, Any]]) -> dict[str, Any]:
        booking = self._active(booking_id)
        disrupted = self._disrupted(booking)
        if not disrupted:
            self._check_changeable(booking)
        if not changes:
            raise Refused("no_changes", "Name each segment to change and its new flight.")
        current = {one["segment_id"]: one for one in self._current(booking_id)}
        pairs = []
        for change in changes:
            old = current.get(change["segment_id"])
            if old is None:
                raise Refused("segment_not_found", f"Booking {booking['confirmation_code']} "
                              f"has no flight segment {change['segment_id']!r}.")
            self._check_segment_not_flown(old)
            new = self._flight_of(change["flight_id"])
            was = self.session.flights[old["flight_id"]]
            if (new["origin"], new["destination"]) != (was["origin"], was["destination"]):
                raise Refused("different_route", f"{new['number']} doesn't fly "
                              f"{was['origin']} to {was['destination']}.")
            if new["status"] != "scheduled" and new["status"] != "delayed":
                raise Refused("flight_unavailable", f"{new['number']} on "
                              f"{new['flight_id'][-8:]} is {new['status']}.")
            if new["flight_id"] == old["flight_id"]:
                raise Refused("same_flight", "The booking is already on that flight.")
            pairs.append((old, new))
        travellers = len(self._passengers(booking_id))
        fares = [(old, new, self.operator.schedule[new["number"]]["fares"][booking["fare"]])
                 for old, new in pairs]
        difference = self._change_charge(booking, sum(fare - old["fare"]
                                                      for old, _new, fare in fares) * travellers,
                                         disrupted)
        fee = 0 if disrupted else self.figures["change_fee"] * travellers
        for old, new, fare in fares:
            old["status"] = "changed"
            self.operator._segment(self.session, booking_id, new["flight_id"], fare, "booked",
                                   old["segment_id"])
        if difference:
            self.operator._pay(self.session, booking_id, "fare_difference", difference)
        if fee:
            self.operator._pay(self.session, booking_id, "change_fee", fee)
        event("flights_changed", session=self.session.session_id, booking=booking_id,
              charged=money(difference + fee))
        return {"booking_id": booking_id,
                "segments": [self.segment_view(one) for one in self._current(booking_id)],
                "fare_difference": money(difference), "change_fee": money(fee),
                "charged_to": f"card ending {booking['card_last_four']}"
                if difference or fee else None}

    def add_checked_bags(self, booking_id: str, passenger_id: str, bags: int) -> dict[str, Any]:
        booking = self._active(booking_id)
        if passenger_id not in {one["passenger_id"] for one in self._passengers(booking_id)}:
            raise Refused("passenger_not_found", f"Booking {booking['confirmation_code']} has no "
                          f"passenger {passenger_id!r}.")
        ahead = [one for one in self._current(booking_id) if one["status"] == "booked"]
        most = self.figures["most_bags"]
        free = self.operator.fares[booking["fare"]]["free_bags"]
        added = []
        for segment in ahead:
            checked = [one for one in self.session.bags.values()
                       if (one["passenger_id"], one["segment_id"]) == (passenger_id,
                                                                       segment["segment_id"])]
            if not 1 <= bags <= most - len(checked):
                raise Refused("bags", f"A passenger can check {most} bags on a flight; "
                              f"{len(checked)} are checked on {segment['segment_id']}.")
            for place in range(len(checked), len(checked) + bags):
                bag = {"bag_id": self.session.next_id("BG"), "booking_id": booking_id,
                       "passenger_id": passenger_id, "segment_id": segment["segment_id"],
                       "fee": money(self._bag_fee(free, place)),
                       "added_at": self.operator.now.isoformat()}
                self.session.bags[bag["bag_id"]] = bag
                added.append(bag)
        total = money(sum(one["fee"] for one in added))
        if total:
            self.operator._pay(self.session, booking_id, "bag", total)
        event("bags_added", session=self.session.session_id, booking=booking_id, fee=total)
        return {"bags": [{key: one[key] for key in ("bag_id", "segment_id", "fee")}
                         for one in added], "total_fee": total,
                "charged_to": f"card ending {booking['card_last_four']}" if total else None}

    def issue_compensation(self, passenger_id: str, flight_id: str) -> dict[str, Any]:
        passenger = self._passenger(passenger_id)
        flight = self._flight_of(flight_id)
        if not any((one["booking_id"], one["flight_id"]) == (passenger["booking_id"], flight_id)
                   for one in self.session.segments.values()):
            raise Refused("not_on_flight", f"{passenger['first_name']} "
                          f"{passenger['last_name']} wasn't booked on {flight['number']}.")
        amount = self._compensation(flight)
        if any((one["passenger_id"], one["flight_id"], one["kind"]) == (
                passenger_id, flight_id, "compensation")
               for one in self.session.credits.values()):
            raise Refused("already_compensated", f"{passenger['first_name']} was already "
                          f"compensated for {flight['number']}.")
        credit = self._credit(passenger["booking_id"], passenger_id, flight_id, "compensation",
                              amount)
        return self.credit_view(credit)

    # -- the checks --------------------------------------------------------------------------

    def _check_not_flown(self, booking: dict[str, Any]) -> None:
        if any(one["status"] == "flown" for one in self._current(booking["booking_id"])):
            raise Refused("flown", f"A flight of booking {booking['confirmation_code']} has "
                          "been flown; customer care handles cancelling a trip already started.")

    def _check_segment_not_flown(self, segment: dict[str, Any]) -> None:
        if segment["status"] == "flown":
            raise Refused("segment_flown", f"Flight segment {segment['segment_id']} has been "
                          "flown; only flights still to come can be changed.")

    def _free_window(self, booking: dict[str, Any]) -> bool:
        """Whether the booking was made in the last 24 hours, at least 7 days before its first
        flight."""
        booked = datetime.fromisoformat(booking["booked_at"])
        first = min(datetime.fromisoformat(self.session.flights[one["flight_id"]][
            "scheduled_departure"]) for one in self._current(booking["booking_id"]))
        soon = self.operator.now - booked <= timedelta(hours=self.figures["free_cancel_hours"])
        early = first - booked >= timedelta(days=self.figures["free_cancel_days_before"])
        return soon and early

    def _disrupted(self, booking: dict[str, Any]) -> bool:
        """Whether a flight of the booking not yet flown was cancelled, or leaves or arrives 3
        hours or more from when it was booked, 6 on an international flight."""
        for segment in self._current(booking["booking_id"]):
            flight = self.session.flights[segment["flight_id"]]
            hours = self.figures["significant_change_hours_international" if flight[
                "international"] else "significant_change_hours"]
            moved = max(abs(datetime.fromisoformat(flight["departure"]) - datetime.fromisoformat(
                flight["scheduled_departure"])), datetime.fromisoformat(flight["arrival"])
                - datetime.fromisoformat(flight["scheduled_arrival"]))
            if segment["status"] != "flown" and (flight["status"] == "cancelled"
                                                 or moved >= timedelta(hours=hours)):
                return True
        return False

    def _cancel_terms(self, booking: dict[str, Any], reason: str) -> tuple[float, str]:
        """What a cancellation gives back, and in what form, ``refund`` or ``travel_credit``."""
        paid = self._paid(booking["booking_id"])
        covered = booking["insured"] and reason in self.operator.covered_reasons
        if self._free_window(booking) or self._disrupted(booking) or covered:
            return paid, "refund"
        fee = self.figures["cancel_fee"] * len(self._passengers(booking["booking_id"]))
        given = self.operator.fares[booking["fare"]]["cancelled"]
        if given == "nothing":
            return 0.0, "nothing"
        return money(max(paid - fee, 0)), "refund" if given == "refund" else "travel_credit"

    def _check_changeable(self, booking: dict[str, Any]) -> None:
        if not self.operator.fares[booking["fare"]]["changeable"]:
            raise Refused("not_changeable", f"A {self._fare_name(booking)} fare can't be "
                          "changed.")

    def _change_charge(self, booking: dict[str, Any], difference: float,
                       disrupted: bool) -> float:
        """What the passenger pays of a change's fare difference: any rise, and nothing where
        the airline disrupted the booking."""
        return 0.0 if disrupted else money(max(difference, 0))

    def _bag_fee(self, free: int, place: int) -> float:
        """The fee of a passenger's bag at ``place`` on a flight, counting from 0."""
        fees = self.operator.bag_fees
        return 0 if place < free else fees[min(place - free, len(fees) - 1)]

    def _compensation(self, flight: dict[str, Any]) -> float:
        """What each passenger on ``flight`` is owed; refused where nothing is."""
        late = datetime.fromisoformat(flight["arrival"]) - datetime.fromisoformat(
            flight["scheduled_arrival"])
        hours = self.figures["compensation_delay_hours"]
        if flight["status"] != "cancelled" and late < timedelta(hours=hours):
            raise Refused("not_disrupted", f"{flight['number']} wasn't cancelled and arrived "
                          f"less than {hours} hours late.")
        self._check_compensated_cause(flight)
        return self.figures["compensation_cancelled" if flight["status"] == "cancelled"
                            else "compensation_delayed"]

    def _check_compensated_cause(self, flight: dict[str, Any]) -> None:
        if flight["cause"] not in self.operator.compensated_causes:
            raise Refused("cause_not_compensated", f"{flight['number']} was disrupted by "
                          f"{flight['cause'].replace('_', ' ')}, for which Pinecrest gives no "
                          "compensation.")

    # -- the records -------------------------------------------------------------------------

    def _credit(self, booking_id: str, passenger_id: str | None, flight_id: str | None,
                kind: str, amount: float) -> dict[str, Any]:
        expires = add_months(self.operator.today, self.figures["credit_valid_months"])
        credit = {"credit_id": self.session.next_id("TC"), "booking_id": booking_id,
                  "passenger_id": passenger_id, "flight_id": flight_id, "kind": kind,
                  "amount": money(amount), "expires_on": expires.isoformat(),
                  "made_at": self.operator.now.isoformat()}
        self.session.credits[credit["credit_id"]] = credit
        event("credit_issued", session=self.session.session_id, credit=credit["credit_id"],
              kind=kind, amount=credit["amount"])
        return credit

    def _paid(self, booking_id: str) -> float:
        return money(sum(one["amount"] for one in self.session.payments.values()
                         if one["booking_id"] == booking_id))

    def _fare_name(self, booking: dict[str, Any]) -> str:
        return self.operator.fares[booking["fare"]]["name"]

    def flight_view(self, flight: dict[str, Any]) -> dict[str, Any]:
        return {key: flight[key] for key in (
            "flight_id", "number", "origin", "destination", "scheduled_departure",
            "scheduled_arrival", "departure", "arrival", "status", "cause")}

    def segment_view(self, segment: dict[str, Any]) -> dict[str, Any]:
        return {"segment_id": segment["segment_id"], "status": segment["status"],
                "fare": segment["fare"],
                "flight": self.flight_view(self.session.flights[segment["flight_id"]])}

    def credit_view(self, credit: dict[str, Any]) -> dict[str, Any]:
        return {key: credit[key] for key in ("credit_id", "kind", "amount", "expires_on")}

    def _booking(self, booking_id: str) -> dict[str, Any]:
        if booking_id not in self.session.bookings:
            raise Refused("booking_not_found", f"No booking has the ID {booking_id!r}.")
        return self.session.bookings[booking_id]

    def _active(self, booking_id: str) -> dict[str, Any]:
        booking = self._booking(booking_id)
        if booking["status"] != "booked":
            raise Refused("booking_cancelled", f"Booking {booking['confirmation_code']} is "
                          "cancelled.")
        return booking

    def _passengers(self, booking_id: str) -> list[dict[str, Any]]:
        return [one for one in self.session.passengers.values()
                if one["booking_id"] == booking_id]

    def _passenger(self, passenger_id: str) -> dict[str, Any]:
        if passenger_id not in self.session.passengers:
            raise Refused("passenger_not_found", f"No passenger has the ID {passenger_id!r}.")
        return self.session.passengers[passenger_id]

    def _current(self, booking_id: str) -> list[dict[str, Any]]:
        return self.operator._segments(self.session, booking_id)

    def _flight_of(self, flight_id: str) -> dict[str, Any]:
        """The flight with ``flight_id``, such as PC210-20260506, its record made where it is
        on the schedule and the session holds none yet."""
        if flight_id in self.session.flights:
            return self.session.flights[flight_id]
        number, _, day = flight_id.partition("-")
        try:
            flies = datetime.strptime(day, "%Y%m%d").date()
        except ValueError:
            raise Refused("flight_not_found", f"No flight has the ID {flight_id!r}.") from None
        if number not in self.operator.schedule:
            raise Refused("flight_not_found", f"No flight has the ID {flight_id!r}.")
        return self.operator._flight(self.session, number, flies)


def _day(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise Refused("search_date", "A date is written as YYYY-MM-DD.") from None


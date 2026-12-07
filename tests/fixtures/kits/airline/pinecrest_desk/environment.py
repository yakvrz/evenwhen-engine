"""The airline's records, and the test data each conversation starts from: a session of its own
in the airline's back office for the passenger the conversation is about, the booking a scenario
makes with its flights, payments and any Trip Protection, the cancellations and delays a scenario
puts on those flights, and the records read back. Each call goes to the back office.

The rules read the records in the shape `RECORDS` gives them, which `snapshot` maps the back
office's bookings, passengers, segments, flights, payments, refunds, credits and bags to."""

import json
import os
import urllib.parse
import urllib.request


def _text(**more):
    return {"type": "string", **more}


def _number():
    return {"type": "number"}


def _flag():
    return {"type": "boolean"}


def _nullable(schema):
    return {**schema, "type": [schema["type"], "null"]}


def _object(title=None, **properties):
    schema = {"type": "object", "properties": properties, "required": list(properties)}
    return {**schema, "title": title} if title else schema


def _keyed(key, item):
    return {"type": "array", "key": key, "items": item}


FARES = ["basic", "standard", "flex"]
SEGMENT_STATUSES = ["booked", "flown", "changed", "cancelled"]
FLIGHT_STATUSES = ["scheduled", "delayed", "cancelled", "departed", "arrived"]
PAYMENT_KINDS = ["fare", "fare_difference", "change_fee", "bag", "trip_protection"]
CREDIT_KINDS = ["travel_credit", "compensation"]

RECORDS = _object(
    now=_text(format="date-time"),
    bookings=_keyed(
        "booking_id",
        _object(
            "booking",
            booking_id=_text(),
            confirmation_code=_text(),
            fare=_text(enum=FARES),
            status=_text(),
            booked_at=_text(format="date-time"),
            insured=_flag(),
            cancelled_at=_nullable(_text(format="date-time")),
        ),
    ),
    passengers=_keyed(
        "passenger_id",
        _object(
            "passenger on a booking",
            passenger_id=_text(),
            booking_id=_text(),
            first_name=_text(),
            last_name=_text(),
        ),
    ),
    segments=_keyed(
        "segment_id",
        _object(
            "flight segment",
            segment_id=_text(),
            booking_id=_text(),
            flight_id=_text(),
            status=_text(enum=SEGMENT_STATUSES),
            fare=_number(),
            replaces=_nullable(_text()),
        ),
    ),
    flights=_keyed(
        "flight_id",
        _object(
            "flight",
            flight_id=_text(),
            number=_text(),
            origin=_text(),
            destination=_text(),
            international=_flag(),
            scheduled_departure=_text(format="date-time"),
            scheduled_arrival=_text(format="date-time"),
            departure=_text(format="date-time"),
            arrival=_text(format="date-time"),
            status=_text(enum=FLIGHT_STATUSES),
            cause=_nullable(_text()),
        ),
    ),
    payments=_keyed(
        "payment_id",
        _object(
            "payment",
            payment_id=_text(),
            booking_id=_text(),
            kind=_text(enum=PAYMENT_KINDS),
            amount=_number(),
            made_at=_text(format="date-time"),
        ),
    ),
    refunds=_keyed(
        "refund_id",
        _object(
            "refund to the original form of payment",
            refund_id=_text(),
            booking_id=_text(),
            amount=_number(),
            made_at=_text(format="date-time"),
        ),
    ),
    credits=_keyed(
        "credit_id",
        _object(
            "travel credit",
            credit_id=_text(),
            booking_id=_text(),
            passenger_id=_nullable(_text()),
            flight_id=_nullable(_text()),
            kind=_text(enum=CREDIT_KINDS),
            amount=_number(),
            made_at=_text(format="date-time"),
        ),
    ),
    bags=_keyed(
        "bag_id",
        _object(
            "checked bag",
            bag_id=_text(),
            booking_id=_text(),
            passenger_id=_text(),
            segment_id=_text(),
            fee=_number(),
            added_at=_text(format="date-time"),
        ),
    ),
)

#: The passenger each conversation is about.
PASSENGER = {"first_name": "Morgan", "last_name": "Reyes"}
#: The airline's hub, and its morning flight to each city and back.
ROUTES = {"SEA": ("PC210", "PC211"), "PHX": ("PC330", "PC331"), "YVR": ("PC610", "PC611")}


def create_account(session_id, seed):
    """A new session ``session_id`` in the airline's back office, which the conversation's desk
    acts on alone, for the passenger `PASSENGER` names, with no booking yet."""
    _back_office("POST", "/sessions", {"session_id": session_id})
    return {"session_id": session_id, **PASSENGER}


def book(account, fare="standard", days_ahead=21, nights=4, booked_hours_ago=240, insured=False,
         flown=0, companions=(), international=False):
    """A round trip for the passenger and ``companions``, each a first name, from Denver to
    Seattle, or to Vancouver where ``international``, on the morning flights, leaving
    ``days_ahead`` days from now (a negative number for a trip already started) and coming back
    ``nights`` nights later, on ``fare``, booked ``booked_hours_ago`` hours ago and paid by card,
    with Trip Protection where ``insured``; its first ``flown`` flights already flown. Answers the
    booking as the desk reads it: its ID, confirmation code, passengers and segments, each with
    its flight."""
    out, back = ROUTES["YVR" if international else "SEA"]
    passengers = [PASSENGER, *({"first_name": one, "last_name": PASSENGER["last_name"]}
                               for one in companions)]
    return _back_office(
        "POST",
        _path(account["session_id"], "bookings"),
        {
            "passengers": passengers,
            "fare": fare,
            "flights": [
                {"number": out, "days_from_now": days_ahead},
                {"number": back, "days_from_now": days_ahead + nights},
            ],
            "booked_hours_ago": booked_hours_ago,
            "insured": insured,
            "flown": flown,
        },
    )


def disrupt(account, booking, segment=0, cancelled=False, hours_late=0, cause="crew"):
    """The flight of the booking's segment at ``segment``, counting from 0, cancelled, or leaving
    and arriving ``hours_late`` hours later than booked, for ``cause``."""
    flight = booking["segments"][segment]["flight"]["flight_id"]
    return _back_office(
        "POST",
        _path(account["session_id"], "flights", flight, "disruption"),
        {"cancelled": cancelled, "minutes_late": round(hours_late * 60), "cause": cause},
    )


def snapshot(account):
    """The records as the back office holds them now: the airline's clock, and the session's
    bookings with their passengers, segments and their flights, payments, refunds, credits and
    bags."""
    held = _back_office("GET", _path(account["session_id"], "records"))
    return {
        "now": held["now"],
        "bookings": [_pick(one, "booking_id", "confirmation_code", "fare", "status", "booked_at",
                           "insured", "cancelled_at") for one in held["bookings"]],
        "passengers": [_pick(one, "passenger_id", "booking_id", "first_name", "last_name")
                       for one in held["passengers"]],
        "segments": [_pick(one, "segment_id", "booking_id", "flight_id", "status", "fare",
                           "replaces") for one in held["segments"]],
        "flights": [_pick(one, "flight_id", "number", "origin", "destination", "international",
                          "scheduled_departure", "scheduled_arrival", "departure", "arrival",
                          "status", "cause") for one in held["flights"]],
        "payments": [_pick(one, "payment_id", "booking_id", "kind", "amount", "made_at")
                     for one in held["payments"]],
        "refunds": [_pick(one, "refund_id", "booking_id", "amount", "made_at")
                    for one in held["refunds"]],
        "credits": [_pick(one, "credit_id", "booking_id", "passenger_id", "flight_id", "kind",
                          "amount", "made_at") for one in held["credits"]],
        "bags": [_pick(one, "bag_id", "booking_id", "passenger_id", "segment_id", "fee",
                       "added_at") for one in held["bags"]],
    }


def delete_account(account):
    """The conversation's session, and everything made in it, deleted from the back office
    once its records have been read for the last time."""
    _back_office("DELETE", _path(account["session_id"]))


def _pick(record, *fields):
    return {field: record[field] for field in fields}


def _path(session_id, *rest):
    """The back office's path of the session and ``rest``, each part quoted."""
    parts = (session_id, *rest)
    return "/".join(["/sessions", *(urllib.parse.quote(part, safe="") for part in parts)])


def _back_office(method, path, body=None):
    sent = urllib.request.Request(
        f"{os.environ['AIRLINE_ADMIN_URL']}{path}",
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {os.environ['AIRLINE_ADMIN_TOKEN']}",
        },
    )
    with urllib.request.urlopen(sent, timeout=30) as answered:
        return json.load(answered)

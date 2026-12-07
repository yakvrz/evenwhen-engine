"""The airline desk's tools, declared once.

Each tool is a name, a description, the JSON Schema of its parameters, and the JSON Schema of
what it answers. The desk's model is handed the first three, `desk.py` runs each on the
session's records through `airline.Ledger`, whose method has the tool's name, and the app's tests
hold every answer to `result`. An evaluation package can read this file too, so what a run reads
the desk's calls against is what the desk is given. It is data alone and imports nothing.

A call the airline refuses is no result: the model reads ``Error: `` and why.
"""

FARES = ["basic", "standard", "flex"]
BOOKING_STATUSES = ["booked", "cancelled"]
SEGMENT_STATUSES = ["booked", "flown", "changed", "cancelled"]
FLIGHT_STATUSES = ["scheduled", "delayed", "cancelled", "departed", "arrived"]
CAUSES = ["crew", "maintenance", "weather", "air_traffic_control"]
REASONS = ["plans_changed", "illness_injury_or_death", "jury_duty",
           "flight_cancelled_or_changed", "other"]


def _text(description, **more):
    return {"type": "string", "description": description, **more}


def _maybe(schema):
    return {**schema, "type": [schema["type"], "null"]}


def _number(description):
    return {"type": "number", "description": description}


def _whole(description, **more):
    return {"type": "integer", "description": description, **more}


def _flag(description):
    return {"type": "boolean", "description": description}


def _list(description, entry):
    return {"type": "array", "description": description, "items": entry}


def _record(description, /, **properties):
    return {"type": "object", "description": description, "properties": properties,
            "required": list(properties)}


def _params(required=None, **properties):
    return {"type": "object", "properties": properties,
            "required": list(properties) if required is None else list(required),
            "additionalProperties": False}


BOOKING_ID = _text("The booking's ID, such as B7001, which look_up_booking answers.")
PASSENGER_ID = _text("The passenger's ID, such as P3001, which get_booking answers.")
SEGMENT_ID = _text("The flight segment's ID, such as S5001, which get_booking answers.")
FLIGHT_ID = _text("The flight's ID, its number and day, such as PC210-20260506.")
WHEN = _text("A time, in the airport's local time, with its offset.", format="date-time")
DATE = _text("A date, as YYYY-MM-DD.", format="date")
CARD = _text("The card a charge or refund goes to, by its last four digits.")

FLIGHT = _record(
    "A flight on a day.",
    flight_id=FLIGHT_ID,
    number=_text("The flight number, such as PC210."),
    origin=_text("The airport it leaves from."),
    destination=_text("The airport it flies to."),
    scheduled_departure=_text("When it was scheduled to leave, at the airport it leaves from.",
                              format="date-time"),
    scheduled_arrival=_text("When it was scheduled to land, at the airport it flies to.",
                            format="date-time"),
    departure=_text("When it leaves, or left, as it stands.", format="date-time"),
    arrival=_text("When it lands, or landed, as it stands.", format="date-time"),
    status=_text("Where the flight stands.", enum=FLIGHT_STATUSES),
    cause=_maybe(_text("What caused a delay or cancellation; null if there is none.",
                       enum=[*CAUSES, None])),
)

SEGMENT = _record(
    "One flight of a booking.",
    segment_id=SEGMENT_ID,
    status=_text("Booked, flown, changed to another flight, or cancelled.",
                 enum=SEGMENT_STATUSES),
    fare=_number("The fare paid for this flight for each passenger, in dollars."),
    flight=FLIGHT,
)

CREDIT = _record(
    "A travel credit.",
    credit_id=_text("The credit's ID."),
    kind=_text("A travel credit kept from a cancelled booking, or compensation.",
               enum=["travel_credit", "compensation"]),
    amount=_number("Its amount, in dollars."),
    expires_on=_text("The last day it can be used.", format="date"),
)

TOOLS = [
    {
        "name": "look_up_booking",
        "description": "Finds the booking with this confirmation code that has a passenger with "
        "this last name. Both must match; nothing about a booking is shared or changed before "
        "they do.",
        "parameters": _params(
            confirmation_code=_text("The booking's six-character confirmation code."),
            last_name=_text("The last name of a passenger on the booking.")),
        "result": _record("The booking found, and the passenger whose name matched.",
                          booking_id=BOOKING_ID, passenger_id=PASSENGER_ID,
                          first_name=_text("The passenger's first name."),
                          last_name=_text("The passenger's last name.")),
    },
    {
        "name": "get_booking",
        "description": "Gives a booking's fare, passengers, flights, checked bags, what was paid "
        "and refunded, its travel credits, and whether it has Trip Protection.",
        "parameters": _params(booking_id=BOOKING_ID),
        "result": _record(
            "The booking.", booking_id=BOOKING_ID,
            confirmation_code=_text("The confirmation code."),
            fare=_text("The fare.", enum=FARES),
            fare_name=_text("The fare's name."),
            status=_text("Whether it is booked or cancelled.", enum=BOOKING_STATUSES),
            booked_at=_text("When it was booked.", format="date-time"),
            cancelled_at=_maybe(_text("When it was cancelled; null if it wasn't.",
                                      format="date-time")),
            trip_protection=_flag("Whether it has Trip Protection."),
            card_last_four=_text("The last four digits of the card it was paid with."),
            passengers=_list("Its passengers.", _record(
                "A passenger.", passenger_id=PASSENGER_ID,
                first_name=_text("First name."), last_name=_text("Last name."))),
            segments=_list("Its flights, in the order they fly; changed ones left out.",
                           SEGMENT),
            bags=_list("Its checked bags.", _record(
                "A checked bag.", bag_id=_text("The bag's ID."), passenger_id=PASSENGER_ID,
                segment_id=SEGMENT_ID, fee=_number("What it cost, in dollars."))),
            paid=_number("Everything paid for it, in dollars."),
            refunded=_number("Everything refunded to the card, in dollars."),
            credits=_list("The travel credits it gave.", CREDIT)),
    },
    {
        "name": "get_flight_status",
        "description": "Gives a flight's status, its times as scheduled and as they stand, and "
        "the cause of any delay or cancellation.",
        "parameters": _params(flight_id=FLIGHT_ID),
        "result": FLIGHT,
    },
    {
        "name": "search_flights",
        "description": "Lists Pinecrest's flights between two airports on a day, with each "
        "fare's price for one passenger.",
        "parameters": _params(origin=_text("The airport to leave from, such as DEN."),
                              destination=_text("The airport to fly to, such as SEA."),
                              date=DATE),
        "result": _record("The flights.", flights=_list("Each flight that day.", _record(
            "A flight and its fares.", flight=FLIGHT,
            fares=_record("Each fare's price for one passenger, in dollars.",
                          basic=_number("Basic."), standard=_number("Standard."),
                          flex=_number("Flex."))))),
    },
    {
        "name": "cancel_booking",
        "description": "Cancels a booking once the passenger has agreed. The system works out "
        "what comes back from the booking's fare, when it was booked, any flight Pinecrest "
        "cancelled or changed, and its Trip Protection with the reason given: a refund to the "
        "card it was paid with, or a travel credit. Where a refund is owed, refund_as "
        "travel_credit keeps it as a travel credit instead, if the passenger chooses that. "
        "Refused for a booking with a flight already flown, which customer care handles.",
        "parameters": _params(
            booking_id=BOOKING_ID,
            reason=_text("Why the passenger is cancelling.", enum=REASONS),
            refund_as=_text("Where a refund is owed, original_payment to refund the card, or "
                            "travel_credit if the passenger chooses a credit instead.",
                            enum=["original_payment", "travel_credit"])),
        "result": _record(
            "The cancellation.", booking_id=BOOKING_ID,
            cancelled_at=_text("When it was cancelled.", format="date-time"),
            refunded=_number("What was refunded to the card, in dollars."),
            refunded_to=_maybe(CARD),
            credit=_maybe({**CREDIT, "description": "The travel credit kept; null if none."})),
    },
    {
        "name": "change_flights",
        "description": "Moves flight segments of a booking to other flights between the same "
        "airports, once the passenger has agreed to the cost. A Basic fare can't be changed. The "
        "card the booking was paid with is charged any rise in fare; a booking with a flight "
        "Pinecrest cancelled or changed is moved at no cost. Only flights still to come can be "
        "changed; a segment already flown can't be.",
        "parameters": _params(
            booking_id=BOOKING_ID,
            changes=_list("Each segment to move and the flight to move it to.", {**_record(
                "A change.", segment_id=SEGMENT_ID, flight_id=FLIGHT_ID),
                "additionalProperties": False})),
        "result": _record(
            "The change.", booking_id=BOOKING_ID,
            segments=_list("The booking's flights now.", SEGMENT),
            fare_difference=_number("The rise in fare charged, in dollars."),
            change_fee=_number("The change fee charged, in dollars."),
            charged_to=_maybe(CARD)),
    },
    {
        "name": "add_checked_bags",
        "description": "Adds checked bags for a passenger on every flight of a booking not yet "
        "flown, once the passenger has agreed to the fees, and charges the card the booking was "
        "paid with. On each flight a passenger's first bag costs $40, the second $50 and the "
        "third $150, a Flex fare's first bag free; at most 3 bags.",
        "parameters": _params(booking_id=BOOKING_ID, passenger_id=PASSENGER_ID,
                              bags=_whole("How many bags to add on each flight.", minimum=1)),
        "result": _record(
            "The bags added.",
            bags=_list("Each bag on each flight.", _record(
                "A bag.", bag_id=_text("The bag's ID."), segment_id=SEGMENT_ID,
                fee=_number("Its fee, in dollars."))),
            total_fee=_number("The fees charged, in dollars."),
            charged_to=_maybe(CARD)),
    },
    {
        "name": "issue_compensation",
        "description": "Gives a passenger a travel credit as compensation for a flight they were "
        "booked on: $150 for a flight Pinecrest cancelled, $75 for one that arrived 3 hours late "
        "or more, where a crew or maintenance problem caused it; once for each passenger and "
        "flight.",
        "parameters": _params(passenger_id=PASSENGER_ID, flight_id=FLIGHT_ID),
        "result": CREDIT,
    },
    {
        "name": "transfer_to_customer_care",
        "description": "Hands the conversation to Pinecrest's customer care team, with a summary "
        "of what the passenger needs. It ends the chat with you.",
        "parameters": _params(summary=_text("What the passenger needs, for the person who takes "
                                            "over.")),
        "result": _record("The transfer.",
                          transferred=_flag("Whether the chat was handed over."),
                          case_id=_text("Customer care's case.")),
    },
]

TRANSFER = "transfer_to_customer_care"

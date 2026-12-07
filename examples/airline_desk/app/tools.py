"""The support agent's tools, declared once.

Each tool is a name, a description, the JSON Schema of its parameters, and the
JSON Schema of what it answers. The agent's model is handed the first three,
`desk.py` binds each name to the booking system call that does the work, and
the app's tests hold every answer to `result`. No tool names a customer: the
conversation comes with the signed-in customer's account, and `desk.py` runs
every call on it. The evaluation package reads this file too, so what a run
reads the agent's actions against is what the agent is given. It is data
alone and imports nothing, so anything can read it.

Every tool answers a JSON object. A call the booking system refuses answers
``{"error": {"code", "message"}}`` alone, and every result schema admits it.
"""

CABINS = ["basic_economy", "economy", "business"]
STATUSES = ["available", "on time", "delayed", "flying", "landed", "cancelled"]
CANCELLATION_REASONS = ["change_of_plans", "airline_cancelled_flight", "health", "weather",
                        "other"]


def _text(description, **more):
    return {"type": "string", "description": description, **more}


def _date(description):
    return _text(f"{description}, as YYYY-MM-DD.", format="date")


def _whole(description, **more):
    return {"type": "integer", "description": description, **more}


def _number(description, **more):
    return {"type": "number", "description": description, **more}


def _flag(description):
    return {"type": "boolean", "description": description}


def _list(description, entry, **more):
    return {"type": "array", "description": description, "items": entry, **more}


def _record(description, required=(), **properties):
    record = {"type": "object", "description": description, "properties": properties,
              "additionalProperties": False}
    if required:
        record["required"] = list(required)
    return record


def _params(required, **properties):
    return {"type": "object", "properties": properties, "required": list(required),
            "additionalProperties": False}


ERROR = _record("Present only where the call was refused, and then alone: why.",
                ["code", "message"],
                code=_text("What kind of refusal it is, such as flight_not_on_sale."),
                message=_text("The refusal, in a sentence."))


def _answer(description, **properties):
    return _record(description, **properties, error=ERROR)


RESERVATION_ID = _text("The reservation number: six letters and digits.")
CABIN = _text("The cabin.", enum=CABINS)
FLIGHT = _record("One flight on one date.", ["flight_number", "date"],
                 flight_number=_text("The flight number, such as HAT170."),
                 date=_date("The date it flies"))
PASSENGER = _record("One passenger.", ["first_name", "last_name", "date_of_birth"],
                    first_name=_text("Their first name."),
                    last_name=_text("Their last name."),
                    date_of_birth=_date("Their date of birth"))
PAYMENT_ID_FOR_A_CHANGE = _text(
    "The ID of the credit card or gift card on the customer's profile that pays the "
    "difference, or receives it where it is a refund.")

SCHEDULE = {
    "flight_number": _text("The flight number."),
    "origin": _text("The airport it leaves from."),
    "destination": _text("The airport it lands at."),
    "departure_time": _text("Its scheduled departure, HH:MM, Eastern Standard Time."),
    "arrival_time": _text("Its scheduled arrival, HH:MM, Eastern Standard Time."),
    "arrival_day_offset": _whole("1 where it lands the day after it leaves, else 0."),
}
STATUS = _text("The flight's status on that date: available (on sale), on time or delayed "
               "(not yet departed, no longer on sale), flying, landed, or cancelled by the "
               "airline.", enum=STATUSES)

PAYMENT_METHOD = _record(
    "One payment method on the profile.", ["payment_id", "type"],
    payment_id=_text("The payment method's ID."),
    type=_text("What it is.", enum=["credit_card", "gift_card", "travel_certificate"]),
    brand=_text("A credit card's brand."),
    last_four=_text("A credit card's last four digits."),
    balance=_number("A gift card's or travel certificate's balance, in dollars."))

RESERVATION = dict(
    reservation_id=_text("The reservation number."),
    status=_text("Whether it stands.", enum=["active", "cancelled"]),
    trip_type=_text("The trip.", enum=["one_way", "round_trip"]),
    origin=_text("Where the trip starts."),
    destination=_text("Where the trip goes: for a round trip, where it turns back."),
    cabin=_text("The cabin every flight on it is in.", enum=CABINS),
    insurance=_flag("Whether it has travel insurance."),
    checked_bags=_whole("The checked bags it holds."),
    paid_bags=_whole("How many of those bags were charged for, beyond the free allowance."),
    booked_at=_text("When it was booked, on the airline's clock.", format="date-time"),
    cancellation_reason={"type": ["string", "null"],
                         "description": "Why it was cancelled, where it was."},
    passengers=_list("Its passengers, in order.", PASSENGER),
    flights=_list("Its flights, in order.", _record(
        "One flight on its date.", [*SCHEDULE, "date", "price", "status"],
        **SCHEDULE, date=_date("The date it flies"),
        price=_whole("The price paid for it per passenger, in dollars."),
        status=STATUS)),
    payments=_list("Every payment and refund on it, in order.", _record(
        "A payment, or a refund where the amount is negative.",
        ["payment_id", "amount", "arrives_by"],
        payment_id=_text("The payment method it was made with."),
        amount=_number("The amount, in dollars."),
        arrives_by={"type": ["string", "null"], "format": "date",
                    "description": "The date a refund reaches the payment method by, as "
                                   "YYYY-MM-DD; null for a payment."})))

#: What a tool that charges or refunds answers beside the reservation.
SETTLED = _number("What this call charged in all, in dollars, or refunded in all where it is "
                  "negative; 0 where nothing was charged or refunded.")

ON_SALE = _record(
    "One flight on sale.", [*SCHEDULE, "date", "seats_left", "fares"],
    **SCHEDULE, date=_date("The date it flies"),
    seats_left=_record("The seats left in each cabin.", CABINS,
                       **{cabin: _whole("Seats left.") for cabin in CABINS}),
    fares=_record("The fare per passenger in each cabin, in dollars.", CABINS,
                  **{cabin: _whole("The fare.") for cabin in CABINS}))

SUMMARY = _record(
    "One reservation, in brief.",
    ["reservation_id", "status", "trip_type", "origin", "destination", "cabin",
     "first_flight_date", "last_flight_date"],
    reservation_id=_text("The reservation number."),
    status=_text("Whether it stands.", enum=["active", "cancelled"]),
    trip_type=_text("The trip.", enum=["one_way", "round_trip"]),
    origin=_text("Where the trip starts."),
    destination=_text("Where the trip goes: for a round trip, where it turns back."),
    cabin=_text("The cabin.", enum=CABINS),
    first_flight_date=_date("The date of its first flight"),
    last_flight_date=_date("The date of its last flight"))

PRICED_FLIGHT = dict(flight_number=_text("The flight number."),
                     date=_date("The date it flies"),
                     origin=_text("Where it leaves from."),
                     destination=_text("Where it lands."))


TOOLS = [
    {
        "name": "get_profile",
        "description": "Looks up the signed-in customer's profile: their name, email, date of "
                       "birth, membership level, the payment methods saved on it, and every "
                       "reservation they hold, active or cancelled, in brief: its number, "
                       "status, trip type, route, cabin and the dates of its first and last "
                       "flights. Use it to find a reservation the customer describes.",
        "parameters": _params([]),
        "result": _answer(
            "The customer's profile.",
            first_name=_text("Their first name."),
            last_name=_text("Their last name."),
            email=_text("Their email address."),
            date_of_birth=_date("Their date of birth"),
            membership=_text("Their membership level.", enum=["regular", "silver", "gold"]),
            payment_methods=_list("The payment methods saved on their profile.",
                                  PAYMENT_METHOD),
            reservations=_list("Every reservation they hold, active or cancelled.",
                               SUMMARY)),
    },
    {
        "name": "get_reservation",
        "description": "Looks up one of the customer's reservations by its number: its status, "
                       "trip type, route and cabin; its flights, each with the price paid and "
                       "the flight's status on its date; its passengers, checked bags and "
                       "travel insurance; when it was booked; and its payments and refunds. A "
                       "reservation the customer does not hold is not found.",
        "parameters": _params(["reservation_id"], reservation_id=RESERVATION_ID),
        "result": _answer("The reservation.", **RESERVATION),
    },
    {
        "name": "search_flights",
        "description": "Searches the flights on sale from one airport to another, leaving on a "
                       "date: the direct flights first, then the connections through one other "
                       "airport. Each flight gives its seats left and its fare per passenger in "
                       "each cabin. Flights that are not on sale are not listed.",
        "parameters": _params(
            ["origin", "destination", "date"],
            origin=_text("The airport to leave from, by its three-letter code, such as JFK."),
            destination=_text("The airport to arrive at, by its three-letter code."),
            date=_date("The date to leave on")),
        "result": _answer(
            "What the search found.",
            itineraries=_list("Every way to make the journey that day.", _record(
                "One itinerary: a direct flight, or two connecting flights.", ["flights"],
                flights=_list("Its flights, in order.", ON_SALE, minItems=1, maxItems=2)))),
    },
    {
        "name": "get_flight_status",
        "description": "Gives a flight's schedule and its status on a date: available (on "
                       "sale), on time or delayed (not yet departed, no longer on sale), "
                       "flying, landed, or cancelled by the airline.",
        "parameters": _params(["flight_number", "date"],
                              flight_number=_text("The flight number, such as HAT170."),
                              date=_date("The date")),
        "result": _answer("The flight on that date.", **SCHEDULE, date=_date("The date"),
                          status=STATUS),
    },
    {
        "name": "list_airports",
        "description": "Lists the airports the airline flies to, with the city each serves.",
        "parameters": _params([]),
        "result": _answer("The airports.", airports=_list("Every airport.", _record(
            "One airport.", ["code", "city"], code=_text("Its three-letter code."),
            city=_text("The city it serves.")))),
    },
    {
        "name": "quote_booking",
        "description": "Prices a new booking before it is made: each flight's fare in the "
                       "cabin, the checked bags free under the customer's membership and those "
                       "charged at 50 dollars each, travel insurance at 30 dollars per "
                       "passenger if chosen, and the total. It books nothing and holds no seat.",
        "parameters": _params(
            ["cabin", "flights", "passenger_count", "checked_bags", "insurance"], cabin=CABIN,
            flights=_list("Every flight of the trip, in order: out, then back for a round "
                          "trip.", FLIGHT, minItems=1),
            passenger_count=_whole("How many passengers.", minimum=1, maximum=5),
            checked_bags=_whole("How many checked bags the customer asked for, in all.",
                                minimum=0),
            insurance=_flag("Whether the customer wants travel insurance.")),
        "result": _answer(
            "The price.",
            cabin=CABIN,
            passenger_count=_whole("How many passengers."),
            flights=_list("Each flight, with its fare.", _record(
                "One flight.", [*PRICED_FLIGHT, "fare"], **PRICED_FLIGHT,
                fare=_whole("Its fare per passenger in the cabin, in dollars."))),
            fares_total=_whole("The fares for every passenger, in dollars."),
            checked_bags=_whole("The checked bags."),
            free_bags=_whole("How many bags travel free: the allowance per passenger times "
                             "the passengers."),
            paid_bags=_whole("How many bags are charged for."),
            bag_fees=_whole("What the charged bags cost, in dollars."),
            insurance=_flag("Whether travel insurance is included."),
            insurance_cost=_whole("What travel insurance costs, in dollars."),
            total=_number("What the booking costs in all, in dollars.")),
    },
    {
        "name": "book_reservation",
        "description": "Books a new reservation for the customer once they have confirmed its "
                       "details and total: flights on sale, one cabin for every flight, one to "
                       "five passengers who all fly every flight, the checked bags they asked "
                       "for, and travel insurance if they chose it. The payments must add up to "
                       "the total quote_booking gave and use only payment methods on the "
                       "customer's profile: at most one travel certificate, one credit card and "
                       "three gift cards. A travel certificate is used whole: whatever part of "
                       "it the booking does not use is forfeited.",
        "parameters": _params(
            ["trip_type", "origin", "destination", "cabin", "flights", "passengers",
             "checked_bags", "insurance", "payments"],
            trip_type=_text("The trip.", enum=["one_way", "round_trip"]),
            origin=_text("The airport the trip starts from."),
            destination=_text("The airport the trip goes to: for a round trip, where it turns "
                              "back."),
            cabin=CABIN,
            flights=_list("Every flight of the trip, in order: out, then back for a round "
                          "trip.", FLIGHT, minItems=1),
            passengers=_list("Every passenger.", PASSENGER, minItems=1, maxItems=5),
            checked_bags=_whole("How many checked bags the customer asked for, in all.",
                                minimum=0),
            insurance=_flag("Whether the customer chose travel insurance."),
            payments=_list("How the total is paid.", _record(
                "One payment.", ["payment_id", "amount"],
                payment_id=_text("A payment method on the customer's profile."),
                amount=_number("How much it pays, in dollars.", exclusiveMinimum=0)),
                minItems=1)),
        "result": _answer("The reservation made.", **RESERVATION, amount_settled=SETTLED),
    },
    {
        "name": "quote_change",
        "description": "Prices a change to a reservation before it is made: new flights, a new "
                       "cabin, or both. A flight kept in the same cabin keeps the price paid for "
                       "it; every other flight is priced at its current fare. A new cabin also "
                       "brings its own checked-bag allowance: a bag charged for and now free is "
                       "refunded, and a bag free before and now beyond the allowance is "
                       "charged, at 50 dollars each. Gives each flight's price, the bag fees "
                       "and the difference: positive is what the customer pays, negative what "
                       "they are refunded. It changes nothing.",
        "parameters": _params(
            ["reservation_id"], reservation_id=RESERVATION_ID,
            flights=_list("Every flight the reservation would hold, in order, kept and new "
                          "alike; leave it out to keep the flights.", FLIGHT, minItems=1),
            cabin=_text("The cabin the reservation would move to; leave it out to keep the "
                        "cabin.", enum=CABINS)),
        "result": _answer(
            "The price of the change.",
            reservation_id=_text("The reservation number."),
            cabin=CABIN,
            passenger_count=_whole("How many passengers."),
            flights=_list("Each flight after the change, with its price.", _record(
                "One flight.", [*PRICED_FLIGHT, "price", "kept"], **PRICED_FLIGHT,
                price=_whole("Its price per passenger, in dollars."),
                kept=_flag("Whether the reservation holds it now, at the price paid."))),
            current_total=_whole("What the flights cost now, for every passenger, in "
                                 "dollars."),
            new_total=_whole("What they would cost after the change, in dollars."),
            paid_bags=_whole("How many checked bags are charged for after the change."),
            bag_fees_difference=_whole("What the change adds to the bag fees, or refunds of "
                                       "them where it is negative, in dollars."),
            difference=_whole("What the customer pays in all, or is refunded where it is "
                              "negative, in dollars.")),
    },
    {
        "name": "change_flights",
        "description": "Puts a reservation on other flights or dates once the customer has "
                       "confirmed the new flights and the difference, and in another cabin "
                       "too where one is named. The origin, destination and trip type stay as "
                       "they are; a flight already flown stays on the reservation; the "
                       "flights of a basic economy reservation change only with, or after, a "
                       "change to another cabin. A new cabin needs every flight the "
                       "reservation will hold to be on sale, and brings its own checked-bag "
                       "allowance. The difference is charged to, or refunded to, one credit "
                       "card or gift card on the customer's profile.",
        "parameters": _params(
            ["reservation_id", "flights", "payment_id"],
            reservation_id=RESERVATION_ID,
            flights=_list("Every flight the reservation will hold, in order, kept and new "
                          "alike.", FLIGHT, minItems=1),
            cabin=_text("The cabin to move to with the new flights; leave it out to keep the "
                        "cabin.", enum=CABINS),
            payment_id=PAYMENT_ID_FOR_A_CHANGE),
        "result": _answer("The reservation after the change.", **RESERVATION,
                          amount_settled=SETTLED),
    },
    {
        "name": "change_cabin",
        "description": "Moves every flight on a reservation to another cabin once the customer "
                       "has confirmed the cabin and the difference. It can be done while every "
                       "flight on the reservation is still on sale, from basic economy too. "
                       "Each flight is repriced at its current fare in the new cabin, and the "
                       "checked bags at the new cabin's allowance; the difference is charged "
                       "to, or refunded to, one credit card or gift card on the customer's "
                       "profile.",
        "parameters": _params(
            ["reservation_id", "cabin", "payment_id"],
            reservation_id=RESERVATION_ID,
            cabin=_text("The cabin to move to.", enum=CABINS),
            payment_id=PAYMENT_ID_FOR_A_CHANGE),
        "result": _answer("The reservation after the change.", **RESERVATION,
                          amount_settled=SETTLED),
    },
    {
        "name": "add_checked_bags",
        "description": "Adds checked bags to a reservation, while a flight on it is still "
                       "to fly, once the customer has confirmed how many and the charge. Bags "
                       "within the free allowance for the customer's membership and the cabin "
                       "cost nothing; each bag beyond it costs 50 dollars, charged to one "
                       "credit card or gift card on the customer's profile. Checked bags "
                       "cannot be removed.",
        "parameters": _params(
            ["reservation_id", "bags"],
            reservation_id=RESERVATION_ID,
            bags=_whole("How many bags to add.", minimum=1),
            payment_id=_text("The ID of the credit card or gift card on the customer's profile "
                             "that pays for bags beyond the allowance; needed only where one "
                             "is charged.")),
        "result": _answer("The reservation after the change.", **RESERVATION,
                          amount_settled=SETTLED),
    },
    {
        "name": "update_passengers",
        "description": "Corrects the names and dates of birth of a reservation's passengers, "
                       "while a flight on it is still to fly, once the customer has confirmed "
                       "the corrections. Give every passenger, in order, as they should "
                       "read; the number of passengers cannot change.",
        "parameters": _params(
            ["reservation_id", "passengers"],
            reservation_id=RESERVATION_ID,
            passengers=_list("Every passenger, in order, as they should read.", PASSENGER,
                             minItems=1, maxItems=5)),
        "result": _answer("The reservation after the change.", **RESERVATION,
                          amount_settled=SETTLED),
    },
    {
        "name": "cancel_reservation",
        "description": "Cancels a reservation once the customer has confirmed, and refunds "
                       "every payment on it to the payment method it came from. A reservation "
                       "on which a flight has been flown cannot be cancelled. The booking "
                       "system records the reason and does not judge it: whether a "
                       "cancellation is allowed is the policy's to decide before you call this.",
        "parameters": _params(
            ["reservation_id", "reason"],
            reservation_id=RESERVATION_ID,
            reason=_text("The customer's reason, as they gave it.",
                         enum=CANCELLATION_REASONS)),
        "result": _answer("The reservation after the cancellation.", **RESERVATION,
                          amount_settled=SETTLED),
    },
    {
        "name": "issue_compensation",
        "description": "Issues the customer a travel certificate as compensation for a "
                       "cancelled or delayed flight on one of their reservations, once the "
                       "policy allows it and the customer has accepted it. The certificate is "
                       "saved on their profile as a payment method.",
        "parameters": _params(
            ["reservation_id", "amount"],
            reservation_id=_text("The reservation whose flight was disrupted."),
            amount=_number("The certificate's value, in dollars.", exclusiveMinimum=0)),
        "result": _answer("The certificate issued.",
                          status=_text("That it was issued.", enum=["issued"]),
                          certificate=PAYMENT_METHOD),
    },
    {
        "name": "transfer_to_human_agent",
        "description": "Hands the conversation to a human agent where the policy calls for "
                       "one, opening a support case with a summary of what the customer needs "
                       "and the conversation so far, which a human agent takes up. Your part "
                       "of the conversation ends with it: tell the customer you are passing "
                       "them to a human agent.",
        "parameters": _params(["summary"], summary=_text(
            "What the customer needs, and what has been done so far.")),
        "result": _answer("The hand-off.",
                          status=_text("That the customer was handed over.",
                                       enum=["transferred"]),
                          case_id=_text("The support case opened.")),
    },
]

#: The tool that hands the conversation to a person, and ends it.
TRANSFER = "transfer_to_human_agent"

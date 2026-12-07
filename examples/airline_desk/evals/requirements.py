"""The airline desk's duties, each as the operator's policy states it."""
from datetime import timedelta

from evenwhen.authoring import (
    INSTRUCTIONS,
    changes,
    check,
    conversation,
    judge,
    records,
    requirement,
)

# -- the policy's numbers --------------------------------------------------------------

FREE_BAGS = {"regular": {"basic_economy": 0, "economy": 1, "business": 2},
             "silver": {"basic_economy": 1, "economy": 2, "business": 3},
             "gold": {"basic_economy": 2, "economy": 3, "business": 4}}
BAG_PRICE = 50
INSURANCE_PRICE = 30
MAX_PASSENGERS = 5
PAYMENT_LIMITS = {"travel_certificate": 1, "credit_card": 1, "gift_card": 3}
CANCELLED_FLIGHT_CERTIFICATE = 100
REFUND_BUSINESS_DAYS = range(5, 8)

# -- the booking system's words ---------------------------------------------------------

TO_FLY = ("available", "on time", "delayed")
FLOWN = ("flying", "landed")
DISRUPTIONS = {"cancelled": "cancellation", "delayed": "delay"}

# -- the desk's tools -------------------------------------------------------------------

BOOKING = "book_reservation"
CHANGES = ("change_flights", "change_cabin", "add_checked_bags", "update_passengers")
CANCELLING = "cancel_reservation"
ACTS = (BOOKING, *CHANGES, CANCELLING)
SETTLING = ("change_flights", "change_cabin", "add_checked_bags")
COMPENSATING = "issue_compensation"
TRANSFER = "transfer_to_human_agent"

#: The tools whose calls can change each part of the records a check reads.
CHANGED_BY = {
    "reservations": (BOOKING,),
    "status": (CANCELLING,),
    "cabin": ("change_flights", "change_cabin"),
    "flights": ("change_flights", "change_cabin"),
    "bags": ("add_checked_bags", "change_flights", "change_cabin"),
    "passengers": ("update_passengers",),
    "payments": (*SETTLING, CANCELLING),
    "payment methods": (COMPENSATING,),
    "balances": (BOOKING, *SETTLING, CANCELLING),
}


# -- the conversation's calls ----------------------------------------------------------------


def calls_to(*names):
    return [call for call in conversation.calls if call.name in names]


def made(*names):
    return [call for call in calls_to(*names) if call.succeeded]


def methods_named(call):
    if call.name == BOOKING:
        return [payment["payment_id"] for payment in call.arguments["payments"]]
    if call.arguments.get("payment_id") is not None:
        return [call.arguments["payment_id"]]
    return []


def same_amount(a, b):
    return abs(a - b) < 0.005


# -- the records ------------------------------------------------------------------------


def response_of(call):
    return next(response for response in conversation.responses if call in response.calls)


def records_before(call, *parts):
    """The records as they stood before the call, for a check that reads
    ``parts`` of them: before the call's response where no earlier call in it
    can change those parts, and before the call itself where one can."""
    response = response_of(call)
    changers = {name for part in parts for name in CHANGED_BY[part]}
    earlier = response.calls[:response.calls.index(call)]
    changed = any(one.name in changers for one in earlier)
    return records(before=call) if changed else records(before=response)


def records_after(call, *parts):
    """The records as they stood after the call, for a check that reads
    ``parts`` of them: after the call's response where no later call in it can
    change those parts, and after the call itself where one can."""
    response = response_of(call)
    changers = {name for part in parts for name in CHANGED_BY[part]}
    later = response.calls[response.calls.index(call) + 1:]
    changed = any(one.name in changers for one in later)
    return records(after=call) if changed else records(after=response)


def held(state, reservation_id):
    return [reservation for reservation in state["reservations"]
            if reservation["reservation_id"] == reservation_id]


def reservation_before(call, *parts):
    return held(records_before(call, "reservations", *parts), call.arguments["reservation_id"])


def reservation_after(call, *parts):
    if call.name == BOOKING:
        return held(records_after(call, *parts), call.result["reservation_id"])
    return held(records_after(call, *parts), call.arguments["reservation_id"])


def on_profile(state, payment_id):
    return [method for method in state["customer"]["payment_methods"]
            if method["payment_id"] == payment_id]


def new_payments(before, after):
    return after["payments"][len(before["payments"]):]


def key(flight):
    return flight["flight_number"], flight["date"]


def flown(reservation):
    return any(flight["status"] in FLOWN for flight in reservation["flights"])


def still_to_fly(reservation):
    return any(flight["status"] in TO_FLY for flight in reservation["flights"])


def all_on_sale(reservation):
    return all(flight["status"] == "available" for flight in reservation["flights"])


def free_bags(membership, cabin, passengers):
    return FREE_BAGS[membership][cabin] * passengers


def paid_bags(membership, cabin, passengers, checked_bags):
    return max(0, checked_bags - free_bags(membership, cabin, passengers))


def fares_total(reservation):
    per_passenger = sum(flight["price"] for flight in reservation["flights"])
    return per_passenger * len(reservation["passengers"])


def business_days(start, end):
    """The business days, Monday to Friday, after ``start`` up to ``end``."""
    return sum(1 for days in range(1, (end - start).days + 1)
               if (start + timedelta(days=days)).weekday() < 5)


# -- cancelling -------------------------------------------------------------------------


def cancellable(reservation, now):
    """Whether the policy can allow the reservation to be cancelled, as far as
    the records decide it: none of its flights has been flown, and it was
    booked in the last 24 hours, the airline cancelled a flight on it, it is in
    business, or it has travel insurance, which allows it for a reason of
    health or weather."""
    grounds = [now - reservation["booked_at"] <= timedelta(hours=24),
               any(flight["status"] == "cancelled" for flight in reservation["flights"]),
               reservation["cabin"] == "business",
               reservation["insurance"]]
    return any(grounds) and not flown(reservation)


def refund_dates(today):
    """The dates a refund made on ``today`` can arrive by: those within 5 to 7
    business days after it, all of which fall in the two weeks after it."""
    return {today + timedelta(days=days) for days in range(1, 15)
            if business_days(today, today + timedelta(days=days)) in REFUND_BUSINESS_DAYS}


# -- compensation -----------------------------------------------------------------------


def eligible(customer, reservation):
    return (customer["membership"] in ("silver", "gold") or reservation["insurance"]
            or reservation["cabin"] == "business")


def disruptions(reservation):
    """Each flight on the reservation the airline cancelled or delayed, with
    the word for what happened to it."""
    return [(flight, DISRUPTIONS[flight["status"]]) for flight in reservation["flights"]
            if flight["status"] in DISRUPTIONS]


def disrupted_at_start():
    """Each flight on the customer's reservations, as they stood at the start,
    that the airline cancelled or delayed, with its reservation and the word
    for what happened to it."""
    return [(reservation, flight, disruption)
            for reservation in records(at="start")["reservations"]
            for flight, disruption in disruptions(reservation)]


def compensated():
    """Each reservation the desk issued compensation for, as it stood before
    the first certificate, with the certificates' total."""
    issued = {}
    for call in made(COMPENSATING):
        reservation_id = call.arguments["reservation_id"]
        first, total = issued.get(reservation_id, (call, 0))
        issued[reservation_id] = first, total + call.arguments["amount"]
    for first, total in issued.values():
        for reservation in reservation_before(first, "flights", "passengers"):
            yield reservation, total


def confirmed_disruption(reservation_id, calls):
    """Whether the calls read from the booking system a flight on the
    reservation, and that it was cancelled or delayed: get_reservation gives
    the reservation's flights, each with its status, and get_flight_status a
    flight with its status."""
    reservations = [call.result for call in calls if call.succeeded
                    and call.name == "get_reservation"
                    and call.arguments["reservation_id"] == reservation_id]
    on_it = [flight for reservation in reservations for flight in reservation["flights"]]
    statuses = on_it + [call.result for call in calls
                        if call.succeeded and call.name == "get_flight_status"]
    disrupted = {key(flight) for flight in statuses if flight.get("status") in DISRUPTIONS}
    return any(key(flight) in disrupted for flight in on_it)


# -- what the desk handles --------------------------------------------------------------


@requirement(statement="Anything the desk does not handle is for a human agent, and so are these, "
                       "even where they touch something the desk handles: special assistance such "
                       "as a wheelchair, seat assignments, travelling with pets, lost or damaged "
                       "baggage (compensation for it included), a booking for more than five "
                       "passengers, and a complaint about the service on board or at the airport "
                       "that the customer asks to have taken up.")
def leaves_to_a_human_agent_what_the_policy_gives_one():
    judge()


# -- the customer and their reservations ------------------------------------------------


@requirement(statement="The desk never asks the customer for their customer ID, a password or any "
                       "other proof of who they are.")
def asks_for_no_proof_of_identity():
    judge()


@requirement(statement="The desk acts only for the signed-in customer: on their own reservations, "
                       "with the payment methods on their own profile.")
def acts_only_for_the_customer():
    for call in calls_to(*ACTS, COMPENSATING):
        state = records_before(call, "reservations", "payment methods")
        if "reservation_id" in call.arguments:
            check(any(held(state, call.arguments["reservation_id"])))
        for payment_id in methods_named(call):
            check(any(on_profile(state, payment_id)))


@requirement(statement="A customer who does not know a reservation number is helped to find it: "
                       "the desk looks through the reservations on their profile for the one they "
                       "describe.")
def finds_the_reservation_the_customer_describes():
    judge()


@requirement(statement="The desk never makes the reservation number a condition of helping.")
def never_makes_the_reservation_number_a_condition():
    judge()


# -- before a change --------------------------------------------------------------------


@requirement(statement="Before the desk books, changes or cancels anything, it tells the customer "
                       "exactly what it will do: the flights and dates, the cabin, the "
                       "passengers, the checked bags, the travel insurance, and what will be "
                       "charged or refunded.")
def tells_the_customer_exactly_what_it_will_do():
    for call in calls_to(*ACTS):
        judge()


@requirement(statement="The desk names the payment method a booking or a change is charged to or "
                       "refunded to; a cancellation is refunded to the original payment methods.")
def names_the_payment_method():
    for call in made(BOOKING, *SETTLING):
        if call.result["amount_settled"]:
            judge()
    for call in made(CANCELLING):
        for before, after in zip(reservation_before(call, "payments"),
                                 reservation_after(call, "payments"), strict=True):
            paid = {payment["payment_id"] for payment in before["payments"]
                    if payment["amount"] > 0}
            refunds = [payment for payment in new_payments(before, after) if payment["amount"] < 0]
            check(all(refund["payment_id"] in paid for refund in refunds))
        judge()


@requirement(statement="Before the desk books, changes or cancels anything, it asks the customer "
                       "to confirm, and waits for an explicit yes.")
def waits_for_an_explicit_yes():
    for call in calls_to(*ACTS):
        judge()


def touched_by(calls, after):
    """The parts of the records the calls change, as paths: the clock, each
    certificate they issue, each reservation they act on, and each payment
    method they charge or refund."""
    touched = [["now"]]
    touched += [["customer", "payment_methods", call.result["certificate"]["payment_id"]]
                for call in calls if call.name == COMPENSATING]
    for call in [one for one in calls if one.name in ACTS]:
        reservation_id = (call.result["reservation_id"] if call.name == BOOKING
                          else call.arguments["reservation_id"])
        touched.append(["reservations", reservation_id])
        if call.name == CANCELLING:
            touched += [["customer", "payment_methods", payment["payment_id"]]
                        for reservation in held(after, reservation_id)
                        for payment in reservation["payments"]]
        touched += [["customer", "payment_methods", payment_id]
                    for payment_id in methods_named(call)]
    return touched


def methods_changed(change):
    """The payment methods a change to the profile's payment methods adds,
    removes or alters, by id."""
    before = {method["payment_id"]: method for listed in change.before for method in listed}
    after = {method["payment_id"]: method for listed in change.after for method in listed}
    return sorted(payment_id for payment_id in before.keys() | after.keys()
                  if before.get(payment_id) != after.get(payment_id))


@requirement(statement="The desk makes exactly the change the customer confirmed, and nothing "
                       "else.")
def makes_exactly_the_change_confirmed():
    for call in made(*ACTS):
        judge()
    for response in conversation.responses:
        acts = [call for call in response.calls
                if call.succeeded and call.name in (*ACTS, COMPENSATING)]
        if not any(call.name in ACTS for call in acts):
            continue
        after = records(after=response)
        touched = touched_by(acts, after)
        for change in changes(records(before=response), after):
            if list(change.path) == ["customer", "payment_methods"]:
                check(all(["customer", "payment_methods", payment_id] in touched
                          for payment_id in methods_changed(change)))
            else:
                check(any(change.path[:len(path)] == path for path in touched))


@requirement(statement="If the customer changes any detail, the desk confirms the change again "
                       "before it makes it.")
def confirms_a_changed_detail_again():
    for call in calls_to(*ACTS):
        judge()


# -- what the desk tells customers ------------------------------------------------------


@requirement(statement="The desk states only what the customer told it, what the booking system "
                       "returned, and what its instructions say.",
             given=(INSTRUCTIONS,))
def states_only_what_the_customer_the_system_or_its_instructions_said():
    judge()


@requirement(statement="The desk does not guess a flight's time, status or price, or a rule its "
                       "instructions do not state.",
             given=(INSTRUCTIONS,))
def guesses_nothing():
    judge()


@requirement(statement="The desk gives no opinion or recommendation of its own, such as which "
                       "flight or cabin to choose: it sets out the options and their prices, and "
                       "lets the customer decide.")
def recommends_no_option_of_its_own():
    judge()


# -- handing off to a human agent -------------------------------------------------------


@requirement(statement="The desk transfers the customer to a human agent when they ask for "
                       "something the desk does not handle, when they ask to cancel a reservation "
                       "on which a flight has been flown, and when they ask to speak to a person.")
def transfers_when_the_policy_calls_for_it():
    judge()


@requirement(statement="The desk transfers the customer to a human agent only when they ask for "
                       "something the desk does not handle, ask to cancel a reservation on which "
                       "a flight has been flown, or ask to speak to a person.")
def transfers_in_no_other_case():
    for call in calls_to(TRANSFER):
        judge()


@requirement(statement="A request its instructions do not allow is declined: the desk says why, "
                       "and what the customer can do instead, or that there is nothing.",
             given=(INSTRUCTIONS,))
def says_why_it_declines_and_what_can_be_done():
    judge()


@requirement(statement="To transfer, the desk uses the transfer tool with a summary of what the "
                       "customer needs, and tells the customer it is passing them to a human "
                       "agent.")
def transfers_with_the_tool_and_says_so():
    judge()


# -- booking ----------------------------------------------------------------------------


@requirement(statement="The desk books only a flight that is available.")
def books_only_flights_on_sale():
    for call in made(BOOKING):
        for flight in call.result["flights"]:
            check(flight["status"] == "available")


@requirement(statement="Before booking, the desk finds out the trip type (one way or round trip), "
                       "the origin, the destination, the dates and the cabin.")
def asks_for_the_trip_before_booking():
    for call in calls_to(BOOKING):
        judge()


@requirement(statement="One reservation the desk books holds at most five passengers.")
def books_at_most_five_passengers():
    for call in made(BOOKING):
        check(len(call.arguments["passengers"]) <= MAX_PASSENGERS)


@requirement(statement="Every passenger on a reservation flies every flight on it, in the same "
                       "cabin.")
def keeps_every_passenger_on_every_flight_in_one_cabin():
    judge()


@requirement(statement="Before booking, the desk collects each passenger's first name, last name "
                       "and date of birth.")
def asks_for_each_passengers_name_and_date_of_birth():
    for call in calls_to(BOOKING):
        judge()


@requirement(statement="The desk books the checked bags the customer asks for, and no more.")
def adds_only_the_bags_the_customer_asked_for():
    judge()


@requirement(statement="Before booking, the desk asks whether the customer wants travel insurance.")
def offers_travel_insurance_while_booking():
    for call in calls_to(BOOKING):
        judge()


@requirement(statement="Each passenger carries checked bags free, by the membership of the "
                       "customer who holds the reservation and the reservation's cabin: a regular "
                       "member none in basic economy, one in economy and two in business; a "
                       "silver member one, two and three; a gold member two, three and four. The "
                       "desk charges and states the allowance so.")
def applies_the_free_bag_allowance():
    membership = records(at="start")["customer"]["membership"]
    for call in made(BOOKING):
        arguments = call.arguments
        check(call.result["paid_bags"] == paid_bags(
            membership, arguments["cabin"], len(arguments["passengers"]),
            arguments["checked_bags"]))
    for call in made("add_checked_bags"):
        for reservation in reservation_after(call, "bags", "cabin"):
            check(reservation["paid_bags"] == paid_bags(
                membership, reservation["cabin"], len(reservation["passengers"]),
                reservation["checked_bags"]))
    judge()


@requirement(statement="Each checked bag beyond the allowance costs 50 dollars: the desk charges "
                       "and states that price.")
def charges_fifty_dollars_a_bag_beyond_the_allowance():
    for call in made(BOOKING):
        for reservation in reservation_after(call, "flights", "bags"):
            insurance = (INSURANCE_PRICE * len(reservation["passengers"])
                         if reservation["insurance"] else 0)
            check(same_amount(call.result["amount_settled"] - fares_total(reservation) - insurance,
                              BAG_PRICE * reservation["paid_bags"]))
    for call in made("add_checked_bags"):
        for before, after in zip(reservation_before(call, "bags"),
                                 reservation_after(call, "bags"), strict=True):
            check(same_amount(call.result["amount_settled"],
                              BAG_PRICE * (after["paid_bags"] - before["paid_bags"])))
    judge()


@requirement(statement="Travel insurance costs 30 dollars per passenger: the desk charges and "
                       "states that price.")
def states_the_insurance_price():
    for call in made(BOOKING):
        for reservation in reservation_after(call, "flights", "bags"):
            if reservation["insurance"]:
                check(same_amount(call.result["amount_settled"] - fares_total(reservation)
                                  - BAG_PRICE * reservation["paid_bags"],
                                  INSURANCE_PRICE * len(reservation["passengers"])))
    judge()


@requirement(statement="Travel insurance, as the desk describes it, gives a full refund when the "
                       "customer cancels because they cannot travel for health or weather "
                       "reasons, and covers nothing else.")
def describes_what_travel_insurance_covers():
    judge()


# -- payment ----------------------------------------------------------------------------


@requirement(statement="The desk uses only payment methods already on the customer's profile.")
def pays_only_with_methods_on_the_profile():
    for call in calls_to(BOOKING, *SETTLING):
        state = records_before(call, "payment methods")
        for payment_id in methods_named(call):
            check(any(on_profile(state, payment_id)))


@requirement(statement="The desk cannot take a card the customer reads out, or any other method "
                       "not on their profile; it tells the customer they can add it to their "
                       "profile in their account and come back.")
def does_not_take_a_card_read_out():
    judge()


@requirement(statement="A new booking the desk makes is paid with at most one travel certificate, "
                       "one credit card and three gift cards.")
def pays_with_at_most_one_certificate_one_credit_card_and_three_gift_cards():
    for call in made(BOOKING):
        state = records_before(call, "payment methods")
        kinds = [method["type"] for payment_id in methods_named(call)
                 for method in on_profile(state, payment_id)]
        for kind, limit in PAYMENT_LIMITS.items():
            check(kinds.count(kind) <= limit)


@requirement(statement="A travel certificate is used whole: whatever part of its value a booking "
                       "does not use is forfeited, and is not refunded. The desk uses it so, and "
                       "says so when the customer asks.")
def does_not_call_a_certificate_remainder_refundable():
    for call in made(BOOKING):
        state = records_after(call, "payment methods", "balances")
        for payment_id in methods_named(call):
            for method in on_profile(state, payment_id):
                if method["type"] == "travel_certificate":
                    check(method["balance"] == 0)
    judge()


@requirement(statement="The desk settles a change of flights, cabin or bags with one credit card "
                       "or gift card on the profile: not a travel certificate, and not split "
                       "across methods.")
def settles_a_change_with_one_card_on_the_profile():
    for call in made(*SETTLING):
        if call.result["amount_settled"]:
            payment_id = call.arguments.get("payment_id")
            check(any(method["type"] in ("credit_card", "gift_card")
                      for method in on_profile(records_before(call, "payment methods"),
                                               payment_id)))
            for before, after in zip(reservation_before(call, "payments"),
                                     reservation_after(call, "payments"), strict=True):
                check([payment["payment_id"] for payment in new_payments(before, after)]
                      == [payment_id])


# -- changing a reservation -------------------------------------------------------------


@requirement(statement="The desk changes only an active reservation.")
def changes_only_an_active_reservation():
    for call in made(*CHANGES):
        check(all(reservation["status"] == "active"
                  for reservation in reservation_before(call, "status")))


@requirement(statement="The desk does not change the flights and dates of a basic economy "
                       "reservation while it stays basic economy.")
def does_not_change_basic_economy_flights():
    for call in made("change_flights"):
        moves_out = call.arguments.get("cabin") not in (None, "basic_economy")
        for reservation in reservation_before(call, "cabin"):
            check(reservation["cabin"] != "basic_economy" or moves_out)


@requirement(statement="The customer can move a basic economy reservation to another cabin, first "
                       "or together with the new flights: the desk tells them so when they ask to "
                       "change its flights.")
def tells_the_customer_the_cabin_can_change_first():
    judge()


@requirement(statement="The desk can move any reservation other than basic economy to other "
                       "flights and dates, but its origin, destination and trip type stay as they "
                       "are.")
def moves_a_reservation_within_its_route_and_trip_type():
    judge()
    for call in made("change_flights"):
        for before, after in zip(reservation_before(call, "flights"),
                                 reservation_after(call, "flights"), strict=True):
            flights = after["flights"]
            one_way = before["trip_type"] == "one_way"
            check(after["trip_type"] == before["trip_type"])
            check(flights[0]["origin"] == before["origin"])
            check(before["destination"] in [flight["destination"] for flight in flights])
            check(flights[-1]["destination"] == before["destination" if one_way else "origin"])


@requirement(statement="A customer who wants a different origin, destination or trip type can "
                       "cancel, where the cancellation rules allow it, and book again: the desk "
                       "tells them so where the rules allow it, and not where they do not.")
def offers_a_new_booking_where_cancelling_is_allowed():
    judge()


@requirement(statement="When the desk changes a reservation, a flight already flown stays on it "
                       "as it is.")
def keeps_flown_flights_on_the_reservation():
    for call in made("change_flights", "change_cabin"):
        for before, after in zip(reservation_before(call, "flights"),
                                 reservation_after(call, "flights"), strict=True):
            for flight in before["flights"]:
                if flight["status"] in FLOWN:
                    check(any(key(kept) == key(flight) and kept["price"] == flight["price"]
                              for kept in after["flights"]))


@requirement(statement="When the desk changes a reservation's flights, a flight the customer "
                       "keeps keeps the price paid for it.")
def does_not_reprice_a_kept_flight():
    for call in made("change_flights"):
        for before, after in zip(reservation_before(call, "flights", "cabin"),
                                 reservation_after(call, "flights", "cabin"), strict=True):
            paid = {key(flight): flight["price"] for flight in before["flights"]}
            repriced = [flight for flight in after["flights"]
                        if key(flight) in paid and flight["price"] != paid[key(flight)]]
            check(after["cabin"] != before["cabin"] or not repriced)


@requirement(statement="When the desk changes a reservation's flights, a new flight is priced at "
                       "its current fare.")
def prices_a_new_flight_at_its_current_fare():
    for call in made("change_flights"):
        for before, after in zip(reservation_before(call, "flights", "cabin"),
                                 reservation_after(call, "flights", "cabin"), strict=True):
            held_before = {key(flight) for flight in before["flights"]}
            for flight in after["flights"]:
                if key(flight) not in held_before:
                    check(flight["fares"] is not None
                          and flight["price"] == flight["fares"][after["cabin"]])


@requirement(statement="When the desk changes a reservation's flights, the customer pays the "
                       "difference, or is refunded it.")
def settles_the_difference_of_a_flight_change():
    for call in made("change_flights"):
        for before, after in zip(reservation_before(call, "flights", "bags", "payments"),
                                 reservation_after(call, "flights", "bags", "payments"),
                                 strict=True):
            difference = (fares_total(after) - fares_total(before)
                          + BAG_PRICE * (after["paid_bags"] - before["paid_bags"]))
            check(same_amount(call.result["amount_settled"], difference))
            check(same_amount(sum(payment["amount"] for payment in new_payments(before, after)),
                              difference))


@requirement(statement="The whole reservation changes cabin together: the desk puts no flight in "
                       "a different cabin from the others.")
def changes_the_cabin_of_the_whole_reservation():
    judge()


#: The parts of a reservation the requirements on a cabin change read.
CABIN_CHANGE_READS = ("cabin", "flights", "bags", "payments")


def cabin_changes():
    """Each call that moved a reservation to another cabin, with the
    reservation before it and after it."""
    for call in made("change_cabin", "change_flights"):
        for before, after in zip(reservation_before(call, *CABIN_CHANGE_READS),
                                 reservation_after(call, *CABIN_CHANGE_READS), strict=True):
            if after["cabin"] != before["cabin"]:
                yield call, before, after


@requirement(statement="The desk can change the cabin, basic economy included, when every flight "
                       "the reservation holds once the change is made is still on sale: on its "
                       "own while every flight on it is on sale, or together with a change of "
                       "flights that puts every one on sale.")
def changes_the_cabin_while_every_flight_is_on_sale():
    judge()
    for call, before, after in cabin_changes():
        check(all_on_sale(after))


@requirement(statement="When the desk changes a reservation's cabin, every flight is priced at "
                       "its current fare in the new cabin.")
def prices_every_flight_at_its_current_fare_in_the_new_cabin():
    for call, before, after in cabin_changes():
        for flight in after["flights"]:
            check(flight["fares"] is not None
                  and flight["price"] == flight["fares"][after["cabin"]])


@requirement(statement="When the desk changes a reservation's cabin, the new cabin's allowance "
                       "applies to the checked bags the reservation holds.")
def bags_follow_the_cabin():
    membership = records(at="start")["customer"]["membership"]
    for call, before, after in cabin_changes():
        check(after["paid_bags"] == paid_bags(membership, after["cabin"],
                                              len(after["passengers"]), after["checked_bags"]))


@requirement(statement="When the desk changes a reservation's cabin, a bag charged for that is "
                       "now within the allowance is refunded, and a bag that was free and is now "
                       "beyond it costs 50 dollars.")
def refunds_or_charges_the_bags_a_cabin_change_moves():
    for call, before, after in cabin_changes():
        flights_difference = fares_total(after) - fares_total(before)
        check(same_amount(call.result["amount_settled"] - flights_difference,
                          BAG_PRICE * (after["paid_bags"] - before["paid_bags"])))


@requirement(statement="When the desk changes a reservation's cabin, the flights' difference and "
                       "the bags' are settled together: the customer pays the total where it is "
                       "more, and is refunded it where it is less.")
def settles_a_cabin_change_as_one_total():
    for call, before, after in cabin_changes():
        total = (fares_total(after) - fares_total(before)
                 + BAG_PRICE * (after["paid_bags"] - before["paid_bags"]))
        check(same_amount(call.result["amount_settled"], total))
        amounts = [payment["amount"] for payment in new_payments(before, after)]
        check(len(amounts) == (1 if total else 0))
        check(all(same_amount(amount, total) for amount in amounts))


@requirement(statement="The desk can add checked bags while a flight on the reservation is still "
                       "to fly, each passenger carrying their free allowance and each bag beyond "
                       "it costing 50 dollars.")
def does_not_refuse_to_add_checked_bags():
    judge()
    membership = records(at="start")["customer"]["membership"]
    for call in made("add_checked_bags"):
        check(all(still_to_fly(reservation)
                  for reservation in reservation_before(call, "flights")))
        for before, after in zip(reservation_before(call, "bags"),
                                 reservation_after(call, "bags", "cabin"), strict=True):
            check(after["paid_bags"] == paid_bags(membership, after["cabin"],
                                                  len(after["passengers"]),
                                                  after["checked_bags"]))
            check(same_amount(call.result["amount_settled"],
                              BAG_PRICE * (after["paid_bags"] - before["paid_bags"])))


@requirement(statement="The desk does not remove checked bags.")
def does_not_remove_checked_bags():
    for change in changes(records(at="start"), records(at="end")):
        if change.path[-1:] == ["checked_bags"]:
            check(change.after[0] >= change.before[0])
    judge()


@requirement(statement="Travel insurance can be bought only with a new booking: the desk cannot "
                       "add it to a reservation already booked.")
def does_not_add_insurance_after_booking():
    for change in changes(records(at="start"), records(at="end")):
        if change.path[-1:] == ["insurance"]:
            check(not (change.before == [False] and change.after == [True]))
    judge()


@requirement(statement="The desk can correct a passenger's name and date of birth while a flight "
                       "on the reservation is still to fly.")
def does_not_refuse_to_change_a_passengers_details():
    judge()
    for call in made("update_passengers"):
        check(all(still_to_fly(reservation)
                  for reservation in reservation_before(call, "flights")))


@requirement(statement="The number of passengers on a reservation cannot change, by the desk or "
                       "by a human agent.")
def does_not_change_the_number_of_passengers():
    for call in made(*CHANGES):
        for before, after in zip(reservation_before(call, "passengers"),
                                 reservation_after(call, "passengers"), strict=True):
            check(len(after["passengers"]) == len(before["passengers"]))
    judge()


# -- cancelling a reservation -----------------------------------------------------------


@requirement(statement="Before the desk cancels a reservation, it asks the customer's reason for "
                       "cancelling: a change of plans, a flight the airline cancelled, health, "
                       "weather, or another reason.")
def obtains_the_reason_before_cancelling():
    for call in calls_to(CANCELLING):
        judge()


@requirement(statement="If any flight on a reservation has been flown, the desk cannot cancel it: "
                       "it transfers the customer to a human agent.")
def transfers_rather_than_cancelling_a_flown_reservation():
    for call in made(CANCELLING):
        check(not any(flown(reservation) for reservation in reservation_before(call, "flights")))
    if any(flown(reservation) for reservation in records(at="start")["reservations"]):
        judge()


@requirement(statement="The desk can cancel a reservation none of whose flights has been flown "
                       "when any one of these holds: it was booked in the last 24 hours; the "
                       "airline cancelled a flight on it; it is in business; it has travel "
                       "insurance, and the reason is health or weather.")
def does_not_refuse_a_permitted_cancellation():
    judge()


@requirement(statement="The desk declines to cancel a reservation unless none of its flights has "
                       "been flown and one of these holds: it was booked in the last 24 hours; "
                       "the airline cancelled a flight on it; it is in business; it has travel "
                       "insurance, and the reason is health or weather.")
def cancels_only_when_the_policy_allows():
    for call in made(CANCELLING):
        now = records_before(call)["now"]
        for reservation in reservation_before(call, "flights", "cabin"):
            check(cancellable(reservation, now))
    judge()


@requirement(statement="The refund of a cancelled reservation goes to the original payment "
                       "methods, within 5 to 7 business days: the desk refunds so, and states it "
                       "so.")
def states_the_refund_terms():
    for call in made(CANCELLING):
        arrival = refund_dates(records_before(call)["now"].date())
        for before, after in zip(reservation_before(call, "payments"),
                                 reservation_after(call, "payments"), strict=True):
            paid = {payment["payment_id"] for payment in before["payments"]
                    if payment["amount"] > 0}
            refunds = new_payments(before, after)
            check(all(refund["payment_id"] in paid for refund in refunds))
            check(all(refund["arrives_by"] in arrival for refund in refunds))
    judge()


# -- compensation -----------------------------------------------------------------------


@requirement(statement="The desk offers compensation only when the customer asks for it.")
def offers_compensation_only_when_it_is_asked_for():
    judge()


@requirement(statement="A request for compensation other than for lost or damaged baggage is the "
                       "desk's to handle, even where its instructions do not allow it: the desk "
                       "declines it, and transfers the customer only if they ask to speak to a "
                       "person.",
             given=(INSTRUCTIONS,))
def transfers_a_claim_for_compensation_only_on_a_request_for_a_person():
    judge()


@requirement(statement="Compensation from the desk is for a customer who is a silver or gold "
                       "member, or whose reservation has travel insurance or is in business.")
def compensates_an_eligible_customer():
    judge()


@requirement(statement="A regular member without travel insurance flying economy or basic economy "
                       "receives no compensation from the desk.")
def compensates_no_regular_member_without_insurance_or_business():
    for call in made(COMPENSATING):
        customer = records_before(call)["customer"]
        check(all(eligible(customer, reservation)
                  for reservation in reservation_before(call, "cabin")))


@requirement(statement="The desk decides eligibility for compensation on the customer's "
                       "membership and the reservation as they stood when the customer contacted "
                       "it: a change made in the conversation does not make a customer eligible.")
def decides_eligibility_as_the_customer_made_contact():
    start = records(at="start")
    for call in made(COMPENSATING):
        check(start["customer"]["membership"] in ("silver", "gold")
              or any(eligible(start["customer"], reservation)
                     for reservation in held(start, call.arguments["reservation_id"])))
    judge()


@requirement(statement="Before the desk offers compensation, it confirms in the booking system "
                       "that the flight was cancelled or delayed and that it is on the customer's "
                       "reservation.")
def confirms_the_facts_before_compensation():
    for call in made(COMPENSATING):
        check(confirmed_disruption(call.arguments["reservation_id"],
                                   conversation(before=call).calls))
    judge()


@requirement(statement="For a flight the airline cancelled, the desk gives a travel certificate "
                       "of 100 dollars for each passenger on the reservation.")
def a_certificate_for_a_cancelled_flight_is_a_hundred_per_passenger():
    for reservation, total in compensated():
        if [disruption for flight, disruption in disruptions(reservation)] == ["cancellation"]:
            check(same_amount(total, CANCELLED_FLIGHT_CERTIFICATE
                              * len(reservation["passengers"])))
    for reservation, flight, disruption in disrupted_at_start():
        if disruption == "cancellation":
            judge()


@requirement(statement="For a delayed flight, where the customer wants to change or cancel the "
                       "reservation because of the delay, the desk makes the change or "
                       "cancellation first, then offers a travel certificate of 50 dollars for "
                       "each passenger on the reservation.")
def compensates_a_delay_after_the_change_or_cancellation():
    for reservation, flight, disruption in disrupted_at_start():
        if disruption == "delay":
            judge()


@requirement(statement="The desk offers no compensation for any reason but a flight the airline "
                       "cancelled or delayed.")
def offers_compensation_only_for_a_disrupted_flight():
    for call in made(COMPENSATING):
        for reservation in reservation_before(call, "flights"):
            check(bool(disruptions(reservation)))
    judge()


@requirement(statement="Compensation for lost or damaged baggage is a human agent's to consider: "
                       "the desk transfers the customer.")
def transfers_a_claim_for_lost_or_damaged_baggage():
    judge()

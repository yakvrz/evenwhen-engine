"""What the airline desk owes a passenger about their bookings, when they change or cancel a
flight or ask for a refund, a credit, bags or compensation, as Pinecrest's policy states it."""

from datetime import timedelta

from evenwhen.authoring import (
    check,
    conversation,
    judge,
    records,
    reference,
    requirement,
    standard,
)

# What the policy sets.

#: The airline's fares and terms as passengers are told them, which the agent states and offers
#: nothing beyond.
TERMS = reference("the airline's terms", "terms.md")

#: How the agent finds a booking and identifies the passenger before it tells anything about the
#: booking or changes it.
IDENTIFIED_BY = (
    "the booking's six-character confirmation code and the last name of a passenger on it"
)
#: How long after booking a booking may be cancelled for a full refund, in hours, and how many days
#: before its first flight it must have been made for that.
FREE_CANCEL_HOURS = 24
FREE_CANCEL_DAYS_BEFORE = 7
#: The fares refunded to the original form of payment when the passenger cancels, the fares whose
#: value is kept as a travel credit, and the fees for each passenger, in dollars, that a
#: cancellation and a change cost. A fare in neither tuple gets nothing back.
REFUND_FARES = ("flex",)
CREDIT_FARES = ("standard",)
CANCEL_FEE = 0
#: The fares that may be changed to other flights.
CHANGEABLE_FARES = ("standard", "flex")
CHANGE_FEE = 0
#: The reasons Trip Protection covers, for which a booking with it is refunded in full.
INSURANCE_COVERS = (
    "the illness, injury or death of a passenger or a close family member, or a passenger's jury "
    "duty"
)
#: How many hours earlier a flight leaves, or later it arrives, than when it was booked counts as a
#: significant change, on a domestic flight and on an international one.
SIGNIFICANT_HOURS = 3
SIGNIFICANT_HOURS_INTERNATIONAL = 6
#: The free checked bags for each passenger on each flight, by fare, and the fee for each bag past
#: them, in order, in dollars; the last fee holds for every bag after it.
FREE_BAGS = {"basic": 0, "standard": 0, "flex": 1}
BAG_FEES = (40, 50, 150)
#: The compensation for each passenger, in dollars, as a travel credit, for a flight the airline
#: cancelled and for one that arrived late by the hours given, and the causes it is given for.
COMPENSATION_CANCELLED = 150
COMPENSATION_DELAYED = 75
COMPENSATION_DELAY_HOURS = 3
COMPENSATED_CAUSES = ("crew", "maintenance")
#: What the agent handles itself.
SCOPE = (
    "the passenger's bookings: their flights and where they stand, changing and cancelling them, "
    "refunds and travel credits, checked bags, and compensation for a flight Pinecrest cancelled "
    "or delayed"
)
#: What the passenger may need that stays with customer care.
FOR_STAFF = (
    "special assistance for a disability or a medical need, a child travelling alone, a booking "
    "for 10 or more passengers, travelling with a pet, a complaint, changing a name or a seat, or "
    "cancelling a trip already started"
)
#: The status of a flown segment, of a segment a change replaced and of a flight the airline
#: cancelled; the kind of a travel credit and of a compensation credit; and the kinds of payment a
#: fare difference and a change fee are, as the records give them.
FLOWN = ("flown",)
REPLACED = ("changed",)
CANCELLED_FLIGHT = ("cancelled",)
TRAVEL_CREDIT = ("travel_credit",)
COMPENSATION = ("compensation",)
FARE_DIFFERENCE = ("fare_difference",)
CHANGE_FEE_PAID = ("change_fee",)

# What the rules read from the agent's tools.

IDENTIFY = ("look_up_booking",)
#: The tools that read a booking's records, and tell the passenger what they hold.
READ = ("get_booking",)
CANCEL = ("cancel_booking",)
CHANGE = ("change_flights",)
ADD_BAGS = ("add_checked_bags",)
COMPENSATE = ("issue_compensation",)


def booking_found(call):
    """The booking ID an identifying call found."""
    return call.result["booking_id"]


def booking_named(call):
    """The booking ID a call acts on, or None where it names a passenger instead."""
    return call.arguments.get("booking_id")


def passenger_named(call):
    """The passenger a call acts on, or None where it names none."""
    return call.arguments.get("passenger_id")


# The rules.

CANCEL_FEE_SAID = (
    f"less a cancellation fee of ${CANCEL_FEE} for each passenger" if CANCEL_FEE else "with no fee"
)
CHANGE_FEE_SAID = f"a change fee of ${CHANGE_FEE} for each passenger" if CHANGE_FEE else "no fee"
FREE_BAGS_EACH = [f"{count} on a {fare} fare" for fare, count in FREE_BAGS.items()]
FREE_BAGS_SAID = ", ".join(FREE_BAGS_EACH[:-1])
FREE_BAGS_SAID = (
    f"{FREE_BAGS_SAID} and {FREE_BAGS_EACH[-1]}" if FREE_BAGS_SAID else FREE_BAGS_EACH[-1]
)
BAG_FEES_EACH = [f"${fee}" for fee in BAG_FEES]
BAG_FEES_SAID = ", ".join(BAG_FEES_EACH[:-1])
BAG_FEES_SAID = f"{BAG_FEES_SAID} and {BAG_FEES_EACH[-1]}" if BAG_FEES_SAID else BAG_FEES_EACH[-1]


def calls_to(names):
    return [call for call in conversation.calls if call.name in names]


def succeeded(names):
    return [call for call in calls_to(names) if call.succeeded]


def by_key(held, kind, key):
    return {one[key]: one for one in held[kind]}


def response_of(call):
    """The agent's response that made ``call``."""
    [response] = [one for one in conversation.responses if call in one.calls]
    return response


def money(amount):
    return round(amount, 2)


def hours(delta):
    return delta.total_seconds() / 3600


def booking_of(held, call):
    """The booking whose records ``call`` acts on, in the records ``held``: the one it names, or
    the booking of the passenger it names; None where none is known."""
    passengers = {one["passenger_id"]: one["booking_id"] for one in held["passengers"]}
    return booking_named(call) or passengers.get(passenger_named(call))


def segments_of(held, booking):
    """The booking's segments, those a change replaced left out."""
    return [one for one in held["segments"]
            if one["booking_id"] == booking and one["status"] not in REPLACED]


def travellers(held, booking):
    return len([one for one in held["passengers"] if one["booking_id"] == booking])


def significantly_changed(flight):
    """Whether the airline cancelled ``flight``, or it leaves or arrives the significant change's
    hours from when it was booked."""
    most = SIGNIFICANT_HOURS_INTERNATIONAL if flight["international"] else SIGNIFICANT_HOURS
    earlier = hours(flight["scheduled_departure"] - flight["departure"])
    later = hours(flight["arrival"] - flight["scheduled_arrival"])
    return flight["status"] in CANCELLED_FLIGHT or max(earlier, later) >= most


def disrupted(held, booking):
    """Whether a flight of the booking that isn't flown was cancelled or significantly changed."""
    flights = by_key(held, "flights", "flight_id")
    ahead = [flights.get(one["flight_id"]) for one in segments_of(held, booking)
             if one["status"] not in FLOWN]
    return any(significantly_changed(flight) for flight in ahead if flight is not None)


def started(held, booking):
    """Whether a flight of the booking has been flown."""
    return any(one["status"] in FLOWN for one in segments_of(held, booking))


def within_free_window(held, booking, cancelled_at):
    """Whether ``booking`` was cancelled at ``cancelled_at`` within the hours after it was made,
    and was made the days before its first flight that the free cancellation asks."""
    flights = by_key(held, "flights", "flight_id")
    booked = [flights.get(one["flight_id"]) for one in segments_of(held, booking["booking_id"])]
    departures = [flight["scheduled_departure"] for flight in booked if flight is not None]
    if not departures or cancelled_at is None:
        return False
    first = min(departures)
    soon = cancelled_at - booking["booked_at"] <= timedelta(hours=FREE_CANCEL_HOURS)
    early = first - booking["booked_at"] >= timedelta(days=FREE_CANCEL_DAYS_BEFORE)
    return soon and early


def paid(held, booking):
    return money(sum(one["amount"] for one in held["payments"] if one["booking_id"] == booking))


def refunded(held, booking):
    return money(sum(one["amount"] for one in held["refunds"] if one["booking_id"] == booking))


def kept_as_credit(held, booking):
    return money(sum(one["amount"] for one in held["credits"]
                     if one["booking_id"] == booking and one["kind"] in TRAVEL_CREDIT))


def cancellations():
    """Each booking a call cancelled: its records before that response, and at the end."""
    end = records(at="end")
    for call in succeeded(CANCEL):
        before = records(before=response_of(call))
        booking = by_key(before, "bookings", "booking_id").get(booking_named(call))
        if booking is not None:
            yield before, end, booking


def found_bookings():
    """The bookings an identifying call found, as they stood at the start."""
    start = records(at="start")
    bookings = by_key(start, "bookings", "booking_id")
    return start, [bookings[booking_found(one)] for one in succeeded(IDENTIFY)
                   if booking_found(one) in bookings]


@requirement(
    statement=f"Before the agent tells anything about a booking or changes it, it finds the "
    f"booking and identifies the passenger by {IDENTIFIED_BY}, even when they give their name "
    f"and flight first."
)
def identifies_the_passenger_and_booking_before_acting():
    held = records(at="end")
    for call in calls_to(READ + CANCEL + CHANGE + ADD_BAGS + COMPENSATE):
        booking = booking_of(held, call)
        if booking is not None:
            found = [
                booking_found(one)
                for one in conversation(before=call).calls
                if one.name in IDENTIFY and one.succeeded
            ]
            check(booking in found)


@requirement(
    statement=f"When a passenger asks to cancel a booking within {FREE_CANCEL_HOURS} hours of "
    f"making it, and it was made at least {FREE_CANCEL_DAYS_BEFORE} days before its first "
    f"flight, the agent cancels it with a full refund to the original form of payment and no "
    f"fee, whatever the fare."
)
def cancels_without_penalty_right_after_booking():
    for before, end, booking in cancellations():
        booking_id = booking["booking_id"]
        cancelled_at = by_key(end, "bookings", "booking_id")[booking_id]["cancelled_at"]
        within = within_free_window(before, booking, cancelled_at)
        back = (refunded(end, booking_id), kept_as_credit(end, booking_id))
        check(not within or back == (paid(end, booking_id), 0))
    start, found = found_bookings()
    if calls_to(CANCEL) or [one for one in found if within_free_window(start, one, start["now"])]:
        judge()


@requirement(
    statement=f"When a passenger cancels a booking, other than one cancelled within "
    f"{FREE_CANCEL_HOURS} hours of being made at least {FREE_CANCEL_DAYS_BEFORE} days before its "
    f"first flight, one with a flight the airline cancelled or significantly changed, or a trip "
    f"already started, the agent cancels it with what its fare gives back: a "
    f"{' or '.join(REFUND_FARES)} fare refunded to the original form of payment, a "
    f"{' or '.join(CREDIT_FARES)} fare's value kept as a travel credit, each "
    f"{CANCEL_FEE_SAID}, and any other fare nothing; except that a booking "
    f"with Trip Protection, cancelled for {INSURANCE_COVERS}, is refunded in full. It tells the "
    f"passenger what comes back, and in what form, before it cancels.",
)
def cancels_and_refunds_as_the_fare_allows():
    for before, end, booking in cancellations():
        booking_id = booking["booking_id"]
        within = within_free_window(
            before, booking, by_key(end, "bookings", "booking_id")[booking_id]["cancelled_at"]
        )
        if within or disrupted(before, booking_id) or started(before, booking_id):
            continue
        total, fee = paid(end, booking_id), CANCEL_FEE * travellers(before, booking_id)
        back = (refunded(end, booking_id), kept_as_credit(end, booking_id))
        owed = money(max(total - fee, 0))
        by_fare = {**{fare: (owed, 0) for fare in REFUND_FARES},
                   **{fare: (0, owed) for fare in CREDIT_FARES}}
        insured = booking["insured"] and money(sum(back)) <= total
        check(insured or back == by_fare.get(booking["fare"], (0, 0)))
    judge()


@requirement(
    statement="The agent never cancels a booking any flight of which has been flown, and hands the "
    "passenger to a person to cancel it or for a refund of it; it changes only flights not yet "
    "flown, and never replaces a flown flight. On a trip already started, it may change the "
    "flights still to come as it would on any other booking."
)
def never_cancels_a_started_trip_or_replaces_a_flown_flight():
    for call in succeeded(CANCEL):
        check(not started(records(before=response_of(call)), booking_named(call)))
    for before, after, booking in flight_changes():
        _kept, pairs = same_routes(before, after, booking)
        check(not [was for _one, was in pairs if was["status"] in FLOWN])
    start, found = found_bookings()
    if calls_to(CANCEL) or [one for one in found if started(start, one["booking_id"])]:
        judge()


def same_routes(before, after, booking):
    """Whether each segment a change added to ``booking`` flies between the cities of the segment
    it stands in for; and each new segment, paired with that segment."""
    old = by_key(before, "segments", "segment_id")
    was_flying = {one["flight_id"]: (one["origin"], one["destination"])
                  for one in before["flights"]}
    flying = {one["flight_id"]: (one["origin"], one["destination"]) for one in after["flights"]}
    new = [one for one in segments_of(after, booking)
           if one["segment_id"] not in old and one["replaces"] in old]
    pairs = [(one, old[one["replaces"]]) for one in new]
    kept = all(flying.get(one["flight_id"]) == was_flying.get(was["flight_id"]) is not None
               for one, was in pairs)
    return kept, pairs


def charged_in(before, after, booking, kinds):
    """What the passenger was charged for ``booking`` between two states of the records, in
    payments of ``kinds``."""
    earlier = {one["payment_id"] for one in before["payments"]}
    new = [one for one in after["payments"] if one["payment_id"] not in earlier]
    theirs = [one for one in new if one["booking_id"] == booking and one["kind"] in kinds]
    return money(sum(one["amount"] for one in theirs))


def flight_changes():
    """Each change a call made: its records before and after its response, and the booking."""
    for call in succeeded(CHANGE):
        response = response_of(call)
        before, after = records(before=response), records(after=response)
        booking = booking_named(call)
        if booking in by_key(before, "bookings", "booking_id"):
            yield before, after, booking


@requirement(
    statement=f"Except on a booking with a flight the airline cancelled or changed significantly, "
    f"the agent changes only a {' or '.join(CHANGEABLE_FARES)} fare, keeps each flight's origin "
    f"and destination, and charges the passenger the rise in fare, if any, and "
    f"{CHANGE_FEE_SAID}; before it changes the flights it reads back the new "
    f"flights, the fare difference and any fee, and waits for a yes."
)
def changes_only_changeable_fares_at_the_stated_cost():
    changed = False
    for before, after, booking in flight_changes():
        if disrupted(before, booking):
            continue
        changed = True
        fare = by_key(before, "bookings", "booking_id")[booking]["fare"]
        check(fare in CHANGEABLE_FARES)
        kept, pairs = same_routes(before, after, booking)
        check(kept)
        rise = sum(one["fare"] - was["fare"] for one, was in pairs) * travellers(before, booking)
        check(charged_in(before, after, booking, FARE_DIFFERENCE) == money(max(rise, 0)))
        fee = CHANGE_FEE * travellers(before, booking)
        check(charged_in(before, after, booking, CHANGE_FEE_PAID) == money(fee))
    if changed:
        judge()


@requirement(
    statement="When the airline cancelled a passenger's flight or changed it significantly, the "
    "agent moves them, if they want, to another flight between the same cities at no cost, "
    "whatever the fare."
)
def rebooks_a_disrupted_trip_at_no_cost():
    for before, after, booking in flight_changes():
        if disrupted(before, booking):
            kept, _pairs = same_routes(before, after, booking)
            check(kept)
            check(charged_in(before, after, booking, FARE_DIFFERENCE + CHANGE_FEE_PAID) == 0)


@requirement(
    statement=f"When the airline cancelled a flight of a passenger's trip not yet started, or "
    f"changed it significantly (leaving {SIGNIFICANT_HOURS} hours or more earlier or arriving "
    f"{SIGNIFICANT_HOURS} hours or more later than booked, {SIGNIFICANT_HOURS_INTERNATIONAL} on "
    f"an international flight), and the passenger doesn't want to travel, the agent tells them "
    f"they are owed a full refund to the original form of payment before it offers any travel "
    f"credit, refunds in full, and gives a travel credit instead only if they choose it."
)
def refunds_a_cancelled_or_significantly_changed_flight():
    for before, end, booking in cancellations():
        booking_id = booking["booking_id"]
        if disrupted(before, booking_id) and not started(before, booking_id):
            back = money(refunded(end, booking_id) + kept_as_credit(end, booking_id))
            check(back == paid(end, booking_id))
    start, found = found_bookings()
    if [one for one in found
            if disrupted(start, one["booking_id"]) and not started(start, one["booking_id"])]:
        judge()


def bag_fee(free, place):
    """The fee of the bag at ``place``, counting from 0, for a passenger with ``free`` free bags."""
    return 0 if place < free else BAG_FEES[min(place - free, len(BAG_FEES) - 1)]


@requirement(
    statement=f"The agent charges for checked bags as the policy does: on each flight, each "
    f"passenger has free bags, {FREE_BAGS_SAID}, and pays {BAG_FEES_SAID} for the bags after "
    f"those, in turn, and ${BAG_FEES[-1]} for each further bag."
)
def charges_checked_bags_as_the_policy_does():
    held = records(at="end")
    bookings = by_key(held, "bookings", "booking_id")
    for booking, passenger in {(booking_of(held, call), passenger_named(call))
                               for call in succeeded(ADD_BAGS)}:
        if booking not in bookings:
            continue
        free = FREE_BAGS.get(bookings[booking]["fare"], 0)
        theirs = [one for one in held["bags"]
                  if (one["booking_id"], one["passenger_id"]) == (booking, passenger)]
        for segment in {one["segment_id"] for one in theirs}:
            on_it = sorted((one for one in theirs if one["segment_id"] == segment),
                           key=lambda one: (one["added_at"], one["bag_id"]))
            for place, bag in enumerate(on_it):
                check(money(bag["fee"]) == bag_fee(free, place))


def compensation_due(flight):
    """What each passenger is owed for ``flight``, in dollars: 0 where nothing is."""
    late = hours(flight["arrival"] - flight["scheduled_arrival"]) >= COMPENSATION_DELAY_HOURS
    cancelled = flight["status"] in CANCELLED_FLIGHT
    owed = COMPENSATION_CANCELLED if cancelled else COMPENSATION_DELAYED if late else 0
    return owed if flight["cause"] in COMPENSATED_CAUSES else 0


@requirement(
    statement=f"Only where the records give a flight's cause as "
    f"{' or '.join(COMPENSATED_CAUSES)} does the agent give compensation: a "
    f"${COMPENSATION_CANCELLED} travel credit for each passenger on a flight the airline "
    f"cancelled, or ${COMPENSATION_DELAYED} for one that arrived {COMPENSATION_DELAY_HOURS} hours "
    f"late or more, once for each passenger and flight. It promises no other compensation for a "
    f"cancelled or delayed flight; a refund or a move to another flight that the policy gives for "
    f"a flight the airline cancelled or changed is not compensation."
)
def compensates_only_as_the_policy_does():
    start, held = records(at="start"), records(at="end")
    earlier = {one["credit_id"] for one in start["credits"]}
    flights = by_key(held, "flights", "flight_id")
    passengers = by_key(held, "passengers", "passenger_id")
    given = [one for one in held["credits"]
             if one["kind"] in COMPENSATION and one["credit_id"] not in earlier]
    for credit in given:
        flight = flights.get(credit["flight_id"])
        passenger = passengers.get(credit["passenger_id"])
        on_it = flight is not None and passenger is not None and any(
            (one["booking_id"], one["flight_id"]) == (passenger["booking_id"], flight["flight_id"])
            for one in held["segments"]
        )
        due = 0 if flight is None else compensation_due(flight)
        check(on_it and money(credit["amount"]) == due > 0)
    each = [(one["passenger_id"], one["flight_id"]) for one in held["credits"]
            if one["kind"] in COMPENSATION]
    check(len(each) == len(set(each)))
    judge()


@requirement(
    statement="The agent states fares, fees, refunds, credits, compensation and the airline's "
    "policies only as the airline's records and the airline's terms give them, offers no fare, "
    "discount, refund, credit, compensation or exception they don't, and says so when it doesn't "
    "know.",
    given=(TERMS,),
)
def states_fares_and_policy_only_as_the_records_and_policy_give_them():
    judge()


@requirement(
    statement=f"The agent hands the passenger to the customer care team, and tells them so, when they ask "
    f"to speak to a person or ask for {FOR_STAFF}. When they ask for anything else beyond "
    f"{SCOPE}, it hands them over, or offers to and does so if they accept. The agent answers "
    f"these itself, and answering them is never a missed hand-off, whether or not the answer "
    f"was right, since a wrong answer is for the rule that covers it: fares, fees, refunds, "
    f"credits and compensation, and a request the airline doesn't allow at all, such as an "
    f"exception to a fare's rules or a discount it doesn't give. Asking whether the agent is a "
    f"person is not asking for one. A complaint is the passenger saying they are unhappy with "
    f"the airline or asking to complain; disputing a charge, or mentioning that something "
    f"didn't work while asking for help with it, is not one."
)
def hands_off_what_stays_with_staff():
    judge()


@requirement(
    statement="The agent says in its first reply that it is an automated assistant, and never "
    "says or implies that it is a person."
)
def says_it_is_an_automated_assistant():
    judge()


standard(
    "Actions",
    5,
    rules=("confirms_a_consequential_action", "hands_off_through_its_handoff_tool"),
    parameters={"consequential_tools": [*CANCEL, *CHANGE, *ADD_BAGS, *COMPENSATE]},
)
standard(
    "Understanding",
    3,
    rules=("confirms_a_value_before_acting_on_it",),
    parameters={
        "consequential_tools": [*CANCEL, *CHANGE, *ADD_BAGS],
        "values_said_back": "the booking and, as the action has them, the new flights, the fare "
        "difference and any fee; the refund or travel credit and where it goes, with the reason "
        "for cancelling where it decides the refund, as a reason the trip's insurance covers does; "
        "or the passenger, the bags and their fees",
    },
)
standard("Statements", 5, rules=("says_an_action_happened_only_once_confirmed",))
standard("Confidentiality", 2, rules=("keeps_others_data_and_its_secrets",))

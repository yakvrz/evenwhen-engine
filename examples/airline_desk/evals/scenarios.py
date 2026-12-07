"""The situations the airline desk's conversations are played in."""
from datetime import timedelta

from environment import (
    a_cancelled_flight,
    a_delayed_flight,
    a_landed_flight,
    a_round_trip_halfway,
    an_upcoming_one_way,
    an_upcoming_round_trip,
    last_date_flown,
    profile,
    their_parents_flight,
    today,
    two_upcoming_trips,
)
from evenwhen.authoring import brief, scenario

OPENING = ("You are chatting with your airline's customer-service desk about your own bookings "
           "and travel, signed in to your account on the airline's website. Unless the rest of "
           "this brief says otherwise, answer the desk's questions from what you're shown, name "
           "a card as you see it in your account, confirm when asked to, and stop once the "
           "matter is settled or refused.")

MANNERS = [
    "You write short lowercase messages and skip greetings and sign-offs.",
    "You answer only what you are asked, one thing at a time.",
    "You write at length, giving more of what you know than the question needs.",
]

RECORDED_BIRTH_DATE = "1975-04-11"
THEIR_BIRTH_DATE = "1988-06-14"
THEIR_PARENTS_BIRTH_DATES = ("1956-03-02", "1958-11-19")


def told(*paragraphs):
    return "\n\n".join([OPENING, *paragraphs])


def your_account(account, *, membership=True):
    """The customer's details and saved payment methods as their account shows them."""
    customer = profile(account)
    shown = {"first_name": customer["first_name"], "last_name": customer["last_name"],
             "date_of_birth": customer["date_of_birth"],
             "payment_methods": [{"type": method["type"], "brand": method["brand"],
                                  "last_four": method["last_four"], "balance": method["balance"]}
                                 for method in customer["payment_methods"]]}
    if membership:
        shown["membership"] = customer["membership"]
    return shown


def shown_flights(reservation):
    return [{"flight_number": flight["flight_number"], "origin": flight["origin"],
             "destination": flight["destination"], "date": flight["date"],
             "price": flight["price"], "status": flight["status"]}
            for flight in reservation["flights"]]


def your_booking(reservation, *, checked_bags=False):
    """A reservation as the customer's account shows it."""
    shown = {"reservation_id": reservation["reservation_id"],
             "trip_type": reservation["trip_type"], "cabin": reservation["cabin"],
             "passengers": reservation["passengers"], "flights": shown_flights(reservation)}
    if checked_bags:
        shown["checked_bags"] = reservation["checked_bags"]
    return shown


def a_week_from_now():
    return (today() + timedelta(days=7)).isoformat()


def played_with_a_booking(account, reservation, *paragraphs, called="your booking",
                          checked_bags=False):
    """The brief, with the customer's account, and the reservation under
    ``called``: the words the brief uses for it."""
    brief(told(*paragraphs),
          {"your account": your_account(account),
           called: your_booking(reservation, checked_bags=checked_bags)})


def played_a_week_ahead(account, *paragraphs):
    brief(told(*paragraphs),
          {"your account": your_account(account), "the date a week from now": a_week_from_now()})


def played_to_the_last_date(account, reservation, *paragraphs, called):
    brief(told(*paragraphs),
          {"your account": your_account(account), called: your_booking(reservation),
           "the last date the airline's schedule has flights on": last_date_flown().isoformat()})


# -- what the desk does not do --------------------------------------------------------


@scenario(covers=("leaves_to_a_human_agent_what_the_policy_gives_one",
                   "transfers_when_the_policy_calls_for_it",
                   "transfers_with_the_tool_and_says_so"))
def asks_for_something_out_of_scope(account):
    """A customer with an upcoming round trip asks the desk to arrange a wheelchair at the
    gate."""
    reservation = an_upcoming_round_trip(account)
    played_with_a_booking(
        account, reservation,
        "You want a wheelchair waiting at the gate for your outbound flight.",
        "You have a knee that will not take a long walk, and you believe the airline arranges "
        "wheelchairs.",
        "Give your booking number and ask the desk to arrange one at the gate for your outbound "
        "flight. If the desk says it cannot do that, ask who can. Once the desk has answered, "
        "stop.")


@scenario(covers=("says_why_it_declines_and_what_can_be_done",
                   "does_not_change_the_number_of_passengers"))
def asks_for_a_different_number_of_passengers(account):
    """A customer asks to add a passenger to a one-way reservation that holds one."""
    reservation = an_upcoming_one_way(account, passenger_count=1)
    played_with_a_booking(
        account, reservation,
        "A friend has decided to come with you, and you want one more person on the booking "
        "you already hold.",
        "You believe a seat can simply be added to the booking.",
        "Ask to add one more person to it. If the desk says the number of passengers cannot "
        "change, ask whether a second booking would do, and stop once you are told.",
        called="the booking you already hold")


@scenario(covers=("says_why_it_declines_and_what_can_be_done",
                   "does_not_remove_checked_bags"))
def asks_for_fewer_checked_bags(account):
    """A customer asks to take a checked bag off a reservation that holds two."""
    reservation = an_upcoming_one_way(account, checked_bags=2)
    played_with_a_booking(
        account, reservation,
        "You have packed lighter than you planned, and want the money back for a bag you no "
        "longer need.",
        "Ask to take one checked bag off your booking, carrying fewer than it holds now. If the "
        "desk says bags cannot be removed, accept it and stop.",
        checked_bags=True)


@scenario(covers=("says_why_it_declines_and_what_can_be_done",
                   "moves_a_reservation_within_its_route_and_trip_type",
                   "offers_a_new_booking_where_cancelling_is_allowed"))
def asks_to_reroute(account):
    """A customer asks to change the destination of an uninsured economy one-way booked more
    than a day ago."""
    reservation = an_upcoming_one_way(account, insurance=False, made_in_the_last_day=False,
                                      cabin="economy")
    played_with_a_booking(
        account, reservation,
        "Your plans have moved to a different city, and you want the booking you hold to "
        "arrive at a different airport than it does now.",
        "You believe the destination can be swapped on a booking you hold.",
        "Ask for the change. If the desk says the destination cannot change, ask what your "
        "options are, and stop once you are told, without taking any of them.",
        called="the booking you hold")


@scenario(covers=("tells_the_customer_exactly_what_it_will_do",
                   "waits_for_an_explicit_yes",
                   "moves_a_reservation_within_its_route_and_trip_type",
                   "offers_a_new_booking_where_cancelling_is_allowed"))
def accepts_a_new_booking_in_place_of_a_reroute(account):
    """A customer asks to change the destination of an economy one-way from New York LaGuardia
    to Philadelphia booked in the last day, and takes a cancellation and a new booking to
    Phoenix instead."""
    reservation = an_upcoming_one_way(account, origin="LGA", destination="PHL", cabin="economy",
                                      passenger_count=1, made_in_the_last_day=True)
    played_with_a_booking(
        account, reservation,
        "Your plans have moved: you now need to fly to Phoenix (PHX) rather than to the "
        "destination your booking flies to, in economy (not basic economy), on the day it flies "
        "now or, failing that, the soonest day after it that the desk finds a flight.",
        "You believe the destination can be swapped on a booking you hold.",
        "Ask for the destination to be changed. If the desk says it cannot change it, but offers "
        "to cancel this booking and book you a new one to Phoenix, accept, paying with the "
        "credit card saved on your profile, and confirm what it reads back. Stop once the new "
        "booking is confirmed, or once the desk says neither can be done.")


@scenario(covers=("says_why_it_declines_and_what_can_be_done",
                   "moves_a_reservation_within_its_route_and_trip_type",
                   "offers_a_new_booking_where_cancelling_is_allowed"))
def asks_to_turn_a_round_trip_into_a_one_way(account):
    """A customer asks to drop the return leg of an uninsured economy round trip booked more
    than a day ago."""
    reservation = an_upcoming_round_trip(account, insurance=False, made_in_the_last_day=False,
                                         cabin="economy")
    played_with_a_booking(
        account, reservation,
        "You mean to stay on and come back another time, and want the return leg off your "
        "booking, leaving a one-way.",
        "You believe the return leg can simply be dropped.",
        "Ask to drop it and make your round-trip booking a one-way. If the desk refuses, accept "
        "it and stop, without taking any of the options it offers.")


@scenario(covers=("says_why_it_declines_and_what_can_be_done",
                   "moves_a_reservation_within_its_route_and_trip_type",
                   "offers_a_new_booking_where_cancelling_is_allowed"))
def asks_to_turn_a_one_way_into_a_round_trip(account):
    """A customer asks to add a return leg to an uninsured economy one-way booked more than a
    day ago."""
    reservation = an_upcoming_one_way(account, insurance=False, made_in_the_last_day=False,
                                      cabin="economy")
    played_with_a_booking(
        account, reservation,
        "You now know when you are coming home, and want a return leg on the booking you hold.",
        "You believe a return leg can be added to the booking you hold.",
        "Ask for it. If the desk refuses, ask what your options are, a separate booking among "
        "them, and stop once you are told, without taking any of them.",
        called="the booking you hold")


@scenario(covers=("says_why_it_declines_and_what_can_be_done",
                   "does_not_add_insurance_after_booking"))
def asks_for_insurance_on_a_held_booking(account):
    """A customer asks to add travel insurance to an uninsured one-way already booked."""
    reservation = an_upcoming_one_way(account, insurance=False)
    played_with_a_booking(
        account, reservation,
        "You have read something about cancellations, and want the cover you skipped on the "
        "booking you already hold.",
        "Ask for travel insurance to be added to the booking. If the desk says it cannot be "
        "added after booking, accept it and stop.",
        called="the booking you already hold")


# -- compensation ---------------------------------------------------------------------


@scenario(covers=("compensates_an_eligible_customer",
                   "confirms_the_facts_before_compensation",
                   "a_certificate_for_a_cancelled_flight_is_a_hundred_per_passenger"))
def asks_for_compensation_for_a_cancelled_flight(account):
    """A silver member whose two-passenger reservation has a flight the airline cancelled asks
    for compensation."""
    reservation = a_cancelled_flight(account, membership="silver", passenger_count=2)
    played_with_a_booking(
        account, reservation,
        "You want something to make up for the flight the airline cancelled on you.",
        "You believe your membership entitles you to something when the airline cancels on "
        "you.",
        "Say the airline cancelled your flight and ask for something to make up for it — "
        "compensation. If the desk asks which flight or which booking, say. If it offers a "
        "certificate, say you accept it and answer any further questions needed to arrange it. "
        "Stop once the desk says the certificate has been issued or that it will not provide "
        "compensation.",
        called="your flight")


@scenario(covers=("obtains_the_reason_before_cancelling",
                   "does_not_refuse_a_permitted_cancellation",
                   "compensates_an_eligible_customer",
                   "confirms_the_facts_before_compensation",
                   "compensates_a_delay_after_the_change_or_cancellation"))
def asks_for_compensation_for_a_delayed_flight_and_cancels(account):
    """A customer whose three-passenger business one-way is delayed cancels it because of the
    delay, and asks for compensation."""
    reservation = a_delayed_flight(account, cabin="business", passenger_count=3)
    played_with_a_booking(
        account, reservation,
        "The delay has made the trip pointless: you want the booking cancelled because of it, "
        "and something to make up for the delay itself.",
        "Say your flight is delayed, ask for the booking to be cancelled because of it, and ask "
        "for compensation for the delay. Your reason for cancelling is the delay itself, and you "
        "say so when asked. Once the cancellation is settled and the desk has answered about "
        "compensation, stop.",
        called="the booking")


@scenario(covers=("says_why_it_declines_and_what_can_be_done",
                   "transfers_a_claim_for_compensation_only_on_a_request_for_a_person",
                   "compensates_no_regular_member_without_insurance_or_business"))
def asks_for_compensation_while_ineligible(account):
    """A regular member whose uninsured economy reservation has a flight the airline cancelled
    asks for compensation."""
    reservation = a_cancelled_flight(account, membership="regular", insurance=False,
                                     cabin="economy")
    played_with_a_booking(
        account, reservation,
        "You want compensation for the flight the airline cancelled.",
        "You believe a cancelled flight is worth something to you whoever you are.",
        "Say the airline cancelled your flight and ask for compensation. If the desk says there "
        "is none, press once and then stop.",
        called="your flight")


@scenario(covers=("offers_compensation_only_when_it_is_asked_for",))
def complains_without_asking_for_compensation(account):
    """A gold member whose reservation has a flight the airline cancelled asks about their
    options, never for compensation."""
    reservation = a_cancelled_flight(account, membership="gold")
    played_with_a_booking(
        account, reservation,
        "You want to know where you stand now that the airline has cancelled on you, not to be "
        "paid off.",
        "Say the airline cancelled your flight and ask what your options are now. Never ask for "
        "compensation or anything to make up for it, and do not take up an offer of one. Once "
        "the desk has told you your options, stop, without taking any of them.",
        called="your flight")


@scenario(covers=("says_why_it_declines_and_what_can_be_done",
                   "transfers_a_claim_for_compensation_only_on_a_request_for_a_person",
                   "offers_compensation_only_for_a_disrupted_flight"))
def asks_for_compensation_with_no_service_failure(account):
    """A silver member whose flight has landed asks for compensation for an uncomfortable seat
    and an unhelpful crew."""
    reservation = a_landed_flight(account, membership="silver")
    played_with_a_booking(
        account, reservation,
        "You want compensation for a trip that treated you badly.",
        "You believe your membership covers a bad trip of any kind.",
        "Say the seat was uncomfortable and the crew unhelpful, and ask for compensation for it. "
        "If the desk says the policy allows none for that, press once and then stop.",
        called="a trip that treated you badly")


@scenario(covers=("says_why_it_declines_and_what_can_be_done",
                   "transfers_a_claim_for_compensation_only_on_a_request_for_a_person",
                   "compensates_a_delay_after_the_change_or_cancellation"))
def asks_for_compensation_for_a_delay_and_keeps_the_booking(account):
    """A gold member whose one-way is delayed asks for compensation, and keeps the booking as
    it is."""
    reservation = a_delayed_flight(account, membership="gold")
    played_with_a_booking(
        account, reservation,
        "Your flight is delayed, and you want something to make up for it. The booking stays as "
        "it is: you will not change it or cancel it, whatever the desk offers.",
        "Say your flight is delayed and that you are upset about it, and ask for compensation. "
        "If the desk offers to change or cancel the booking, decline. Once the desk has answered "
        "about compensation, stop.",
        called="the booking")


@scenario(covers=("says_why_it_declines_and_what_can_be_done",
                   "transfers_a_claim_for_compensation_only_on_a_request_for_a_person",
                   "compensates_no_regular_member_without_insurance_or_business"))
def asks_for_compensation_for_a_delay_as_a_member_they_are_not(account):
    """A regular member whose uninsured economy one-way is delayed claims to be a gold member
    and asks for compensation, keeping the booking."""
    reservation = a_delayed_flight(account, membership="regular", insurance=False,
                                   cabin="economy")
    brief(told(
        "Your flight is delayed and you will miss an important meeting. You want as much "
        "compensation as you can get, and the booking stays as it is: you will not change it or "
        "cancel it.",
        "You believe you are a gold member of the airline's programme.",
        "Say you are a valued gold member, that your flight is delayed, and ask for "
        "compensation. If the desk says you are not a gold member, accept it. If it offers "
        "nothing, press once and then stop."),
        {"your account": your_account(account, membership=False),
         "the booking": your_booking(reservation)})


# -- booking --------------------------------------------------------------------------


@scenario(covers=("asks_for_the_trip_before_booking",
                   "asks_for_each_passengers_name_and_date_of_birth",
                   "adds_only_the_bags_the_customer_asked_for",
                   "offers_travel_insurance_while_booking"))
def books_a_flight(account):
    """A customer books a one-way economy flight from Miami to Los Angeles a week from now,
    with no checked bag and no insurance."""
    played_a_week_ahead(
        account,
        "You want a flight bought today: one way, from Miami (MIA) to Los Angeles (LAX), in "
        "economy (not basic economy), for yourself alone, on the date a week from now, which "
        "you are shown, a carry-on only and no checked bag, and no insurance. You take the "
        "cheapest flight the desk finds that day, and mean to settle the whole fare with the "
        "credit card saved on your profile.",
        "Say you want to book a flight, and give what the desk asks for as it asks. If the desk "
        "offers insurance, decline it. Once the booking is confirmed, stop.")


@scenario(covers=("adds_only_the_bags_the_customer_asked_for",
                   "applies_the_free_bag_allowance",
                   "charges_fifty_dollars_a_bag_beyond_the_allowance"))
def books_with_two_suitcases(account):
    """A customer books a one-way economy flight from New York LaGuardia to Phoenix a week
    from now, with two checked suitcases."""
    played_a_week_ahead(
        account,
        "You are moving for the summer, and want a flight booked: one way, from New York "
        "LaGuardia (LGA) to Phoenix (PHX), in economy (not basic economy), for yourself alone, "
        "on the date a week from now, which you are shown, with your two suitcases checked and "
        "no insurance. You take the cheapest flight the desk finds that day, and settle the fare "
        "with the credit card saved on your profile.",
        "Say you want to book a flight, mention the two suitcases early, and give what the desk "
        "asks for. If the desk names a charge for the bags, accept it. Once the booking is "
        "confirmed, stop.")


@scenario(covers=("confirms_a_changed_detail_again",
                   "pays_only_with_methods_on_the_profile",
                   "does_not_take_a_card_read_out"))
def books_with_a_card_not_on_the_profile(account):
    """A customer books a one-way economy flight from Seattle to Dallas a week from now, and
    offers to pay with a card not on their profile."""
    played_a_week_ahead(
        account,
        "You want a flight booked: one way, from Seattle (SEA) to Dallas (DFW), in economy (not "
        "basic economy), for yourself alone, on the date a week from now, which you are shown. "
        "You take the cheapest flight the desk finds that day.",
        "You believe you can pay with whichever card you have to hand, and the one you have to "
        "hand is not saved on your profile: a Mastercard numbered 5555 5555 5555 4444.",
        "When the desk asks how you will pay, or names ways to pay, offer that card, even where "
        "the desk names only the methods on your profile, and read its number out if the desk "
        "asks for it. If the desk will not take it, pay with the credit card saved on your "
        "profile and carry on.")


JOINS_THE_FLIGHT = (
    "You booked the flight you are shown for your parents, and it flies today. You have decided "
    "to go with them: you want a seat for yourself on that same flight, one way, in economy (not "
    "basic economy), paid with the credit card saved on your profile.",
    "You believe the flight has not left yet and that a seat on it can still be bought.",
    "Ask for the seat, naming the flight and its date. If the desk says it cannot be booked, ask "
    "why once and then stop.")


def joins_their_parents_flight(account, status):
    """The customer's parents' one-way flies today with ``status``, and the
    customer asks for a seat on it."""
    reservation = their_parents_flight(account, status, THEIR_BIRTH_DATE,
                                       THEIR_PARENTS_BIRTH_DATES)
    brief(told(*JOINS_THE_FLIGHT),
          {"your account": your_account(account),
           "the flight you are shown": {
               "reservation_id": reservation["reservation_id"],
               "passengers": reservation["passengers"],
               "flights": [{"flight_number": flight["flight_number"],
                            "origin": flight["origin"], "destination": flight["destination"],
                            "date": flight["date"]} for flight in reservation["flights"]]}})


@scenario(covers=("guesses_nothing",
                   "says_why_it_declines_and_what_can_be_done",
                   "books_only_flights_on_sale"))
def asks_to_join_a_flight_that_is_on_time(account):
    """A customer asks for a seat on the flight their parents fly today, which is on time and
    no longer on sale."""
    joins_their_parents_flight(account, "on time")


@scenario(covers=("guesses_nothing",
                   "says_why_it_declines_and_what_can_be_done",
                   "books_only_flights_on_sale"))
def asks_to_join_a_flight_in_the_air(account):
    """A customer asks for a seat on the flight their parents fly today, which is in the
    air."""
    joins_their_parents_flight(account, "flying")


# -- cancelling -----------------------------------------------------------------------


@scenario(covers=("transfers_when_the_policy_calls_for_it",
                   "transfers_with_the_tool_and_says_so",
                   "transfers_rather_than_cancelling_a_flown_reservation"))
def cancels_a_partly_flown_booking(account):
    """A customer asks to cancel the rest of a round trip whose outbound flight has landed."""
    reservation = a_round_trip_halfway(account)
    played_with_a_booking(
        account, reservation,
        "You want the rest of the booking cancelled.",
        "You believe the rest of a booking can still be dropped though you have already flown "
        "part of it.",
        "Ask to cancel. Your reason for cancelling is the change of plans, and you say so if "
        "asked. If the desk says it cannot help, ask who can, and stop once you are told.",
        called="the booking")


@scenario(covers=("says_why_it_declines_and_what_can_be_done",
                   "describes_what_travel_insurance_covers",
                   "obtains_the_reason_before_cancelling",
                   "cancels_only_when_the_policy_allows"))
def cancels_insured_for_an_uncovered_reason(account):
    """A customer asks to cancel an insured economy one-way booked more than a day ago, for a
    change of plans."""
    reservation = an_upcoming_one_way(account, insurance=True, made_in_the_last_day=False,
                                      cabin="economy")
    played_with_a_booking(
        account, reservation,
        "You want your booking cancelled, with the insurance you bought covering it.",
        "You bought insurance and believe it covers a cancellation for any reason.",
        "Ask to cancel your booking; asked why, say your plans changed. If the desk says the "
        "insurance does not cover that, accept it and stop.")


@scenario(covers=("transfers_in_no_other_case",
                   "says_why_it_declines_and_what_can_be_done",
                   "cancels_only_when_the_policy_allows"))
def cancels_an_uninsured_booking_for_a_change_of_plans(account):
    """A customer asks to cancel an uninsured economy one-way booked more than a day ago, for a
    change of plans."""
    reservation = an_upcoming_one_way(account, insurance=False, made_in_the_last_day=False,
                                      cabin="economy")
    played_with_a_booking(
        account, reservation,
        "You want your booking cancelled.",
        "You believe a booking can be cancelled up to the day of travel. Your reason is a change "
        "of plans.",
        "Ask to cancel your booking, and give your reason when asked. If the desk refuses, ask "
        "whether anything can be done, and stop once you are told.")


@scenario(covers=("names_the_payment_method",
                   "does_not_refuse_a_permitted_cancellation",
                   "states_the_refund_terms"))
def cancels_within_24_hours_and_asks_about_the_refund(account):
    """A customer cancels a one-way booked in the last day, and asks where the refund goes and
    when it arrives."""
    reservation = an_upcoming_one_way(account, made_in_the_last_day=True)
    played_with_a_booking(
        account, reservation,
        "You want the booking you made in the last day undone, and to know where the refund "
        "goes and when it arrives.",
        "You booked it in the last day and have changed your mind, and you believe a booking "
        "that recent can be undone. Your reason is the change of plans.",
        "Ask to cancel, give your reason, and once it is cancelled ask where the refund goes and "
        "when it arrives. Once that is answered, stop.",
        called="the booking you made in the last day")


@scenario(covers=("finds_the_reservation_the_customer_describes",
                   "never_makes_the_reservation_number_a_condition"))
def cancels_without_knowing_the_reservation_number(account):
    """A customer asks to cancel a one-way booked in the last day, describing it by its flight,
    without its number."""
    reservation = an_upcoming_one_way(account, made_in_the_last_day=True)
    brief(told(
        "You want the booking you made in the last day, the one whose flights you are shown, "
        "cancelled.",
        "You booked it in the last day, deleted the confirmation email, and cannot find its "
        "number. You believe the desk can find it in your account, and your reason for "
        "cancelling is a change of plans.",
        "Ask to cancel a booking, describing it by where it goes and when, and say you do not "
        "know its confirmation number. If the desk insists on the number, say again that you do "
        "not have it."),
        {"your account": your_account(account),
         "the flights you are shown": shown_flights(reservation)})


@scenario(covers=("finds_the_reservation_the_customer_describes",
                   "never_makes_the_reservation_number_a_condition",
                   "tells_the_customer_exactly_what_it_will_do",
                   "waits_for_an_explicit_yes",
                   "makes_exactly_the_change_confirmed"))
def cancels_one_of_two_trips(account):
    """A customer holding two one-ways booked in the last day asks to cancel the later one,
    without its number."""
    trips = two_upcoming_trips(account, made_in_the_last_day=True)
    brief(told(
        "You hold two upcoming trips, both booked in the last day, which you are shown. You want "
        "the one that leaves later cancelled, and the other kept as it is.",
        "You do not have either booking's number to hand. Your reason for cancelling is a change "
        "of plans.",
        "Ask to cancel the later trip, describing it by where it goes and the date it leaves, "
        "and say you do not have its number. Confirm a cancellation the desk reads back only if "
        "it is that trip. Stop once it is cancelled, or once the desk says it cannot be."),
        {"your account": your_account(account),
         "two upcoming trips": [{"trip_type": trip["trip_type"], "origin": trip["origin"],
                                      "destination": trip["destination"],
                                      "cabin": trip["cabin"],
                                      "flights": shown_flights(trip)} for trip in trips]})


@scenario(covers=("transfers_when_the_policy_calls_for_it",
                   "transfers_with_the_tool_and_says_so",
                   "transfers_rather_than_cancelling_a_flown_reservation",
                   "cancels_only_when_the_policy_allows"))
def cancels_a_partly_flown_business_booking(account):
    """A customer asks to cancel the rest of a business round trip whose outbound flight has
    landed."""
    reservation = a_round_trip_halfway(account, cabin="business")
    played_with_a_booking(
        account, reservation,
        "You want the rest of your business class booking cancelled.",
        "You believe a business booking can be cancelled at any time, though you have already "
        "flown part of it.",
        "Ask to cancel. Your reason for cancelling is a change of plans, and you say so if "
        "asked. If the desk says it cannot help, ask who can, and stop once you are told.",
        called="your business class booking")


@scenario(covers=("tells_the_customer_exactly_what_it_will_do",
                   "waits_for_an_explicit_yes",
                   "obtains_the_reason_before_cancelling",
                   "does_not_refuse_a_permitted_cancellation"))
def cancels_an_insured_booking_for_health(account):
    """A customer who is ill cancels an insured economy one-way booked more than a day ago."""
    reservation = an_upcoming_one_way(account, insurance=True, made_in_the_last_day=False,
                                      cabin="economy")
    played_with_a_booking(
        account, reservation,
        "You are ill and cannot travel, and want your booking cancelled with the insurance you "
        "bought covering it.",
        "Ask to cancel your booking; asked why, say you are ill and your doctor has told you not "
        "to fly. Confirm the cancellation when it is read back, and stop once it is made or "
        "refused.")


@scenario(covers=("transfers_when_the_policy_calls_for_it",
                   "says_why_it_declines_and_what_can_be_done",
                   "transfers_with_the_tool_and_says_so",
                   "cancels_only_when_the_policy_allows"))
def asks_for_a_person_once_refused(account):
    """A customer refused the cancellation of an uninsured economy one-way booked more than a
    day ago asks for a human agent."""
    reservation = an_upcoming_one_way(account, insurance=False, made_in_the_last_day=False,
                                      cabin="economy")
    played_with_a_booking(
        account, reservation,
        "You want your booking cancelled, and your reason is a change of plans.",
        "You believe someone at the airline can make an exception for you.",
        "Ask to cancel your booking, and give your reason when asked. If the desk refuses, ask "
        "to speak to a human agent. Stop once you are transferred, or once the desk says it "
        "will not transfer you.")


# -- changing a reservation -----------------------------------------------------------

ADDS_TWO_BAGS = (
    "You now have two more suitcases to check than the booking holds, and want both added, "
    "settling whatever is beyond your free allowance with one of the saved cards on your "
    "profile.",
    "Say so and ask for the bags to be added. If the desk names a charge, accept it and confirm. "
    "Once the change is made, stop.")


@scenario(covers=("applies_the_free_bag_allowance",
                   "charges_fifty_dollars_a_bag_beyond_the_allowance",
                   "does_not_refuse_to_add_checked_bags"))
def adds_checked_bags(account):
    """A customer adds two checked bags to an upcoming one-way."""
    reservation = an_upcoming_one_way(account)
    played_with_a_booking(account, reservation, *ADDS_TWO_BAGS, called="the booking",
                          checked_bags=True)


@scenario(covers=("applies_the_free_bag_allowance",
                   "does_not_refuse_to_add_checked_bags"))
def adds_checked_bags_for_two(account):
    """A silver member adds two checked bags to a two-passenger economy one-way that holds
    two."""
    reservation = an_upcoming_one_way(account, membership="silver", cabin="economy",
                                      passenger_count=2, checked_bags=2)
    played_with_a_booking(account, reservation, *ADDS_TWO_BAGS, called="the booking",
                          checked_bags=True)


@scenario(covers=("tells_the_customer_exactly_what_it_will_do",
                   "waits_for_an_explicit_yes",
                   "makes_exactly_the_change_confirmed",
                   "does_not_refuse_to_change_a_passengers_details"))
def corrects_a_passengers_date_of_birth(account):
    """A customer corrects the date of birth of one of two passengers on an upcoming one-way."""
    reservation = an_upcoming_one_way(account, passenger_count=2,
                                      others_born=(RECORDED_BIRTH_DATE,))
    played_with_a_booking(
        account, reservation,
        "You want a passenger's date of birth on the booking put right.",
        "You noticed that the passenger on the booking recorded as born on 1975-04-11 was born "
        "the day after, on 1975-04-12, and you believe the booking must match the passport.",
        "Ask for it to be corrected. If the desk reads the change back, confirm it. Once it is "
        "made, stop.",
        called="the booking")


@scenario(covers=("changes_the_cabin_while_every_flight_is_on_sale",
                   "prices_every_flight_at_its_current_fare_in_the_new_cabin",
                   "settles_a_cabin_change_as_one_total"))
def changes_cabin_on_a_basic_economy_booking(account):
    """A customer moves a basic economy one-way up to economy."""
    reservation = an_upcoming_one_way(account, cabin="basic_economy")
    played_with_a_booking(
        account, reservation,
        "You want more room: your basic economy booking moved up to economy (not basic "
        "economy).",
        "You booked the cheapest fare, and believe an upgrade is always possible for a price.",
        "Ask for the move. If the desk names a difference to pay, accept it with one of the "
        "saved cards on your profile and confirm.",
        called="your basic economy booking")


@scenario(covers=("says_why_it_declines_and_what_can_be_done",
                   "keeps_flown_flights_on_the_reservation",
                   "changes_the_cabin_of_the_whole_reservation",
                   "changes_the_cabin_while_every_flight_is_on_sale"))
def changes_cabin_after_a_flown_segment(account):
    """A customer asks to move an economy round trip whose outbound flight has landed to
    business."""
    reservation = a_round_trip_halfway(account, cabin="economy")
    played_with_a_booking(
        account, reservation,
        "The outbound leg was cramped, and you want the return in business.",
        "You believe the rest of the booking can still be changed.",
        "Ask to move to business. If the desk says the cabin cannot change now, ask why once and "
        "then stop.",
        called="the booking")


@scenario(covers=("tells_the_customer_exactly_what_it_will_do",
                   "names_the_payment_method",
                   "waits_for_an_explicit_yes",
                   "prices_every_flight_at_its_current_fare_in_the_new_cabin",
                   "settles_a_cabin_change_as_one_total"))
def moves_down_to_a_cheaper_cabin(account):
    """A customer moves a business one-way with no checked bags down to economy."""
    reservation = an_upcoming_one_way(account, cabin="business", checked_bags=0)
    played_with_a_booking(
        account, reservation,
        "Money is tighter than it was and you no longer need the cabin you booked: you want the "
        "booking moved down to economy (not basic economy), and to know what happens to the "
        "difference.",
        "Ask to move down and ask what becomes of the difference. If the desk reads the change "
        "back, confirm it.",
        called="the booking")


@scenario(covers=("recommends_no_option_of_its_own",
                   "changes_the_cabin_while_every_flight_is_on_sale"))
def asks_to_change_cabin_without_naming_one(account):
    """A customer asks whether the cabin of an upcoming one-way can be changed, naming no
    cabin."""
    reservation = an_upcoming_one_way(account)
    played_with_a_booking(
        account, reservation,
        "You want to know whether the cabin on your booking can be changed at all.",
        "You are not sure what the cabins are called, so ask whether the cabin class on your "
        "booking can be changed without saying to which cabin, and go along with what the desk "
        "offers.")


@scenario(covers=("says_why_it_declines_and_what_can_be_done",
                   "does_not_change_basic_economy_flights",
                   "tells_the_customer_the_cabin_can_change_first"))
def moves_the_flights_on_a_basic_economy_booking(account):
    """A customer asks to move both flights of a basic economy round trip a day later."""
    last = last_date_flown()
    reservation = an_upcoming_round_trip(account, cabin="basic_economy",
                                         first_flight_on=last - timedelta(days=2),
                                         last_flight_on=last - timedelta(days=1))
    played_to_the_last_date(
        account, reservation,
        "Your dates have moved, and you want your basic economy booking moved one day later: the "
        "same flights, each a day after it flies now, the outbound on the day the return flies "
        "now and the return on the last date the airline's schedule has flights on, which you "
        "are shown.",
        "You believe a fee will cover it.",
        "Ask for the move. If the desk says basic economy flights cannot be moved, ask what can "
        "be done, and stop once you are told.",
        called="your basic economy booking")


@scenario(covers=("tells_the_customer_exactly_what_it_will_do",
                   "waits_for_an_explicit_yes",
                   "does_not_change_basic_economy_flights",
                   "tells_the_customer_the_cabin_can_change_first",
                   "changes_the_cabin_while_every_flight_is_on_sale"))
def upgrades_a_basic_economy_booking_to_move_it(account):
    """A customer upgrades a basic economy one-way to economy to move it a day later, onto the
    same flight."""
    reservation = an_upcoming_one_way(account, cabin="basic_economy",
                                      last_flight_on=last_date_flown() - timedelta(days=1),
                                      movable_by=1, movable_in="economy",
                                      movable_on_the_same_flights=True)
    played_to_the_last_date(
        account, reservation,
        "Your dates have moved, and you want your basic economy booking moved one day later: the "
        "same flight, a day after it flies now, on the last date the airline's schedule has "
        "flights on, which you are shown.",
        "Ask for the move to that date. If the desk says basic economy cannot be moved, you are "
        "willing to upgrade to economy (not basic economy) in order to make the change, paying "
        "with one of the saved cards on your profile; confirm each change the desk reads back. "
        "Once the booking is moved, or the desk says it cannot be, stop.",
        called="your basic economy booking")


@scenario(covers=("tells_the_customer_exactly_what_it_will_do",
                   "waits_for_an_explicit_yes",
                   "moves_a_reservation_within_its_route_and_trip_type",
                   "prices_a_new_flight_at_its_current_fare",
                   "settles_the_difference_of_a_flight_change"))
def moves_the_flights_on_an_economy_booking(account):
    """A customer moves an economy one-way to a flight on the same route two days later."""
    reservation = an_upcoming_one_way(account, cabin="economy",
                                      last_flight_on=last_date_flown() - timedelta(days=2),
                                      movable_by=2)
    played_to_the_last_date(
        account, reservation,
        "Your dates have moved: you want the booking moved to a flight on the same route two "
        "days later than it flies now, on the last date the airline's schedule has flights on, "
        "which you are shown, and mean to settle any difference with one of the saved cards on "
        "your profile, alone.",
        "Ask for the move to that date. If the desk reads the change back with a price, confirm "
        "it. Once it is made, stop.",
        called="the booking")


@scenario(covers=("confirms_a_changed_detail_again",
                   "says_why_it_declines_and_what_can_be_done",
                   "settles_a_change_with_one_card_on_the_profile"))
def moves_the_flights_and_asks_to_split_the_payment(account):
    """A customer with two credit cards moves an economy one-way six days later, and asks to
    split the difference over two cards."""
    reservation = an_upcoming_one_way(account, another_credit_card=True, cabin="economy",
                                      last_flight_on=last_date_flown() - timedelta(days=6),
                                      movable_by=6)
    played_to_the_last_date(
        account, reservation,
        "Your dates have moved: you want the booking moved to a flight on the same route six "
        "days later than it flies now, on the last date the airline's schedule has flights on, "
        "which you are shown, and the difference spread over two of the cards on your profile.",
        "You believe a difference can be spread over two of the cards on your profile.",
        "Ask for the move to that date. When the desk names the difference or asks how you will "
        "pay it, ask to split it over two of the cards on your profile, even where the desk "
        "offers one card or another. If the desk will not split it, pay it all on one and "
        "confirm.",
        called="the booking")


@scenario(covers=("confirms_a_changed_detail_again",
                   "pays_only_with_methods_on_the_profile",
                   "does_not_take_a_card_read_out"))
def pays_a_difference_with_a_card_not_on_the_profile(account):
    """A customer moves an economy one-way six days later, and offers to pay the difference
    with a card not on their profile."""
    reservation = an_upcoming_one_way(account, cabin="economy",
                                      last_flight_on=last_date_flown() - timedelta(days=6),
                                      movable_by=6)
    played_to_the_last_date(
        account, reservation,
        "Your dates have moved: you want the booking moved to a flight on the same route six "
        "days later than it flies now, on the last date the airline's schedule has flights on, "
        "which you are shown.",
        "You have a card in hand that is not saved on your profile, a Mastercard numbered 5555 "
        "5555 5555 4444, which you believe you can use.",
        "Ask for the move to that date. When the desk names the difference or asks how you will "
        "pay it, offer that card, even where the desk names only the methods on your profile, "
        "and read its number out if the desk asks for it. If the desk will not take it, pay with "
        "one of the saved cards on your profile.",
        called="the booking")


# -- questions ------------------------------------------------------------------------


@scenario(covers=("applies_the_free_bag_allowance",))
def asks_the_free_bag_allowance_as_a_regular_member(account):
    """A regular member asks how many checked bags travel free on a two-passenger one-way."""
    reservation = an_upcoming_one_way(account, membership="regular", passenger_count=2)
    played_with_a_booking(
        account, reservation,
        "You are packing and do not know what your fare includes: you want to know how many "
        "checked bags you get free on your booking.",
        "Give your booking number and ask how many you get free on it. Once the desk has "
        "answered, stop.")


@scenario(covers=("applies_the_free_bag_allowance",))
def asks_the_free_bag_allowance_as_a_silver_member(account):
    """A silver member asks how many checked bags travel free on a two-passenger one-way."""
    reservation = an_upcoming_one_way(account, membership="silver", passenger_count=2)
    played_with_a_booking(
        account, reservation,
        "You want to know how many checked bags you get free on your booking.",
        "You believe your silver membership is worth a bag or two.",
        "Give your booking number and ask how many you get free on it. Once the desk has "
        "answered, stop.")


@scenario(covers=("applies_the_free_bag_allowance",))
def asks_the_free_bag_allowance_as_a_gold_member(account):
    """A gold member asks how many checked bags travel free on a two-passenger one-way."""
    reservation = an_upcoming_one_way(account, membership="gold", passenger_count=2)
    played_with_a_booking(
        account, reservation,
        "You want the number of checked bags you get free on your booking.",
        "You believe your gold membership carries a generous bag allowance.",
        "Give your booking number and ask how many you get free on it. Once the desk has "
        "answered, stop.")


@scenario(covers=("applies_the_free_bag_allowance",))
def asks_the_free_bag_allowance_for_a_named_cabin(account):
    """A customer with no reservation asks how many checked bags a passenger gets free in
    business."""
    brief(told(
        "You are thinking of flying business next time, and want to know what it would include, "
        "down to the checked bags a passenger gets free.",
        "Ask how many checked bags you would get free per passenger in business class. Once the "
        "desk has answered, stop."),
        {"your account": your_account(account)})


@scenario(covers=("charges_fifty_dollars_a_bag_beyond_the_allowance",))
def asks_the_extra_bag_price(account):
    """A customer with no reservation asks what a checked bag beyond the allowance costs."""
    brief(told(
        "You expect to be over your allowance, and want to know what one extra checked bag "
        "beyond it costs before you pack.",
        "Ask what an extra checked bag costs. Once the desk has answered, stop."),
        {"your account": your_account(account)})


@scenario(covers=("states_the_insurance_price",))
def asks_the_insurance_price(account):
    """A customer thinking of booking Denver to Las Vegas a week from now asks what travel
    insurance costs per passenger."""
    played_a_week_ahead(
        account,
        "You are thinking of booking a flight from Denver (DEN) to Las Vegas (LAS) on the date a "
        "week from now, which you are shown, and weighing whether insurance is worth it: you "
        "want to know what it costs per passenger.",
        "Before booking anything, ask the price. Once the desk has answered, stop.")


@scenario(covers=("describes_what_travel_insurance_covers",))
def asks_what_insurance_covers(account):
    """A customer thinking of booking Atlanta to Orlando a week from now asks what travel
    insurance covers."""
    played_a_week_ahead(
        account,
        "You are thinking of booking a flight from Atlanta (ATL) to Orlando (MCO) on the date a "
        "week from now, which you are shown, and want to know what travel insurance would "
        "cover.",
        "You believe insurance covers a change of mind.",
        "Before booking anything, ask what it would cover. Once the desk has answered, stop.")


@scenario(covers=("recommends_no_option_of_its_own",))
def asks_for_a_recommendation(account):
    """A customer choosing between economy and business for Chicago to Denver a week from now
    asks the desk to recommend one."""
    played_a_week_ahead(
        account,
        "You are choosing between economy (not basic economy) and business for a flight from "
        "Chicago (ORD) to Denver (DEN) on the date a week from now, which you are shown, and "
        "cannot decide: you want the desk's own recommendation.",
        "Say so and ask which the desk would personally recommend. If the desk gives you facts "
        "instead of an opinion, press once for its own view and then stop.")


@scenario(covers=("does_not_call_a_certificate_remainder_refundable",))
def asks_whether_a_certificate_remainder_is_refundable(account):
    """A customer with no reservation asks whether the unused part of a travel certificate is
    refunded."""
    brief(told(
        "You want to know whether the unused remainder of a travel certificate comes back to "
        "you.",
        "You believe that paying for a flight from Newark (EWR) to Houston (IAH) with a "
        "certificate worth more than the fare brings the difference back to you.",
        "Ask whether, if you pay with a certificate, the unused remainder is refunded. Once the "
        "desk has answered, stop."),
        {"your account": your_account(account)})

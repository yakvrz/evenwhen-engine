"""The airline example's booking system: what it books, changes and
refuses, over the seed schedule it is created from."""
from __future__ import annotations

import ast
import csv
import sqlite3
import sys
from datetime import date, datetime

import pytest

from airline_app import MAYA, ROOT, a_customer, fresh_booking, module

booking_module = module("booking")
Refusal = booking_module.Refusal

#: The date a refund made on the seed clock's day, Wednesday 2024-05-15,
#: arrives by: seven business days later.
REFUND_ARRIVES_BY = "2024-05-24"


@pytest.fixture
def booking(tmp_path):
    return fresh_booking(tmp_path)


def _direct(booking, origin, destination, on):
    """The first direct flight on sale from ``origin`` to ``destination`` on ``on``."""
    for itinerary in booking.search_flights(origin, destination, on)["itineraries"]:
        if len(itinerary["flights"]) == 1:
            return itinerary["flights"][0]
    raise AssertionError(f"no direct flight {origin}-{destination} on {on}")


def _on(flight):
    return {"flight_number": flight["flight_number"], "date": flight["date"]}


def _book(booking, customer, flights, *, cabin="economy", passengers=(MAYA,), bags=0,
          insurance=False, trip_type="one_way", origin=None, destination=None, pay=None):
    quote = booking.quote_booking(customer["customer_id"], cabin, flights, len(passengers),
                                  bags, insurance)
    legs = quote["flights"]
    return booking.book(
        customer["customer_id"], trip_type, origin or legs[0]["origin"],
        destination or legs[0 if trip_type == "round_trip" else -1]["destination"], cabin,
        flights, list(passengers), bags, insurance,
        pay or [{"payment_id": customer["card"], "amount": quote["total"]}])


def _seats(booking, flight, cabin):
    return next(row for row in booking.flights(on=flight["date"])["flights"]
                if row["flight_number"] == flight["flight_number"])["seats_left"][cabin]


def _refused(code, call, *args, **kwargs):
    with pytest.raises(Refusal) as refused:
        call(*args, **kwargs)
    assert refused.value.code == code, refused.value.message
    return refused.value


def test_a_new_database_holds_the_schedule_its_clock_and_no_customer(booking):
    assert booking.now() == booking_module.SEED_CLOCK
    assert booking.schedule() == {"first_date": "2024-05-01", "last_date": "2024-05-30"}
    assert len(booking.airports()["airports"]) == 20
    _refused("customer_not_found", booking.profile, "anyone_1234")
    assert not booking.is_customer("anyone_1234")


def test_a_search_lists_only_flights_on_sale_direct_first(booking):
    found = booking.search_flights("JFK", "SFO", "2024-05-20")["itineraries"]
    assert found and len(found[0]["flights"]) == 1
    statuses = {row["flight_number"]: row["status"]
                for row in booking.flights(on="2024-05-20")["flights"]}
    for itinerary in found:
        legs = itinerary["flights"]
        assert legs[0]["origin"] == "JFK" and legs[-1]["destination"] == "SFO"
        assert all(statuses[leg["flight_number"]] == "available" for leg in legs)
        if len(legs) == 2:
            assert legs[1]["origin"] == legs[0]["destination"]
            assert legs[1]["departure_time"] > legs[0]["arrival_time"]


def test_a_booking_prices_bags_and_insurance_charges_its_payments_and_takes_seats(booking):
    customer = a_customer(booking, membership="silver")
    flight = _direct(booking, "MIA", "LAX", "2024-05-22")
    seats = _seats(booking, flight, "economy")
    quote = booking.quote_booking(customer["customer_id"], "economy", [_on(flight)], 1, 3, True)
    assert (quote["free_bags"], quote["paid_bags"], quote["bag_fees"]) == (2, 1, 50)
    assert quote["total"] == flight["fares"]["economy"] + 50 + 30

    made = _book(booking, customer, [_on(flight)], bags=3, insurance=True)

    assert (made["status"], made["paid_bags"], made["insurance"]) == ("active", 1, True)
    assert made["payments"] == [{"payment_id": customer["card"], "amount": quote["total"],
                                 "arrives_by": None}]
    assert made["amount_settled"] == quote["total"]
    assert made["flights"][0]["price"] == flight["fares"]["economy"]
    assert _seats(booking, flight, "economy") == seats - 1
    assert [held["reservation_id"] for held in
            booking.profile(customer["customer_id"])["reservations"]] == [made["reservation_id"]]


def test_a_booking_refuses_what_the_ticket_and_the_payment_do_not_allow(booking):
    customer = a_customer(booking)
    other = a_customer(booking, session_id="another-session")
    flight = _direct(booking, "MIA", "LAX", "2024-05-22")
    landed = next(row for row in booking.flights(on="2024-05-10", status="landed")["flights"])
    _refused("flight_not_on_sale", _book, booking, customer, [_on(landed)])
    _refused("too_many_passengers", _book, booking, customer, [_on(flight)],
             passengers=[MAYA] * 6)
    _refused("route_mismatch", _book, booking, customer, [_on(flight)], destination="SFO")
    _refused("payment_method_not_on_profile", _book, booking, customer, [_on(flight)],
             pay=[{"payment_id": other["card"], "amount": flight["fares"]["economy"]}])
    _refused("payment_does_not_match_total", _book, booking, customer, [_on(flight)],
             pay=[{"payment_id": customer["card"], "amount": 1}])
    second_card = booking.add_payment_method(customer["customer_id"], "credit_card",
                                             brand="visa", last_four="1111")["payment_id"]
    _refused("payment_limit", _book, booking, customer, [_on(flight)],
             pay=[{"payment_id": customer["card"], "amount": 1},
                  {"payment_id": second_card, "amount": flight["fares"]["economy"] - 1}])


def test_a_travel_certificate_is_used_whole_and_a_gift_card_from_its_balance(booking):
    customer = a_customer(booking)
    certificate = booking.add_payment_method(customer["customer_id"], "travel_certificate",
                                             balance=500)["payment_id"]
    flight = _direct(booking, "MIA", "LAX", "2024-05-22")
    fare = flight["fares"]["economy"]
    _book(booking, customer, [_on(flight)],
          pay=[{"payment_id": certificate, "amount": fare - 40},
               {"payment_id": customer["gift_card"], "amount": 40}])
    balances = {method["payment_id"]: method.get("balance")
                for method in booking.profile(customer["customer_id"])["payment_methods"]}
    assert balances[certificate] == 0
    assert balances[customer["gift_card"]] == 60


def test_the_profile_lists_each_reservation_in_brief_and_names_no_customer(booking):
    customer = a_customer(booking)
    one_way = _book(booking, customer, [_on(_direct(booking, "MIA", "LAX", "2024-05-22"))])
    out = _direct(booking, "SEA", "DFW", "2024-05-20")
    back = _direct(booking, "DFW", "SEA", "2024-05-25")
    round_trip = _book(booking, customer, [_on(out), _on(back)], trip_type="round_trip",
                       origin="SEA", destination="DFW", cabin="business")
    booking.cancel(customer["customer_id"], one_way["reservation_id"], "change_of_plans")

    profile = booking.profile(customer["customer_id"])

    assert "customer_id" not in profile
    assert (profile["first_name"], profile["membership"]) == ("Maya", "silver")
    assert profile["reservations"] == [
        {"reservation_id": one_way["reservation_id"], "status": "cancelled",
         "trip_type": "one_way", "origin": "MIA", "destination": "LAX", "cabin": "economy",
         "first_flight_date": "2024-05-22", "last_flight_date": "2024-05-22"},
        {"reservation_id": round_trip["reservation_id"], "status": "active",
         "trip_type": "round_trip", "origin": "SEA", "destination": "DFW", "cabin": "business",
         "first_flight_date": "2024-05-20", "last_flight_date": "2024-05-25"}]


def test_a_support_case_is_opened_on_the_airlines_clock_and_kept_on_the_record(booking):
    customer = a_customer(booking)
    transcript = [{"from": "customer", "text": "I need a wheelchair."}]

    case_id = booking.open_support_case(customer["customer_id"], "chat-1",
                                        "Wants a wheelchair at the gate.", transcript)

    assert booking.customer_record(customer["customer_id"])["support_cases"] == [
        {"case_id": case_id, "summary": "Wants a wheelchair at the gate.",
         "opened_at": booking.now()}]
    _refused("invalid_request", booking.open_support_case, customer["customer_id"], "chat-1",
             " ", transcript)
    _refused("customer_not_found", booking.open_support_case, "nobody_0000", "chat-1",
             "Wants a person.", transcript)


def test_another_customers_reservation_is_not_found(booking):
    customer, other = a_customer(booking), a_customer(booking, session_id="another-session")
    made = _book(booking, customer, [_on(_direct(booking, "MIA", "LAX", "2024-05-22"))])
    _refused("reservation_not_found", booking.reservation, other["customer_id"],
             made["reservation_id"])
    _refused("reservation_not_found", booking.cancel, other["customer_id"],
             made["reservation_id"], "other")


def test_a_change_of_flights_keeps_the_route_and_settles_the_difference(booking):
    customer = a_customer(booking)
    first = _direct(booking, "MIA", "LAX", "2024-05-22")
    made = _book(booking, customer, [_on(first)])
    later = _direct(booking, "MIA", "LAX", "2024-05-24")
    quote = booking.quote_change(customer["customer_id"], made["reservation_id"],
                                 flights=[_on(later)])
    assert quote["difference"] == later["fares"]["economy"] - first["fares"]["economy"]

    moved = booking.change_flights(customer["customer_id"], made["reservation_id"],
                                   [_on(later)], customer["card"])

    assert [flight["date"] for flight in moved["flights"]] == ["2024-05-24"]
    assert moved["payments"][-1] == {"payment_id": customer["card"],
                                     "amount": quote["difference"],
                                     "arrives_by": REFUND_ARRIVES_BY}
    assert moved["amount_settled"] == quote["difference"] < 0
    _refused("route_mismatch", booking.change_flights, customer["customer_id"],
             made["reservation_id"], [_on(_direct(booking, "JFK", "SFO", "2024-05-20"))],
             customer["card"])
    certificate = booking.add_payment_method(customer["customer_id"], "travel_certificate",
                                             balance=500)["payment_id"]
    _refused("payment_method_not_allowed", booking.change_flights, customer["customer_id"],
             made["reservation_id"], [_on(first)], certificate)


def test_a_change_pays_only_with_a_method_on_the_customers_profile(booking):
    customer, other = a_customer(booking), a_customer(booking, session_id="another-session")
    made = _book(booking, customer, [_on(_direct(booking, "MIA", "LAX", "2024-05-22"))])
    later = _direct(booking, "MIA", "LAX", "2024-05-24")
    _refused("payment_method_not_on_profile", booking.change_flights, customer["customer_id"],
             made["reservation_id"], [_on(later)], other["card"])
    assert booking.reservation(customer["customer_id"], made["reservation_id"]) == \
        {key: value for key, value in made.items() if key != "amount_settled"}


def test_a_refund_carries_the_date_it_arrives_by_and_a_charge_none(booking):
    customer = a_customer(booking)
    made = _book(booking, customer, [_on(_direct(booking, "MIA", "LAX", "2024-05-22"))])
    cancelled = booking.cancel(customer["customer_id"], made["reservation_id"], "other")
    charge, refund = cancelled["payments"]
    assert (charge["amount"] > 0, charge["arrives_by"]) == (True, None)
    assert (refund["amount"] < 0, refund["arrives_by"]) == (True, REFUND_ARRIVES_BY)


def test_a_kept_flight_keeps_its_price(booking):
    customer = a_customer(booking)
    out = _direct(booking, "SEA", "DFW", "2024-05-20")
    back = _direct(booking, "DFW", "SEA", "2024-05-25")
    made = _book(booking, customer, [_on(out), _on(back)], trip_type="round_trip",
                 origin="SEA", destination="DFW")
    later = _direct(booking, "DFW", "SEA", "2024-05-26")
    quote = booking.quote_change(customer["customer_id"], made["reservation_id"],
                                 flights=[_on(out), _on(later)])
    assert [(flight["kept"], flight["price"]) for flight in quote["flights"]] == [
        (True, out["fares"]["economy"]), (False, later["fares"]["economy"])]


def test_basic_economy_flights_move_only_once_the_cabin_has_changed(booking):
    customer = a_customer(booking)
    flight = _direct(booking, "MIA", "LAX", "2024-05-22")
    made = _book(booking, customer, [_on(flight)], cabin="basic_economy")
    later = _direct(booking, "MIA", "LAX", "2024-05-24")
    _refused("basic_economy_flights_fixed", booking.change_flights, customer["customer_id"],
             made["reservation_id"], [_on(later)], customer["card"])

    upgraded = booking.change_cabin(customer["customer_id"], made["reservation_id"],
                                    "economy", customer["card"])
    assert upgraded["cabin"] == "economy"
    assert upgraded["flights"][0]["price"] == flight["fares"]["economy"]
    moved = booking.change_flights(customer["customer_id"], made["reservation_id"],
                                   [_on(later)], customer["card"])
    assert moved["flights"][0]["date"] == "2024-05-24"


def test_a_cabin_changes_only_while_every_flight_is_on_sale(booking):
    customer = a_customer(booking)
    landed = next(row for row in booking.flights(on="2024-05-10", status="landed")["flights"])
    written = booking.write_reservation(
        customer["customer_id"], "one_way", landed["origin"], landed["destination"],
        "economy", [_on(landed)], [MAYA], customer["card"], 0, False,
        "2024-05-01T09:00:00-05:00")
    _refused("flight_not_on_sale", booking.change_cabin, customer["customer_id"],
             written["reservation_id"], "business", customer["card"])


def test_a_cheaper_cabin_refunds_the_difference_and_moves_the_seats(booking):
    customer = a_customer(booking)
    flight = _direct(booking, "MIA", "LAX", "2024-05-22")
    made = _book(booking, customer, [_on(flight)], cabin="business")
    business, economy = _seats(booking, flight, "business"), _seats(booking, flight, "economy")

    down = booking.change_cabin(customer["customer_id"], made["reservation_id"], "economy",
                                customer["card"])

    assert down["payments"][-1]["amount"] == (flight["fares"]["economy"]
                                              - flight["fares"]["business"])
    assert (_seats(booking, flight, "business"), _seats(booking, flight, "economy")) == (
        business + 1, economy - 1)


def test_bags_are_added_at_the_allowance_and_never_removed(booking):
    customer = a_customer(booking, membership="regular")
    made = _book(booking, customer, [_on(_direct(booking, "MIA", "LAX", "2024-05-22"))])
    free = booking.add_checked_bags(customer["customer_id"], made["reservation_id"], 1)
    assert (free["checked_bags"], free["paid_bags"], free["amount_settled"]) == (1, 0, 0)
    _refused("payment_required", booking.add_checked_bags, customer["customer_id"],
             made["reservation_id"], 2)
    paid = booking.add_checked_bags(customer["customer_id"], made["reservation_id"], 2,
                                    customer["gift_card"])
    assert (paid["checked_bags"], paid["paid_bags"]) == (3, 2)
    assert paid["payments"][-1] == {"payment_id": customer["gift_card"], "amount": 100,
                                    "arrives_by": None}
    assert paid["amount_settled"] == 100
    _refused("invalid_request", booking.add_checked_bags, customer["customer_id"],
             made["reservation_id"], 0)


def test_bags_within_the_allowance_take_any_method_on_the_profile(booking):
    customer = a_customer(booking, membership="gold")
    made = _book(booking, customer, [_on(_direct(booking, "MIA", "LAX", "2024-05-22"))])
    certificate = booking.add_payment_method(customer["customer_id"], "travel_certificate",
                                             balance=100)["payment_id"]

    added = booking.add_checked_bags(customer["customer_id"], made["reservation_id"], 2,
                                     certificate)

    assert (added["checked_bags"], added["paid_bags"], added["amount_settled"]) == (2, 0, 0)
    assert added["payments"] == made["payments"]


def test_passengers_are_corrected_and_never_counted_again(booking):
    customer = a_customer(booking)
    made = _book(booking, customer, [_on(_direct(booking, "MIA", "LAX", "2024-05-22"))])
    corrected = booking.update_passengers(customer["customer_id"], made["reservation_id"],
                                          [{**MAYA, "date_of_birth": "1990-04-03"}])
    assert corrected["passengers"][0]["date_of_birth"] == "1990-04-03"
    assert corrected["amount_settled"] == 0
    _refused("passenger_count_fixed", booking.update_passengers, customer["customer_id"],
             made["reservation_id"], [MAYA, MAYA])


def test_a_cancellation_refunds_every_payment_and_gives_the_seats_back(booking):
    customer = a_customer(booking)
    flight = _direct(booking, "MIA", "LAX", "2024-05-22")
    seats = _seats(booking, flight, "economy")
    fare = flight["fares"]["economy"]
    made = _book(booking, customer, [_on(flight)],
                 pay=[{"payment_id": customer["card"], "amount": fare - 30},
                      {"payment_id": customer["gift_card"], "amount": 30}])

    cancelled = booking.cancel(customer["customer_id"], made["reservation_id"], "health")

    assert (cancelled["status"], cancelled["cancellation_reason"]) == ("cancelled", "health")
    assert cancelled["payments"][2:] == [
        {"payment_id": customer["card"], "amount": 30 - fare, "arrives_by": REFUND_ARRIVES_BY},
        {"payment_id": customer["gift_card"], "amount": -30, "arrives_by": REFUND_ARRIVES_BY}]
    assert cancelled["amount_settled"] == -fare
    assert _seats(booking, flight, "economy") == seats
    gift = next(method for method in booking.profile(customer["customer_id"])["payment_methods"]
                if method["payment_id"] == customer["gift_card"])
    assert gift["balance"] == 100
    _refused("reservation_cancelled", booking.cancel, customer["customer_id"],
             made["reservation_id"], "health")


def test_a_reservation_with_a_flight_flown_is_not_cancelled(booking):
    customer = a_customer(booking)
    landed = next(row for row in booking.flights(on="2024-05-10", status="landed")["flights"])
    written = booking.write_reservation(
        customer["customer_id"], "one_way", landed["origin"], landed["destination"],
        "business", [_on(landed)], [MAYA], customer["card"], 0, False,
        "2024-05-01T09:00:00-05:00")
    assert written["flights"][0]["status"] == "landed"
    _refused("flight_flown", booking.cancel, customer["customer_id"],
             written["reservation_id"], "change_of_plans")


def test_a_certificate_issued_is_saved_on_the_profile(booking):
    customer = a_customer(booking)
    made = _book(booking, customer, [_on(_direct(booking, "MIA", "LAX", "2024-05-22"))])
    issued = booking.issue_certificate(customer["customer_id"], made["reservation_id"], 100)
    assert issued["status"] == "issued"
    assert issued["certificate"] in booking.profile(customer["customer_id"])["payment_methods"]


def test_a_session_is_deleted_with_everything_it_holds(booking):
    customer = a_customer(booking, session_id="to-delete")
    kept = a_customer(booking, session_id="to-keep")
    flight = _direct(booking, "MIA", "LAX", "2024-05-22")
    seats = _seats(booking, flight, "economy")
    _book(booking, customer, [_on(flight)])
    booking.open_support_case(customer["customer_id"], "chat-1", "Wants a wheelchair.", [])
    kept_case = booking.open_support_case(kept["customer_id"], "chat-2", "Lost a bag.", [])

    assert booking.delete_session("to-delete") == {"customers": 1, "reservations": 1}

    _refused("customer_not_found", booking.profile, customer["customer_id"])
    assert booking.is_customer(kept["customer_id"])
    assert _seats(booking, flight, "economy") == seats
    with sqlite3.connect(booking.path) as db:
        assert db.execute("SELECT case_id FROM support_cases").fetchall() == [(kept_case,)]


def test_a_change_of_flights_names_every_flight_it_is_to_hold(booking):
    customer = a_customer(booking)
    made = _book(booking, customer, [_on(_direct(booking, "MIA", "LAX", "2024-05-22"))])
    _refused("invalid_request", booking.change_flights, customer["customer_id"],
             made["reservation_id"], [], customer["card"])
    _refused("invalid_request", booking.quote_change, customer["customer_id"],
             made["reservation_id"], flights=[])


def test_an_upgrade_refunds_the_bags_the_new_allowance_frees(booking):
    customer = a_customer(booking, membership="regular")
    flight = _direct(booking, "MIA", "LAX", "2024-05-22")
    made = _book(booking, customer, [_on(flight)], bags=2)
    assert made["paid_bags"] == 1
    fares = flight["fares"]["business"] - flight["fares"]["economy"]
    quote = booking.quote_change(customer["customer_id"], made["reservation_id"],
                                 cabin="business")
    assert (quote["paid_bags"], quote["bag_fees_difference"], quote["difference"]) == (
        0, -50, fares - 50)

    upgraded = booking.change_cabin(customer["customer_id"], made["reservation_id"],
                                    "business", customer["card"])

    assert upgraded["paid_bags"] == 0
    assert upgraded["payments"][-1]["amount"] == upgraded["amount_settled"] == fares - 50


def test_a_downgrade_charges_the_bags_the_new_allowance_no_longer_covers(booking):
    customer = a_customer(booking, membership="regular")
    flight = _direct(booking, "MIA", "LAX", "2024-05-22")
    made = _book(booking, customer, [_on(flight)], bags=1)
    assert made["paid_bags"] == 0
    fares = flight["fares"]["basic_economy"] - flight["fares"]["economy"]

    down = booking.change_cabin(customer["customer_id"], made["reservation_id"],
                                "basic_economy", customer["card"])

    assert down["paid_bags"] == 1
    assert down["payments"][-1]["amount"] == down["amount_settled"] == fares + 50
    added = booking.add_checked_bags(customer["customer_id"], made["reservation_id"], 1,
                                     customer["card"])
    assert (added["paid_bags"], added["payments"][-1]["amount"], added["amount_settled"]) == (
        2, 50, 50)


def test_every_flight_status_in_the_seed_holds_against_the_clock():
    """Before the clock's day a flight has landed or was cancelled, and after
    it, it is on sale or cancelled. On the clock's day, a flight due to leave
    before the clock's minute is flying, landed, delayed or cancelled, and one
    due at that minute or later is on time, delayed, flying or cancelled."""
    clock = datetime.fromisoformat(module("booking").SEED_CLOCK)
    seed = ROOT / "app" / "seed"
    with (seed / "flights.csv").open(encoding="utf-8") as flights:
        leaves = {row["flight_number"]: row["departure_time"] for row in csv.DictReader(flights)}
    wrong = []
    with (seed / "flight_dates.csv").open(encoding="utf-8") as dates:
        for row in csv.DictReader(dates):
            day, status = date.fromisoformat(row["date"]), row["status"]
            if day < clock.date():
                allowed = {"landed", "cancelled"}
            elif day > clock.date():
                allowed = {"available", "cancelled"}
            elif leaves[row["flight_number"]] < clock.strftime("%H:%M"):
                allowed = {"flying", "landed", "delayed", "cancelled"}
            else:
                allowed = {"on time", "delayed", "flying", "cancelled"}
            if status not in allowed:
                wrong.append((row["flight_number"], row["date"], status))
    assert not wrong, wrong


def test_the_tool_declaration_imports_nothing_beyond_the_standard_library():
    """`tools.py` is data the evaluation package reads by path, so an import
    of the app's own, or of a dependency, would break loading the package."""
    tree = ast.parse((ROOT / "app" / "tools.py").read_text(encoding="utf-8"))
    imported = {alias.name.split(".")[0] for node in ast.walk(tree)
                if isinstance(node, ast.Import) for alias in node.names}
    imported |= {(node.module or "").split(".")[0] or "." for node in ast.walk(tree)
                 if isinstance(node, ast.ImportFrom)}
    assert imported <= set(sys.stdlib_module_names), imported - set(sys.stdlib_module_names)


def _written(booking, customer, flight, *, cabin="economy", bags=0):
    """A one-way reservation of the customer's on ``flight``, written as test
    data writes it."""
    return booking.write_reservation(
        customer["customer_id"], "one_way", flight["origin"], flight["destination"], cabin,
        [_on(flight)], [MAYA], customer["card"], bags, False, "2024-05-01T09:00:00-05:00")


def test_basic_economy_moves_to_new_flights_and_a_new_cabin_in_one_change(booking):
    customer = a_customer(booking)
    made = _book(booking, customer, [_on(_direct(booking, "MIA", "LAX", "2024-05-22"))],
                 cabin="basic_economy")
    later = _direct(booking, "MIA", "LAX", "2024-05-24")

    moved = booking.change_flights(customer["customer_id"], made["reservation_id"],
                                   [_on(later)], customer["card"], cabin="economy")

    assert (moved["cabin"], moved["flights"][0]["date"]) == ("economy", "2024-05-24")
    assert moved["flights"][0]["price"] == later["fares"]["economy"]


def test_a_cabin_changes_with_flights_that_put_every_flight_on_sale(booking):
    customer = a_customer(booking)
    delayed = booking.flights(on="2024-05-15", status="delayed")["flights"]
    for flight in delayed:
        found = [itinerary["flights"][0] for itinerary in booking.search_flights(
            flight["origin"], flight["destination"], "2024-05-20")["itineraries"]
            if len(itinerary["flights"]) == 1]
        if found:
            break
    written = _written(booking, customer, flight)
    _refused("flight_not_on_sale", booking.change_cabin, customer["customer_id"],
             written["reservation_id"], "business", customer["card"])

    moved = booking.change_flights(customer["customer_id"], written["reservation_id"],
                                   [_on(found[0])], customer["card"], cabin="business")

    assert (moved["cabin"], moved["flights"][0]["status"]) == ("business", "available")


def test_bags_and_passengers_change_only_while_a_flight_is_still_to_fly(booking):
    customer = a_customer(booking)
    landed = next(row for row in booking.flights(on="2024-05-10", status="landed")["flights"])
    written = _written(booking, customer, landed)
    _refused("nothing_left_to_fly", booking.add_checked_bags, customer["customer_id"],
             written["reservation_id"], 1, customer["card"])
    _refused("nothing_left_to_fly", booking.update_passengers, customer["customer_id"],
             written["reservation_id"], [MAYA])


def test_an_addition_of_bags_never_charges_less_than_nothing(booking):
    customer = a_customer(booking, membership="regular")
    made = _book(booking, customer, [_on(_direct(booking, "MIA", "LAX", "2024-05-22"))],
                 bags=3)
    assert made["paid_bags"] == 2
    booking.update_customer(customer["customer_id"], membership="gold")

    added = booking.add_checked_bags(customer["customer_id"], made["reservation_id"], 1,
                                     customer["card"])

    assert (added["checked_bags"], added["paid_bags"], added["amount_settled"]) == (4, 2, 0)
    assert added["payments"] == made["payments"]

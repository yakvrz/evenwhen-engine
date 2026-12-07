"""The airline example's back office: the routes its staff tools and test
fixtures call, behind the admin token."""
from __future__ import annotations

import pytest

pytest.importorskip("opentelemetry", reason="the example's app traces with OpenTelemetry: "
                                            "pip install -e '.[airline-desk]'")

from fastapi.testclient import TestClient  # noqa: E402

from airline_app import MAYA, fresh_booking, module  # noqa: E402

TOKEN = "a-token-for-the-tests"
ADMITTED = {"Authorization": f"Bearer {TOKEN}"}


class NoModel:
    """A desk the back office never reaches."""

    def reply(self, *_):
        raise AssertionError("the back office called the desk")


@pytest.fixture
def client(tmp_path):
    booking = fresh_booking(tmp_path)
    return TestClient(module("server").create_app(booking, NoModel(), TOKEN))


def _customer(client, session_id="a-session", membership="gold"):
    made = client.post("/admin/customers", headers=ADMITTED, json={
        "session_id": session_id, "first_name": "Maya", "last_name": "Okafor",
        "date_of_birth": "1990-04-02", "membership": membership})
    assert made.status_code == 201, made.text
    return made.json()["customer_id"]


def test_the_back_office_admits_only_its_token(client):
    for headers in ({}, {"Authorization": "Bearer another-token"}):
        answered = client.get("/admin/clock", headers=headers)
        assert answered.status_code == 401
        assert answered.json()["error"]["code"] == "unauthorized"
    assert client.get("/admin/clock", headers=ADMITTED).json() == {
        "now": module("booking").SEED_CLOCK}


def test_a_test_customer_is_set_up_and_read_back_whole(client):
    customer_id = _customer(client)
    assert client.patch(f"/admin/customers/{customer_id}", headers=ADMITTED,
                        json={"membership": "regular"}).json()["membership"] == "regular"
    card = client.post(f"/admin/customers/{customer_id}/payment-methods", headers=ADMITTED,
                       json={"type": "credit_card", "brand": "visa", "last_four": "4242"})
    assert card.status_code == 201
    landed = client.get("/admin/flights", headers=ADMITTED,
                        params={"date": "2024-05-10", "status": "landed"}).json()["flights"][0]
    written = client.post(f"/admin/customers/{customer_id}/reservations", headers=ADMITTED, json={
        "trip_type": "one_way", "origin": landed["origin"], "destination": landed["destination"],
        "cabin": "economy", "passengers": [MAYA], "payment_id": card.json()["payment_id"],
        "flights": [{"flight_number": landed["flight_number"], "date": landed["date"]}],
        "checked_bags": 2, "insurance": True, "booked_at": "2024-04-20T10:00:00-05:00"})
    assert written.status_code == 201, written.text

    record = client.get(f"/admin/customers/{customer_id}", headers=ADMITTED).json()

    assert record["as_of"] == module("booking").SEED_CLOCK
    assert record["customer"]["membership"] == "regular"
    assert [method["type"] for method in record["customer"]["payment_methods"]] == [
        "credit_card"]
    [reservation] = record["reservations"]
    assert reservation["booked_at"] == "2024-04-20T10:00:00-05:00"
    assert reservation["flights"][0]["status"] == "landed"
    assert (reservation["checked_bags"], reservation["paid_bags"]) == (2, 1)


def test_a_sessions_customers_are_deleted_together(client):
    gone, kept = _customer(client, "to-delete"), _customer(client, "to-keep")
    assert client.delete("/admin/sessions/to-delete", headers=ADMITTED).json() == {
        "customers": 1, "reservations": 0}
    assert client.get(f"/admin/customers/{gone}", headers=ADMITTED).status_code == 404
    assert client.get(f"/admin/customers/{kept}", headers=ADMITTED).status_code == 200


def test_a_malformed_request_is_refused_with_its_reason(client):
    answered = client.post("/admin/customers", headers=ADMITTED, json={"session_id": "s"})
    assert answered.status_code == 400
    assert answered.json()["error"]["code"] == "invalid_request"
    assert "first_name" in answered.json()["error"]["message"]
    unknown = client.get("/admin/customers/nobody_0000", headers=ADMITTED)
    assert (unknown.status_code, unknown.json()["error"]["code"]) == (404, "customer_not_found")

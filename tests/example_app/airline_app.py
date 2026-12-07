"""The airline example's app, for the suite that tests it.

The app is the program the example ships in place of an operator's own
service: code this repository maintains, run as `python -m app` from the
example's root. Its tests import it from there, as that command does. What
is built here is only what every test of it needs: a fresh database, and a
customer holding a credit card and a gift card.
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2] / "examples" / "airline_desk"


def module(name: str) -> ModuleType:
    """``app.<name>``, imported from the example's root."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    return importlib.import_module(f"app.{name}")


def fresh_booking(tmp_path: Path):
    """A booking system over a new database holding the seed schedule."""
    return module("booking").Booking.create(tmp_path / "airline.db")


def a_customer(booking, *, membership: str = "silver", session_id: str = "a-session") -> dict:
    """A customer with a credit card and a gift card of 100 dollars, as the
    back office creates one: their customer ID and payment method ids."""
    made = booking.create_customer(session_id, "Maya", "Okafor", "1990-04-02", membership)
    card = booking.add_payment_method(made["customer_id"], "credit_card", brand="visa",
                                      last_four="4242")
    gift = booking.add_payment_method(made["customer_id"], "gift_card", balance=100)
    return {"customer_id": made["customer_id"], "card": card["payment_id"],
            "gift_card": gift["payment_id"]}


#: The customer as a passenger.
MAYA = {"first_name": "Maya", "last_name": "Okafor", "date_of_birth": "1990-04-02"}

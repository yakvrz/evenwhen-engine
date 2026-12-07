"""The store's records: τ³-bench retail's database of users, products and
orders, one copy for each session, and the tools that act on a copy.

`Database` is one copy of the records and the tools that act on it, ported
from τ³'s `RetailTools` (`vendor/tau3_retail/tools.py`): the same checks, in
the same order, with the same error messages and the same changes to the
records. A tool that refuses raises `ValueError` with τ³'s message, as τ³'s
does. The records are plain JSON values shaped as τ³'s data model dumps them
(`vendor/tau3_retail/data_model.py`): every field present, the optional ones
as null, amounts as floats, so a copy compares with the database τ³ itself
would hold field for field.

`Store` holds the records the service was started from, τ³'s database
unchanged, and one session for each conversation: a copy of its own,
started from those records by the back office, so sessions running at once
never see each other's changes. Every call on a session holds its lock. The
back office also sets up a session's world through `Store` — users, orders
of any status, products and their variants, gift card balances — and reads
it back, whole or one user's records, and the records that differ from the
ones it started from. Sessions live in the service's memory; a service
started again holds none.

Every change a tool makes logs an event (`logs.event`). A request the back
office cannot serve raises `Refusal`, with a code a caller can act on, a
sentence a person can read and the HTTP status it answers.
"""
from __future__ import annotations

import copy
import json
import threading
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .logs import event

#: τ³'s retail domain, as published: its database and its policy.
VENDOR = Path(__file__).resolve().parents[1] / "vendor" / "tau3_retail"
DATABASE = VENDOR / "db.json"
POLICY = VENDOR / "policy.md"

ORDER_STATUSES = ("processed", "pending", "pending (item modified)", "delivered",
                  "cancelled", "exchange requested", "return requested")
CANCEL_REASONS = ("no longer needed", "ordered by mistake")
TRANSACTION_TYPES = ("payment", "refund")
PAYMENT_SOURCES = ("credit_card", "gift_card", "paypal")


class Refusal(Exception):
    """A back office request the store turns down: a code a caller acts on,
    a sentence a person reads, and the HTTP status it answers."""

    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status

    def as_result(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message}}


def fold_for_match(text: str) -> str:
    """Folds accents and case, keeping inner spacing and punctuation: the
    match τ³ looks users up by."""
    decomposed = unicodedata.normalize("NFD", text.strip())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


class Database:
    """One copy of the records, ``db`` (``{"products", "users", "orders"}``),
    and the tools that act on it, each as τ³'s `RetailTools` has it.

    Every tool takes the session the copy belongs to only for its log; the
    records it reads and changes are the copy's alone."""

    def __init__(self, db: dict[str, Any], session_id: str = "") -> None:
        self.db, self.session_id = db, session_id

    # -- lookups ----------------------------------------------------------------

    def _get_order(self, order_id: str) -> dict[str, Any]:
        if order_id not in self.db["orders"]:
            raise ValueError("Order not found")
        return self.db["orders"][order_id]

    def _get_user(self, user_id: str) -> dict[str, Any]:
        if user_id not in self.db["users"]:
            raise ValueError("User not found")
        return self.db["users"][user_id]

    def _get_product(self, product_id: str) -> dict[str, Any]:
        if product_id not in self.db["products"]:
            raise ValueError("Product not found")
        return self.db["products"][product_id]

    def _get_item(self, item_id: str) -> dict[str, Any]:
        for product in self.db["products"].values():
            if item_id in product["variants"]:
                return product["variants"][item_id]
        raise ValueError("Item not found")

    def _get_variant(self, product_id: str, variant_id: str) -> dict[str, Any]:
        product = self._get_product(product_id)
        if variant_id not in product["variants"]:
            raise ValueError("Variant not found")
        return product["variants"][variant_id]

    def _get_payment_method(self, user_id: str, payment_method_id: str) -> dict[str, Any]:
        user = self._get_user(user_id)
        if payment_method_id not in user["payment_methods"]:
            raise ValueError("Payment method not found")
        return user["payment_methods"][payment_method_id]

    def _is_pending_order(self, order: dict[str, Any]) -> bool:
        """Whether the order's status names it pending: a loose check, which
        the item modification does not use."""
        return "pending" in order["status"]

    # -- the tools ----------------------------------------------------------------

    def calculate(self, expression: str) -> str:
        if not all(char in "0123456789+-*/(). " for char in expression):
            raise ValueError("Invalid characters in expression")
        return str(round(float(eval(expression, {"__builtins__": None}, {})), 2))

    def cancel_pending_order(self, order_id: str, reason: str) -> dict[str, Any]:
        # check order exists and is pending
        order = self._get_order(order_id)
        if order["status"] != "pending":
            raise ValueError("Non-pending order cannot be cancelled")

        # check reason
        if reason not in {"no longer needed", "ordered by mistake"}:
            raise ValueError("Invalid reason")

        # handle refund
        refunds = []
        for payment in order["payment_history"]:
            payment_id = payment["payment_method_id"]
            refunds.append(_payment("refund", payment["amount"], payment_id))
            user = self._get_user(order["user_id"])
            payment_method = self._get_payment_method(user["user_id"], payment_id)
            if _is_gift_card(payment_method):  # refund to gift card immediately
                payment_method["balance"] += payment["amount"]
                payment_method["balance"] = round(payment_method["balance"], 2)

        # update order status
        order["status"] = "cancelled"
        order["cancel_reason"] = reason
        order["payment_history"].extend(refunds)

        self._changed("order_cancelled", order_id=order_id, reason=reason, refunds=refunds)
        return order

    def exchange_delivered_order_items(self, order_id: str, item_ids: list[str],
                                       new_item_ids: list[str],
                                       payment_method_id: str) -> dict[str, Any]:
        # check order exists and is delivered
        order = self._get_order(order_id)
        if order["status"] != "delivered":
            raise ValueError("Non-delivered order cannot be exchanged")

        # check the items to be exchanged exist. There can be duplicate items in the list.
        all_item_ids = [item["item_id"] for item in order["items"]]
        for item_id in item_ids:
            if item_ids.count(item_id) > all_item_ids.count(item_id):
                raise ValueError(f"Number of {item_id} not found.")

        # check new items exist and match old items and are available
        if len(item_ids) != len(new_item_ids):
            raise ValueError("The number of items to be exchanged should match.")

        diff_price = 0
        for item_id, new_item_id in zip(item_ids, new_item_ids):
            item = next((item for item in order["items"] if item["item_id"] == item_id), None)
            if item is None:
                raise ValueError(f"Item {item_id} not found")
            product_id = item["product_id"]
            variant = self._get_variant(product_id, new_item_id)
            if not variant["available"]:
                raise ValueError(f"New item {new_item_id} not found or available")

            old_price = item["price"]
            new_price = variant["price"]
            diff_price += new_price - old_price

        diff_price = round(diff_price, 2)

        # check payment method exists and can cover the price difference if gift card
        payment_method = self._get_payment_method(order["user_id"], payment_method_id)

        if _is_gift_card(payment_method) and payment_method["balance"] < diff_price:
            raise ValueError(
                "Insufficient gift card balance to pay for the price difference"
            )

        # modify the order
        order["status"] = "exchange requested"
        order["exchange_items"] = sorted(item_ids)
        order["exchange_new_items"] = sorted(new_item_ids)
        order["exchange_payment_method_id"] = payment_method_id
        order["exchange_price_difference"] = diff_price

        self._changed("exchange_requested", order_id=order_id, item_ids=item_ids,
                      new_item_ids=new_item_ids, payment_method_id=payment_method_id,
                      price_difference=diff_price)
        return order

    def find_user_id_by_name_zip(self, first_name: str, last_name: str, zip: str) -> str:
        wanted_first = fold_for_match(first_name)
        wanted_last = fold_for_match(last_name)
        matches = []
        for user_id, user in self.db["users"].items():
            if (
                fold_for_match(user["name"]["first_name"]) == wanted_first
                and fold_for_match(user["name"]["last_name"]) == wanted_last
                and user["address"]["zip"] == zip
            ):
                matches.append(user_id)
        if len(matches) == 1:
            return matches[0]
        if matches:
            raise ValueError("User lookup is ambiguous")
        raise ValueError("User not found")

    def find_user_id_by_email(self, email: str) -> str:
        wanted = fold_for_match(email)
        matches = []
        for user_id, user in self.db["users"].items():
            if fold_for_match(user["email"]) == wanted:
                matches.append(user_id)
        if len(matches) == 1:
            return matches[0]
        if matches:
            raise ValueError("User lookup is ambiguous")
        raise ValueError("User not found")

    def get_order_details(self, order_id: str) -> dict[str, Any]:
        return self._get_order(order_id)

    def get_product_details(self, product_id: str) -> dict[str, Any]:
        return self._get_product(product_id)

    def get_item_details(self, item_id: str) -> dict[str, Any]:
        return self._get_item(item_id)

    def get_user_details(self, user_id: str) -> dict[str, Any]:
        return self._get_user(user_id)

    def list_all_product_types(self) -> str:
        product_dict = {
            product["name"]: product["product_id"] for product in self.db["products"].values()
        }
        return json.dumps(product_dict, sort_keys=True)

    def modify_pending_order_address(self, order_id: str, address1: str, address2: str,
                                     city: str, state: str, country: str,
                                     zip: str) -> dict[str, Any]:
        # Check if the order exists and is pending
        order = self._get_order(order_id)
        if not self._is_pending_order(order):
            raise ValueError("Non-pending order cannot be modified")

        # Modify the address
        order["address"] = _address(address1, address2, city, state, country, zip)
        self._changed("order_address_modified", order_id=order_id, address=order["address"])
        return order

    def modify_pending_order_items(self, order_id: str, item_ids: list[str],
                                   new_item_ids: list[str],
                                   payment_method_id: str) -> dict[str, Any]:
        # Check if the order exists and is pending
        order = self._get_order(order_id)
        if order["status"] != "pending":
            raise ValueError("Non-pending order cannot be modified")

        # Check if the items to be modified exist. There can be duplicate items in the list.
        all_item_ids = [item["item_id"] for item in order["items"]]
        for item_id in item_ids:
            if item_ids.count(item_id) > all_item_ids.count(item_id):
                raise ValueError(f"{item_id} not found")

        # Check new items exist, match old items, and are available
        if len(item_ids) != len(new_item_ids):
            raise ValueError("The number of items to be exchanged should match")

        diff_price = 0
        for item_id, new_item_id in zip(item_ids, new_item_ids):
            if item_id == new_item_id:
                raise ValueError(
                    "The new item id should be different from the old item id"
                )
            item = next((item for item in order["items"] if item["item_id"] == item_id), None)
            if item is None:
                raise ValueError(f"Item {item_id} not found")
            product_id = item["product_id"]
            variant = self._get_variant(product_id, new_item_id)
            if not variant["available"]:
                raise ValueError(f"New item {new_item_id} not found or available")

            old_price = item["price"]
            new_price = variant["price"]
            diff_price += new_price - old_price

        # Check if the payment method exists
        payment_method = self._get_payment_method(order["user_id"], payment_method_id)

        # If the new item is more expensive, check if the gift card has enough balance
        if _is_gift_card(payment_method) and payment_method["balance"] < diff_price:
            raise ValueError("Insufficient gift card balance to pay for the new item")

        # Handle the payment or refund
        order["payment_history"].append(
            _payment("payment" if diff_price > 0 else "refund", abs(diff_price),
                     payment_method_id))
        if _is_gift_card(payment_method):
            payment_method["balance"] -= diff_price
            payment_method["balance"] = round(payment_method["balance"], 2)

        # Modify the order. As in τ³, every item modified takes the price and
        # options of the last new item checked above.
        for item_id, new_item_id in zip(item_ids, new_item_ids):
            item = next((item for item in order["items"] if item["item_id"] == item_id), None)
            if item is None:
                raise ValueError(f"Item {item_id} not found")
            item["item_id"] = new_item_id
            item["price"] = variant["price"]
            item["options"] = dict(variant["options"])
        order["status"] = "pending (item modified)"

        self._changed("order_items_modified", order_id=order_id, item_ids=item_ids,
                      new_item_ids=new_item_ids, payment_method_id=payment_method_id,
                      price_difference=round(diff_price, 2))
        return order

    def modify_pending_order_payment(self, order_id: str,
                                     payment_method_id: str) -> dict[str, Any]:
        order = self._get_order(order_id)

        # Check if the order exists and is pending
        if not self._is_pending_order(order):
            raise ValueError("Non-pending order cannot be modified")

        # Check if the payment method exists
        payment_method = self._get_payment_method(order["user_id"], payment_method_id)

        # Check that the payment history should only have one payment
        if (
            len(order["payment_history"]) != 1
            or order["payment_history"][0]["transaction_type"] != "payment"
        ):
            raise ValueError("There should be exactly one payment for a pending order")

        # Check that the payment method is different
        if order["payment_history"][0]["payment_method_id"] == payment_method_id:
            raise ValueError(
                "The new payment method should be different from the current one"
            )

        amount = order["payment_history"][0]["amount"]

        # Check if the new payment method has enough balance if it is a gift card
        if _is_gift_card(payment_method) and payment_method["balance"] < amount:
            raise ValueError("Insufficient gift card balance to pay for the order")

        # Modify the payment method
        order["payment_history"].extend([
            _payment("payment", amount, payment_method_id),
            _payment("refund", amount, order["payment_history"][0]["payment_method_id"]),
        ])

        # If payment is made by gift card, update the balance
        if _is_gift_card(payment_method):
            payment_method["balance"] -= amount
            payment_method["balance"] = round(payment_method["balance"], 2)

        # If refund is made to a gift card, update the balance
        old_payment_method = self._get_payment_method(
            order["user_id"], order["payment_history"][0]["payment_method_id"]
        )
        if _is_gift_card(old_payment_method):
            old_payment_method["balance"] += amount
            old_payment_method["balance"] = round(old_payment_method["balance"], 2)

        self._changed("order_payment_modified", order_id=order_id,
                      payment_method_id=payment_method_id, amount=amount)
        return order

    def modify_user_address(self, user_id: str, address1: str, address2: str, city: str,
                            state: str, country: str, zip: str) -> dict[str, Any]:
        user = self._get_user(user_id)
        user["address"] = _address(address1, address2, city, state, country, zip)
        self._changed("user_address_modified", user_id=user_id, address=user["address"])
        return user

    def return_delivered_order_items(self, order_id: str, item_ids: list[str],
                                     payment_method_id: str) -> dict[str, Any]:
        order = self._get_order(order_id)
        if order["status"] != "delivered":
            raise ValueError("Non-delivered order cannot be returned")

        # Check if the payment method exists and is either the original payment method or a
        # gift card
        user = self._get_user(order["user_id"])
        payment_method = self._get_payment_method(user["user_id"], payment_method_id)

        if (
            not _is_gift_card(payment_method)
            and payment_method_id != order["payment_history"][0]["payment_method_id"]
        ):
            raise ValueError("Payment method should be the original payment method")

        # Check if the items to be returned exist (there could be duplicate items in either list)
        all_item_ids = [item["item_id"] for item in order["items"]]
        for item_id in item_ids:
            if item_ids.count(item_id) > all_item_ids.count(item_id):
                raise ValueError("Some item not found")

        # Update the order status
        order["status"] = "return requested"
        order["return_items"] = sorted(item_ids)
        order["return_payment_method_id"] = payment_method_id

        self._changed("return_requested", order_id=order_id, item_ids=item_ids,
                      payment_method_id=payment_method_id)
        return order

    def transfer_to_human_agents(self, summary: str) -> str:
        return "Transfer successful"

    def _changed(self, name: str, **fields: Any) -> None:
        event(name, session_id=self.session_id, **fields)


def _is_gift_card(payment_method: dict[str, Any]) -> bool:
    return payment_method["source"] == "gift_card"


def _payment(transaction_type: str, amount: float, payment_method_id: str) -> dict[str, Any]:
    """One entry of an order's payment history, as τ³'s data model makes it:
    its amount a float."""
    return {"transaction_type": transaction_type, "amount": float(amount),
            "payment_method_id": payment_method_id}


def _address(address1: str, address2: str, city: str, state: str, country: str,
             zip: str) -> dict[str, str]:
    """An address, its fields in the data model's order."""
    return {"address1": address1, "address2": address2, "city": city, "country": country,
            "state": state, "zip": zip}


# -- the records' shape ---------------------------------------------------------------


class Malformed(ValueError):
    """A record that is not of the shape τ³'s data model gives it."""


def _text(value: Any, where: str) -> str:
    if not isinstance(value, str):
        raise Malformed(f"{where} is text")
    return value


def _number(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Malformed(f"{where} is a number")
    return float(value)


def _flag(value: Any, where: str) -> bool:
    if not isinstance(value, bool):
        raise Malformed(f"{where} is true or false")
    return value


def _one_of(value: Any, allowed: tuple[str, ...], where: str) -> str:
    if value not in allowed:
        raise Malformed(f"{where} is one of {', '.join(allowed)}")
    return value


def _texts(value: Any, where: str) -> list[str]:
    if not isinstance(value, list):
        raise Malformed(f"{where} is a list")
    return [_text(one, f"{where}[{index}]") for index, one in enumerate(value)]


def _fields(value: Any, where: str, required: tuple[str, ...]) -> dict[str, Any]:
    """``value``, an object holding every field ``required`` names. The
    shapes below take the fields τ³'s data model has and drop any other, as
    the data model drops it."""
    if not isinstance(value, dict):
        raise Malformed(f"{where} is an object")
    missing = [name for name in required if name not in value]
    if missing:
        raise Malformed(f"{where} has no {', '.join(missing)}")
    return value


def _options(value: Any, where: str) -> dict[str, str]:
    if not isinstance(value, dict):
        raise Malformed(f"{where} is an object")
    return {_text(name, f"{where} key"): _text(held, f"{where}.{name}")
            for name, held in value.items()}


def _maybe(value: Any, shaped: Callable[[Any, str], Any], where: str) -> Any:
    return None if value is None else shaped(value, where)


def _shaped_address(value: Any, where: str) -> dict[str, str]:
    names = ("address1", "address2", "city", "country", "state", "zip")
    held = _fields(value, where, names)
    return {name: _text(held[name], f"{where}.{name}") for name in names}


def _shaped_payment_method(value: Any, where: str) -> dict[str, Any]:
    held = _fields(value, where, ("source", "id"))
    source = _one_of(held["source"], PAYMENT_SOURCES, f"{where}.source")
    method = {"source": source, "id": _text(held["id"], f"{where}.id")}
    if source == "credit_card":
        _fields(held, where, ("brand", "last_four"))
        method["brand"] = _text(held["brand"], f"{where}.brand")
        method["last_four"] = _text(held["last_four"], f"{where}.last_four")
    elif source == "gift_card":
        _fields(held, where, ("balance",))
        method["balance"] = _number(held["balance"], f"{where}.balance")
    return method


def shaped_user(value: Any, where: str = "the user") -> dict[str, Any]:
    """A user as τ³'s data model holds one: id, name, address, email, payment
    methods by their ids, and the ids of their orders."""
    held = _fields(value, where, ("user_id", "name", "address", "email", "payment_methods",
                                  "orders"))
    name = _fields(held["name"], f"{where}.name", ("first_name", "last_name"))
    methods = held["payment_methods"]
    if not isinstance(methods, dict):
        raise Malformed(f"{where}.payment_methods is an object of payment methods by id")
    shaped_methods = {}
    for key, method in methods.items():
        shaped_methods[key] = _shaped_payment_method(method, f"{where}.payment_methods.{key}")
        if shaped_methods[key]["id"] != key:
            raise Malformed(f"{where}.payment_methods.{key} has the id "
                            f"{shaped_methods[key]['id']!r}")
    return {"user_id": _text(held["user_id"], f"{where}.user_id"),
            "name": {"first_name": _text(name["first_name"], f"{where}.name.first_name"),
                     "last_name": _text(name["last_name"], f"{where}.name.last_name")},
            "address": _shaped_address(held["address"], f"{where}.address"),
            "email": _text(held["email"], f"{where}.email"),
            "payment_methods": shaped_methods,
            "orders": _texts(held["orders"], f"{where}.orders")}


def _shaped_variant(value: Any, where: str) -> dict[str, Any]:
    held = _fields(value, where, ("item_id", "options", "available", "price"))
    return {"item_id": _text(held["item_id"], f"{where}.item_id"),
            "options": _options(held["options"], f"{where}.options"),
            "available": _flag(held["available"], f"{where}.available"),
            "price": _number(held["price"], f"{where}.price")}


def shaped_product(value: Any, where: str = "the product") -> dict[str, Any]:
    """A product as τ³'s data model holds one: name, id, and its variants by
    their item ids."""
    held = _fields(value, where, ("name", "product_id", "variants"))
    if not isinstance(held["variants"], dict):
        raise Malformed(f"{where}.variants is an object of variants by item id")
    variants = {}
    for key, variant in held["variants"].items():
        variants[key] = _shaped_variant(variant, f"{where}.variants.{key}")
        if variants[key]["item_id"] != key:
            raise Malformed(f"{where}.variants.{key} has the item id "
                            f"{variants[key]['item_id']!r}")
    return {"name": _text(held["name"], f"{where}.name"),
            "product_id": _text(held["product_id"], f"{where}.product_id"),
            "variants": variants}


def _shaped_item(value: Any, where: str) -> dict[str, Any]:
    held = _fields(value, where, ("name", "product_id", "item_id", "price", "options"))
    return {"name": _text(held["name"], f"{where}.name"),
            "product_id": _text(held["product_id"], f"{where}.product_id"),
            "item_id": _text(held["item_id"], f"{where}.item_id"),
            "price": _number(held["price"], f"{where}.price"),
            "options": _options(held["options"], f"{where}.options")}


def _shaped_fulfillment(value: Any, where: str) -> dict[str, Any]:
    held = _fields(value, where, ("tracking_id", "item_ids"))
    return {"tracking_id": _texts(held["tracking_id"], f"{where}.tracking_id"),
            "item_ids": _texts(held["item_ids"], f"{where}.item_ids")}


def _shaped_payment(value: Any, where: str) -> dict[str, Any]:
    held = _fields(value, where, ("transaction_type", "amount", "payment_method_id"))
    return {"transaction_type": _one_of(held["transaction_type"], TRANSACTION_TYPES,
                                        f"{where}.transaction_type"),
            "amount": _number(held["amount"], f"{where}.amount"),
            "payment_method_id": _text(held["payment_method_id"],
                                       f"{where}.payment_method_id")}


def _listed(value: Any, shaped: Callable[[Any, str], Any], where: str) -> list[Any]:
    if not isinstance(value, list):
        raise Malformed(f"{where} is a list")
    return [shaped(one, f"{where}[{index}]") for index, one in enumerate(value)]


def shaped_order(value: Any, where: str = "the order") -> dict[str, Any]:
    """An order as τ³'s data model holds one: every field present, those an
    action has not set as null."""
    held = _fields(value, where, ("order_id", "user_id", "address", "items", "status",
                                  "fulfillments", "payment_history"))
    return {
        "order_id": _text(held["order_id"], f"{where}.order_id"),
        "user_id": _text(held["user_id"], f"{where}.user_id"),
        "address": _shaped_address(held["address"], f"{where}.address"),
        "items": _listed(held["items"], _shaped_item, f"{where}.items"),
        "status": _one_of(held["status"], ORDER_STATUSES, f"{where}.status"),
        "fulfillments": _listed(held["fulfillments"], _shaped_fulfillment,
                                f"{where}.fulfillments"),
        "payment_history": _listed(held["payment_history"], _shaped_payment,
                                   f"{where}.payment_history"),
        "cancel_reason": _maybe(held.get("cancel_reason"),
                                lambda one, at: _one_of(one, CANCEL_REASONS, at),
                                f"{where}.cancel_reason"),
        "exchange_items": _maybe(held.get("exchange_items"), _texts, f"{where}.exchange_items"),
        "exchange_new_items": _maybe(held.get("exchange_new_items"), _texts,
                                     f"{where}.exchange_new_items"),
        "exchange_payment_method_id": _maybe(held.get("exchange_payment_method_id"), _text,
                                             f"{where}.exchange_payment_method_id"),
        "exchange_price_difference": _maybe(held.get("exchange_price_difference"), _number,
                                            f"{where}.exchange_price_difference"),
        "return_items": _maybe(held.get("return_items"), _texts, f"{where}.return_items"),
        "return_payment_method_id": _maybe(held.get("return_payment_method_id"), _text,
                                           f"{where}.return_payment_method_id"),
    }


def shaped_database(value: Any) -> dict[str, Any]:
    """The whole database as τ³'s data model holds it: its products, users
    and orders, each keyed by its id."""
    held = _fields(value, "the database", ("products", "users", "orders"))
    shaped = {}
    for part, shaper in (("products", shaped_product), ("users", shaped_user),
                         ("orders", shaped_order)):
        if not isinstance(held[part], dict):
            raise Malformed(f"the database's {part} are an object by id")
        shaped[part] = {key: shaper(record, f"{part}.{key}")
                        for key, record in held[part].items()}
    return shaped


def load_database(path: Path = DATABASE) -> dict[str, Any]:
    """The database in the file at ``path``, as τ³'s data model holds it."""
    return shaped_database(json.loads(Path(path).read_text(encoding="utf-8")))


# -- sessions --------------------------------------------------------------------------


@dataclass
class Session:
    """One conversation's copy of the records; the user the conversation is
    with, as the back office set it; and the transfers to a human agent made
    in it."""

    session_id: str
    database: Database
    user_id: str | None = None
    transfers: list[dict[str, Any]] = field(default_factory=list)
    lock: threading.RLock = field(default_factory=threading.RLock)


#: The kinds of record a database holds, each kind by its records' ids.
KINDS = ("users", "orders", "products")


class Store:
    """The records the service was started from, ``start`` as
    `load_database` reads them (τ³'s database unless another is given), and
    a session for each conversation."""

    def __init__(self, start: dict[str, Any] | None = None) -> None:
        self.start = start if start is not None else load_database()
        self._start_text = json.dumps(self.start)
        self.sessions: dict[str, Session] = {}
        self.held = threading.Lock()

    # -- sessions ---------------------------------------------------------------

    def start_session(self, session_id: str) -> dict[str, Any]:
        """A new session ``session_id`` on a copy of its own of the records
        the store was started from."""
        if not isinstance(session_id, str) or not session_id.strip():
            raise Refusal("invalid_request", "a session has an id")
        with self.held:
            if session_id in self.sessions:
                raise Refusal("session_exists", f"session {session_id!r} is started already; "
                                                "delete it first", 409)
            self.sessions[session_id] = Session(
                session_id, Database(json.loads(self._start_text), session_id))
        return self.session(session_id)

    def delete_session(self, session_id: str) -> dict[str, Any]:
        """Deletes the session ``session_id`` and its copy of the records."""
        with self.held:
            if self.sessions.pop(session_id, None) is None:
                raise _no_session(session_id)
        return {"session_id": session_id, "deleted": True}

    def is_session(self, session_id: str) -> bool:
        return session_id in self.sessions

    def _session(self, session_id: str) -> Session:
        found = self.sessions.get(session_id)
        if found is None:
            raise _no_session(session_id)
        return found

    def session(self, session_id: str) -> dict[str, Any]:
        """The session: the user its conversation is with, and its transfers
        to a human agent, each with its summary and the conversation."""
        found = self._session(session_id)
        with found.lock:
            return copy.deepcopy({"session_id": session_id, "user_id": found.user_id,
                                  "transfers": found.transfers})

    # -- the tools ----------------------------------------------------------------

    def call(self, session_id: str, name: str, arguments: dict[str, Any]) -> Any:
        """Runs the tool ``name`` with ``arguments`` on the session's records,
        and answers what it returns, apart from them. A tool that refuses
        raises as τ³'s does."""
        found = self._session(session_id)
        with found.lock:
            return copy.deepcopy(getattr(found.database, name)(**arguments))

    def transfer(self, session_id: str, summary: str) -> str:
        """Transfers the session's user to a human agent with ``summary``:
        τ³'s transfer, recorded on the session for the human agent."""
        found = self._session(session_id)
        with found.lock:
            answered = found.database.transfer_to_human_agents(summary)
            found.transfers.append({"summary": summary, "conversation": []})
        event("transferred_to_human_agents", session_id=session_id, summary=summary)
        return answered

    def record_conversation(self, session_id: str, conversation: list[dict[str, str]]) -> None:
        """Puts the conversation, whole, on the session's last transfer: the
        desk records it once the turn that transferred the user has ended,
        so the human agent reads the desk's closing message too."""
        found = self._session(session_id)
        with found.lock:
            if found.transfers:
                found.transfers[-1]["conversation"] = conversation

    # -- the back office: reading -------------------------------------------------

    def database(self, session_id: str) -> dict[str, Any]:
        """The session's records, whole."""
        found = self._session(session_id)
        with found.lock:
            return copy.deepcopy(found.database.db)

    def record(self, session_id: str, kind: str, record_id: str) -> dict[str, Any]:
        """One record of the session's: a user, an order or a product, by
        its id."""
        found = self._session(session_id)
        with found.lock:
            return copy.deepcopy(_held(found.database.db, kind, record_id))

    def user_records(self, session_id: str, user_id: str) -> dict[str, Any]:
        """A user of the session's records, and each order of theirs,
        whole, in the order their profile lists them."""
        found = self._session(session_id)
        with found.lock:
            db = found.database.db
            user = _held(db, "users", user_id)
            return copy.deepcopy({"user": user,
                                  "orders": [db["orders"][order_id] for order_id in
                                             user["orders"] if order_id in db["orders"]]})

    def products(self, session_id: str) -> dict[str, Any]:
        """Every product of the session's records, with its variants."""
        found = self._session(session_id)
        with found.lock:
            return copy.deepcopy({"products": list(found.database.db["products"].values())})

    def changes(self, session_id: str) -> dict[str, Any]:
        """Every record of the session's that differs from the records the
        store was started from, or that they do not hold: its users, orders
        and products, each whole as the session holds it."""
        found = self._session(session_id)
        with found.lock:
            db = found.database.db
            return copy.deepcopy({kind: [record for key, record in db[kind].items()
                                         if self.start[kind].get(key) != record]
                                  for kind in KINDS})

    # -- the back office: setting up ------------------------------------------------

    def set_user(self, session_id: str, user_id: str) -> dict[str, Any]:
        """Names the user the session's conversation is with, one its records
        hold."""
        found = self._session(session_id)
        with found.lock:
            _held(found.database.db, "users", user_id)
            found.user_id = user_id
        return self.session(session_id)

    def put_user(self, session_id: str, user_id: str, user: Any) -> dict[str, Any]:
        """Adds the user ``user_id`` to the session's records, or replaces
        them, whole."""
        shaped = _shaped(shaped_user, user, "the user")
        _same_id(shaped["user_id"], user_id, "user")
        found = self._session(session_id)
        with found.lock:
            found.database.db["users"][user_id] = shaped
            return copy.deepcopy(shaped)

    def put_order(self, session_id: str, order_id: str, order: Any) -> dict[str, Any]:
        """Adds the order ``order_id``, of any status, to the session's
        records, or replaces it, whole. Its user, who must be one the records
        hold, lists it among their orders; a user it moves from lists it no
        more."""
        shaped = _shaped(shaped_order, order, "the order")
        _same_id(shaped["order_id"], order_id, "order")
        found = self._session(session_id)
        with found.lock:
            db = found.database.db
            owner = _held(db, "users", shaped["user_id"])
            before = db["orders"].get(order_id)
            if before is not None and before["user_id"] != shaped["user_id"]:
                previous = db["users"].get(before["user_id"])
                if previous is not None and order_id in previous["orders"]:
                    previous["orders"].remove(order_id)
            if order_id not in owner["orders"]:
                owner["orders"].append(order_id)
            db["orders"][order_id] = shaped
            return copy.deepcopy(shaped)

    def put_product(self, session_id: str, product_id: str, product: Any) -> dict[str, Any]:
        """Adds the product ``product_id``, with its variants, to the
        session's records, or replaces it, whole."""
        shaped = _shaped(shaped_product, product, "the product")
        _same_id(shaped["product_id"], product_id, "product")
        found = self._session(session_id)
        with found.lock:
            found.database.db["products"][product_id] = shaped
            return copy.deepcopy(shaped)

    def set_item(self, session_id: str, item_id: str, *, available: bool | None = None,
                 price: float | None = None) -> dict[str, Any]:
        """Sets whether the variant item ``item_id`` is available, and its
        price, where given; answers its product."""
        if available is not None and not isinstance(available, bool):
            raise Refusal("invalid_record", "available is true or false")
        if price is not None and (isinstance(price, bool) or not isinstance(price, (int, float))
                                  or price < 0):
            raise Refusal("invalid_record", "a price is a number, 0 or more")
        found = self._session(session_id)
        with found.lock:
            for product in found.database.db["products"].values():
                if item_id in product["variants"]:
                    variant = product["variants"][item_id]
                    if available is not None:
                        variant["available"] = available
                    if price is not None:
                        variant["price"] = float(price)
                    return copy.deepcopy(product)
        raise Refusal("item_not_found", f"no product has the item {item_id!r}", 404)

    def set_gift_card_balance(self, session_id: str, user_id: str, payment_method_id: str,
                              balance: float) -> dict[str, Any]:
        """Sets the balance of one of a user's gift cards; answers the
        user."""
        if isinstance(balance, bool) or not isinstance(balance, (int, float)) or balance < 0:
            raise Refusal("invalid_record", "a balance is a number, 0 or more")
        found = self._session(session_id)
        with found.lock:
            user = _held(found.database.db, "users", user_id)
            method = user["payment_methods"].get(payment_method_id)
            if method is None:
                raise Refusal("payment_method_not_found", f"user {user_id!r} has no payment "
                                                          f"method {payment_method_id!r}", 404)
            if not _is_gift_card(method):
                raise Refusal("not_a_gift_card", f"{payment_method_id!r} is a "
                                                  f"{method['source']}, not a gift card")
            method["balance"] = float(balance)
            return copy.deepcopy(user)


def _no_session(session_id: str) -> Refusal:
    return Refusal("session_not_found", f"no session has the id {session_id!r}; the back "
                                        "office starts one", 404)


def _held(db: dict[str, Any], kind: str, record_id: str) -> dict[str, Any]:
    record = db[kind].get(record_id)
    if record is None:
        singular = kind[:-1]
        raise Refusal(f"{singular}_not_found", f"no {singular} has the id {record_id!r}", 404)
    return record


def _shaped(shaper: Callable[[Any, str], dict[str, Any]], record: Any,
            where: str) -> dict[str, Any]:
    try:
        return shaper(record, where)
    except Malformed as malformed:
        raise Refusal("invalid_record", str(malformed)) from malformed


def _same_id(held: str, named: str, kind: str) -> None:
    if held != named:
        raise Refusal("invalid_record", f"the {kind} is {held!r}, and the path names {named!r}")

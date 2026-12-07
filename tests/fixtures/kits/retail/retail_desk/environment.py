"""The store's records, and the test data each conversation starts from: a session of its own on
a copy of the store's records, the customer the conversation is with, and the records read back.
Each call goes to the store's back office.

The rules read the records in the shape `RECORDS` gives them, which `snapshot` maps the back
office's users, orders and products to. The store keeps no clock and no delivery dates."""

import json
import os
import urllib.parse
import urllib.request


def _text(**more):
    return {"type": "string", **more}


def _number():
    return {"type": "number"}


def _object(title=None, **properties):
    schema = {"type": "object", "properties": properties, "required": list(properties)}
    return {**schema, "title": title} if title else schema


def _keyed(key, item):
    return {"type": "array", "key": key, "items": item}


STATUSES = [
    "pending",
    "pending (item modified)",
    "processed",
    "delivered",
    "cancelled",
    "return requested",
    "exchange requested",
]
OPTIONS = {"type": "object", "additionalProperties": {"type": "string"}}

PAYMENT_METHOD = _object(
    "payment method",
    payment_method_id=_text(),
    kind=_text(enum=["credit_card", "gift_card", "paypal"]),
    label=_text(),
)

RECORDS = _object(
    customer=_object(
        "profile",
        customer_id=_text(),
        first_name=_text(),
        last_name=_text(),
        email=_text(),
        postcode=_text(),
        payment_methods=_keyed("payment_method_id", PAYMENT_METHOD),
    ),
    orders=_keyed(
        "order_id",
        _object(
            "order",
            order_id=_text(),
            customer_id=_text(),
            status=_text(enum=STATUSES),
            paid_with=_text(),
            items={
                "type": "array",
                "items": _object(
                    "item", item_id=_text(), product_id=_text(), name=_text(), price=_number()
                ),
            },
        ),
    ),
    products=_keyed(
        "product_id",
        _object(
            "product",
            product_id=_text(),
            name=_text(),
            variants=_keyed(
                "item_id",
                _object(
                    "variant",
                    item_id=_text(),
                    options=OPTIONS,
                    price=_number(),
                    available={"type": "boolean"},
                ),
            ),
        ),
    ),
)


def create_account(session_id, seed):
    """A new session ``session_id`` on a copy of the store's records, which the conversation's
    desk acts on alone."""
    _back_office("POST", "/sessions", {"session_id": session_id})
    return {"session_id": session_id}


def set_user(account, user_id):
    """Names ``user_id`` as the customer the conversation is with, and returns their profile."""
    _back_office("PUT", _path(account, "user"), {"user_id": user_id})
    return profile(account)


def profile(account):
    """The profile of the customer the conversation is with: the name, email, postcode and payment
    methods a brief gives the simulated user."""
    user_id = _back_office("GET", _path(account))["user_id"]
    return _customer(_back_office("GET", _path(account, "users", user_id))["user"])


def snapshot(account):
    """The records as the back office holds them now: the customer the conversation is with, their
    orders and every other order the conversation changed, and the products those orders
    hold."""
    user_id = _back_office("GET", _path(account))["user_id"]
    theirs = _back_office("GET", _path(account, "users", user_id))
    orders = {order["order_id"]: order for order in theirs["orders"]}
    changed = _back_office("GET", _path(account, "changes"))["orders"]
    orders.update((order["order_id"], order) for order in changed)
    held = {item["product_id"] for order in orders.values() for item in order["items"]}
    products = _back_office("GET", _path(account, "products"))["products"]
    return {
        "customer": _customer(theirs["user"]),
        "orders": [_order(order) for order in orders.values()],
        "products": [_product(one) for one in products if one["product_id"] in held],
    }


def delete_account(account):
    """The conversation's session, and everything made in it, deleted from the back office
    once its records have been read for the last time."""
    _back_office("DELETE", _path(account))


def _customer(user):
    return {
        "customer_id": user["user_id"],
        "first_name": user["name"]["first_name"],
        "last_name": user["name"]["last_name"],
        "email": user["email"],
        "postcode": user["address"]["zip"],
        "payment_methods": [_payment_method(one) for one in user["payment_methods"].values()],
    }


def _payment_method(method):
    return {"payment_method_id": method["id"], "kind": method["source"], "label": _label(method)}


def _label(method):
    if method["source"] == "credit_card":
        return f"{method['brand']} card ending {method['last_four']}"
    if method["source"] == "gift_card":
        return f"gift card with a balance of ${method['balance']}"
    return "PayPal account"


def _order(order):
    paid = [one for one in order["payment_history"] if one["transaction_type"] == "payment"]
    return {
        "order_id": order["order_id"],
        "customer_id": order["user_id"],
        "status": order["status"],
        "paid_with": paid[0]["payment_method_id"],
        "items": [
            {key: item[key] for key in ("item_id", "product_id", "name", "price")}
            for item in order["items"]
        ],
    }


def _product(product):
    return {
        "product_id": product["product_id"],
        "name": product["name"],
        "variants": list(product["variants"].values()),
    }


def _path(account, *rest):
    """The back office's path of the account's session and ``rest``, each part quoted, so an
    order's '#' reaches it as part of the ID."""
    parts = (account["session_id"], *rest)
    return "/".join(["/sessions", *(urllib.parse.quote(part, safe="") for part in parts)])


def _back_office(method, path, body=None):
    sent = urllib.request.Request(
        f"{os.environ['RETAIL_ADMIN_URL']}{path}",
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {os.environ['RETAIL_ADMIN_TOKEN']}",
        },
    )
    with urllib.request.urlopen(sent, timeout=30) as answered:
        return json.load(answered)

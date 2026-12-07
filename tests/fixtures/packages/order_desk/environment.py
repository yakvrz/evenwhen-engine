"""The order desk's records, and its accounts, held in memory: each account
a customer and the orders placed for them."""
from datetime import datetime, timezone

RECORDS = {
    "type": "object",
    "properties": {
        "now": {"type": "string", "format": "date-time"},
        "customer": {"type": "object", "title": "profile", "properties": {
            "name": {"type": "string"},
            "email": {"type": "string"}}},
        "orders": {"type": "array", "key": "order_id", "items": {
            "type": "object", "title": "order", "properties": {
                "order_id": {"type": "string"},
                "status": {"type": "string", "enum": ["processing", "shipped", "cancelled"]},
                "total": {"type": "number"},
                "placed": {"type": "string", "format": "date-time"},
                "note": {"type": ["string", "null"]}}}},
    },
}

_ACCOUNTS: dict[str, dict] = {}


def create_account(session_id, seed):
    _ACCOUNTS[session_id] = {"customer": {"name": "Ann Lee", "email": "ann@example.com"},
                             "orders": []}
    return session_id


def place_order(account, status):
    orders = _ACCOUNTS[account]["orders"]
    order = {"order_id": f"W{4400 + len(orders)}", "status": status, "total": 42.0,
             "placed": datetime.now(timezone.utc).isoformat(), "note": None}
    orders.append(order)
    return order


def snapshot(account):
    return {"now": datetime.now(timezone.utc).isoformat(), **_ACCOUNTS[account]}

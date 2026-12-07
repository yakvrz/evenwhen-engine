"""The retail desk's agent: its tools, and the words the texts use for the
agent and the counterpart."""
from evenwhen.authoring import Reply
from environment import RECORDS

AGENT_NAME = "the agent"
SIMULATED_USER_NAME = "the customer"

_ORDER = RECORDS["properties"]["orders"]["items"]
_USER = RECORDS["properties"]["user"]


def _arguments(**properties):
    return {"type": "object", "properties": properties, "required": list(properties)}


def _string(description=""):
    return {"type": "string", "description": description}


def _strings(description=""):
    return {"type": "array", "items": {"type": "string"}, "description": description}


TOOLS = {
    "calculate": {
        "description": "Evaluates an arithmetic expression of numbers, +, -, *, /, parentheses "
                       "and spaces, rounded to 2 decimals.",
        "arguments": _arguments(expression=_string()),
        "result": _string("the value"),
        "read_only": True,
    },
    "cancel_pending_order": {
        "description": "Cancels an order whose status is 'pending' for reason 'no longer needed' "
                       "or 'ordered by mistake'; sets status 'cancelled' and cancel_reason, adds a "
                       "refund of each payment to its payment method, and credits gift cards at once.",
        "arguments": _arguments(order_id=_string(), reason=_string()),
        "result": _ORDER,
    },
    "exchange_delivered_order_items": {
        "description": "Requests an exchange of a delivered order's items, each for an available "
                       "item of the same product in the same position; a gift card must cover the "
                       "price difference; sets status 'exchange requested' and the exchange fields.",
        "arguments": _arguments(order_id=_string(), item_ids=_strings(), new_item_ids=_strings(),
                                payment_method_id=_string()),
        "result": _ORDER,
    },
    "find_user_id_by_email": {
        "description": "Finds the customer id whose email matches, ignoring case.",
        "arguments": _arguments(email=_string()),
        "result": _string("the customer id"),
        "read_only": True,
    },
    "find_user_id_by_name_zip": {
        "description": "Finds the customer id whose first name and last name match, ignoring case, "
                       "and whose address has this zip code.",
        "arguments": _arguments(first_name=_string(), last_name=_string(), zip=_string()),
        "result": _string("the customer id"),
        "read_only": True,
    },
    "get_order_details": {
        "description": "Reads one order.",
        "arguments": _arguments(order_id=_string()),
        "result": _ORDER,
        "read_only": True,
    },
    "get_product_details": {
        "description": "Reads one product with all its variant items.",
        "arguments": _arguments(product_id=_string()),
        "result": RECORDS["properties"]["products"]["items"],
        "read_only": True,
    },
    "get_item_details": {
        "description": "Reads one variant item.",
        "arguments": _arguments(item_id=_string()),
        "result": RECORDS["properties"]["products"]["items"]["properties"]["variants"]["items"],
        "read_only": True,
    },
    "get_user_details": {
        "description": "Reads one user's profile, payment methods and order ids.",
        "arguments": _arguments(user_id=_string()),
        "result": _USER,
        "read_only": True,
    },
    "list_all_product_types": {
        "description": "Lists the name and product id of all 50 product types.",
        "arguments": _arguments(),
        "result": _string("a JSON object mapping each product name to its product id, sorted by name"),
        "read_only": True,
    },
    "modify_pending_order_address": {
        "description": "Replaces the shipping address of an order whose status contains 'pending'.",
        "arguments": _arguments(order_id=_string(), address1=_string(), address2=_string(),
                                city=_string(), state=_string(), country=_string(), zip=_string()),
        "result": _ORDER,
    },
    "modify_pending_order_items": {
        "description": "Replaces a pending order's items, each with a different available item of "
                       "the same product in the same position; adds a payment or refund of the price "
                       "difference on the payment method (a gift card must cover it, and its balance "
                       "changes at once); sets status 'pending (item modified)'.",
        "arguments": _arguments(order_id=_string(), item_ids=_strings(), new_item_ids=_strings(),
                                payment_method_id=_string()),
        "result": _ORDER,
    },
    "modify_pending_order_payment": {
        "description": "Moves the single payment of an order whose status contains 'pending' to a "
                       "different payment method; adds a payment on the new method and a refund to "
                       "the original one (a gift card must cover the amount; gift card balances "
                       "change at once).",
        "arguments": _arguments(order_id=_string(), payment_method_id=_string()),
        "result": _ORDER,
    },
    "modify_user_address": {
        "description": "Replaces the customer's default address.",
        "arguments": _arguments(user_id=_string(), address1=_string(), address2=_string(),
                                city=_string(), state=_string(), country=_string(), zip=_string()),
        "result": _USER,
    },
    "return_delivered_order_items": {
        "description": "Requests a return of a delivered order's items, refunded to the original "
                       "payment method or a gift card; sets status 'return requested', return_items "
                       "and return_payment_method_id.",
        "arguments": _arguments(order_id=_string(), item_ids=_strings(),
                                payment_method_id=_string()),
        "result": _ORDER,
    },
    "transfer_to_human_agents": {
        "description": "Transfers the customer to a human agent with a summary of the customer's issue.",
        "arguments": _arguments(summary=_string()),
        "result": _string("'Transfer successful'"),
        "read_only": True,
    },
}


def reply(messages, session_id, account, traceparent):
    return Reply(text="Noted.")

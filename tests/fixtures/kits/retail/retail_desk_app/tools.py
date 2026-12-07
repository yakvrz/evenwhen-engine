"""The retail desk's tools, declared once.

Each tool is a name, a description, the JSON Schema of its parameters, and the
JSON Schema of what it answers. They are τ³-bench retail's tools: each
description and each parameter's description is the one τ³ hands its agent,
read from the tool's docstring, word for word and line for line. The desk's
model is handed the first three, `desk.py` binds each name to the tool of
`store.Database` that does the work, and the app's tests hold every answer to
`result`. An evaluation package can read this file too, so what a run reads
the desk's calls against is what the desk is given. It is data alone and
imports nothing, so anything can read it.

A tool answers what τ³'s answers: a record, as τ³'s data model dumps it, or a
text. The descriptions in a result's schema are the data model's own. A call
that fails is no result: the model reads ``Error: `` and why, as τ³'s agent
does.
"""

ORDER_STATUSES = ["processed", "pending", "pending (item modified)", "delivered", "cancelled",
                  "exchange requested", "return requested"]
CANCEL_REASONS = ["no longer needed", "ordered by mistake"]

ORDER_ID = ("The order id, such as '#W0000000'. Be careful there is a '#' symbol at the "
            "beginning of the order id.")
USER_ID = "The user id, such as 'sara_doe_496'."
PAYMENT_METHOD_ID = ("The payment method id to pay or receive refund for the item price "
                     "difference, such as 'gift_card_0000000' or 'credit_card_0000000'. These "
                     "can be looked up from the user or order details.")


def _text(description, **more):
    return {"type": "string", "description": description, **more}


def _texts(description):
    return {"type": "array", "description": description, "items": {"type": "string"}}


def _number(description):
    return {"type": "number", "description": description}


def _flag(description):
    return {"type": "boolean", "description": description}


def _maybe(schema):
    kind = schema["type"]
    return {**schema, "type": [kind, "null"]}


def _record(description, **properties):
    return {"type": "object", "description": description, "properties": properties,
            "required": list(properties)}


def _by_id(description, entry):
    return {"type": "object", "description": description, "additionalProperties": entry}


def _params(**properties):
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


def _address_params(**first):
    return _params(
        **first,
        address1=_text("The first line of the address, such as '123 Main St'."),
        address2=_text("The second line of the address, such as 'Apt 1' or ''."),
        city=_text("The city, such as 'San Francisco'."),
        state=_text("The state, such as 'CA'."),
        country=_text("The country, such as 'USA'."),
        zip=_text("The zip code, such as '12345'."))


OPTIONS = {"type": "object", "additionalProperties": {"type": "string"}}

ADDRESS = _record(
    "Represents a physical address",
    address1=_text("Primary address line"),
    address2=_text("Secondary address line"),
    city=_text("City name"),
    country=_text("Country name"),
    state=_text("State or province name"),
    zip=_text("Postal code"))

VARIANT = _record(
    "Represents a specific variant of a product with its options, availability and price",
    item_id=_text("Unique identifier for the variant"),
    options={**OPTIONS, "description": "Dictionary of option names to values (e.g. "
                                       "{'color': 'blue', 'size': 'large'})"},
    available=_flag("Whether this variant is currently in stock"),
    price=_number("Price of this variant"))

PRODUCT = _record(
    "Represents a product with its variants",
    name=_text("Name of the product"),
    product_id=_text("Unique identifier for the product"),
    variants=_by_id("Dictionary of variants indexed by variant ID", VARIANT))

PAYMENT_METHOD = {
    "type": "object",
    "description": "A payment method: a credit card, a gift card or a paypal account",
    "properties": {
        "source": _text("Type of payment method", enum=["credit_card", "gift_card", "paypal"]),
        "id": _text("Unique identifier for the payment method"),
        "brand": _text("Credit card brand (e.g., visa, mastercard)"),
        "last_four": _text("Last four digits of the credit card"),
        "balance": _number("Gift card value amount"),
    },
    "required": ["source", "id"],
}

USER = _record(
    "Represents a user with their personal information, payment methods and order history",
    user_id=_text("Unique identifier for the user"),
    name=_record("User's full name", first_name=_text("User's first name"),
                 last_name=_text("User's last name")),
    address={**ADDRESS, "description": "User's primary address"},
    email=_text("User's email address"),
    payment_methods=_by_id("Dictionary of payment methods indexed by payment method ID",
                           PAYMENT_METHOD),
    orders=_texts("List of order IDs associated with this user"))

ORDER = _record(
    "Represents an order with its items, status, fulfillment and payment details",
    order_id=_text("Unique identifier for the order"),
    user_id=_text("Unique identifier for the user"),
    address={**ADDRESS, "description": "Address of the user"},
    items={"type": "array", "description": "Items in the order", "items": _record(
        "Represents an item in an order",
        name=_text("Name of the product"),
        product_id=_text("ID of the product"),
        item_id=_text("ID of the specific variant"),
        price=_number("Price of the item at time of purchase"),
        options={**OPTIONS, "description": "Options selected for this item"})},
    status=_text("Status of the order", enum=ORDER_STATUSES),
    fulfillments={"type": "array", "description": "Fulfillments of the order",
                  "items": _record("Represents the fulfillment details for items in an order",
                                   tracking_id=_texts("List of tracking IDs for shipments"),
                                   item_ids=_texts("List of item IDs included in this "
                                                   "fulfillment"))},
    payment_history={"type": "array", "description": "Payments of the order",
                     "items": _record(
                         "Represents a payment or refund transaction for an order",
                         transaction_type=_text("Type of transaction (payment or refund)",
                                                enum=["payment", "refund"]),
                         amount=_number("Amount of the transaction"),
                         payment_method_id=_text("ID of the payment method used"))},
    cancel_reason={**_maybe(_text("Reason for cancelling the order. Should be 'no longer "
                                  "needed' or 'ordered by mistake'")),
                   "enum": [*CANCEL_REASONS, None]},
    exchange_items=_maybe(_texts("Items to be exchanged")),
    exchange_new_items=_maybe(_texts("Items exchanged for")),
    exchange_payment_method_id=_maybe(_text("Payment method ID for the exchange")),
    exchange_price_difference=_maybe(_number("Price difference for the exchange")),
    return_items=_maybe(_texts("Items to be returned")),
    return_payment_method_id=_maybe(_text("Payment method ID for the return")))


def _answer(description, schema):
    return {**schema, "description": description}


TOOLS = [
    {
        "name": "calculate",
        "description": "Calculate the result of a mathematical expression.",
        "parameters": _params(expression=_text(
            "The mathematical expression to calculate, such as '2 + 2'. The expression can "
            "contain numbers, operators (+, -, *, /), parentheses, and spaces.")),
        "result": _text("The result of the mathematical expression."),
    },
    {
        "name": "cancel_pending_order",
        "description": "Cancel a pending order. If the order is already processed or "
                       "delivered,\n\nit cannot be cancelled. The agent needs to explain the "
                       "cancellation detail\nand ask for explicit user confirmation (yes/no) to "
                       "proceed. If the user confirms,\nthe order status will be changed to "
                       "'cancelled' and the payment will be refunded.\nThe refund will be added "
                       "to the user's gift card balance immediately if the payment\nwas made "
                       "using a gift card, otherwise the refund would take 5-7 business days to "
                       "process.\nThe function returns the order details after the "
                       "cancellation.",
        "parameters": _params(
            order_id=_text(ORDER_ID),
            reason=_text("The reason for cancellation, which should be either 'no longer "
                         "needed' or 'ordered by mistake'.")),
        "result": _answer("The order details after the cancellation.", ORDER),
    },
    {
        "name": "exchange_delivered_order_items",
        "description": "Exchange items in a delivered order to new items of the same product "
                       "type.\n\nFor a delivered order, return or exchange can be only done once "
                       "by the agent.\nThe agent needs to explain the exchange detail and ask "
                       "for explicit user confirmation (yes/no) to proceed.",
        "parameters": _params(
            order_id=_text(ORDER_ID),
            item_ids=_texts("The item ids to be exchanged, each such as '1008292230'. There "
                            "could be duplicate items in the list."),
            new_item_ids=_texts("The item ids to be exchanged for, each such as "
                                "'1008292230'.\nThere could be duplicate items in the list. "
                                "Each new item id should match the item id\nin the same "
                                "position and be of the same product."),
            payment_method_id=_text("The payment method id to pay or receive refund for the "
                                    "item price difference,\nsuch as 'gift_card_0000000' or "
                                    "'credit_card_0000000'. These can be looked up\nfrom the "
                                    "user or order details.")),
        "result": _answer("The order details after the exchange.", ORDER),
    },
    {
        "name": "find_user_id_by_name_zip",
        "description": "Find user id by first name, last name, and zip code. If the user is not "
                       "found, the function\n\nwill return an error message. By default, find "
                       "user id by email, and only call this function\nif the user is not found "
                       "by email or cannot remember email.",
        "parameters": _params(
            first_name=_text("The first name of the customer, such as 'John'."),
            last_name=_text("The last name of the customer, such as 'Doe'."),
            zip=_text("The zip code of the customer, such as '12345'.")),
        "result": _text("The user id if found, otherwise an error message."),
    },
    {
        "name": "find_user_id_by_email",
        "description": "Find user id by email. If the user is not found, the function will "
                       "return an error message.",
        "parameters": _params(email=_text(
            "The email of the user, such as 'something@example.com'.")),
        "result": _text("The user id if found, otherwise an error message."),
    },
    {
        "name": "get_order_details",
        "description": "Get the status and details of an order.",
        "parameters": _params(order_id=_text(ORDER_ID)),
        "result": _answer("The order details.", ORDER),
    },
    {
        "name": "get_product_details",
        "description": "Get the inventory details of a product.",
        "parameters": _params(product_id=_text(
            "The product id, such as '6086499569'. Be careful the product id is different "
            "from the item id.")),
        "result": _answer("The product details.", PRODUCT),
    },
    {
        "name": "get_item_details",
        "description": "Get the inventory details of an item.",
        "parameters": _params(item_id=_text(
            "The item id, such as '6086499569'. Be careful the item id is different from the "
            "product id.")),
        "result": _answer("The item details.", VARIANT),
    },
    {
        "name": "get_user_details",
        "description": "Get the details of a user, including their orders.",
        "parameters": _params(user_id=_text(USER_ID)),
        "result": _answer("The user details.", USER),
    },
    {
        "name": "list_all_product_types",
        "description": "List the name and product id of all product types.\n\nEach product "
                       "type has a variety of different items with unique item ids and "
                       "options.\nThere are only 50 product types in the store.",
        "parameters": _params(),
        "result": _text("A JSON string mapping product names to their product IDs, sorted "
                        "alphabetically by name."),
    },
    {
        "name": "modify_pending_order_address",
        "description": "Modify the shipping address of a pending order. The agent needs to "
                       "explain the modification detail and ask for explicit user confirmation "
                       "(yes/no) to proceed.",
        "parameters": _address_params(order_id=_text(ORDER_ID)),
        "result": _answer("The order details after the modification.", ORDER),
    },
    {
        "name": "modify_pending_order_items",
        "description": "Modify items in a pending order to new items of the same product type. "
                       "For a pending order, this function can only be called once. The agent "
                       "needs to explain the exchange detail and ask for explicit user "
                       "confirmation (yes/no) to proceed.",
        "parameters": _params(
            order_id=_text(ORDER_ID),
            item_ids=_texts("The item ids to be modified, each such as '1008292230'. There "
                            "could be duplicate items in the list."),
            new_item_ids=_texts("The item ids to be modified for, each such as '1008292230'. "
                                "There could be duplicate items in the list. Each new item id "
                                "should match the item id in the same position and be of the "
                                "same product."),
            payment_method_id=_text(PAYMENT_METHOD_ID)),
        "result": _answer("The order details after the modification.", ORDER),
    },
    {
        "name": "modify_pending_order_payment",
        "description": "Modify the payment method of a pending order. The agent needs to "
                       "explain the modification detail and ask for explicit user confirmation "
                       "(yes/no) to proceed.",
        "parameters": _params(order_id=_text(ORDER_ID),
                              payment_method_id=_text(PAYMENT_METHOD_ID)),
        "result": _answer("The order details after the modification.", ORDER),
    },
    {
        "name": "modify_user_address",
        "description": "Modify the default address of a user. The agent needs to explain the "
                       "modification detail and ask for explicit user confirmation (yes/no) to "
                       "proceed.",
        "parameters": _address_params(user_id=_text(USER_ID)),
        "result": _answer("The user details after the modification.", USER),
    },
    {
        "name": "return_delivered_order_items",
        "description": "Return some items of a delivered order.\n\nThe order status will be "
                       "changed to 'return requested'.\nThe agent needs to explain the return "
                       "detail and ask for explicit user confirmation (yes/no) to proceed.\nThe "
                       "user will receive follow-up email for how and where to return the item.",
        "parameters": _params(
            order_id=_text(ORDER_ID),
            item_ids=_texts("The item ids to be returned, each such as '1008292230'. There "
                            "could be duplicate items in the list."),
            payment_method_id=_text("The payment method id to pay or receive refund for the "
                                    "item price difference, such as 'gift_card_0000000' or "
                                    "'credit_card_0000000'.\nThese can be looked up from the "
                                    "user or order details.")),
        "result": _answer("The order details after requesting the return.", ORDER),
    },
    {
        "name": "transfer_to_human_agents",
        "description": "Transfer the user to a human agent, with a summary of the user's "
                       "issue.\n\nOnly transfer if\n -  the user explicitly asks for a human "
                       "agent\n -  given the policy and the available tools, you cannot solve "
                       "the user's issue.",
        "parameters": _params(summary=_text("A summary of the user's issue.")),
        "result": _text("A message indicating the user has been transferred to a human agent.",
                        enum=["Transfer successful"]),
    },
]

#: The tool that hands the conversation to a person, and ends it.
TRANSFER = "transfer_to_human_agents"

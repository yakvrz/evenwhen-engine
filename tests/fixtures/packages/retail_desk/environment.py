"""The retail desk's records, and its accounts, whose bodies reach no
backend here."""


def _string(description):
    return {"type": "string", "description": description}


def _address(description):
    return {"type": "object", "description": description, "properties": {
        "address1": _string("primary address line"),
        "address2": _string("secondary address line (may be empty)"),
        "city": _string("city"),
        "state": _string("state or province"),
        "country": _string("country"),
        "zip": _string("zip code")}}


_STATUSES = ["pending", "processed", "delivered", "cancelled", "pending (item modified)",
             "exchange requested", "return requested"]

RECORDS = {
    "type": "object",
    "properties": {
        "user": {"type": "object", "title": "profile", "description": "the signed-in user's profile",
                 "properties": {
            "user_id": _string("the customer's unique id, such as 'sara_doe_496'"),
            "name": {"type": "object", "description": "the customer's full name", "properties": {
                "first_name": _string("first name"),
                "last_name": _string("last name")}},
            "address": _address("the customer's default address"),
            "email": _string("email address"),
            "orders": {"type": "array", "items": {"type": "string"},
                       "description": "the order ids of the customer's orders"},
            "payment_methods": {
                "type": "array", "key": "id", "description": "every payment method of the customer's",
                "items": {"type": "object", "title": "payment method", "properties": {
                    "id": _string("the payment method's unique id, such as 'credit_card_0000000' "
                                  "or 'gift_card_0000000'"),
                    "source": {"type": "string", "enum": ["credit_card", "paypal", "gift_card"]},
                    "brand": {"type": ["string", "null"],
                              "description": "card brand, such as visa (credit cards only)"},
                    "last_four": {"type": ["string", "null"],
                                  "description": "last four digits of the card (credit cards only)"},
                    "balance": {"type": ["number", "null"],
                                "description": "remaining balance (gift cards only)"}}}}}},
        "orders": {
            "type": "array", "key": "order_id",
            "description": "every order of the customer's, with its items, status, fulfillments and payments",
            "items": {"type": "object", "title": "order", "properties": {
                "order_id": _string("the order's unique id, such as '#W0000000'"),
                "user_id": _string("the id of the customer who placed the order"),
                "address": _address("the order's shipping address"),
                "items": {"type": "array",
                          "description": "the items ordered; the same item_id may appear more than once",
                          "items": {"type": "object", "title": "ordered item", "properties": {
                              "name": _string("the product's name"),
                              "product_id": _string("the id of the item's product"),
                              "item_id": _string("the id of the variant item ordered"),
                              "price": {"type": "number",
                                        "description": "the item's price at the time of purchase"},
                              "options": {"type": "object",
                                          "description": "the item's option names mapped to their values"}}}},
                "status": {"type": "string", "enum": _STATUSES},
                "fulfillments": {"type": "array", "description": "the order's shipments",
                                 "items": {"type": "object", "properties": {
                                     "tracking_id": {"type": "array", "items": {"type": "string"}},
                                     "item_ids": {"type": "array", "items": {"type": "string"}}}}},
                "payment_history": {
                    "type": "array", "description": "the order's payments and refunds, oldest first",
                    "items": {"type": "object", "title": "transaction", "properties": {
                        "transaction_type": {"type": "string", "enum": ["payment", "refund"]},
                        "amount": {"type": "number"},
                        "payment_method_id": _string("the id of the payment method paid from or "
                                                     "refunded to")}}},
                "cancel_reason": {"type": ["string", "null"],
                                  "enum": ["no longer needed", "ordered by mistake", None],
                                  "description": "set when the order is cancelled"},
                "exchange_items": {"type": ["array", "null"], "items": {"type": "string"},
                                   "description": "the item ids to be exchanged, sorted; set when an "
                                                  "exchange is requested"},
                "exchange_new_items": {"type": ["array", "null"], "items": {"type": "string"},
                                       "description": "the item ids they are exchanged for, sorted"},
                "exchange_payment_method_id": {"type": ["string", "null"],
                                               "description": "the payment method that pays or "
                                                              "receives the exchange's price difference"},
                "exchange_price_difference": {"type": ["number", "null"],
                                              "description": "new prices minus old prices"},
                "return_items": {"type": ["array", "null"], "items": {"type": "string"},
                                 "description": "the item ids to be returned, sorted; set when a "
                                                "return is requested"},
                "return_payment_method_id": {"type": ["string", "null"],
                                             "description": "the payment method that receives the "
                                                            "return's refund"}}}},
        "products": {
            "type": "array", "key": "product_id",
            "description": "every product the customer's orders reference, with all its variants",
            "items": {"type": "object", "title": "product", "properties": {
                "product_id": _string("the product's unique id, unrelated to item ids"),
                "name": _string("the product's name"),
                "variants": {"type": "array", "key": "item_id",
                             "items": {"type": "object", "title": "variant", "properties": {
                                 "item_id": _string("the variant item's unique id"),
                                 "options": {"type": "object",
                                             "description": "the item's option names mapped to "
                                                            "their values"},
                                 "available": {"type": "boolean",
                                               "description": "whether the item is in stock"},
                                 "price": {"type": "number"}}}}}}},
    },
}


def create_account(session_id, seed):
    return {"session_id": session_id}


def snapshot(account):
    return {}

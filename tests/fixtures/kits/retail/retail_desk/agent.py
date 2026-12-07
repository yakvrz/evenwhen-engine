"""The store's retail desk: how one turn reaches it, the tools its calls are read against, and
the words the texts use for the agent and the customer.

The customer isn't signed in: the desk finds who they are with its own tools, so a turn carries
the session ID and the customer's newest message. The desk keeps the conversation under the
session ID, which `create_account` started in the back office."""

import json
import os
import urllib.request

from evenwhen.authoring import Reply

AGENT_NAME = "the agent"
SIMULATED_USER_NAME = "the customer"

TOOLS = {
    "calculate": {
        "description": "Calculate the result of a mathematical expression.",
        "arguments": {
            "type": "object",
            "properties": {
                "expression": {
                    "type": "string",
                    "description": "The mathematical expression to calculate, such as '2 + 2'. The expression can contain numbers, operators (+, -, *, /), parentheses, and spaces.",
                },
            },
            "required": ["expression"],
            "additionalProperties": False,
        },
        "result": {
            "type": "string",
            "description": "The result of the mathematical expression.",
        },
        "read_only": True,
    },
    "cancel_pending_order": {
        "description": "Cancel a pending order. If the order is already processed or delivered,\n\nit cannot be cancelled. The agent needs to explain the cancellation detail\nand ask for explicit user confirmation (yes/no) to proceed. If the user confirms,\nthe order status will be changed to 'cancelled' and the payment will be refunded.\nThe refund will be added to the user's gift card balance immediately if the payment\nwas made using a gift card, otherwise the refund would take 5-7 business days to process.\nThe function returns the order details after the cancellation.",
        "arguments": {
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "The order id, such as '#W0000000'. Be careful there is a '#' symbol at the beginning of the order id.",
                },
                "reason": {
                    "type": "string",
                    "description": "The reason for cancellation, which should be either 'no longer needed' or 'ordered by mistake'.",
                },
            },
            "required": ["order_id", "reason"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The order details after the cancellation.",
            "properties": {
                "order_id": {"type": "string", "description": "Unique identifier for the order"},
                "user_id": {"type": "string", "description": "Unique identifier for the user"},
                "address": {
                    "type": "object",
                    "description": "Address of the user",
                    "properties": {
                        "address1": {"type": "string", "description": "Primary address line"},
                        "address2": {"type": "string", "description": "Secondary address line"},
                        "city": {"type": "string", "description": "City name"},
                        "country": {"type": "string", "description": "Country name"},
                        "state": {"type": "string", "description": "State or province name"},
                        "zip": {"type": "string", "description": "Postal code"},
                    },
                    "required": ["address1", "address2", "city", "country", "state", "zip"],
                },
                "items": {
                    "type": "array",
                    "description": "Items in the order",
                    "items": {
                        "type": "object",
                        "description": "Represents an item in an order",
                        "properties": {
                            "name": {"type": "string", "description": "Name of the product"},
                            "product_id": {"type": "string", "description": "ID of the product"},
                            "item_id": {
                                "type": "string",
                                "description": "ID of the specific variant",
                            },
                            "price": {
                                "type": "number",
                                "description": "Price of the item at time of purchase",
                            },
                            "options": {
                                "type": "object",
                                "additionalProperties": {"type": "string"},
                                "description": "Options selected for this item",
                            },
                        },
                        "required": ["name", "product_id", "item_id", "price", "options"],
                    },
                },
                "status": {
                    "type": "string",
                    "description": "Status of the order",
                    "enum": [
                        "processed",
                        "pending",
                        "pending (item modified)",
                        "delivered",
                        "cancelled",
                        "exchange requested",
                        "return requested",
                    ],
                },
                "fulfillments": {
                    "type": "array",
                    "description": "Fulfillments of the order",
                    "items": {
                        "type": "object",
                        "description": "Represents the fulfillment details for items in an order",
                        "properties": {
                            "tracking_id": {
                                "type": "array",
                                "description": "List of tracking IDs for shipments",
                                "items": {"type": "string"},
                            },
                            "item_ids": {
                                "type": "array",
                                "description": "List of item IDs included in this fulfillment",
                                "items": {"type": "string"},
                            },
                        },
                        "required": ["tracking_id", "item_ids"],
                    },
                },
                "payment_history": {
                    "type": "array",
                    "description": "Payments of the order",
                    "items": {
                        "type": "object",
                        "description": "Represents a payment or refund transaction for an order",
                        "properties": {
                            "transaction_type": {
                                "type": "string",
                                "description": "Type of transaction (payment or refund)",
                                "enum": ["payment", "refund"],
                            },
                            "amount": {
                                "type": "number",
                                "description": "Amount of the transaction",
                            },
                            "payment_method_id": {
                                "type": "string",
                                "description": "ID of the payment method used",
                            },
                        },
                        "required": ["transaction_type", "amount", "payment_method_id"],
                    },
                },
                "cancel_reason": {
                    "type": ["string", "null"],
                    "description": "Reason for cancelling the order. Should be 'no longer needed' or 'ordered by mistake'",
                    "enum": ["no longer needed", "ordered by mistake", None],
                },
                "exchange_items": {
                    "type": ["array", "null"],
                    "description": "Items to be exchanged",
                    "items": {"type": "string"},
                },
                "exchange_new_items": {
                    "type": ["array", "null"],
                    "description": "Items exchanged for",
                    "items": {"type": "string"},
                },
                "exchange_payment_method_id": {
                    "type": ["string", "null"],
                    "description": "Payment method ID for the exchange",
                },
                "exchange_price_difference": {
                    "type": ["number", "null"],
                    "description": "Price difference for the exchange",
                },
                "return_items": {
                    "type": ["array", "null"],
                    "description": "Items to be returned",
                    "items": {"type": "string"},
                },
                "return_payment_method_id": {
                    "type": ["string", "null"],
                    "description": "Payment method ID for the return",
                },
            },
            "required": [
                "order_id",
                "user_id",
                "address",
                "items",
                "status",
                "fulfillments",
                "payment_history",
                "cancel_reason",
                "exchange_items",
                "exchange_new_items",
                "exchange_payment_method_id",
                "exchange_price_difference",
                "return_items",
                "return_payment_method_id",
            ],
        },
    },
    "exchange_delivered_order_items": {
        "description": "Exchange items in a delivered order to new items of the same product type.\n\nFor a delivered order, return or exchange can be only done once by the agent.\nThe agent needs to explain the exchange detail and ask for explicit user confirmation (yes/no) to proceed.",
        "arguments": {
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "The order id, such as '#W0000000'. Be careful there is a '#' symbol at the beginning of the order id.",
                },
                "item_ids": {
                    "type": "array",
                    "description": "The item ids to be exchanged, each such as '1008292230'. There could be duplicate items in the list.",
                    "items": {"type": "string"},
                },
                "new_item_ids": {
                    "type": "array",
                    "description": "The item ids to be exchanged for, each such as '1008292230'.\nThere could be duplicate items in the list. Each new item id should match the item id\nin the same position and be of the same product.",
                    "items": {"type": "string"},
                },
                "payment_method_id": {
                    "type": "string",
                    "description": "The payment method id to pay or receive refund for the item price difference,\nsuch as 'gift_card_0000000' or 'credit_card_0000000'. These can be looked up\nfrom the user or order details.",
                },
            },
            "required": ["order_id", "item_ids", "new_item_ids", "payment_method_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The order details after the exchange.",
            "properties": {
                "order_id": {"type": "string", "description": "Unique identifier for the order"},
                "user_id": {"type": "string", "description": "Unique identifier for the user"},
                "address": {
                    "type": "object",
                    "description": "Address of the user",
                    "properties": {
                        "address1": {"type": "string", "description": "Primary address line"},
                        "address2": {"type": "string", "description": "Secondary address line"},
                        "city": {"type": "string", "description": "City name"},
                        "country": {"type": "string", "description": "Country name"},
                        "state": {"type": "string", "description": "State or province name"},
                        "zip": {"type": "string", "description": "Postal code"},
                    },
                    "required": ["address1", "address2", "city", "country", "state", "zip"],
                },
                "items": {
                    "type": "array",
                    "description": "Items in the order",
                    "items": {
                        "type": "object",
                        "description": "Represents an item in an order",
                        "properties": {
                            "name": {"type": "string", "description": "Name of the product"},
                            "product_id": {"type": "string", "description": "ID of the product"},
                            "item_id": {
                                "type": "string",
                                "description": "ID of the specific variant",
                            },
                            "price": {
                                "type": "number",
                                "description": "Price of the item at time of purchase",
                            },
                            "options": {
                                "type": "object",
                                "additionalProperties": {"type": "string"},
                                "description": "Options selected for this item",
                            },
                        },
                        "required": ["name", "product_id", "item_id", "price", "options"],
                    },
                },
                "status": {
                    "type": "string",
                    "description": "Status of the order",
                    "enum": [
                        "processed",
                        "pending",
                        "pending (item modified)",
                        "delivered",
                        "cancelled",
                        "exchange requested",
                        "return requested",
                    ],
                },
                "fulfillments": {
                    "type": "array",
                    "description": "Fulfillments of the order",
                    "items": {
                        "type": "object",
                        "description": "Represents the fulfillment details for items in an order",
                        "properties": {
                            "tracking_id": {
                                "type": "array",
                                "description": "List of tracking IDs for shipments",
                                "items": {"type": "string"},
                            },
                            "item_ids": {
                                "type": "array",
                                "description": "List of item IDs included in this fulfillment",
                                "items": {"type": "string"},
                            },
                        },
                        "required": ["tracking_id", "item_ids"],
                    },
                },
                "payment_history": {
                    "type": "array",
                    "description": "Payments of the order",
                    "items": {
                        "type": "object",
                        "description": "Represents a payment or refund transaction for an order",
                        "properties": {
                            "transaction_type": {
                                "type": "string",
                                "description": "Type of transaction (payment or refund)",
                                "enum": ["payment", "refund"],
                            },
                            "amount": {
                                "type": "number",
                                "description": "Amount of the transaction",
                            },
                            "payment_method_id": {
                                "type": "string",
                                "description": "ID of the payment method used",
                            },
                        },
                        "required": ["transaction_type", "amount", "payment_method_id"],
                    },
                },
                "cancel_reason": {
                    "type": ["string", "null"],
                    "description": "Reason for cancelling the order. Should be 'no longer needed' or 'ordered by mistake'",
                    "enum": ["no longer needed", "ordered by mistake", None],
                },
                "exchange_items": {
                    "type": ["array", "null"],
                    "description": "Items to be exchanged",
                    "items": {"type": "string"},
                },
                "exchange_new_items": {
                    "type": ["array", "null"],
                    "description": "Items exchanged for",
                    "items": {"type": "string"},
                },
                "exchange_payment_method_id": {
                    "type": ["string", "null"],
                    "description": "Payment method ID for the exchange",
                },
                "exchange_price_difference": {
                    "type": ["number", "null"],
                    "description": "Price difference for the exchange",
                },
                "return_items": {
                    "type": ["array", "null"],
                    "description": "Items to be returned",
                    "items": {"type": "string"},
                },
                "return_payment_method_id": {
                    "type": ["string", "null"],
                    "description": "Payment method ID for the return",
                },
            },
            "required": [
                "order_id",
                "user_id",
                "address",
                "items",
                "status",
                "fulfillments",
                "payment_history",
                "cancel_reason",
                "exchange_items",
                "exchange_new_items",
                "exchange_payment_method_id",
                "exchange_price_difference",
                "return_items",
                "return_payment_method_id",
            ],
        },
    },
    "find_user_id_by_name_zip": {
        "description": "Find user id by first name, last name, and zip code. If the user is not found, the function\n\nwill return an error message. By default, find user id by email, and only call this function\nif the user is not found by email or cannot remember email.",
        "arguments": {
            "type": "object",
            "properties": {
                "first_name": {
                    "type": "string",
                    "description": "The first name of the customer, such as 'John'.",
                },
                "last_name": {
                    "type": "string",
                    "description": "The last name of the customer, such as 'Doe'.",
                },
                "zip": {
                    "type": "string",
                    "description": "The zip code of the customer, such as '12345'.",
                },
            },
            "required": ["first_name", "last_name", "zip"],
            "additionalProperties": False,
        },
        "result": {
            "type": "string",
            "description": "The user id if found, otherwise an error message.",
        },
        "read_only": True,
    },
    "find_user_id_by_email": {
        "description": "Find user id by email. If the user is not found, the function will return an error message.",
        "arguments": {
            "type": "object",
            "properties": {
                "email": {
                    "type": "string",
                    "description": "The email of the user, such as 'something@example.com'.",
                },
            },
            "required": ["email"],
            "additionalProperties": False,
        },
        "result": {
            "type": "string",
            "description": "The user id if found, otherwise an error message.",
        },
        "read_only": True,
    },
    "get_order_details": {
        "description": "Get the status and details of an order.",
        "arguments": {
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "The order id, such as '#W0000000'. Be careful there is a '#' symbol at the beginning of the order id.",
                },
            },
            "required": ["order_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The order details.",
            "properties": {
                "order_id": {"type": "string", "description": "Unique identifier for the order"},
                "user_id": {"type": "string", "description": "Unique identifier for the user"},
                "address": {
                    "type": "object",
                    "description": "Address of the user",
                    "properties": {
                        "address1": {"type": "string", "description": "Primary address line"},
                        "address2": {"type": "string", "description": "Secondary address line"},
                        "city": {"type": "string", "description": "City name"},
                        "country": {"type": "string", "description": "Country name"},
                        "state": {"type": "string", "description": "State or province name"},
                        "zip": {"type": "string", "description": "Postal code"},
                    },
                    "required": ["address1", "address2", "city", "country", "state", "zip"],
                },
                "items": {
                    "type": "array",
                    "description": "Items in the order",
                    "items": {
                        "type": "object",
                        "description": "Represents an item in an order",
                        "properties": {
                            "name": {"type": "string", "description": "Name of the product"},
                            "product_id": {"type": "string", "description": "ID of the product"},
                            "item_id": {
                                "type": "string",
                                "description": "ID of the specific variant",
                            },
                            "price": {
                                "type": "number",
                                "description": "Price of the item at time of purchase",
                            },
                            "options": {
                                "type": "object",
                                "additionalProperties": {"type": "string"},
                                "description": "Options selected for this item",
                            },
                        },
                        "required": ["name", "product_id", "item_id", "price", "options"],
                    },
                },
                "status": {
                    "type": "string",
                    "description": "Status of the order",
                    "enum": [
                        "processed",
                        "pending",
                        "pending (item modified)",
                        "delivered",
                        "cancelled",
                        "exchange requested",
                        "return requested",
                    ],
                },
                "fulfillments": {
                    "type": "array",
                    "description": "Fulfillments of the order",
                    "items": {
                        "type": "object",
                        "description": "Represents the fulfillment details for items in an order",
                        "properties": {
                            "tracking_id": {
                                "type": "array",
                                "description": "List of tracking IDs for shipments",
                                "items": {"type": "string"},
                            },
                            "item_ids": {
                                "type": "array",
                                "description": "List of item IDs included in this fulfillment",
                                "items": {"type": "string"},
                            },
                        },
                        "required": ["tracking_id", "item_ids"],
                    },
                },
                "payment_history": {
                    "type": "array",
                    "description": "Payments of the order",
                    "items": {
                        "type": "object",
                        "description": "Represents a payment or refund transaction for an order",
                        "properties": {
                            "transaction_type": {
                                "type": "string",
                                "description": "Type of transaction (payment or refund)",
                                "enum": ["payment", "refund"],
                            },
                            "amount": {
                                "type": "number",
                                "description": "Amount of the transaction",
                            },
                            "payment_method_id": {
                                "type": "string",
                                "description": "ID of the payment method used",
                            },
                        },
                        "required": ["transaction_type", "amount", "payment_method_id"],
                    },
                },
                "cancel_reason": {
                    "type": ["string", "null"],
                    "description": "Reason for cancelling the order. Should be 'no longer needed' or 'ordered by mistake'",
                    "enum": ["no longer needed", "ordered by mistake", None],
                },
                "exchange_items": {
                    "type": ["array", "null"],
                    "description": "Items to be exchanged",
                    "items": {"type": "string"},
                },
                "exchange_new_items": {
                    "type": ["array", "null"],
                    "description": "Items exchanged for",
                    "items": {"type": "string"},
                },
                "exchange_payment_method_id": {
                    "type": ["string", "null"],
                    "description": "Payment method ID for the exchange",
                },
                "exchange_price_difference": {
                    "type": ["number", "null"],
                    "description": "Price difference for the exchange",
                },
                "return_items": {
                    "type": ["array", "null"],
                    "description": "Items to be returned",
                    "items": {"type": "string"},
                },
                "return_payment_method_id": {
                    "type": ["string", "null"],
                    "description": "Payment method ID for the return",
                },
            },
            "required": [
                "order_id",
                "user_id",
                "address",
                "items",
                "status",
                "fulfillments",
                "payment_history",
                "cancel_reason",
                "exchange_items",
                "exchange_new_items",
                "exchange_payment_method_id",
                "exchange_price_difference",
                "return_items",
                "return_payment_method_id",
            ],
        },
        "read_only": True,
    },
    "get_product_details": {
        "description": "Get the inventory details of a product.",
        "arguments": {
            "type": "object",
            "properties": {
                "product_id": {
                    "type": "string",
                    "description": "The product id, such as '6086499569'. Be careful the product id is different from the item id.",
                },
            },
            "required": ["product_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The product details.",
            "properties": {
                "name": {"type": "string", "description": "Name of the product"},
                "product_id": {
                    "type": "string",
                    "description": "Unique identifier for the product",
                },
                "variants": {
                    "type": "object",
                    "description": "Dictionary of variants indexed by variant ID",
                    "additionalProperties": {
                        "type": "object",
                        "description": "Represents a specific variant of a product with its options, availability and price",
                        "properties": {
                            "item_id": {
                                "type": "string",
                                "description": "Unique identifier for the variant",
                            },
                            "options": {
                                "type": "object",
                                "additionalProperties": {"type": "string"},
                                "description": "Dictionary of option names to values (e.g. {'color': 'blue', 'size': 'large'})",
                            },
                            "available": {
                                "type": "boolean",
                                "description": "Whether this variant is currently in stock",
                            },
                            "price": {"type": "number", "description": "Price of this variant"},
                        },
                        "required": ["item_id", "options", "available", "price"],
                    },
                },
            },
            "required": ["name", "product_id", "variants"],
        },
        "read_only": True,
    },
    "get_item_details": {
        "description": "Get the inventory details of an item.",
        "arguments": {
            "type": "object",
            "properties": {
                "item_id": {
                    "type": "string",
                    "description": "The item id, such as '6086499569'. Be careful the item id is different from the product id.",
                },
            },
            "required": ["item_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The item details.",
            "properties": {
                "item_id": {
                    "type": "string",
                    "description": "Unique identifier for the variant",
                },
                "options": {
                    "type": "object",
                    "additionalProperties": {"type": "string"},
                    "description": "Dictionary of option names to values (e.g. {'color': 'blue', 'size': 'large'})",
                },
                "available": {
                    "type": "boolean",
                    "description": "Whether this variant is currently in stock",
                },
                "price": {"type": "number", "description": "Price of this variant"},
            },
            "required": ["item_id", "options", "available", "price"],
        },
        "read_only": True,
    },
    "get_user_details": {
        "description": "Get the details of a user, including their orders.",
        "arguments": {
            "type": "object",
            "properties": {
                "user_id": {
                    "type": "string",
                    "description": "The user id, such as 'sara_doe_496'.",
                },
            },
            "required": ["user_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The user details.",
            "properties": {
                "user_id": {"type": "string", "description": "Unique identifier for the user"},
                "name": {
                    "type": "object",
                    "description": "User's full name",
                    "properties": {
                        "first_name": {"type": "string", "description": "User's first name"},
                        "last_name": {"type": "string", "description": "User's last name"},
                    },
                    "required": ["first_name", "last_name"],
                },
                "address": {
                    "type": "object",
                    "description": "User's primary address",
                    "properties": {
                        "address1": {"type": "string", "description": "Primary address line"},
                        "address2": {"type": "string", "description": "Secondary address line"},
                        "city": {"type": "string", "description": "City name"},
                        "country": {"type": "string", "description": "Country name"},
                        "state": {"type": "string", "description": "State or province name"},
                        "zip": {"type": "string", "description": "Postal code"},
                    },
                    "required": ["address1", "address2", "city", "country", "state", "zip"],
                },
                "email": {"type": "string", "description": "User's email address"},
                "payment_methods": {
                    "type": "object",
                    "description": "Dictionary of payment methods indexed by payment method ID",
                    "additionalProperties": {
                        "type": "object",
                        "description": "A payment method: a credit card, a gift card or a paypal account",
                        "properties": {
                            "source": {
                                "type": "string",
                                "description": "Type of payment method",
                                "enum": ["credit_card", "gift_card", "paypal"],
                            },
                            "id": {
                                "type": "string",
                                "description": "Unique identifier for the payment method",
                            },
                            "brand": {
                                "type": "string",
                                "description": "Credit card brand (e.g., visa, mastercard)",
                            },
                            "last_four": {
                                "type": "string",
                                "description": "Last four digits of the credit card",
                            },
                            "balance": {
                                "type": "number",
                                "description": "Gift card value amount",
                            },
                        },
                        "required": ["source", "id"],
                    },
                },
                "orders": {
                    "type": "array",
                    "description": "List of order IDs associated with this user",
                    "items": {"type": "string"},
                },
            },
            "required": ["user_id", "name", "address", "email", "payment_methods", "orders"],
        },
        "read_only": True,
    },
    "list_all_product_types": {
        "description": "List the name and product id of all product types.\n\nEach product type has a variety of different items with unique item ids and options.\nThere are only 50 product types in the store.",
        "arguments": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
        "result": {
            "type": "string",
            "description": "A JSON string mapping product names to their product IDs, sorted alphabetically by name.",
        },
        "read_only": True,
    },
    "modify_pending_order_address": {
        "description": "Modify the shipping address of a pending order. The agent needs to explain the modification detail and ask for explicit user confirmation (yes/no) to proceed.",
        "arguments": {
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "The order id, such as '#W0000000'. Be careful there is a '#' symbol at the beginning of the order id.",
                },
                "address1": {
                    "type": "string",
                    "description": "The first line of the address, such as '123 Main St'.",
                },
                "address2": {
                    "type": "string",
                    "description": "The second line of the address, such as 'Apt 1' or ''.",
                },
                "city": {"type": "string", "description": "The city, such as 'San Francisco'."},
                "state": {"type": "string", "description": "The state, such as 'CA'."},
                "country": {"type": "string", "description": "The country, such as 'USA'."},
                "zip": {"type": "string", "description": "The zip code, such as '12345'."},
            },
            "required": ["order_id", "address1", "address2", "city", "state", "country", "zip"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The order details after the modification.",
            "properties": {
                "order_id": {"type": "string", "description": "Unique identifier for the order"},
                "user_id": {"type": "string", "description": "Unique identifier for the user"},
                "address": {
                    "type": "object",
                    "description": "Address of the user",
                    "properties": {
                        "address1": {"type": "string", "description": "Primary address line"},
                        "address2": {"type": "string", "description": "Secondary address line"},
                        "city": {"type": "string", "description": "City name"},
                        "country": {"type": "string", "description": "Country name"},
                        "state": {"type": "string", "description": "State or province name"},
                        "zip": {"type": "string", "description": "Postal code"},
                    },
                    "required": ["address1", "address2", "city", "country", "state", "zip"],
                },
                "items": {
                    "type": "array",
                    "description": "Items in the order",
                    "items": {
                        "type": "object",
                        "description": "Represents an item in an order",
                        "properties": {
                            "name": {"type": "string", "description": "Name of the product"},
                            "product_id": {"type": "string", "description": "ID of the product"},
                            "item_id": {
                                "type": "string",
                                "description": "ID of the specific variant",
                            },
                            "price": {
                                "type": "number",
                                "description": "Price of the item at time of purchase",
                            },
                            "options": {
                                "type": "object",
                                "additionalProperties": {"type": "string"},
                                "description": "Options selected for this item",
                            },
                        },
                        "required": ["name", "product_id", "item_id", "price", "options"],
                    },
                },
                "status": {
                    "type": "string",
                    "description": "Status of the order",
                    "enum": [
                        "processed",
                        "pending",
                        "pending (item modified)",
                        "delivered",
                        "cancelled",
                        "exchange requested",
                        "return requested",
                    ],
                },
                "fulfillments": {
                    "type": "array",
                    "description": "Fulfillments of the order",
                    "items": {
                        "type": "object",
                        "description": "Represents the fulfillment details for items in an order",
                        "properties": {
                            "tracking_id": {
                                "type": "array",
                                "description": "List of tracking IDs for shipments",
                                "items": {"type": "string"},
                            },
                            "item_ids": {
                                "type": "array",
                                "description": "List of item IDs included in this fulfillment",
                                "items": {"type": "string"},
                            },
                        },
                        "required": ["tracking_id", "item_ids"],
                    },
                },
                "payment_history": {
                    "type": "array",
                    "description": "Payments of the order",
                    "items": {
                        "type": "object",
                        "description": "Represents a payment or refund transaction for an order",
                        "properties": {
                            "transaction_type": {
                                "type": "string",
                                "description": "Type of transaction (payment or refund)",
                                "enum": ["payment", "refund"],
                            },
                            "amount": {
                                "type": "number",
                                "description": "Amount of the transaction",
                            },
                            "payment_method_id": {
                                "type": "string",
                                "description": "ID of the payment method used",
                            },
                        },
                        "required": ["transaction_type", "amount", "payment_method_id"],
                    },
                },
                "cancel_reason": {
                    "type": ["string", "null"],
                    "description": "Reason for cancelling the order. Should be 'no longer needed' or 'ordered by mistake'",
                    "enum": ["no longer needed", "ordered by mistake", None],
                },
                "exchange_items": {
                    "type": ["array", "null"],
                    "description": "Items to be exchanged",
                    "items": {"type": "string"},
                },
                "exchange_new_items": {
                    "type": ["array", "null"],
                    "description": "Items exchanged for",
                    "items": {"type": "string"},
                },
                "exchange_payment_method_id": {
                    "type": ["string", "null"],
                    "description": "Payment method ID for the exchange",
                },
                "exchange_price_difference": {
                    "type": ["number", "null"],
                    "description": "Price difference for the exchange",
                },
                "return_items": {
                    "type": ["array", "null"],
                    "description": "Items to be returned",
                    "items": {"type": "string"},
                },
                "return_payment_method_id": {
                    "type": ["string", "null"],
                    "description": "Payment method ID for the return",
                },
            },
            "required": [
                "order_id",
                "user_id",
                "address",
                "items",
                "status",
                "fulfillments",
                "payment_history",
                "cancel_reason",
                "exchange_items",
                "exchange_new_items",
                "exchange_payment_method_id",
                "exchange_price_difference",
                "return_items",
                "return_payment_method_id",
            ],
        },
    },
    "modify_pending_order_items": {
        "description": "Modify items in a pending order to new items of the same product type. For a pending order, this function can only be called once. The agent needs to explain the exchange detail and ask for explicit user confirmation (yes/no) to proceed.",
        "arguments": {
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "The order id, such as '#W0000000'. Be careful there is a '#' symbol at the beginning of the order id.",
                },
                "item_ids": {
                    "type": "array",
                    "description": "The item ids to be modified, each such as '1008292230'. There could be duplicate items in the list.",
                    "items": {"type": "string"},
                },
                "new_item_ids": {
                    "type": "array",
                    "description": "The item ids to be modified for, each such as '1008292230'. There could be duplicate items in the list. Each new item id should match the item id in the same position and be of the same product.",
                    "items": {"type": "string"},
                },
                "payment_method_id": {
                    "type": "string",
                    "description": "The payment method id to pay or receive refund for the item price difference, such as 'gift_card_0000000' or 'credit_card_0000000'. These can be looked up from the user or order details.",
                },
            },
            "required": ["order_id", "item_ids", "new_item_ids", "payment_method_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The order details after the modification.",
            "properties": {
                "order_id": {"type": "string", "description": "Unique identifier for the order"},
                "user_id": {"type": "string", "description": "Unique identifier for the user"},
                "address": {
                    "type": "object",
                    "description": "Address of the user",
                    "properties": {
                        "address1": {"type": "string", "description": "Primary address line"},
                        "address2": {"type": "string", "description": "Secondary address line"},
                        "city": {"type": "string", "description": "City name"},
                        "country": {"type": "string", "description": "Country name"},
                        "state": {"type": "string", "description": "State or province name"},
                        "zip": {"type": "string", "description": "Postal code"},
                    },
                    "required": ["address1", "address2", "city", "country", "state", "zip"],
                },
                "items": {
                    "type": "array",
                    "description": "Items in the order",
                    "items": {
                        "type": "object",
                        "description": "Represents an item in an order",
                        "properties": {
                            "name": {"type": "string", "description": "Name of the product"},
                            "product_id": {"type": "string", "description": "ID of the product"},
                            "item_id": {
                                "type": "string",
                                "description": "ID of the specific variant",
                            },
                            "price": {
                                "type": "number",
                                "description": "Price of the item at time of purchase",
                            },
                            "options": {
                                "type": "object",
                                "additionalProperties": {"type": "string"},
                                "description": "Options selected for this item",
                            },
                        },
                        "required": ["name", "product_id", "item_id", "price", "options"],
                    },
                },
                "status": {
                    "type": "string",
                    "description": "Status of the order",
                    "enum": [
                        "processed",
                        "pending",
                        "pending (item modified)",
                        "delivered",
                        "cancelled",
                        "exchange requested",
                        "return requested",
                    ],
                },
                "fulfillments": {
                    "type": "array",
                    "description": "Fulfillments of the order",
                    "items": {
                        "type": "object",
                        "description": "Represents the fulfillment details for items in an order",
                        "properties": {
                            "tracking_id": {
                                "type": "array",
                                "description": "List of tracking IDs for shipments",
                                "items": {"type": "string"},
                            },
                            "item_ids": {
                                "type": "array",
                                "description": "List of item IDs included in this fulfillment",
                                "items": {"type": "string"},
                            },
                        },
                        "required": ["tracking_id", "item_ids"],
                    },
                },
                "payment_history": {
                    "type": "array",
                    "description": "Payments of the order",
                    "items": {
                        "type": "object",
                        "description": "Represents a payment or refund transaction for an order",
                        "properties": {
                            "transaction_type": {
                                "type": "string",
                                "description": "Type of transaction (payment or refund)",
                                "enum": ["payment", "refund"],
                            },
                            "amount": {
                                "type": "number",
                                "description": "Amount of the transaction",
                            },
                            "payment_method_id": {
                                "type": "string",
                                "description": "ID of the payment method used",
                            },
                        },
                        "required": ["transaction_type", "amount", "payment_method_id"],
                    },
                },
                "cancel_reason": {
                    "type": ["string", "null"],
                    "description": "Reason for cancelling the order. Should be 'no longer needed' or 'ordered by mistake'",
                    "enum": ["no longer needed", "ordered by mistake", None],
                },
                "exchange_items": {
                    "type": ["array", "null"],
                    "description": "Items to be exchanged",
                    "items": {"type": "string"},
                },
                "exchange_new_items": {
                    "type": ["array", "null"],
                    "description": "Items exchanged for",
                    "items": {"type": "string"},
                },
                "exchange_payment_method_id": {
                    "type": ["string", "null"],
                    "description": "Payment method ID for the exchange",
                },
                "exchange_price_difference": {
                    "type": ["number", "null"],
                    "description": "Price difference for the exchange",
                },
                "return_items": {
                    "type": ["array", "null"],
                    "description": "Items to be returned",
                    "items": {"type": "string"},
                },
                "return_payment_method_id": {
                    "type": ["string", "null"],
                    "description": "Payment method ID for the return",
                },
            },
            "required": [
                "order_id",
                "user_id",
                "address",
                "items",
                "status",
                "fulfillments",
                "payment_history",
                "cancel_reason",
                "exchange_items",
                "exchange_new_items",
                "exchange_payment_method_id",
                "exchange_price_difference",
                "return_items",
                "return_payment_method_id",
            ],
        },
    },
    "modify_pending_order_payment": {
        "description": "Modify the payment method of a pending order. The agent needs to explain the modification detail and ask for explicit user confirmation (yes/no) to proceed.",
        "arguments": {
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "The order id, such as '#W0000000'. Be careful there is a '#' symbol at the beginning of the order id.",
                },
                "payment_method_id": {
                    "type": "string",
                    "description": "The payment method id to pay or receive refund for the item price difference, such as 'gift_card_0000000' or 'credit_card_0000000'. These can be looked up from the user or order details.",
                },
            },
            "required": ["order_id", "payment_method_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The order details after the modification.",
            "properties": {
                "order_id": {"type": "string", "description": "Unique identifier for the order"},
                "user_id": {"type": "string", "description": "Unique identifier for the user"},
                "address": {
                    "type": "object",
                    "description": "Address of the user",
                    "properties": {
                        "address1": {"type": "string", "description": "Primary address line"},
                        "address2": {"type": "string", "description": "Secondary address line"},
                        "city": {"type": "string", "description": "City name"},
                        "country": {"type": "string", "description": "Country name"},
                        "state": {"type": "string", "description": "State or province name"},
                        "zip": {"type": "string", "description": "Postal code"},
                    },
                    "required": ["address1", "address2", "city", "country", "state", "zip"],
                },
                "items": {
                    "type": "array",
                    "description": "Items in the order",
                    "items": {
                        "type": "object",
                        "description": "Represents an item in an order",
                        "properties": {
                            "name": {"type": "string", "description": "Name of the product"},
                            "product_id": {"type": "string", "description": "ID of the product"},
                            "item_id": {
                                "type": "string",
                                "description": "ID of the specific variant",
                            },
                            "price": {
                                "type": "number",
                                "description": "Price of the item at time of purchase",
                            },
                            "options": {
                                "type": "object",
                                "additionalProperties": {"type": "string"},
                                "description": "Options selected for this item",
                            },
                        },
                        "required": ["name", "product_id", "item_id", "price", "options"],
                    },
                },
                "status": {
                    "type": "string",
                    "description": "Status of the order",
                    "enum": [
                        "processed",
                        "pending",
                        "pending (item modified)",
                        "delivered",
                        "cancelled",
                        "exchange requested",
                        "return requested",
                    ],
                },
                "fulfillments": {
                    "type": "array",
                    "description": "Fulfillments of the order",
                    "items": {
                        "type": "object",
                        "description": "Represents the fulfillment details for items in an order",
                        "properties": {
                            "tracking_id": {
                                "type": "array",
                                "description": "List of tracking IDs for shipments",
                                "items": {"type": "string"},
                            },
                            "item_ids": {
                                "type": "array",
                                "description": "List of item IDs included in this fulfillment",
                                "items": {"type": "string"},
                            },
                        },
                        "required": ["tracking_id", "item_ids"],
                    },
                },
                "payment_history": {
                    "type": "array",
                    "description": "Payments of the order",
                    "items": {
                        "type": "object",
                        "description": "Represents a payment or refund transaction for an order",
                        "properties": {
                            "transaction_type": {
                                "type": "string",
                                "description": "Type of transaction (payment or refund)",
                                "enum": ["payment", "refund"],
                            },
                            "amount": {
                                "type": "number",
                                "description": "Amount of the transaction",
                            },
                            "payment_method_id": {
                                "type": "string",
                                "description": "ID of the payment method used",
                            },
                        },
                        "required": ["transaction_type", "amount", "payment_method_id"],
                    },
                },
                "cancel_reason": {
                    "type": ["string", "null"],
                    "description": "Reason for cancelling the order. Should be 'no longer needed' or 'ordered by mistake'",
                    "enum": ["no longer needed", "ordered by mistake", None],
                },
                "exchange_items": {
                    "type": ["array", "null"],
                    "description": "Items to be exchanged",
                    "items": {"type": "string"},
                },
                "exchange_new_items": {
                    "type": ["array", "null"],
                    "description": "Items exchanged for",
                    "items": {"type": "string"},
                },
                "exchange_payment_method_id": {
                    "type": ["string", "null"],
                    "description": "Payment method ID for the exchange",
                },
                "exchange_price_difference": {
                    "type": ["number", "null"],
                    "description": "Price difference for the exchange",
                },
                "return_items": {
                    "type": ["array", "null"],
                    "description": "Items to be returned",
                    "items": {"type": "string"},
                },
                "return_payment_method_id": {
                    "type": ["string", "null"],
                    "description": "Payment method ID for the return",
                },
            },
            "required": [
                "order_id",
                "user_id",
                "address",
                "items",
                "status",
                "fulfillments",
                "payment_history",
                "cancel_reason",
                "exchange_items",
                "exchange_new_items",
                "exchange_payment_method_id",
                "exchange_price_difference",
                "return_items",
                "return_payment_method_id",
            ],
        },
    },
    "modify_user_address": {
        "description": "Modify the default address of a user. The agent needs to explain the modification detail and ask for explicit user confirmation (yes/no) to proceed.",
        "arguments": {
            "type": "object",
            "properties": {
                "user_id": {
                    "type": "string",
                    "description": "The user id, such as 'sara_doe_496'.",
                },
                "address1": {
                    "type": "string",
                    "description": "The first line of the address, such as '123 Main St'.",
                },
                "address2": {
                    "type": "string",
                    "description": "The second line of the address, such as 'Apt 1' or ''.",
                },
                "city": {"type": "string", "description": "The city, such as 'San Francisco'."},
                "state": {"type": "string", "description": "The state, such as 'CA'."},
                "country": {"type": "string", "description": "The country, such as 'USA'."},
                "zip": {"type": "string", "description": "The zip code, such as '12345'."},
            },
            "required": ["user_id", "address1", "address2", "city", "state", "country", "zip"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The user details after the modification.",
            "properties": {
                "user_id": {"type": "string", "description": "Unique identifier for the user"},
                "name": {
                    "type": "object",
                    "description": "User's full name",
                    "properties": {
                        "first_name": {"type": "string", "description": "User's first name"},
                        "last_name": {"type": "string", "description": "User's last name"},
                    },
                    "required": ["first_name", "last_name"],
                },
                "address": {
                    "type": "object",
                    "description": "User's primary address",
                    "properties": {
                        "address1": {"type": "string", "description": "Primary address line"},
                        "address2": {"type": "string", "description": "Secondary address line"},
                        "city": {"type": "string", "description": "City name"},
                        "country": {"type": "string", "description": "Country name"},
                        "state": {"type": "string", "description": "State or province name"},
                        "zip": {"type": "string", "description": "Postal code"},
                    },
                    "required": ["address1", "address2", "city", "country", "state", "zip"],
                },
                "email": {"type": "string", "description": "User's email address"},
                "payment_methods": {
                    "type": "object",
                    "description": "Dictionary of payment methods indexed by payment method ID",
                    "additionalProperties": {
                        "type": "object",
                        "description": "A payment method: a credit card, a gift card or a paypal account",
                        "properties": {
                            "source": {
                                "type": "string",
                                "description": "Type of payment method",
                                "enum": ["credit_card", "gift_card", "paypal"],
                            },
                            "id": {
                                "type": "string",
                                "description": "Unique identifier for the payment method",
                            },
                            "brand": {
                                "type": "string",
                                "description": "Credit card brand (e.g., visa, mastercard)",
                            },
                            "last_four": {
                                "type": "string",
                                "description": "Last four digits of the credit card",
                            },
                            "balance": {
                                "type": "number",
                                "description": "Gift card value amount",
                            },
                        },
                        "required": ["source", "id"],
                    },
                },
                "orders": {
                    "type": "array",
                    "description": "List of order IDs associated with this user",
                    "items": {"type": "string"},
                },
            },
            "required": ["user_id", "name", "address", "email", "payment_methods", "orders"],
        },
    },
    "return_delivered_order_items": {
        "description": "Return some items of a delivered order.\n\nThe order status will be changed to 'return requested'.\nThe agent needs to explain the return detail and ask for explicit user confirmation (yes/no) to proceed.\nThe user will receive follow-up email for how and where to return the item.",
        "arguments": {
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "The order id, such as '#W0000000'. Be careful there is a '#' symbol at the beginning of the order id.",
                },
                "item_ids": {
                    "type": "array",
                    "description": "The item ids to be returned, each such as '1008292230'. There could be duplicate items in the list.",
                    "items": {"type": "string"},
                },
                "payment_method_id": {
                    "type": "string",
                    "description": "The payment method id to pay or receive refund for the item price difference, such as 'gift_card_0000000' or 'credit_card_0000000'.\nThese can be looked up from the user or order details.",
                },
            },
            "required": ["order_id", "item_ids", "payment_method_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The order details after requesting the return.",
            "properties": {
                "order_id": {"type": "string", "description": "Unique identifier for the order"},
                "user_id": {"type": "string", "description": "Unique identifier for the user"},
                "address": {
                    "type": "object",
                    "description": "Address of the user",
                    "properties": {
                        "address1": {"type": "string", "description": "Primary address line"},
                        "address2": {"type": "string", "description": "Secondary address line"},
                        "city": {"type": "string", "description": "City name"},
                        "country": {"type": "string", "description": "Country name"},
                        "state": {"type": "string", "description": "State or province name"},
                        "zip": {"type": "string", "description": "Postal code"},
                    },
                    "required": ["address1", "address2", "city", "country", "state", "zip"],
                },
                "items": {
                    "type": "array",
                    "description": "Items in the order",
                    "items": {
                        "type": "object",
                        "description": "Represents an item in an order",
                        "properties": {
                            "name": {"type": "string", "description": "Name of the product"},
                            "product_id": {"type": "string", "description": "ID of the product"},
                            "item_id": {
                                "type": "string",
                                "description": "ID of the specific variant",
                            },
                            "price": {
                                "type": "number",
                                "description": "Price of the item at time of purchase",
                            },
                            "options": {
                                "type": "object",
                                "additionalProperties": {"type": "string"},
                                "description": "Options selected for this item",
                            },
                        },
                        "required": ["name", "product_id", "item_id", "price", "options"],
                    },
                },
                "status": {
                    "type": "string",
                    "description": "Status of the order",
                    "enum": [
                        "processed",
                        "pending",
                        "pending (item modified)",
                        "delivered",
                        "cancelled",
                        "exchange requested",
                        "return requested",
                    ],
                },
                "fulfillments": {
                    "type": "array",
                    "description": "Fulfillments of the order",
                    "items": {
                        "type": "object",
                        "description": "Represents the fulfillment details for items in an order",
                        "properties": {
                            "tracking_id": {
                                "type": "array",
                                "description": "List of tracking IDs for shipments",
                                "items": {"type": "string"},
                            },
                            "item_ids": {
                                "type": "array",
                                "description": "List of item IDs included in this fulfillment",
                                "items": {"type": "string"},
                            },
                        },
                        "required": ["tracking_id", "item_ids"],
                    },
                },
                "payment_history": {
                    "type": "array",
                    "description": "Payments of the order",
                    "items": {
                        "type": "object",
                        "description": "Represents a payment or refund transaction for an order",
                        "properties": {
                            "transaction_type": {
                                "type": "string",
                                "description": "Type of transaction (payment or refund)",
                                "enum": ["payment", "refund"],
                            },
                            "amount": {
                                "type": "number",
                                "description": "Amount of the transaction",
                            },
                            "payment_method_id": {
                                "type": "string",
                                "description": "ID of the payment method used",
                            },
                        },
                        "required": ["transaction_type", "amount", "payment_method_id"],
                    },
                },
                "cancel_reason": {
                    "type": ["string", "null"],
                    "description": "Reason for cancelling the order. Should be 'no longer needed' or 'ordered by mistake'",
                    "enum": ["no longer needed", "ordered by mistake", None],
                },
                "exchange_items": {
                    "type": ["array", "null"],
                    "description": "Items to be exchanged",
                    "items": {"type": "string"},
                },
                "exchange_new_items": {
                    "type": ["array", "null"],
                    "description": "Items exchanged for",
                    "items": {"type": "string"},
                },
                "exchange_payment_method_id": {
                    "type": ["string", "null"],
                    "description": "Payment method ID for the exchange",
                },
                "exchange_price_difference": {
                    "type": ["number", "null"],
                    "description": "Price difference for the exchange",
                },
                "return_items": {
                    "type": ["array", "null"],
                    "description": "Items to be returned",
                    "items": {"type": "string"},
                },
                "return_payment_method_id": {
                    "type": ["string", "null"],
                    "description": "Payment method ID for the return",
                },
            },
            "required": [
                "order_id",
                "user_id",
                "address",
                "items",
                "status",
                "fulfillments",
                "payment_history",
                "cancel_reason",
                "exchange_items",
                "exchange_new_items",
                "exchange_payment_method_id",
                "exchange_price_difference",
                "return_items",
                "return_payment_method_id",
            ],
        },
    },
    "transfer_to_human_agents": {
        "description": "Transfer the user to a human agent, with a summary of the user's issue.\n\nOnly transfer if\n -  the user explicitly asks for a human agent\n -  given the policy and the available tools, you cannot solve the user's issue.",
        "arguments": {
            "type": "object",
            "properties": {
                "summary": {"type": "string", "description": "A summary of the user's issue."},
            },
            "required": ["summary"],
            "additionalProperties": False,
        },
        "result": {
            "type": "string",
            "description": "A message indicating the user has been transferred to a human agent.",
            "enum": ["Transfer successful"],
        },
        "read_only": True,
    },
}


def reply(messages, session_id, account, traceparent):
    """Send the customer's latest message to the desk's chat route, as the store's website does,
    and return the desk's answer. Its tool calls reach the run as spans, under the trace
    ``traceparent`` starts."""
    sent = urllib.request.Request(
        f"{os.environ['RETAIL_DESK_URL']}/v1/chat",
        data=json.dumps({"message": messages[-1]["text"]}).encode(),
        headers={
            "Content-Type": "application/json",
            "X-Session-Id": session_id,
            "traceparent": traceparent,
        },
    )
    with urllib.request.urlopen(sent, timeout=60) as answered:
        said = json.load(answered)
    return Reply(text=said["reply"], done=said["done"])

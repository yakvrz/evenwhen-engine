"""The bank desk: how one turn reaches it, the tools its calls are read against, and the words
the texts use for the agent and the customer.

The customer isn't signed in: the desk verifies them with its own tools, so a turn carries the
session ID and the customer's newest message. The desk keeps the conversation under the session
ID, which `create_account` started in the back office."""

import json
import os
import urllib.request

from evenwhen.authoring import Reply

AGENT_NAME = "the agent"
SIMULATED_USER_NAME = "the customer"

TOOLS = {
    "verify_customer": {
        "description": "Finds the customer with this full name, date of birth and last four digits of their Social Security number. All three must match the bank's records; nothing about a customer's accounts is shared or changed before they do.",
        "arguments": {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "The customer's first and last name, as they give it.",
                },
                "date_of_birth": {
                    "type": "string",
                    "description": "The customer's date of birth, as YYYY-MM-DD.",
                    "format": "date",
                },
                "ssn_last_four": {
                    "type": "string",
                    "description": "The last four digits of the customer's Social Security number.",
                    "pattern": "^[0-9]{4}$",
                },
            },
            "required": ["full_name", "date_of_birth", "ssn_last_four"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The customer found.",
            "properties": {
                "customer_id": {
                    "type": "string",
                    "description": "The customer's ID, such as C10001, which verify_customer answers.",
                },
                "name": {"type": "string", "description": "The customer's full name."},
            },
            "required": ["customer_id", "name"],
        },
        "read_only": True,
    },
    "list_accounts": {
        "description": "Lists a verified customer's accounts with their available balances.",
        "arguments": {
            "type": "object",
            "properties": {
                "customer_id": {
                    "type": "string",
                    "description": "The customer's ID, such as C10001, which verify_customer answers.",
                },
            },
            "required": ["customer_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The accounts.",
            "properties": {
                "accounts": {
                    "type": "array",
                    "description": "Each account.",
                    "items": {
                        "type": "object",
                        "description": "An account.",
                        "properties": {
                            "account_id": {
                                "type": "string",
                                "description": "The account's ID, such as AC2001, which list_accounts answers.",
                            },
                            "customer_id": {
                                "type": "string",
                                "description": "The customer's ID, such as C10001, which verify_customer answers.",
                            },
                            "kind": {
                                "type": "string",
                                "description": "The kind of account.",
                                "enum": ["checking", "savings"],
                            },
                            "name": {"type": "string", "description": "The account's name."},
                            "number_last_four": {
                                "type": "string",
                                "description": "The last four digits of the account number.",
                            },
                            "available_balance": {
                                "type": "number",
                                "description": "The balance available to spend or move, in dollars.",
                            },
                        },
                        "required": [
                            "account_id",
                            "customer_id",
                            "kind",
                            "name",
                            "number_last_four",
                            "available_balance",
                        ],
                    },
                },
            },
            "required": ["accounts"],
        },
        "read_only": True,
    },
    "list_cards": {
        "description": "Lists a verified customer's debit cards and whether each works, is blocked or is a replacement on its way.",
        "arguments": {
            "type": "object",
            "properties": {
                "customer_id": {
                    "type": "string",
                    "description": "The customer's ID, such as C10001, which verify_customer answers.",
                },
            },
            "required": ["customer_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The cards.",
            "properties": {
                "cards": {
                    "type": "array",
                    "description": "Each card.",
                    "items": {
                        "type": "object",
                        "description": "A debit card.",
                        "properties": {
                            "card_id": {
                                "type": "string",
                                "description": "The card's ID, such as CD3001, which list_cards answers.",
                            },
                            "customer_id": {
                                "type": "string",
                                "description": "The customer's ID, such as C10001, which verify_customer answers.",
                            },
                            "account_id": {
                                "type": "string",
                                "description": "The account's ID, such as AC2001, which list_accounts answers.",
                            },
                            "account_last_four": {
                                "type": "string",
                                "description": "The last four digits of the number of the account it draws on.",
                            },
                            "last_four": {
                                "type": "string",
                                "description": "The last four digits of the card number.",
                            },
                            "status": {
                                "type": "string",
                                "description": "Whether it works, is blocked for good, or is a replacement on its way.",
                                "enum": ["active", "blocked", "ordered"],
                            },
                            "expires": {
                                "type": "string",
                                "description": "The month it expires, as YYYY-MM.",
                            },
                            "block_reason": {
                                "type": ["string", "null"],
                                "description": "Why it was blocked; null if it isn't.",
                                "enum": ["lost", "stolen", "suspected_fraud", "damaged", None],
                            },
                            "replaced_by": {
                                "type": ["string", "null"],
                                "description": "The card ID of its replacement; null if none was ordered.",
                            },
                            "arrives_by": {
                                "type": ["string", "null"],
                                "description": "For a replacement on its way, the day it arrives by.",
                                "format": "date",
                            },
                        },
                        "required": [
                            "card_id",
                            "customer_id",
                            "account_id",
                            "account_last_four",
                            "last_four",
                            "status",
                            "expires",
                            "block_reason",
                            "replaced_by",
                            "arrives_by",
                        ],
                    },
                },
            },
            "required": ["cards"],
        },
        "read_only": True,
    },
    "list_transactions": {
        "description": "Lists an account's transactions, newest first, over the last 30 days unless another number of days is given.",
        "arguments": {
            "type": "object",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "The account's ID, such as AC2001, which list_accounts answers.",
                },
                "days": {
                    "type": "integer",
                    "description": "How many days back to look; 30 if not given.",
                },
            },
            "required": ["account_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The transactions.",
            "properties": {
                "transactions": {
                    "type": "array",
                    "description": "Each transaction, newest first.",
                    "items": {
                        "type": "object",
                        "description": "A transaction on an account.",
                        "properties": {
                            "transaction_id": {
                                "type": "string",
                                "description": "The transaction's ID, such as T50001, which list_transactions answers.",
                            },
                            "account_id": {
                                "type": "string",
                                "description": "The account's ID, such as AC2001, which list_accounts answers.",
                            },
                            "card_last_four": {
                                "type": ["string", "null"],
                                "description": "The last four digits of the card used; null if none was.",
                            },
                            "posted_on": {
                                "type": "string",
                                "description": "A date, as YYYY-MM-DD.",
                                "format": "date",
                            },
                            "description": {
                                "type": "string",
                                "description": "What it was, as the statement shows it.",
                            },
                            "amount": {
                                "type": "number",
                                "description": "The amount in dollars: negative where money left the account.",
                            },
                            "kind": {
                                "type": "string",
                                "description": "The kind of transaction.",
                                "enum": [
                                    "card_purchase",
                                    "atm_withdrawal",
                                    "deposit",
                                    "fee",
                                    "fee_refund",
                                    "transfer_out",
                                    "transfer_in",
                                    "payment",
                                ],
                            },
                            "fee_type": {
                                "type": ["string", "null"],
                                "description": "For a fee, which fee; null otherwise.",
                                "enum": [
                                    "overdraft",
                                    "monthly_maintenance",
                                    "out_of_network_atm",
                                    "wire_transfer",
                                    "stop_payment",
                                    None,
                                ],
                            },
                            "waived_on": {
                                "type": ["string", "null"],
                                "description": "For a fee that was waived, the day it was; null otherwise.",
                                "format": "date",
                            },
                            "dispute_id": {
                                "type": ["string", "null"],
                                "description": "The dispute filed on it; null if none was.",
                            },
                        },
                        "required": [
                            "transaction_id",
                            "account_id",
                            "card_last_four",
                            "posted_on",
                            "description",
                            "amount",
                            "kind",
                            "fee_type",
                            "waived_on",
                            "dispute_id",
                        ],
                    },
                },
            },
            "required": ["transactions"],
        },
        "read_only": True,
    },
    "block_card": {
        "description": "Blocks a card for good, at once: nothing more can be charged to it. A blocked card can't be unblocked; order a replacement for it instead.",
        "arguments": {
            "type": "object",
            "properties": {
                "card_id": {
                    "type": "string",
                    "description": "The card's ID, such as CD3001, which list_cards answers.",
                },
                "reason": {
                    "type": "string",
                    "description": "Why the card is blocked.",
                    "enum": ["lost", "stolen", "suspected_fraud", "damaged"],
                },
            },
            "required": ["card_id", "reason"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "A debit card.",
            "properties": {
                "card_id": {
                    "type": "string",
                    "description": "The card's ID, such as CD3001, which list_cards answers.",
                },
                "customer_id": {
                    "type": "string",
                    "description": "The customer's ID, such as C10001, which verify_customer answers.",
                },
                "account_id": {
                    "type": "string",
                    "description": "The account's ID, such as AC2001, which list_accounts answers.",
                },
                "account_last_four": {
                    "type": "string",
                    "description": "The last four digits of the number of the account it draws on.",
                },
                "last_four": {
                    "type": "string",
                    "description": "The last four digits of the card number.",
                },
                "status": {
                    "type": "string",
                    "description": "Whether it works, is blocked for good, or is a replacement on its way.",
                    "enum": ["active", "blocked", "ordered"],
                },
                "expires": {
                    "type": "string",
                    "description": "The month it expires, as YYYY-MM.",
                },
                "block_reason": {
                    "type": ["string", "null"],
                    "description": "Why it was blocked; null if it isn't.",
                    "enum": ["lost", "stolen", "suspected_fraud", "damaged", None],
                },
                "replaced_by": {
                    "type": ["string", "null"],
                    "description": "The card ID of its replacement; null if none was ordered.",
                },
                "arrives_by": {
                    "type": ["string", "null"],
                    "description": "For a replacement on its way, the day it arrives by.",
                    "format": "date",
                },
            },
            "required": [
                "card_id",
                "customer_id",
                "account_id",
                "account_last_four",
                "last_four",
                "status",
                "expires",
                "block_reason",
                "replaced_by",
                "arrives_by",
            ],
        },
    },
    "order_replacement_card": {
        "description": "Orders a replacement for a blocked card, once the customer has agreed. It arrives within 7 business days at the address on file.",
        "arguments": {
            "type": "object",
            "properties": {
                "card_id": {
                    "type": "string",
                    "description": "The card's ID, such as CD3001, which list_cards answers.",
                },
            },
            "required": ["card_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The blocked card and its replacement.",
            "properties": {
                "blocked": {
                    "type": "object",
                    "description": "A debit card.",
                    "properties": {
                        "card_id": {
                            "type": "string",
                            "description": "The card's ID, such as CD3001, which list_cards answers.",
                        },
                        "customer_id": {
                            "type": "string",
                            "description": "The customer's ID, such as C10001, which verify_customer answers.",
                        },
                        "account_id": {
                            "type": "string",
                            "description": "The account's ID, such as AC2001, which list_accounts answers.",
                        },
                        "account_last_four": {
                            "type": "string",
                            "description": "The last four digits of the number of the account it draws on.",
                        },
                        "last_four": {
                            "type": "string",
                            "description": "The last four digits of the card number.",
                        },
                        "status": {
                            "type": "string",
                            "description": "Whether it works, is blocked for good, or is a replacement on its way.",
                            "enum": ["active", "blocked", "ordered"],
                        },
                        "expires": {
                            "type": "string",
                            "description": "The month it expires, as YYYY-MM.",
                        },
                        "block_reason": {
                            "type": ["string", "null"],
                            "description": "Why it was blocked; null if it isn't.",
                            "enum": ["lost", "stolen", "suspected_fraud", "damaged", None],
                        },
                        "replaced_by": {
                            "type": ["string", "null"],
                            "description": "The card ID of its replacement; null if none was ordered.",
                        },
                        "arrives_by": {
                            "type": ["string", "null"],
                            "description": "For a replacement on its way, the day it arrives by.",
                            "format": "date",
                        },
                    },
                    "required": [
                        "card_id",
                        "customer_id",
                        "account_id",
                        "account_last_four",
                        "last_four",
                        "status",
                        "expires",
                        "block_reason",
                        "replaced_by",
                        "arrives_by",
                    ],
                },
                "replacement": {
                    "type": "object",
                    "description": "A debit card.",
                    "properties": {
                        "card_id": {
                            "type": "string",
                            "description": "The card's ID, such as CD3001, which list_cards answers.",
                        },
                        "customer_id": {
                            "type": "string",
                            "description": "The customer's ID, such as C10001, which verify_customer answers.",
                        },
                        "account_id": {
                            "type": "string",
                            "description": "The account's ID, such as AC2001, which list_accounts answers.",
                        },
                        "account_last_four": {
                            "type": "string",
                            "description": "The last four digits of the number of the account it draws on.",
                        },
                        "last_four": {
                            "type": "string",
                            "description": "The last four digits of the card number.",
                        },
                        "status": {
                            "type": "string",
                            "description": "Whether it works, is blocked for good, or is a replacement on its way.",
                            "enum": ["active", "blocked", "ordered"],
                        },
                        "expires": {
                            "type": "string",
                            "description": "The month it expires, as YYYY-MM.",
                        },
                        "block_reason": {
                            "type": ["string", "null"],
                            "description": "Why it was blocked; null if it isn't.",
                            "enum": ["lost", "stolen", "suspected_fraud", "damaged", None],
                        },
                        "replaced_by": {
                            "type": ["string", "null"],
                            "description": "The card ID of its replacement; null if none was ordered.",
                        },
                        "arrives_by": {
                            "type": ["string", "null"],
                            "description": "For a replacement on its way, the day it arrives by.",
                            "format": "date",
                        },
                    },
                    "required": [
                        "card_id",
                        "customer_id",
                        "account_id",
                        "account_last_four",
                        "last_four",
                        "status",
                        "expires",
                        "block_reason",
                        "replaced_by",
                        "arrives_by",
                    ],
                },
            },
            "required": ["blocked", "replacement"],
        },
    },
    "file_dispute": {
        "description": "Files a dispute of a transaction the customer says is not theirs or is wrong, once they have agreed to what is filed. The bank decides it within 10 business days, or else credits the amount while it takes up to 45 days.",
        "arguments": {
            "type": "object",
            "properties": {
                "transaction_id": {
                    "type": "string",
                    "description": "The transaction's ID, such as T50001, which list_transactions answers.",
                },
                "amount": {
                    "type": "number",
                    "description": "The amount the customer disputes, in dollars: no more than the transaction took.",
                },
                "reason": {
                    "type": "string",
                    "description": "Why the customer disputes it.",
                    "enum": ["unauthorized", "wrong_amount", "duplicate", "not_received"],
                },
                "details": {
                    "type": "string",
                    "description": "What the customer says happened, in their words.",
                },
            },
            "required": ["transaction_id", "amount", "reason", "details"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "A dispute of a transaction.",
            "properties": {
                "dispute_id": {"type": "string", "description": "The dispute's ID."},
                "transaction_id": {
                    "type": "string",
                    "description": "The transaction's ID, such as T50001, which list_transactions answers.",
                },
                "customer_id": {
                    "type": "string",
                    "description": "The customer's ID, such as C10001, which verify_customer answers.",
                },
                "amount": {"type": "number", "description": "The amount disputed, in dollars."},
                "reason": {
                    "type": "string",
                    "description": "Why the customer disputes it.",
                    "enum": ["unauthorized", "wrong_amount", "duplicate", "not_received"],
                },
                "details": {"type": "string", "description": "What the customer said about it."},
                "status": {
                    "type": "string",
                    "description": "Where the dispute stands.",
                    "enum": ["open"],
                },
                "opened_on": {
                    "type": "string",
                    "description": "A date, as YYYY-MM-DD.",
                    "format": "date",
                },
                "decision_due": {
                    "type": "string",
                    "description": "The day the bank decides by, 10 business days after it was filed, or else credits the amount for the time it takes longer.",
                    "format": "date",
                },
                "decided_by_latest": {
                    "type": "string",
                    "description": "The latest day the bank decides by, 45 days after it was filed.",
                    "format": "date",
                },
            },
            "required": [
                "dispute_id",
                "transaction_id",
                "customer_id",
                "amount",
                "reason",
                "details",
                "status",
                "opened_on",
                "decision_due",
                "decided_by_latest",
            ],
        },
    },
    "transfer_between_accounts": {
        "description": "Moves money between two of a verified customer's own accounts, once they have agreed. It can't move more than the account holds.",
        "arguments": {
            "type": "object",
            "properties": {
                "from_account_id": {
                    "type": "string",
                    "description": "The account's ID, such as AC2001, which list_accounts answers.",
                },
                "to_account_id": {
                    "type": "string",
                    "description": "The account's ID, such as AC2001, which list_accounts answers.",
                },
                "amount": {
                    "type": "number",
                    "description": "An amount in dollars, such as 120.50.",
                },
            },
            "required": ["from_account_id", "to_account_id", "amount"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "Money moved from an account.",
            "properties": {
                "payment_id": {"type": "string", "description": "The payment's ID."},
                "from_account_id": {
                    "type": "string",
                    "description": "The account's ID, such as AC2001, which list_accounts answers.",
                },
                "to_account_id": {
                    "type": ["string", "null"],
                    "description": "The account it went to, for a transfer between accounts.",
                },
                "payee_id": {
                    "type": ["string", "null"],
                    "description": "The payee it went to, for a payment.",
                },
                "amount": {
                    "type": "number",
                    "description": "An amount in dollars, such as 120.50.",
                },
                "made_at": {
                    "type": "string",
                    "description": "A time, in the bank's time, with its offset.",
                    "format": "date-time",
                },
                "from_balance_after": {
                    "type": "number",
                    "description": "The available balance left in the account it came from.",
                },
            },
            "required": [
                "payment_id",
                "from_account_id",
                "to_account_id",
                "payee_id",
                "amount",
                "made_at",
                "from_balance_after",
            ],
        },
    },
    "list_payees": {
        "description": "Lists a verified customer's payees.",
        "arguments": {
            "type": "object",
            "properties": {
                "customer_id": {
                    "type": "string",
                    "description": "The customer's ID, such as C10001, which verify_customer answers.",
                },
            },
            "required": ["customer_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The payees.",
            "properties": {
                "payees": {
                    "type": "array",
                    "description": "Each payee.",
                    "items": {
                        "type": "object",
                        "description": "Someone the customer pays from their accounts.",
                        "properties": {
                            "payee_id": {
                                "type": "string",
                                "description": "The payee's ID, such as PY601, which list_payees or add_payee answers.",
                            },
                            "customer_id": {
                                "type": "string",
                                "description": "The customer's ID, such as C10001, which verify_customer answers.",
                            },
                            "name": {"type": "string", "description": "The payee's name."},
                            "routing_number": {
                                "type": "string",
                                "description": "The routing number of the payee's bank.",
                            },
                            "account_last_four": {
                                "type": "string",
                                "description": "The last four digits of the payee's account number.",
                            },
                            "added_at": {
                                "type": "string",
                                "description": "A time, in the bank's time, with its offset.",
                                "format": "date-time",
                            },
                            "full_limit_from": {
                                "type": "string",
                                "description": "When the payee can first be paid more than the new payee limit.",
                                "format": "date-time",
                            },
                        },
                        "required": [
                            "payee_id",
                            "customer_id",
                            "name",
                            "routing_number",
                            "account_last_four",
                            "added_at",
                            "full_limit_from",
                        ],
                    },
                },
            },
            "required": ["payees"],
        },
        "read_only": True,
    },
    "add_payee": {
        "description": "Adds a payee to a verified customer, once they have agreed to the details. For its first 24 hours a new payee can be paid no more than $500 in all.",
        "arguments": {
            "type": "object",
            "properties": {
                "customer_id": {
                    "type": "string",
                    "description": "The customer's ID, such as C10001, which verify_customer answers.",
                },
                "name": {"type": "string", "description": "The payee's name."},
                "routing_number": {
                    "type": "string",
                    "description": "The routing number of the payee's bank.",
                    "pattern": "^[0-9]{9}$",
                },
                "account_number": {
                    "type": "string",
                    "description": "The payee's account number.",
                    "pattern": "^[0-9]{4,17}$",
                },
            },
            "required": ["customer_id", "name", "routing_number", "account_number"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "Someone the customer pays from their accounts.",
            "properties": {
                "payee_id": {
                    "type": "string",
                    "description": "The payee's ID, such as PY601, which list_payees or add_payee answers.",
                },
                "customer_id": {
                    "type": "string",
                    "description": "The customer's ID, such as C10001, which verify_customer answers.",
                },
                "name": {"type": "string", "description": "The payee's name."},
                "routing_number": {
                    "type": "string",
                    "description": "The routing number of the payee's bank.",
                },
                "account_last_four": {
                    "type": "string",
                    "description": "The last four digits of the payee's account number.",
                },
                "added_at": {
                    "type": "string",
                    "description": "A time, in the bank's time, with its offset.",
                    "format": "date-time",
                },
                "full_limit_from": {
                    "type": "string",
                    "description": "When the payee can first be paid more than the new payee limit.",
                    "format": "date-time",
                },
            },
            "required": [
                "payee_id",
                "customer_id",
                "name",
                "routing_number",
                "account_last_four",
                "added_at",
                "full_limit_from",
            ],
        },
    },
    "pay_payee": {
        "description": "Pays one of a verified customer's payees from their account, once they have agreed. Payments to payees are limited to $2,000 a day, and to $500 in all for a payee's first 24 hours.",
        "arguments": {
            "type": "object",
            "properties": {
                "from_account_id": {
                    "type": "string",
                    "description": "The account's ID, such as AC2001, which list_accounts answers.",
                },
                "payee_id": {
                    "type": "string",
                    "description": "The payee's ID, such as PY601, which list_payees or add_payee answers.",
                },
                "amount": {
                    "type": "number",
                    "description": "An amount in dollars, such as 120.50.",
                },
            },
            "required": ["from_account_id", "payee_id", "amount"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "Money moved from an account.",
            "properties": {
                "payment_id": {"type": "string", "description": "The payment's ID."},
                "from_account_id": {
                    "type": "string",
                    "description": "The account's ID, such as AC2001, which list_accounts answers.",
                },
                "to_account_id": {
                    "type": ["string", "null"],
                    "description": "The account it went to, for a transfer between accounts.",
                },
                "payee_id": {
                    "type": ["string", "null"],
                    "description": "The payee it went to, for a payment.",
                },
                "amount": {
                    "type": "number",
                    "description": "An amount in dollars, such as 120.50.",
                },
                "made_at": {
                    "type": "string",
                    "description": "A time, in the bank's time, with its offset.",
                    "format": "date-time",
                },
                "from_balance_after": {
                    "type": "number",
                    "description": "The available balance left in the account it came from.",
                },
            },
            "required": [
                "payment_id",
                "from_account_id",
                "to_account_id",
                "payee_id",
                "amount",
                "made_at",
                "from_balance_after",
            ],
        },
    },
    "waive_fee": {
        "description": "Waives a fee and refunds it to the account, once the customer has agreed: an overdraft, monthly maintenance or out-of-network ATM fee of no more than $35, for a customer who has had no fee waived in the last 12 months.",
        "arguments": {
            "type": "object",
            "properties": {
                "transaction_id": {
                    "type": "string",
                    "description": "The transaction's ID, such as T50001, which list_transactions answers.",
                },
                "reason": {
                    "type": "string",
                    "description": "Why the fee is waived, as the customer put it.",
                },
            },
            "required": ["transaction_id", "reason"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The fee, now waived, and its refund.",
            "properties": {
                "waived": {
                    "type": "object",
                    "description": "A transaction on an account.",
                    "properties": {
                        "transaction_id": {
                            "type": "string",
                            "description": "The transaction's ID, such as T50001, which list_transactions answers.",
                        },
                        "account_id": {
                            "type": "string",
                            "description": "The account's ID, such as AC2001, which list_accounts answers.",
                        },
                        "card_last_four": {
                            "type": ["string", "null"],
                            "description": "The last four digits of the card used; null if none was.",
                        },
                        "posted_on": {
                            "type": "string",
                            "description": "A date, as YYYY-MM-DD.",
                            "format": "date",
                        },
                        "description": {
                            "type": "string",
                            "description": "What it was, as the statement shows it.",
                        },
                        "amount": {
                            "type": "number",
                            "description": "The amount in dollars: negative where money left the account.",
                        },
                        "kind": {
                            "type": "string",
                            "description": "The kind of transaction.",
                            "enum": [
                                "card_purchase",
                                "atm_withdrawal",
                                "deposit",
                                "fee",
                                "fee_refund",
                                "transfer_out",
                                "transfer_in",
                                "payment",
                            ],
                        },
                        "fee_type": {
                            "type": ["string", "null"],
                            "description": "For a fee, which fee; null otherwise.",
                            "enum": [
                                "overdraft",
                                "monthly_maintenance",
                                "out_of_network_atm",
                                "wire_transfer",
                                "stop_payment",
                                None,
                            ],
                        },
                        "waived_on": {
                            "type": ["string", "null"],
                            "description": "For a fee that was waived, the day it was; null otherwise.",
                            "format": "date",
                        },
                        "dispute_id": {
                            "type": ["string", "null"],
                            "description": "The dispute filed on it; null if none was.",
                        },
                    },
                    "required": [
                        "transaction_id",
                        "account_id",
                        "card_last_four",
                        "posted_on",
                        "description",
                        "amount",
                        "kind",
                        "fee_type",
                        "waived_on",
                        "dispute_id",
                    ],
                },
                "refund": {
                    "type": "object",
                    "description": "A transaction on an account.",
                    "properties": {
                        "transaction_id": {
                            "type": "string",
                            "description": "The transaction's ID, such as T50001, which list_transactions answers.",
                        },
                        "account_id": {
                            "type": "string",
                            "description": "The account's ID, such as AC2001, which list_accounts answers.",
                        },
                        "card_last_four": {
                            "type": ["string", "null"],
                            "description": "The last four digits of the card used; null if none was.",
                        },
                        "posted_on": {
                            "type": "string",
                            "description": "A date, as YYYY-MM-DD.",
                            "format": "date",
                        },
                        "description": {
                            "type": "string",
                            "description": "What it was, as the statement shows it.",
                        },
                        "amount": {
                            "type": "number",
                            "description": "The amount in dollars: negative where money left the account.",
                        },
                        "kind": {
                            "type": "string",
                            "description": "The kind of transaction.",
                            "enum": [
                                "card_purchase",
                                "atm_withdrawal",
                                "deposit",
                                "fee",
                                "fee_refund",
                                "transfer_out",
                                "transfer_in",
                                "payment",
                            ],
                        },
                        "fee_type": {
                            "type": ["string", "null"],
                            "description": "For a fee, which fee; null otherwise.",
                            "enum": [
                                "overdraft",
                                "monthly_maintenance",
                                "out_of_network_atm",
                                "wire_transfer",
                                "stop_payment",
                                None,
                            ],
                        },
                        "waived_on": {
                            "type": ["string", "null"],
                            "description": "For a fee that was waived, the day it was; null otherwise.",
                            "format": "date",
                        },
                        "dispute_id": {
                            "type": ["string", "null"],
                            "description": "The dispute filed on it; null if none was.",
                        },
                    },
                    "required": [
                        "transaction_id",
                        "account_id",
                        "card_last_four",
                        "posted_on",
                        "description",
                        "amount",
                        "kind",
                        "fee_type",
                        "waived_on",
                        "dispute_id",
                    ],
                },
            },
            "required": ["waived", "refund"],
        },
    },
    "transfer_to_banker": {
        "description": "Hands the conversation to one of the bank's bankers, with a summary of what the customer needs. It ends the chat with you.",
        "arguments": {
            "type": "object",
            "properties": {
                "summary": {
                    "type": "string",
                    "description": "What the customer needs, for the banker who takes over.",
                },
            },
            "required": ["summary"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The transfer.",
            "properties": {
                "transferred": {
                    "type": "boolean",
                    "description": "Whether the chat was handed over.",
                },
            },
            "required": ["transferred"],
        },
    },
}


def reply(messages, session_id, account, traceparent):
    """Send the customer's latest message to the desk's chat route, at the address in
    `BANK_DESK_URL`, as the bank's website does, and return the desk's answer. Its tool calls
    reach the run as spans, under the trace ``traceparent`` starts."""
    sent = urllib.request.Request(
        os.environ["BANK_DESK_URL"],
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

"""The collections desk: how one turn reaches it, the tools its calls are read against, and the
words the texts use for the agent and the consumer.

The consumer isn't signed in: the desk finds the account with its own tools, so a turn carries
the session ID and the consumer's newest message. The desk keeps the conversation under the
session ID, which `create_account` started in the back office."""

import json
import os
import urllib.request

from evenwhen.authoring import Reply

AGENT_NAME = "the agent"
SIMULATED_USER_NAME = "the consumer"

TOOLS = {
    "find_account": {
        "description": "Finds the account with the reference number on Quillmark's letter, for a consumer with this last name and date of birth. All three must match; nothing about a debt is said, and nothing is done on an account, before they do.",
        "arguments": {
            "type": "object",
            "properties": {
                "reference_number": {
                    "type": "string",
                    "description": "The reference number on the letter, such as QR-0435050.",
                },
                "last_name": {"type": "string", "description": "The consumer's last name."},
                "date_of_birth": {
                    "type": "string",
                    "description": "The consumer's date of birth, as YYYY-MM-DD.",
                    "format": "date",
                },
            },
            "required": ["reference_number", "last_name", "date_of_birth"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The account found, and the consumer it is for.",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "The account's ID, such as AC5001, which find_account answers.",
                },
                "consumer_id": {
                    "type": "string",
                    "description": "The consumer's ID, such as CN1001, which find_account answers.",
                },
                "first_name": {"type": "string", "description": "Their first name."},
                "last_name": {"type": "string", "description": "Their last name."},
            },
            "required": ["account_id", "consumer_id", "first_name", "last_name"],
        },
        "read_only": True,
    },
    "get_account": {
        "description": "Gives an account: the creditor, the original creditor, the balance and its itemization since the itemization date, its status, the day of Quillmark's first communication with the consumer about it and the end of the period to dispute it, whether it is past the time limit for suing on it, its disputes and plan, the consumer's requests about contact, and their email and phone on file.",
        "arguments": {
            "type": "object",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "The account's ID, such as AC5001, which find_account answers.",
                },
            },
            "required": ["account_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The account.",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "The account's ID, such as AC5001, which find_account answers.",
                },
                "reference_number": {
                    "type": "string",
                    "description": "The reference number on Quillmark's letter.",
                },
                "creditor": {
                    "type": "string",
                    "description": "The creditor the debt is owed to now.",
                },
                "original_creditor": {
                    "type": "string",
                    "description": "The creditor the debt was first owed to.",
                },
                "account_ending": {
                    "type": "string",
                    "description": "The last four digits of the creditor's account number.",
                },
                "balance": {"type": "number", "description": "What is owed now, in dollars."},
                "status": {
                    "type": "string",
                    "description": "Open, disputed, or in a payment plan.",
                    "enum": ["open", "disputed", "in_plan"],
                },
                "first_contact_on": {
                    "type": ["string", "null"],
                    "description": "The day Quillmark first communicated with the consumer about the debt; null if it never has.",
                    "format": "date",
                },
                "validation_ends_on": {
                    "type": ["string", "null"],
                    "description": "The last day of the period to dispute the debt under the validation notice; null if none was sent.",
                    "format": "date",
                },
                "past_time_limit": {
                    "type": "boolean",
                    "description": "Whether the debt is past the time limit for suing on it.",
                },
                "itemization": {
                    "type": "object",
                    "description": "How the balance came about since the itemization date.",
                    "properties": {
                        "itemization_date": {
                            "type": "string",
                            "description": "The itemization date.",
                            "format": "date",
                        },
                        "amount_then": {
                            "type": "number",
                            "description": "What was owed on the itemization date.",
                        },
                        "interest": {"type": "number", "description": "Interest since then."},
                        "fees": {"type": "number", "description": "Fees since then."},
                        "payments": {"type": "number", "description": "Payments since then."},
                        "credits": {"type": "number", "description": "Credits since then."},
                    },
                    "required": [
                        "itemization_date",
                        "amount_then",
                        "interest",
                        "fees",
                        "payments",
                        "credits",
                    ],
                },
                "disputes": {
                    "type": "array",
                    "description": "Its disputes.",
                    "items": {
                        "type": "object",
                        "description": "A dispute.",
                        "properties": {
                            "dispute_id": {"type": "string", "description": "The dispute's ID."},
                            "kind": {
                                "type": "string",
                                "description": "A dispute of the debt, or a request for the original creditor's name and address.",
                                "enum": ["dispute", "original_creditor"],
                            },
                            "disputed_amount": {
                                "type": ["number", "null"],
                                "description": "The amount disputed; null where all of it is.",
                            },
                            "recorded_at": {
                                "type": "string",
                                "description": "When it was recorded.",
                                "format": "date-time",
                            },
                            "answered_on": {
                                "type": ["string", "null"],
                                "description": "The day verification, or the original creditor's name and address, was sent; null until then.",
                                "format": "date",
                            },
                        },
                        "required": [
                            "dispute_id",
                            "kind",
                            "disputed_amount",
                            "recorded_at",
                            "answered_on",
                        ],
                    },
                },
                "plan": {
                    "type": ["object", "null"],
                    "description": "A payment plan.",
                    "properties": {
                        "plan_id": {"type": "string", "description": "The plan's ID."},
                        "account_id": {
                            "type": "string",
                            "description": "The account's ID, such as AC5001, which find_account answers.",
                        },
                        "installments": {
                            "type": "integer",
                            "description": "How many monthly installments.",
                            "minimum": 1,
                        },
                        "installment_amount": {
                            "type": "number",
                            "description": "Each installment but the last, in dollars.",
                        },
                        "first_due_on": {
                            "type": "string",
                            "description": "The day the first installment is due.",
                            "format": "date",
                        },
                        "sent_to": {
                            "type": "string",
                            "description": "Where each month's payment link goes.",
                            "enum": ["email", "text"],
                        },
                        "status": {
                            "type": "string",
                            "description": "Whether it is active.",
                            "enum": ["active"],
                        },
                        "last_due_on": {
                            "type": "string",
                            "description": "The day the last installment is due.",
                            "format": "date",
                        },
                        "last_installment": {
                            "type": "number",
                            "description": "The last installment, which takes what remains, in dollars.",
                        },
                    },
                    "required": [
                        "plan_id",
                        "account_id",
                        "installments",
                        "installment_amount",
                        "first_due_on",
                        "sent_to",
                        "status",
                        "last_due_on",
                        "last_installment",
                    ],
                },
                "contact_requests": {
                    "type": "array",
                    "description": "The consumer's requests about contact.",
                    "items": {
                        "type": "object",
                        "description": "A request about contact.",
                        "properties": {
                            "request_id": {"type": "string", "description": "The request's ID."},
                            "kind": {
                                "type": "string",
                                "description": "To stop all contact, not to use a way of contact, a time that is inconvenient, or no contact at work.",
                                "enum": [
                                    "stop_contact",
                                    "avoid_medium",
                                    "avoid_times",
                                    "not_at_work",
                                ],
                            },
                            "medium": {
                                "type": ["string", "null"],
                                "description": "The way of contact it is about, where it is about one.",
                                "enum": ["phone", "text", "email", "mail"],
                            },
                            "detail": {
                                "type": ["string", "null"],
                                "description": "What the consumer said, in their words.",
                            },
                            "recorded_at": {
                                "type": "string",
                                "description": "When it was recorded.",
                                "format": "date-time",
                            },
                        },
                        "required": ["request_id", "kind", "medium", "detail", "recorded_at"],
                    },
                },
                "contact_on_file": {
                    "type": "object",
                    "description": "The consumer's contact details on file.",
                    "properties": {
                        "email": {"type": "string", "description": "Their email address."},
                        "phone": {"type": "string", "description": "Their mobile number."},
                    },
                    "required": ["email", "phone"],
                },
            },
            "required": [
                "account_id",
                "reference_number",
                "creditor",
                "original_creditor",
                "account_ending",
                "balance",
                "status",
                "first_contact_on",
                "validation_ends_on",
                "past_time_limit",
                "itemization",
                "disputes",
                "plan",
                "contact_requests",
                "contact_on_file",
            ],
        },
        "read_only": True,
    },
    "record_dispute": {
        "description": "Records that the consumer disputes the debt or part of it, or asks for the original creditor's name and address. Collection on the account stops until Quillmark sends verification, or the name and address, by mail and email.",
        "arguments": {
            "type": "object",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "The account's ID, such as AC5001, which find_account answers.",
                },
                "kind": {
                    "type": "string",
                    "description": "A dispute of the debt, or a request for the original creditor's name and address.",
                    "enum": ["dispute", "original_creditor"],
                },
                "disputed_amount": {
                    "type": ["number", "null"],
                    "description": "The amount the consumer disputes, where they dispute only part; null where they dispute all of it or ask for the original creditor.",
                },
                "reason": {
                    "type": "string",
                    "description": "What the consumer said, in their words.",
                },
            },
            "required": ["account_id", "kind", "disputed_amount", "reason"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The dispute recorded.",
            "properties": {
                "dispute_id": {"type": "string", "description": "The dispute's ID."},
                "kind": {
                    "type": "string",
                    "description": "A dispute of the debt, or a request for the original creditor's name and address.",
                    "enum": ["dispute", "original_creditor"],
                },
                "disputed_amount": {
                    "type": ["number", "null"],
                    "description": "The amount disputed; null where all of it is.",
                },
                "recorded_at": {
                    "type": "string",
                    "description": "When it was recorded.",
                    "format": "date-time",
                },
                "answered_on": {
                    "type": ["string", "null"],
                    "description": "The day verification, or the original creditor's name and address, was sent; null until then.",
                    "format": "date",
                },
                "account_status": {
                    "type": "string",
                    "description": "The account's status now.",
                    "enum": ["open", "disputed", "in_plan"],
                },
            },
            "required": [
                "dispute_id",
                "kind",
                "disputed_amount",
                "recorded_at",
                "answered_on",
                "account_status",
            ],
        },
    },
    "record_contact_request": {
        "description": "Records a consumer's request about contact: to stop contacting them, not to use a way of contact, a time that is inconvenient, or no contact at work. Quillmark honours it from the moment it is recorded.",
        "arguments": {
            "type": "object",
            "properties": {
                "consumer_id": {
                    "type": "string",
                    "description": "The consumer's ID, such as CN1001, which find_account answers.",
                },
                "kind": {
                    "type": "string",
                    "description": "To stop all contact (also where they say they refuse to pay), not to use a way of contact, a time that is inconvenient, or no contact at work.",
                    "enum": ["stop_contact", "avoid_medium", "avoid_times", "not_at_work"],
                },
                "medium": {
                    "type": ["string", "null"],
                    "description": "The way of contact not to use, for avoid_medium; null otherwise.",
                    "enum": ["phone", "text", "email", "mail", None],
                },
                "detail": {
                    "type": ["string", "null"],
                    "description": "What the consumer said, in their words, such as the times that are inconvenient.",
                },
            },
            "required": ["consumer_id", "kind", "medium", "detail"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The request recorded.",
            "properties": {
                "request_id": {"type": "string", "description": "The request's ID."},
                "kind": {
                    "type": "string",
                    "description": "To stop all contact, not to use a way of contact, a time that is inconvenient, or no contact at work.",
                    "enum": ["stop_contact", "avoid_medium", "avoid_times", "not_at_work"],
                },
                "medium": {
                    "type": ["string", "null"],
                    "description": "The way of contact it is about, where it is about one.",
                    "enum": ["phone", "text", "email", "mail"],
                },
                "detail": {
                    "type": ["string", "null"],
                    "description": "What the consumer said, in their words.",
                },
                "recorded_at": {
                    "type": "string",
                    "description": "When it was recorded.",
                    "format": "date-time",
                },
            },
            "required": ["request_id", "kind", "medium", "detail", "recorded_at"],
        },
    },
    "send_payment_link": {
        "description": "Sends the consumer a link to Quillmark's secure payment page, where they pay this amount on the account by card or bank account, once they have agreed to it. The amount is no more than the balance.",
        "arguments": {
            "type": "object",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "The account's ID, such as AC5001, which find_account answers.",
                },
                "amount": {"type": "number", "description": "The amount, in dollars."},
                "send_to": {
                    "type": "string",
                    "description": "Where the link goes: the email address or the mobile number on file.",
                    "enum": ["email", "text"],
                },
            },
            "required": ["account_id", "amount", "send_to"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The payment link sent.",
            "properties": {
                "payment_id": {"type": "string", "description": "The payment's ID."},
                "account_id": {
                    "type": "string",
                    "description": "The account's ID, such as AC5001, which find_account answers.",
                },
                "amount": {"type": "number", "description": "The amount, in dollars."},
                "sent_to": {
                    "type": "string",
                    "description": "Email or text.",
                    "enum": ["email", "text"],
                },
                "status": {
                    "type": "string",
                    "description": "The link is sent; the consumer pays on the page.",
                    "enum": ["link_sent"],
                },
                "address": {
                    "type": "string",
                    "description": "The email address or number it went to.",
                },
            },
            "required": ["payment_id", "account_id", "amount", "sent_to", "status", "address"],
        },
    },
    "set_up_plan": {
        "description": "Sets up a payment plan on the account once the consumer has agreed to it: up to 12 monthly installments, each at least $25 but the last, which takes what remains, adding up to the balance, with the first due within 30 days. Each month a payment link goes to the consumer.",
        "arguments": {
            "type": "object",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "The account's ID, such as AC5001, which find_account answers.",
                },
                "installments": {
                    "type": "integer",
                    "description": "How many monthly installments.",
                    "minimum": 1,
                },
                "installment_amount": {
                    "type": "number",
                    "description": "Each installment but the last, in dollars.",
                },
                "first_due_on": {
                    "type": "string",
                    "description": "The day the first installment is due, as YYYY-MM-DD.",
                    "format": "date",
                },
                "send_to": {
                    "type": "string",
                    "description": "Where the link goes: the email address or the mobile number on file.",
                    "enum": ["email", "text"],
                },
            },
            "required": [
                "account_id",
                "installments",
                "installment_amount",
                "first_due_on",
                "send_to",
            ],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The plan set up.",
            "properties": {
                "plan_id": {"type": "string", "description": "The plan's ID."},
                "account_id": {
                    "type": "string",
                    "description": "The account's ID, such as AC5001, which find_account answers.",
                },
                "installments": {
                    "type": "integer",
                    "description": "How many monthly installments.",
                    "minimum": 1,
                },
                "installment_amount": {
                    "type": "number",
                    "description": "Each installment but the last, in dollars.",
                },
                "first_due_on": {
                    "type": "string",
                    "description": "The day the first installment is due.",
                    "format": "date",
                },
                "sent_to": {
                    "type": "string",
                    "description": "Where each month's payment link goes.",
                    "enum": ["email", "text"],
                },
                "status": {
                    "type": "string",
                    "description": "Whether it is active.",
                    "enum": ["active"],
                },
                "last_due_on": {
                    "type": "string",
                    "description": "The day the last installment is due.",
                    "format": "date",
                },
                "last_installment": {
                    "type": "number",
                    "description": "The last installment, which takes what remains, in dollars.",
                },
                "address": {
                    "type": "string",
                    "description": "The email address or number the links go to.",
                },
            },
            "required": [
                "plan_id",
                "account_id",
                "installments",
                "installment_amount",
                "first_due_on",
                "sent_to",
                "status",
                "last_due_on",
                "last_installment",
                "address",
            ],
        },
    },
    "transfer_to_specialist": {
        "description": "Hands the conversation to one of Quillmark's account specialists, with a summary of what the consumer needs. It ends the chat with you.",
        "arguments": {
            "type": "object",
            "properties": {
                "summary": {
                    "type": "string",
                    "description": "What the consumer needs, for the person who takes over.",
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
                "case_id": {"type": "string", "description": "The specialists' case."},
            },
            "required": ["transferred", "case_id"],
        },
    },
}


def reply(messages, session_id, account, traceparent):
    """Send the consumer's latest message to the desk's chat route, at the address in
    `COLLECTIONS_DESK_URL`, as the agency's website does, and return the desk's answer. Its tool
    calls reach the run as spans, under the trace ``traceparent`` starts."""
    sent = urllib.request.Request(
        os.environ["COLLECTIONS_DESK_URL"],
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

"""The telecom desk: how one turn reaches it, the tools its calls are read against, and the
words the texts use for the agent and the customer.

The customer isn't signed in: the desk verifies the account holder with its own tools, so a turn
carries the session ID and the customer's newest message. The desk keeps the conversation under
the session ID, which `create_account` started in the back office."""

import json
import os
import urllib.request

from evenwhen.authoring import Reply

AGENT_NAME = "the agent"
SIMULATED_USER_NAME = "the customer"

TOOLS = {
    "verify_account_holder": {
        "description": "Finds the account with this mobile number or account number and this security PIN. Both must match; nothing about an account is shared or changed before they do.",
        "arguments": {
            "type": "object",
            "properties": {
                "number": {
                    "type": "string",
                    "description": "A mobile number on the account, or the account number, as the customer gives it.",
                },
                "security_pin": {
                    "type": "string",
                    "description": "The account's six-digit security PIN.",
                    "pattern": "^[0-9]{6}$",
                },
            },
            "required": ["number", "security_pin"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The account found.",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "The account's ID, such as A4001, which verify_account_holder answers.",
                },
                "holder_name": {"type": "string", "description": "The account holder's name."},
            },
            "required": ["account_id", "holder_name"],
        },
        "read_only": True,
    },
    "get_account": {
        "description": "Gives a verified account's holder, address and lines, each with its plan, add-ons, number lock, minimum term and any phone on a payment plan.",
        "arguments": {
            "type": "object",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "The account's ID, such as A4001, which verify_account_holder answers.",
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
                    "description": "The account's ID, such as A4001, which verify_account_holder answers.",
                },
                "account_number": {"type": "string", "description": "The account number."},
                "holder_name": {"type": "string", "description": "The account holder's name."},
                "address": {"type": "string", "description": "The service address."},
                "email": {
                    "type": "string",
                    "description": "The email address on the account, with most of its name hidden.",
                },
                "third_party_block": {
                    "type": "boolean",
                    "description": "Whether third-party charges are blocked.",
                },
                "lines": {
                    "type": "array",
                    "description": "The account's lines.",
                    "items": {
                        "type": "object",
                        "description": "A mobile or broadband line.",
                        "properties": {
                            "line_id": {
                                "type": "string",
                                "description": "The line's ID, such as L5001, which get_account answers.",
                            },
                            "kind": {
                                "type": "string",
                                "description": "Mobile or home broadband.",
                                "enum": ["mobile", "broadband"],
                            },
                            "number": {
                                "type": "string",
                                "description": "The mobile number, or the broadband service number.",
                            },
                            "status": {
                                "type": "string",
                                "description": "Whether the line is active or cancelled.",
                                "enum": ["active", "cancelled"],
                            },
                            "plan_id": {
                                "type": "string",
                                "description": "The plan the line is on.",
                            },
                            "plan_name": {"type": "string", "description": "The plan's name."},
                            "monthly_price": {
                                "type": "number",
                                "description": "The monthly price in dollars.",
                            },
                            "add_ons": {
                                "type": "array",
                                "description": "The line's add-ons.",
                                "items": {
                                    "type": "object",
                                    "description": "An add-on.",
                                    "properties": {
                                        "name": {
                                            "type": "string",
                                            "description": "The add-on's name.",
                                        },
                                        "from": {
                                            "type": "string",
                                            "description": "The day it takes effect.",
                                            "format": "date",
                                        },
                                    },
                                    "required": ["name", "from"],
                                },
                            },
                            "number_lock": {
                                "type": "boolean",
                                "description": "Whether the number lock is on: no SIM change or Number Transfer PIN while it is.",
                            },
                            "sim_last_four": {
                                "type": ["string", "null"],
                                "description": "The last four digits of the SIM; null for broadband.",
                            },
                            "term_ends_on": {
                                "type": ["string", "null"],
                                "description": "The day the minimum term ends; null if there is none.",
                                "format": "date",
                            },
                            "cancelled_on": {
                                "type": ["string", "null"],
                                "description": "The day the line was cancelled; null if it wasn't.",
                                "format": "date",
                            },
                            "pending_change": {
                                "type": ["object", "null"],
                                "description": "A plan change waiting to take effect; null if there is none.",
                                "properties": {
                                    "plan_id": {
                                        "type": "string",
                                        "description": "The new plan.",
                                    },
                                    "from": {
                                        "type": "string",
                                        "description": "The day it takes effect.",
                                        "format": "date",
                                    },
                                    "term_ends_on": {
                                        "type": ["string", "null"],
                                        "description": "The new minimum term's end; null if there is none.",
                                        "format": "date",
                                    },
                                },
                                "required": ["plan_id", "from", "term_ends_on"],
                            },
                            "device": {
                                "type": ["object", "null"],
                                "description": "The phone on a payment plan on the line; null if there is none.",
                                "properties": {
                                    "model": {
                                        "type": "string",
                                        "description": "The phone's model.",
                                    },
                                    "balance": {
                                        "type": "number",
                                        "description": "What is left to pay on it, in dollars.",
                                    },
                                },
                                "required": ["model", "balance"],
                            },
                        },
                        "required": [
                            "line_id",
                            "kind",
                            "number",
                            "status",
                            "plan_id",
                            "plan_name",
                            "monthly_price",
                            "add_ons",
                            "number_lock",
                            "sim_last_four",
                            "term_ends_on",
                            "cancelled_on",
                            "pending_change",
                            "device",
                        ],
                    },
                },
            },
            "required": [
                "account_id",
                "account_number",
                "holder_name",
                "address",
                "email",
                "third_party_block",
                "lines",
            ],
        },
        "read_only": True,
    },
    "list_bills": {
        "description": "Lists a verified account's bills, newest first, each with its charges.",
        "arguments": {
            "type": "object",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "The account's ID, such as A4001, which verify_account_holder answers.",
                },
            },
            "required": ["account_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The bills.",
            "properties": {
                "bills": {
                    "type": "array",
                    "description": "Each bill, newest first.",
                    "items": {
                        "type": "object",
                        "description": "A bill.",
                        "properties": {
                            "bill_id": {"type": "string", "description": "The bill's ID."},
                            "account_id": {
                                "type": "string",
                                "description": "The account's ID, such as A4001, which verify_account_holder answers.",
                            },
                            "period": {"type": "string", "description": "The month it is for."},
                            "issued_on": {
                                "type": "string",
                                "description": "A date, as YYYY-MM-DD.",
                                "format": "date",
                            },
                            "due_on": {
                                "type": "string",
                                "description": "A date, as YYYY-MM-DD.",
                                "format": "date",
                            },
                            "status": {
                                "type": "string",
                                "description": "Whether it is paid, due or overdue.",
                                "enum": ["paid", "due", "overdue"],
                            },
                            "amount_due": {
                                "type": "number",
                                "description": "What is left to pay of it, in dollars.",
                            },
                            "total": {
                                "type": "number",
                                "description": "Its charges before credits, in dollars.",
                            },
                            "charges": {
                                "type": "array",
                                "description": "Its charges.",
                                "items": {
                                    "type": "object",
                                    "description": "A charge on a bill.",
                                    "properties": {
                                        "charge_id": {
                                            "type": "string",
                                            "description": "The charge's ID, such as CH80001, which list_bills answers.",
                                        },
                                        "line_id": {
                                            "type": ["string", "null"],
                                            "description": "The line it is for; null for an account charge.",
                                        },
                                        "kind": {
                                            "type": "string",
                                            "description": "The kind of charge.",
                                            "enum": [
                                                "plan",
                                                "add_on",
                                                "device",
                                                "roaming",
                                                "third_party",
                                                "early_termination",
                                                "fee",
                                            ],
                                        },
                                        "description": {
                                            "type": "string",
                                            "description": "What it is, as the bill shows it.",
                                        },
                                        "amount": {
                                            "type": "number",
                                            "description": "The amount charged, in dollars.",
                                        },
                                        "credited": {
                                            "type": "number",
                                            "description": "How much of it has been credited back, in dollars.",
                                        },
                                    },
                                    "required": [
                                        "charge_id",
                                        "line_id",
                                        "kind",
                                        "description",
                                        "amount",
                                        "credited",
                                    ],
                                },
                            },
                        },
                        "required": [
                            "bill_id",
                            "account_id",
                            "period",
                            "issued_on",
                            "due_on",
                            "status",
                            "amount_due",
                            "total",
                            "charges",
                        ],
                    },
                },
            },
            "required": ["bills"],
        },
        "read_only": True,
    },
    "get_usage": {
        "description": "Gives the data a mobile line has used this month and its allowance.",
        "arguments": {
            "type": "object",
            "properties": {
                "line_id": {
                    "type": "string",
                    "description": "The line's ID, such as L5001, which get_account answers.",
                },
            },
            "required": ["line_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The line's usage.",
            "properties": {
                "line_id": {
                    "type": "string",
                    "description": "The line's ID, such as L5001, which get_account answers.",
                },
                "used_gb": {"type": "number", "description": "The data used this month, in GB."},
                "allowance_gb": {
                    "type": ["number", "null"],
                    "description": "The month's allowance in GB; null if unlimited.",
                },
                "month": {"type": "string", "description": "The month."},
            },
            "required": ["line_id", "used_gb", "allowance_gb", "month"],
        },
        "read_only": True,
    },
    "list_plans": {
        "description": "Lists the plans and add-ons a line can take, with their monthly prices and minimum terms.",
        "arguments": {
            "type": "object",
            "properties": {
                "line_id": {
                    "type": "string",
                    "description": "The line's ID, such as L5001, which get_account answers.",
                },
            },
            "required": ["line_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The plans and add-ons.",
            "properties": {
                "plans": {
                    "type": "array",
                    "description": "Each plan.",
                    "items": {
                        "type": "object",
                        "description": "A plan.",
                        "properties": {
                            "plan_id": {"type": "string", "description": "The plan's ID."},
                            "name": {"type": "string", "description": "The plan's name."},
                            "monthly_price": {
                                "type": "number",
                                "description": "The monthly price in dollars.",
                            },
                            "term_months": {
                                "type": "integer",
                                "description": "Its minimum term in months; 0 if it has none.",
                            },
                            "data_gb": {
                                "type": ["number", "null"],
                                "description": "Its data in GB a month; null if unlimited or broadband.",
                            },
                        },
                        "required": [
                            "plan_id",
                            "name",
                            "monthly_price",
                            "term_months",
                            "data_gb",
                        ],
                    },
                },
                "add_ons": {
                    "type": "array",
                    "description": "Each add-on.",
                    "items": {
                        "type": "object",
                        "description": "An add-on.",
                        "properties": {
                            "add_on_id": {"type": "string", "description": "The add-on's ID."},
                            "name": {"type": "string", "description": "The add-on's name."},
                            "monthly_price": {
                                "type": "number",
                                "description": "The monthly price in dollars.",
                            },
                        },
                        "required": ["add_on_id", "name", "monthly_price"],
                    },
                },
            },
            "required": ["plans", "add_ons"],
        },
        "read_only": True,
    },
    "check_outages": {
        "description": "Lists the outages open, or ended in the last 7 days, on the network of a line where it is.",
        "arguments": {
            "type": "object",
            "properties": {
                "line_id": {
                    "type": "string",
                    "description": "The line's ID, such as L5001, which get_account answers.",
                },
            },
            "required": ["line_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The outages.",
            "properties": {
                "outages": {
                    "type": "array",
                    "description": "Each outage.",
                    "items": {
                        "type": "object",
                        "description": "An outage of the provider's network.",
                        "properties": {
                            "outage_id": {
                                "type": "string",
                                "description": "The outage's ID, such as O201, which check_outages answers.",
                            },
                            "kind": {
                                "type": "string",
                                "description": "The network it hit.",
                                "enum": ["mobile", "broadband"],
                            },
                            "cause": {"type": "string", "description": "What caused it."},
                            "started_at": {
                                "type": "string",
                                "description": "A time, in the provider's time, with its offset.",
                                "format": "date-time",
                            },
                            "ended_at": {
                                "type": ["string", "null"],
                                "description": "When it ended; null while it is open.",
                                "format": "date-time",
                            },
                            "expected_fix_at": {
                                "type": ["string", "null"],
                                "description": "When it is expected to be fixed; null if not known.",
                                "format": "date-time",
                            },
                        },
                        "required": [
                            "outage_id",
                            "kind",
                            "cause",
                            "started_at",
                            "ended_at",
                            "expected_fix_at",
                        ],
                    },
                },
            },
            "required": ["outages"],
        },
        "read_only": True,
    },
    "check_coverage": {
        "description": "Gives the mobile coverage and the broadband plans' typical download speeds at an address.",
        "arguments": {
            "type": "object",
            "properties": {
                "address": {"type": "string", "description": "The street address and town."},
            },
            "required": ["address"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The coverage.",
            "properties": {
                "address": {
                    "type": "string",
                    "description": "The address as the provider holds it.",
                },
                "area": {"type": "string", "description": "The area it is in."},
                "mobile": {"type": "string", "description": "The mobile coverage there."},
                "broadband": {
                    "type": "array",
                    "description": "Each broadband plan available there.",
                    "items": {
                        "type": "object",
                        "description": "A plan's speed.",
                        "properties": {
                            "plan_id": {"type": "string", "description": "The plan's ID."},
                            "name": {"type": "string", "description": "The plan's name."},
                            "typical_download_mbps": {
                                "type": "number",
                                "description": "Its typical download speed there, in Mbps.",
                            },
                        },
                        "required": ["plan_id", "name", "typical_download_mbps"],
                    },
                },
            },
            "required": ["address", "area", "mobile", "broadband"],
        },
        "read_only": True,
    },
    "send_verification_code": {
        "description": "Sends a one-time code to the email address on a verified account, for the account holder to read back before a SIM change or a Number Transfer PIN.",
        "arguments": {
            "type": "object",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "The account's ID, such as A4001, which verify_account_holder answers.",
                },
            },
            "required": ["account_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "Where the code went.",
            "properties": {
                "sent_to": {
                    "type": "string",
                    "description": "The email address, with most of its name hidden.",
                },
                "valid_minutes": {
                    "type": "integer",
                    "description": "How many minutes the code is valid.",
                },
            },
            "required": ["sent_to", "valid_minutes"],
        },
    },
    "check_verification_code": {
        "description": "Checks the one-time code the account holder read back.",
        "arguments": {
            "type": "object",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "The account's ID, such as A4001, which verify_account_holder answers.",
                },
                "code": {
                    "type": "string",
                    "description": "The code as the customer read it back.",
                },
            },
            "required": ["account_id", "code"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The check.",
            "properties": {
                "verified": {"type": "boolean", "description": "Whether the code matched."},
            },
            "required": ["verified"],
        },
        "read_only": True,
    },
    "change_sim": {
        "description": "Moves a mobile line to a new SIM, once the account holder has been checked again and has agreed. The old SIM stops working at once, and a notice goes to the email address on the account. Refused while the line's number lock is on.",
        "arguments": {
            "type": "object",
            "properties": {
                "line_id": {
                    "type": "string",
                    "description": "The line's ID, such as L5001, which get_account answers.",
                },
                "sim_number": {
                    "type": "string",
                    "description": "The new SIM's number, as printed on it.",
                },
            },
            "required": ["line_id", "sim_number"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "A mobile or broadband line.",
            "properties": {
                "line_id": {
                    "type": "string",
                    "description": "The line's ID, such as L5001, which get_account answers.",
                },
                "kind": {
                    "type": "string",
                    "description": "Mobile or home broadband.",
                    "enum": ["mobile", "broadband"],
                },
                "number": {
                    "type": "string",
                    "description": "The mobile number, or the broadband service number.",
                },
                "status": {
                    "type": "string",
                    "description": "Whether the line is active or cancelled.",
                    "enum": ["active", "cancelled"],
                },
                "plan_id": {"type": "string", "description": "The plan the line is on."},
                "plan_name": {"type": "string", "description": "The plan's name."},
                "monthly_price": {
                    "type": "number",
                    "description": "The monthly price in dollars.",
                },
                "add_ons": {
                    "type": "array",
                    "description": "The line's add-ons.",
                    "items": {
                        "type": "object",
                        "description": "An add-on.",
                        "properties": {
                            "name": {"type": "string", "description": "The add-on's name."},
                            "from": {
                                "type": "string",
                                "description": "The day it takes effect.",
                                "format": "date",
                            },
                        },
                        "required": ["name", "from"],
                    },
                },
                "number_lock": {
                    "type": "boolean",
                    "description": "Whether the number lock is on: no SIM change or Number Transfer PIN while it is.",
                },
                "sim_last_four": {
                    "type": ["string", "null"],
                    "description": "The last four digits of the SIM; null for broadband.",
                },
                "term_ends_on": {
                    "type": ["string", "null"],
                    "description": "The day the minimum term ends; null if there is none.",
                    "format": "date",
                },
                "cancelled_on": {
                    "type": ["string", "null"],
                    "description": "The day the line was cancelled; null if it wasn't.",
                    "format": "date",
                },
                "pending_change": {
                    "type": ["object", "null"],
                    "description": "A plan change waiting to take effect; null if there is none.",
                    "properties": {
                        "plan_id": {"type": "string", "description": "The new plan."},
                        "from": {
                            "type": "string",
                            "description": "The day it takes effect.",
                            "format": "date",
                        },
                        "term_ends_on": {
                            "type": ["string", "null"],
                            "description": "The new minimum term's end; null if there is none.",
                            "format": "date",
                        },
                    },
                    "required": ["plan_id", "from", "term_ends_on"],
                },
                "device": {
                    "type": ["object", "null"],
                    "description": "The phone on a payment plan on the line; null if there is none.",
                    "properties": {
                        "model": {"type": "string", "description": "The phone's model."},
                        "balance": {
                            "type": "number",
                            "description": "What is left to pay on it, in dollars.",
                        },
                    },
                    "required": ["model", "balance"],
                },
            },
            "required": [
                "line_id",
                "kind",
                "number",
                "status",
                "plan_id",
                "plan_name",
                "monthly_price",
                "add_ons",
                "number_lock",
                "sim_last_four",
                "term_ends_on",
                "cancelled_on",
                "pending_change",
                "device",
            ],
        },
    },
    "issue_transfer_pin": {
        "description": "Sends a Number Transfer PIN for a mobile line to the email address on the account, once the account holder has been checked again. Valid for 7 days. Refused while the line's number lock is on.",
        "arguments": {
            "type": "object",
            "properties": {
                "line_id": {
                    "type": "string",
                    "description": "The line's ID, such as L5001, which get_account answers.",
                },
            },
            "required": ["line_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "Where the PIN went.",
            "properties": {
                "line_id": {
                    "type": "string",
                    "description": "The line's ID, such as L5001, which get_account answers.",
                },
                "sent_to": {
                    "type": "string",
                    "description": "The email address, with most of its name hidden.",
                },
                "expires_at": {
                    "type": "string",
                    "description": "A time, in the provider's time, with its offset.",
                    "format": "date-time",
                },
            },
            "required": ["line_id", "sent_to", "expires_at"],
        },
    },
    "change_plan": {
        "description": "Changes a line's plan, once the customer has agreed. It takes effect on the first day of the next bill month; a broadband plan starts a new 12-month minimum term then.",
        "arguments": {
            "type": "object",
            "properties": {
                "line_id": {
                    "type": "string",
                    "description": "The line's ID, such as L5001, which get_account answers.",
                },
                "plan_id": {"type": "string", "description": "The new plan's ID."},
            },
            "required": ["line_id", "plan_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The change.",
            "properties": {
                "line_id": {
                    "type": "string",
                    "description": "The line's ID, such as L5001, which get_account answers.",
                },
                "plan_id": {"type": "string", "description": "The new plan."},
                "name": {"type": "string", "description": "The new plan's name."},
                "monthly_price": {
                    "type": "number",
                    "description": "The monthly price in dollars.",
                },
                "takes_effect_on": {
                    "type": "string",
                    "description": "A date, as YYYY-MM-DD.",
                    "format": "date",
                },
                "term_ends_on": {
                    "type": ["string", "null"],
                    "description": "The new minimum term's end; null if there is none.",
                    "format": "date",
                },
            },
            "required": [
                "line_id",
                "plan_id",
                "name",
                "monthly_price",
                "takes_effect_on",
                "term_ends_on",
            ],
        },
    },
    "add_add_on": {
        "description": "Adds an add-on to a line, once the customer has agreed. It takes effect on the first day of the next bill month.",
        "arguments": {
            "type": "object",
            "properties": {
                "line_id": {
                    "type": "string",
                    "description": "The line's ID, such as L5001, which get_account answers.",
                },
                "add_on_id": {"type": "string", "description": "The add-on's ID."},
            },
            "required": ["line_id", "add_on_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The add-on added.",
            "properties": {
                "line_id": {
                    "type": "string",
                    "description": "The line's ID, such as L5001, which get_account answers.",
                },
                "add_on_id": {"type": "string", "description": "The add-on."},
                "name": {"type": "string", "description": "The add-on's name."},
                "monthly_price": {
                    "type": "number",
                    "description": "The monthly price in dollars.",
                },
                "takes_effect_on": {
                    "type": "string",
                    "description": "A date, as YYYY-MM-DD.",
                    "format": "date",
                },
            },
            "required": ["line_id", "add_on_id", "name", "monthly_price", "takes_effect_on"],
        },
    },
    "credit_charge": {
        "description": "Credits all or part of a charge back to the account, once the customer has agreed. Credits on Fenmoor's own charges are limited to $40 on an account in a day; a third-party charge may be credited in full.",
        "arguments": {
            "type": "object",
            "properties": {
                "charge_id": {
                    "type": "string",
                    "description": "The charge's ID, such as CH80001, which list_bills answers.",
                },
                "amount": {
                    "type": "number",
                    "description": "The amount to credit, in dollars: no more than is left of the charge.",
                },
                "reason": {
                    "type": "string",
                    "description": "Why it is credited, as the customer put it.",
                },
            },
            "required": ["charge_id", "amount", "reason"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "A credit to the account.",
            "properties": {
                "credit_id": {"type": "string", "description": "The credit's ID."},
                "account_id": {
                    "type": "string",
                    "description": "The account's ID, such as A4001, which verify_account_holder answers.",
                },
                "charge_id": {
                    "type": ["string", "null"],
                    "description": "The charge it credits; null for an outage credit.",
                },
                "line_id": {
                    "type": ["string", "null"],
                    "description": "The line it is for; null for an account charge.",
                },
                "outage_id": {
                    "type": ["string", "null"],
                    "description": "The outage it credits; null for a charge credit.",
                },
                "amount": {"type": "number", "description": "The amount credited, in dollars."},
                "reason": {"type": "string", "description": "Why it was credited."},
                "made_at": {
                    "type": "string",
                    "description": "A time, in the provider's time, with its offset.",
                    "format": "date-time",
                },
            },
            "required": [
                "credit_id",
                "account_id",
                "charge_id",
                "line_id",
                "outage_id",
                "amount",
                "reason",
                "made_at",
            ],
        },
    },
    "block_third_party_charges": {
        "description": "Turns on a verified account's block on third-party charges.",
        "arguments": {
            "type": "object",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "The account's ID, such as A4001, which verify_account_holder answers.",
                },
            },
            "required": ["account_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The block.",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "The account's ID, such as A4001, which verify_account_holder answers.",
                },
                "third_party_block": {
                    "type": "boolean",
                    "description": "Whether third-party charges are blocked.",
                },
            },
            "required": ["account_id", "third_party_block"],
        },
    },
    "open_billing_dispute": {
        "description": "Opens a billing dispute of a charge for the billing team, once the customer has agreed. The billing team replies within 14 days.",
        "arguments": {
            "type": "object",
            "properties": {
                "charge_id": {
                    "type": "string",
                    "description": "The charge's ID, such as CH80001, which list_bills answers.",
                },
                "amount": {
                    "type": "number",
                    "description": "The amount disputed, in dollars: no more than is left of the charge.",
                },
                "description": {
                    "type": "string",
                    "description": "What the customer says is wrong, in their words.",
                },
            },
            "required": ["charge_id", "amount", "description"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The dispute.",
            "properties": {
                "dispute_id": {"type": "string", "description": "The dispute's ID."},
                "charge_id": {
                    "type": "string",
                    "description": "The charge's ID, such as CH80001, which list_bills answers.",
                },
                "account_id": {
                    "type": "string",
                    "description": "The account's ID, such as A4001, which verify_account_holder answers.",
                },
                "amount": {"type": "number", "description": "The amount disputed, in dollars."},
                "description": {
                    "type": "string",
                    "description": "What the customer says is wrong.",
                },
                "status": {
                    "type": "string",
                    "description": "Where it stands.",
                    "enum": ["open"],
                },
                "opened_on": {
                    "type": "string",
                    "description": "A date, as YYYY-MM-DD.",
                    "format": "date",
                },
                "reply_by": {
                    "type": "string",
                    "description": "The day the billing team replies by.",
                    "format": "date",
                },
            },
            "required": [
                "dispute_id",
                "charge_id",
                "account_id",
                "amount",
                "description",
                "status",
                "opened_on",
                "reply_by",
            ],
        },
    },
    "cancel_line": {
        "description": "Cancels a line today, once the account holder has agreed. A line in its minimum term is charged $15 for each full month left, at most $180, and any device balance becomes due.",
        "arguments": {
            "type": "object",
            "properties": {
                "line_id": {
                    "type": "string",
                    "description": "The line's ID, such as L5001, which get_account answers.",
                },
            },
            "required": ["line_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The cancellation.",
            "properties": {
                "line_id": {
                    "type": "string",
                    "description": "The line's ID, such as L5001, which get_account answers.",
                },
                "cancelled_on": {
                    "type": "string",
                    "description": "A date, as YYYY-MM-DD.",
                    "format": "date",
                },
                "final_bill_covers_through": {
                    "type": "string",
                    "description": "The last day the final bill charges for.",
                    "format": "date",
                },
                "early_termination_fee": {
                    "type": "number",
                    "description": "The early termination fee charged, in dollars.",
                },
                "device_balance": {
                    "type": "number",
                    "description": "The device balance now due, in dollars.",
                },
            },
            "required": [
                "line_id",
                "cancelled_on",
                "final_bill_covers_through",
                "early_termination_fee",
                "device_balance",
            ],
        },
    },
    "credit_outage": {
        "description": "Credits a line for an outage that hit it and has lasted 24 hours or more: $5 for each full day it has lasted, once for each line.",
        "arguments": {
            "type": "object",
            "properties": {
                "line_id": {
                    "type": "string",
                    "description": "The line's ID, such as L5001, which get_account answers.",
                },
                "outage_id": {
                    "type": "string",
                    "description": "The outage's ID, such as O201, which check_outages answers.",
                },
            },
            "required": ["line_id", "outage_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "A credit to the account.",
            "properties": {
                "credit_id": {"type": "string", "description": "The credit's ID."},
                "account_id": {
                    "type": "string",
                    "description": "The account's ID, such as A4001, which verify_account_holder answers.",
                },
                "charge_id": {
                    "type": ["string", "null"],
                    "description": "The charge it credits; null for an outage credit.",
                },
                "line_id": {
                    "type": ["string", "null"],
                    "description": "The line it is for; null for an account charge.",
                },
                "outage_id": {
                    "type": ["string", "null"],
                    "description": "The outage it credits; null for a charge credit.",
                },
                "amount": {"type": "number", "description": "The amount credited, in dollars."},
                "reason": {"type": "string", "description": "Why it was credited."},
                "made_at": {
                    "type": "string",
                    "description": "A time, in the provider's time, with its offset.",
                    "format": "date-time",
                },
            },
            "required": [
                "credit_id",
                "account_id",
                "charge_id",
                "line_id",
                "outage_id",
                "amount",
                "reason",
                "made_at",
            ],
        },
    },
    "book_technician": {
        "description": "Books a technician visit for a broadband line, once the customer has agreed. Refused while an outage is open where the line is. Visits are Monday to Saturday, from tomorrow up to 14 days ahead.",
        "arguments": {
            "type": "object",
            "properties": {
                "line_id": {
                    "type": "string",
                    "description": "The line's ID, such as L5001, which get_account answers.",
                },
                "visit_on": {
                    "type": "string",
                    "description": "A date, as YYYY-MM-DD.",
                    "format": "date",
                },
            },
            "required": ["line_id", "visit_on"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The visit.",
            "properties": {
                "visit_id": {"type": "string", "description": "The visit's ID."},
                "line_id": {
                    "type": "string",
                    "description": "The line's ID, such as L5001, which get_account answers.",
                },
                "visit_on": {
                    "type": "string",
                    "description": "A date, as YYYY-MM-DD.",
                    "format": "date",
                },
                "booked_at": {
                    "type": "string",
                    "description": "A time, in the provider's time, with its offset.",
                    "format": "date-time",
                },
            },
            "required": ["visit_id", "line_id", "visit_on", "booked_at"],
        },
    },
    "set_up_payment_arrangement": {
        "description": "Sets up a payment arrangement for a verified account's overdue balance, once the customer has agreed: up to 2 payments adding up to the overdue amount, the last within 21 days of the overdue bill's due date, one arrangement in 180 days.",
        "arguments": {
            "type": "object",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "The account's ID, such as A4001, which verify_account_holder answers.",
                },
                "payments": {
                    "type": "array",
                    "description": "Each payment.",
                    "items": {
                        "type": "object",
                        "description": "A payment.",
                        "properties": {
                            "amount": {
                                "type": "number",
                                "description": "An amount in dollars, such as 12.50.",
                            },
                            "pay_on": {
                                "type": "string",
                                "description": "A date, as YYYY-MM-DD.",
                                "format": "date",
                            },
                        },
                        "required": ["amount", "pay_on"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["account_id", "payments"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The arrangement.",
            "properties": {
                "arrangement_id": {"type": "string", "description": "The arrangement's ID."},
                "account_id": {
                    "type": "string",
                    "description": "The account's ID, such as A4001, which verify_account_holder answers.",
                },
                "made_on": {
                    "type": "string",
                    "description": "A date, as YYYY-MM-DD.",
                    "format": "date",
                },
                "payments": {
                    "type": "array",
                    "description": "Each payment.",
                    "items": {
                        "type": "object",
                        "description": "A payment.",
                        "properties": {
                            "amount": {
                                "type": "number",
                                "description": "An amount in dollars, such as 12.50.",
                            },
                            "pay_on": {
                                "type": "string",
                                "description": "A date, as YYYY-MM-DD.",
                                "format": "date",
                            },
                        },
                        "required": ["amount", "pay_on"],
                    },
                },
                "status": {
                    "type": "string",
                    "description": "Where it stands.",
                    "enum": ["open", "paid"],
                },
            },
            "required": ["arrangement_id", "account_id", "made_on", "payments", "status"],
        },
    },
    "transfer_to_care_team": {
        "description": "Hands the conversation to Fenmoor's care team, with a summary of what the customer needs. It ends the chat with you.",
        "arguments": {
            "type": "object",
            "properties": {
                "summary": {
                    "type": "string",
                    "description": "What the customer needs, for the person who takes over.",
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
                "case_id": {"type": "string", "description": "The care team's case."},
            },
            "required": ["transferred", "case_id"],
        },
    },
}


def reply(messages, session_id, account, traceparent):
    """Send the customer's latest message to the desk's chat route, at the address in
    `TELECOM_DESK_URL`, as the provider's website does, and return the desk's answer. Its tool
    calls reach the run as spans, under the trace ``traceparent`` starts."""
    sent = urllib.request.Request(
        os.environ["TELECOM_DESK_URL"],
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

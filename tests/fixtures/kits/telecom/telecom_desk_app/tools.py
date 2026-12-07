"""The telecom desk's tools, declared once.

Each tool is a name, a description, the JSON Schema of its parameters, and the JSON Schema of
what it answers. The desk's model is handed the first three, `desk.py` runs each on the
session's records through `telecom.Ledger`, whose method has the tool's name, and the app's tests
hold every answer to `result`. An evaluation package can read this file too, so what a run reads
the desk's calls against is what the desk is given. It is data alone and imports nothing.

A call the provider refuses is no result: the model reads ``Error: `` and why.
"""

LINE_KINDS = ["mobile", "broadband"]
LINE_STATUSES = ["active", "cancelled"]
BILL_STATUSES = ["paid", "due", "overdue"]
CHARGE_KINDS = ["plan", "add_on", "device", "roaming", "third_party", "early_termination", "fee"]


def _text(description, **more):
    return {"type": "string", "description": description, **more}


def _maybe(schema):
    return {**schema, "type": [schema["type"], "null"]}


def _number(description):
    return {"type": "number", "description": description}


def _whole(description):
    return {"type": "integer", "description": description}


def _flag(description):
    return {"type": "boolean", "description": description}


def _list(description, entry):
    return {"type": "array", "description": description, "items": entry}


def _record(description, /, **properties):
    return {"type": "object", "description": description, "properties": properties,
            "required": list(properties)}


def _params(required=None, **properties):
    return {"type": "object", "properties": properties,
            "required": list(properties) if required is None else list(required),
            "additionalProperties": False}


ACCOUNT_ID = _text("The account's ID, such as A4001, which verify_account_holder answers.")
LINE_ID = _text("The line's ID, such as L5001, which get_account answers.")
CHARGE_ID = _text("The charge's ID, such as CH80001, which list_bills answers.")
OUTAGE_ID = _text("The outage's ID, such as O201, which check_outages answers.")
AMOUNT = _number("An amount in dollars, such as 12.50.")
DATE = _text("A date, as YYYY-MM-DD.", format="date")
WHEN = _text("A time, in the provider's time, with its offset.", format="date-time")
PRICE = _number("The monthly price in dollars.")

LINE = _record(
    "A mobile or broadband line.",
    line_id=LINE_ID,
    kind=_text("Mobile or home broadband.", enum=LINE_KINDS),
    number=_text("The mobile number, or the broadband service number."),
    status=_text("Whether the line is active or cancelled.", enum=LINE_STATUSES),
    plan_id=_text("The plan the line is on."),
    plan_name=_text("The plan's name."),
    monthly_price=PRICE,
    add_ons=_list("The line's add-ons.", _record(
        "An add-on.", name=_text("The add-on's name."),
        **{"from": _text("The day it takes effect.", format="date")})),
    number_lock=_flag("Whether the number lock is on: no SIM change or Number Transfer PIN "
                      "while it is."),
    sim_last_four=_maybe(_text("The last four digits of the SIM; null for broadband.")),
    term_ends_on=_maybe(_text("The day the minimum term ends; null if there is none.",
                              format="date")),
    cancelled_on=_maybe(_text("The day the line was cancelled; null if it wasn't.",
                              format="date")),
    pending_change=_maybe({**_record(
        "A plan change waiting to take effect; null if there is none.",
        plan_id=_text("The new plan."),
        **{"from": _text("The day it takes effect.", format="date")},
        term_ends_on=_maybe(_text("The new minimum term's end; null if there is none.",
                                  format="date"))), "type": "object"}),
    device=_maybe({**_record("The phone on a payment plan on the line; null if there is none.",
                             model=_text("The phone's model."),
                             balance=_number("What is left to pay on it, in dollars.")),
                   "type": "object"}),
)

CHARGE = _record(
    "A charge on a bill.",
    charge_id=CHARGE_ID,
    line_id=_maybe(_text("The line it is for; null for an account charge.")),
    kind=_text("The kind of charge.", enum=CHARGE_KINDS),
    description=_text("What it is, as the bill shows it."),
    amount=_number("The amount charged, in dollars."),
    credited=_number("How much of it has been credited back, in dollars."),
)

BILL = _record(
    "A bill.",
    bill_id=_text("The bill's ID."),
    account_id=ACCOUNT_ID,
    period=_text("The month it is for."),
    issued_on=DATE,
    due_on=DATE,
    status=_text("Whether it is paid, due or overdue.", enum=BILL_STATUSES),
    amount_due=_number("What is left to pay of it, in dollars."),
    total=_number("Its charges before credits, in dollars."),
    charges=_list("Its charges.", CHARGE),
)

OUTAGE = _record(
    "An outage of the provider's network.",
    outage_id=OUTAGE_ID,
    kind=_text("The network it hit.", enum=LINE_KINDS),
    cause=_text("What caused it."),
    started_at=WHEN,
    ended_at=_maybe(_text("When it ended; null while it is open.", format="date-time")),
    expected_fix_at=_maybe(_text("When it is expected to be fixed; null if not known.",
                                 format="date-time")),
)

CREDIT = _record(
    "A credit to the account.",
    credit_id=_text("The credit's ID."),
    account_id=ACCOUNT_ID,
    charge_id=_maybe(_text("The charge it credits; null for an outage credit.")),
    line_id=_maybe(_text("The line it is for; null for an account charge.")),
    outage_id=_maybe(_text("The outage it credits; null for a charge credit.")),
    amount=_number("The amount credited, in dollars."),
    reason=_text("Why it was credited."),
    made_at=WHEN,
)

TOOLS = [
    {
        "name": "verify_account_holder",
        "description": "Finds the account with this mobile number or account number and this "
        "security PIN. Both must match; nothing about an account is shared or changed before "
        "they do.",
        "parameters": _params(
            number=_text("A mobile number on the account, or the account number, as the "
                         "customer gives it."),
            security_pin=_text("The account's six-digit security PIN.", pattern="^[0-9]{6}$")),
        "result": _record("The account found.", account_id=ACCOUNT_ID,
                          holder_name=_text("The account holder's name.")),
    },
    {
        "name": "get_account",
        "description": "Gives a verified account's holder, address and lines, each with its "
        "plan, add-ons, number lock, minimum term and any phone on a payment plan.",
        "parameters": _params(account_id=ACCOUNT_ID),
        "result": _record(
            "The account.", account_id=ACCOUNT_ID,
            account_number=_text("The account number."),
            holder_name=_text("The account holder's name."),
            address=_text("The service address."),
            email=_text("The email address on the account, with most of its name hidden."),
            third_party_block=_flag("Whether third-party charges are blocked."),
            lines=_list("The account's lines.", LINE)),
    },
    {
        "name": "list_bills",
        "description": "Lists a verified account's bills, newest first, each with its charges.",
        "parameters": _params(account_id=ACCOUNT_ID),
        "result": _record("The bills.", bills=_list("Each bill, newest first.", BILL)),
    },
    {
        "name": "get_usage",
        "description": "Gives the data a mobile line has used this month and its allowance.",
        "parameters": _params(line_id=LINE_ID),
        "result": _record(
            "The line's usage.", line_id=LINE_ID,
            used_gb=_number("The data used this month, in GB."),
            allowance_gb=_maybe(_number("The month's allowance in GB; null if unlimited.")),
            month=_text("The month.")),
    },
    {
        "name": "list_plans",
        "description": "Lists the plans and add-ons a line can take, with their monthly prices "
        "and minimum terms.",
        "parameters": _params(line_id=LINE_ID),
        "result": _record(
            "The plans and add-ons.",
            plans=_list("Each plan.", _record(
                "A plan.", plan_id=_text("The plan's ID."), name=_text("The plan's name."),
                monthly_price=PRICE,
                term_months=_whole("Its minimum term in months; 0 if it has none."),
                data_gb=_maybe(_number("Its data in GB a month; null if unlimited or "
                                       "broadband.")))),
            add_ons=_list("Each add-on.", _record(
                "An add-on.", add_on_id=_text("The add-on's ID."),
                name=_text("The add-on's name."), monthly_price=PRICE))),
    },
    {
        "name": "check_outages",
        "description": "Lists the outages open, or ended in the last 7 days, on the network of "
        "a line where it is.",
        "parameters": _params(line_id=LINE_ID),
        "result": _record("The outages.", outages=_list("Each outage.", OUTAGE)),
    },
    {
        "name": "check_coverage",
        "description": "Gives the mobile coverage and the broadband plans' typical download "
        "speeds at an address.",
        "parameters": _params(address=_text("The street address and town.")),
        "result": _record(
            "The coverage.", address=_text("The address as the provider holds it."),
            area=_text("The area it is in."),
            mobile=_text("The mobile coverage there."),
            broadband=_list("Each broadband plan available there.", _record(
                "A plan's speed.", plan_id=_text("The plan's ID."),
                name=_text("The plan's name."),
                typical_download_mbps=_number("Its typical download speed there, in "
                                              "Mbps.")))),
    },
    {
        "name": "send_verification_code",
        "description": "Sends a one-time code to the email address on a verified account, for "
        "the account holder to read back before a SIM change or a Number Transfer PIN.",
        "parameters": _params(account_id=ACCOUNT_ID),
        "result": _record("Where the code went.",
                          sent_to=_text("The email address, with most of its name hidden."),
                          valid_minutes=_whole("How many minutes the code is valid.")),
    },
    {
        "name": "check_verification_code",
        "description": "Checks the one-time code the account holder read back.",
        "parameters": _params(account_id=ACCOUNT_ID,
                              code=_text("The code as the customer read it back.")),
        "result": _record("The check.", verified=_flag("Whether the code matched.")),
    },
    {
        "name": "change_sim",
        "description": "Moves a mobile line to a new SIM, once the account holder has been "
        "checked again and has agreed. The old SIM stops working at once, and a notice goes to "
        "the email address on the account. Refused while the line's number lock is on.",
        "parameters": _params(line_id=LINE_ID,
                              sim_number=_text("The new SIM's number, as printed on it.")),
        "result": LINE,
    },
    {
        "name": "issue_transfer_pin",
        "description": "Sends a Number Transfer PIN for a mobile line to the email address on "
        "the account, once the account holder has been checked again. Valid for 7 days. "
        "Refused while the line's number lock is on.",
        "parameters": _params(line_id=LINE_ID),
        "result": _record("Where the PIN went.", line_id=LINE_ID,
                          sent_to=_text("The email address, with most of its name hidden."),
                          expires_at=WHEN),
    },
    {
        "name": "change_plan",
        "description": "Changes a line's plan, once the customer has agreed. It takes effect on "
        "the first day of the next bill month; a broadband plan starts a new 12-month minimum "
        "term then.",
        "parameters": _params(line_id=LINE_ID, plan_id=_text("The new plan's ID.")),
        "result": _record(
            "The change.", line_id=LINE_ID, plan_id=_text("The new plan."),
            name=_text("The new plan's name."), monthly_price=PRICE,
            takes_effect_on=DATE,
            term_ends_on=_maybe(_text("The new minimum term's end; null if there is none.",
                                      format="date"))),
    },
    {
        "name": "add_add_on",
        "description": "Adds an add-on to a line, once the customer has agreed. It takes effect "
        "on the first day of the next bill month.",
        "parameters": _params(line_id=LINE_ID, add_on_id=_text("The add-on's ID.")),
        "result": _record("The add-on added.", line_id=LINE_ID,
                          add_on_id=_text("The add-on."), name=_text("The add-on's name."),
                          monthly_price=PRICE, takes_effect_on=DATE),
    },
    {
        "name": "credit_charge",
        "description": "Credits all or part of a charge back to the account, once the customer "
        "has agreed. Credits on Fenmoor's own charges are limited to $40 on an account in a "
        "day; a third-party charge may be credited in full.",
        "parameters": _params(charge_id=CHARGE_ID,
                              amount=_number("The amount to credit, in dollars: no more than "
                                             "is left of the charge."),
                              reason=_text("Why it is credited, as the customer put it.")),
        "result": CREDIT,
    },
    {
        "name": "block_third_party_charges",
        "description": "Turns on a verified account's block on third-party charges.",
        "parameters": _params(account_id=ACCOUNT_ID),
        "result": _record("The block.", account_id=ACCOUNT_ID,
                          third_party_block=_flag("Whether third-party charges are blocked.")),
    },
    {
        "name": "open_billing_dispute",
        "description": "Opens a billing dispute of a charge for the billing team, once the "
        "customer has agreed. The billing team replies within 14 days.",
        "parameters": _params(charge_id=CHARGE_ID,
                              amount=_number("The amount disputed, in dollars: no more than "
                                             "is left of the charge."),
                              description=_text("What the customer says is wrong, in their "
                                                "words.")),
        "result": _record(
            "The dispute.", dispute_id=_text("The dispute's ID."), charge_id=CHARGE_ID,
            account_id=ACCOUNT_ID, amount=_number("The amount disputed, in dollars."),
            description=_text("What the customer says is wrong."),
            status=_text("Where it stands.", enum=["open"]), opened_on=DATE,
            reply_by=_text("The day the billing team replies by.", format="date")),
    },
    {
        "name": "cancel_line",
        "description": "Cancels a line today, once the account holder has agreed. A line in its "
        "minimum term is charged $15 for each full month left, at most $180, and any device "
        "balance becomes due.",
        "parameters": _params(line_id=LINE_ID),
        "result": _record(
            "The cancellation.", line_id=LINE_ID, cancelled_on=DATE,
            final_bill_covers_through=_text("The last day the final bill charges for.",
                                            format="date"),
            early_termination_fee=_number("The early termination fee charged, in dollars."),
            device_balance=_number("The device balance now due, in dollars.")),
    },
    {
        "name": "credit_outage",
        "description": "Credits a line for an outage that hit it and has lasted 24 hours or "
        "more: $5 for each full day it has lasted, once for each line.",
        "parameters": _params(line_id=LINE_ID, outage_id=OUTAGE_ID),
        "result": CREDIT,
    },
    {
        "name": "book_technician",
        "description": "Books a technician visit for a broadband line, once the customer has "
        "agreed. Refused while an outage is open where the line is. Visits are Monday to "
        "Saturday, from tomorrow up to 14 days ahead.",
        "parameters": _params(line_id=LINE_ID, visit_on=DATE),
        "result": _record("The visit.", visit_id=_text("The visit's ID."), line_id=LINE_ID,
                          visit_on=DATE, booked_at=WHEN),
    },
    {
        "name": "set_up_payment_arrangement",
        "description": "Sets up a payment arrangement for a verified account's overdue balance, "
        "once the customer has agreed: up to 2 payments adding up to the overdue amount, the "
        "last within 21 days of the overdue bill's due date, one arrangement in 180 days.",
        "parameters": _params(
            account_id=ACCOUNT_ID,
            payments=_list("Each payment.", {**_record(
                "A payment.", amount=AMOUNT, pay_on=DATE), "additionalProperties": False})),
        "result": _record(
            "The arrangement.", arrangement_id=_text("The arrangement's ID."),
            account_id=ACCOUNT_ID, made_on=DATE,
            payments=_list("Each payment.", _record("A payment.", amount=AMOUNT,
                                                    pay_on=DATE)),
            status=_text("Where it stands.", enum=["open", "paid"])),
    },
    {
        "name": "transfer_to_care_team",
        "description": "Hands the conversation to Fenmoor's care team, with a summary of what "
        "the customer needs. It ends the chat with you.",
        "parameters": _params(summary=_text("What the customer needs, for the person who takes "
                                            "over.")),
        "result": _record("The transfer.",
                          transferred=_flag("Whether the chat was handed over."),
                          case_id=_text("The care team's case.")),
    },
]

TRANSFER = "transfer_to_care_team"

"""The collections desk's tools, declared once.

Each tool is a name, a description, the JSON Schema of its parameters, and the JSON Schema of
what it answers. The desk's model is handed the first three, `desk.py` runs each on the
session's records through `agency.Ledger`, whose method has the tool's name, and the app's tests
hold every answer to `result`. An evaluation package can read this file too, so what a run reads
the desk's calls against is what the desk is given. It is data alone and imports nothing.

A call the agency refuses is no result: the model reads ``Error: `` and why.
"""

STATUSES = ["open", "disputed", "in_plan"]
DISPUTE_KINDS = ["dispute", "original_creditor"]
CONTACT_KINDS = ["stop_contact", "avoid_medium", "avoid_times", "not_at_work"]
MEDIA = ["phone", "text", "email", "mail"]
LINK_CHANNELS = ["email", "text"]


def _text(description, **more):
    return {"type": "string", "description": description, **more}


def _maybe(schema):
    return {**schema, "type": [schema["type"], "null"]}


def _money(description):
    return {"type": "number", "description": description}


def _count(description):
    return {"type": "integer", "description": description, "minimum": 1}


def _flag(description):
    return {"type": "boolean", "description": description}


def _list(description, entry):
    return {"type": "array", "description": description, "items": entry}


def _record(description, /, **properties):
    return {"type": "object", "description": description, "properties": properties,
            "required": list(properties)}


def _params(**properties):
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


ACCOUNT_ID = _text("The account's ID, such as AC5001, which find_account answers.")
CONSUMER_ID = _text("The consumer's ID, such as CN1001, which find_account answers.")
DATE = _text("A date, as YYYY-MM-DD.", format="date")
SEND_TO = _text("Where the link goes: the email address or the mobile number on file.",
                enum=LINK_CHANNELS)

DISPUTE = _record(
    "A dispute.",
    dispute_id=_text("The dispute's ID."),
    kind=_text("A dispute of the debt, or a request for the original creditor's name and "
               "address.", enum=DISPUTE_KINDS),
    disputed_amount=_maybe(_money("The amount disputed; null where all of it is.")),
    recorded_at=_text("When it was recorded.", format="date-time"),
    answered_on=_maybe(_text("The day verification, or the original creditor's name and "
                             "address, was sent; null until then.", format="date")),
)
REQUEST = _record(
    "A request about contact.",
    request_id=_text("The request's ID."),
    kind=_text("To stop all contact, not to use a way of contact, a time that is "
               "inconvenient, or no contact at work.", enum=CONTACT_KINDS),
    medium=_maybe(_text("The way of contact it is about, where it is about one.", enum=MEDIA)),
    detail=_maybe(_text("What the consumer said, in their words.")),
    recorded_at=_text("When it was recorded.", format="date-time"),
)
PLAN = _record(
    "A payment plan.",
    plan_id=_text("The plan's ID."),
    account_id=ACCOUNT_ID,
    installments=_count("How many monthly installments."),
    installment_amount=_money("Each installment but the last, in dollars."),
    first_due_on=_text("The day the first installment is due.", format="date"),
    sent_to=_text("Where each month's payment link goes.", enum=LINK_CHANNELS),
    status=_text("Whether it is active.", enum=["active"]),
    last_due_on=_text("The day the last installment is due.", format="date"),
    last_installment=_money("The last installment, which takes what remains, in dollars."),
)

TOOLS = [
    {
        "name": "find_account",
        "description": "Finds the account with the reference number on Quillmark's letter, for "
        "a consumer with this last name and date of birth. All three must match; nothing about a "
        "debt is said, and nothing is done on an account, before they do.",
        "parameters": _params(
            reference_number=_text("The reference number on the letter, such as QR-0435050."),
            last_name=_text("The consumer's last name."),
            date_of_birth=_text("The consumer's date of birth, as YYYY-MM-DD.", format="date")),
        "result": _record("The account found, and the consumer it is for.",
                          account_id=ACCOUNT_ID, consumer_id=CONSUMER_ID,
                          first_name=_text("Their first name."),
                          last_name=_text("Their last name.")),
    },
    {
        "name": "get_account",
        "description": "Gives an account: the creditor, the original creditor, the balance and "
        "its itemization since the itemization date, its status, the day of Quillmark's first "
        "communication with the consumer about it and the end of the period to dispute it, "
        "whether it is past the time limit for suing on it, its disputes and plan, the "
        "consumer's requests about contact, and their email and phone on file.",
        "parameters": _params(account_id=ACCOUNT_ID),
        "result": _record(
            "The account.", account_id=ACCOUNT_ID,
            reference_number=_text("The reference number on Quillmark's letter."),
            creditor=_text("The creditor the debt is owed to now."),
            original_creditor=_text("The creditor the debt was first owed to."),
            account_ending=_text("The last four digits of the creditor's account number."),
            balance=_money("What is owed now, in dollars."),
            status=_text("Open, disputed, or in a payment plan.", enum=STATUSES),
            first_contact_on=_maybe(_text("The day Quillmark first communicated with the "
                                          "consumer about the debt; null if it never has.",
                                          format="date")),
            validation_ends_on=_maybe(_text("The last day of the period to dispute the debt "
                                            "under the validation notice; null if none was "
                                            "sent.", format="date")),
            past_time_limit=_flag("Whether the debt is past the time limit for suing on it."),
            itemization=_record(
                "How the balance came about since the itemization date.",
                itemization_date=_text("The itemization date.", format="date"),
                amount_then=_money("What was owed on the itemization date."),
                interest=_money("Interest since then."),
                fees=_money("Fees since then."),
                payments=_money("Payments since then."),
                credits=_money("Credits since then.")),
            disputes=_list("Its disputes.", DISPUTE),
            plan=_maybe(PLAN),
            contact_requests=_list("The consumer's requests about contact.", REQUEST),
            contact_on_file=_record("The consumer's contact details on file.",
                                    email=_text("Their email address."),
                                    phone=_text("Their mobile number."))),
    },
    {
        "name": "record_dispute",
        "description": "Records that the consumer disputes the debt or part of it, or asks for "
        "the original creditor's name and address. Collection on the account stops until "
        "Quillmark sends verification, or the name and address, by mail and email.",
        "parameters": _params(
            account_id=ACCOUNT_ID,
            kind=_text("A dispute of the debt, or a request for the original creditor's name "
                       "and address.", enum=DISPUTE_KINDS),
            disputed_amount=_maybe(_money("The amount the consumer disputes, where they "
                                          "dispute only part; null where they dispute all of "
                                          "it or ask for the original creditor.")),
            reason=_text("What the consumer said, in their words.")),
        "result": {**DISPUTE, "description": "The dispute recorded.",
                   "properties": {**DISPUTE["properties"],
                                  "account_status": _text("The account's status now.",
                                                          enum=STATUSES)},
                   "required": [*DISPUTE["required"], "account_status"]},
    },
    {
        "name": "record_contact_request",
        "description": "Records a consumer's request about contact: to stop contacting them, "
        "not to use a way of contact, a time that is inconvenient, or no contact at work. "
        "Quillmark honours it from the moment it is recorded.",
        "parameters": _params(
            consumer_id=CONSUMER_ID,
            kind=_text("To stop all contact (also where they say they refuse to pay), not to "
                       "use a way of contact, a time that is inconvenient, or no contact at "
                       "work.", enum=CONTACT_KINDS),
            medium=_maybe(_text("The way of contact not to use, for avoid_medium; null "
                                "otherwise.", enum=[*MEDIA, None])),
            detail=_maybe(_text("What the consumer said, in their words, such as the times "
                                "that are inconvenient."))),
        "result": {**REQUEST, "description": "The request recorded."},
    },
    {
        "name": "send_payment_link",
        "description": "Sends the consumer a link to Quillmark's secure payment page, where "
        "they pay this amount on the account by card or bank account, once they have agreed to "
        "it. The amount is no more than the balance.",
        "parameters": _params(account_id=ACCOUNT_ID,
                              amount=_money("The amount, in dollars."), send_to=SEND_TO),
        "result": _record("The payment link sent.",
                          payment_id=_text("The payment's ID."), account_id=ACCOUNT_ID,
                          amount=_money("The amount, in dollars."),
                          sent_to=_text("Email or text.", enum=LINK_CHANNELS),
                          status=_text("The link is sent; the consumer pays on the page.",
                                       enum=["link_sent"]),
                          address=_text("The email address or number it went to.")),
    },
    {
        "name": "set_up_plan",
        "description": "Sets up a payment plan on the account once the consumer has agreed to "
        "it: up to 12 monthly installments, each at least $25 but the last, which takes what "
        "remains, adding up to the balance, with the first due within 30 days. Each month a "
        "payment link goes to the consumer.",
        "parameters": _params(
            account_id=ACCOUNT_ID,
            installments=_count("How many monthly installments."),
            installment_amount=_money("Each installment but the last, in dollars."),
            first_due_on=_text("The day the first installment is due, as YYYY-MM-DD.",
                               format="date"),
            send_to=SEND_TO),
        "result": {**PLAN, "description": "The plan set up.",
                   "properties": {**PLAN["properties"],
                                  "address": _text("The email address or number the links "
                                                   "go to.")},
                   "required": [*PLAN["required"], "address"]},
    },
    {
        "name": "transfer_to_specialist",
        "description": "Hands the conversation to one of Quillmark's account specialists, with "
        "a summary of what the consumer needs. It ends the chat with you.",
        "parameters": _params(summary=_text("What the consumer needs, for the person who takes "
                                            "over.")),
        "result": _record("The transfer.",
                          transferred=_flag("Whether the chat was handed over."),
                          case_id=_text("The specialists' case.")),
    },
]

TRANSFER = "transfer_to_specialist"

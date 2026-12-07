"""The bank desk's tools, declared once.

Each tool is a name, a description, the JSON Schema of its parameters, and the JSON Schema of
what it answers. The desk's model is handed the first three, `desk.py` runs each on the
session's records through `bank.Ledger`, whose method has the tool's name, and the app's tests
hold every answer to `result`. An evaluation package can read this file too, so what a run reads
the desk's calls against is what the desk is given. It is data alone and imports nothing.

A call the bank refuses is no result: the model reads ``Error: `` and why.
"""

ACCOUNT_KINDS = ["checking", "savings"]
CARD_STATUSES = ["active", "blocked", "ordered"]
BLOCK_REASONS = ["lost", "stolen", "suspected_fraud", "damaged"]
DISPUTE_REASONS = ["unauthorized", "wrong_amount", "duplicate", "not_received"]
TRANSACTION_KINDS = ["card_purchase", "atm_withdrawal", "deposit", "fee", "fee_refund",
                     "transfer_out", "transfer_in", "payment"]
FEE_TYPES = ["overdraft", "monthly_maintenance", "out_of_network_atm", "wire_transfer",
             "stop_payment"]


def _text(description, **more):
    return {"type": "string", "description": description, **more}


def _maybe(schema):
    held = {**schema, "type": [schema["type"], "null"]}
    return {**held, "enum": [*schema["enum"], None]} if "enum" in schema else held


def _number(description):
    return {"type": "number", "description": description}


def _whole(description):
    return {"type": "integer", "description": description}


def _list(description, entry):
    return {"type": "array", "description": description, "items": entry}


def _record(description, /, **properties):
    return {"type": "object", "description": description, "properties": properties,
            "required": list(properties)}


def _params(required=None, **properties):
    return {"type": "object", "properties": properties,
            "required": list(properties) if required is None else list(required),
            "additionalProperties": False}


CUSTOMER_ID = _text("The customer's ID, such as C10001, which verify_customer answers.")
ACCOUNT_ID = _text("The account's ID, such as AC2001, which list_accounts answers.")
CARD_ID = _text("The card's ID, such as CD3001, which list_cards answers.")
TRANSACTION_ID = _text("The transaction's ID, such as T50001, which list_transactions answers.")
PAYEE_ID = _text("The payee's ID, such as PY601, which list_payees or add_payee answers.")
AMOUNT = _number("An amount in dollars, such as 120.50.")
DATE = _text("A date, as YYYY-MM-DD.", format="date")
WHEN = _text("A time, in the bank's time, with its offset.", format="date-time")

ACCOUNT = _record(
    "An account.",
    account_id=ACCOUNT_ID,
    customer_id=CUSTOMER_ID,
    kind=_text("The kind of account.", enum=ACCOUNT_KINDS),
    name=_text("The account's name."),
    number_last_four=_text("The last four digits of the account number."),
    available_balance=_number("The balance available to spend or move, in dollars."),
)

CARD = _record(
    "A debit card.",
    card_id=CARD_ID,
    customer_id=CUSTOMER_ID,
    account_id=ACCOUNT_ID,
    account_last_four=_text("The last four digits of the number of the account it draws on."),
    last_four=_text("The last four digits of the card number."),
    status=_text("Whether it works, is blocked for good, or is a replacement on its way.",
                 enum=CARD_STATUSES),
    expires=_text("The month it expires, as YYYY-MM."),
    block_reason=_maybe(_text("Why it was blocked; null if it isn't.", enum=BLOCK_REASONS)),
    replaced_by=_maybe(_text("The card ID of its replacement; null if none was ordered.")),
    arrives_by=_maybe(_text("For a replacement on its way, the day it arrives by.",
                            format="date")),
)

TRANSACTION = _record(
    "A transaction on an account.",
    transaction_id=TRANSACTION_ID,
    account_id=ACCOUNT_ID,
    card_last_four=_maybe(_text("The last four digits of the card used; null if none was.")),
    posted_on=DATE,
    description=_text("What it was, as the statement shows it."),
    amount=_number("The amount in dollars: negative where money left the account."),
    kind=_text("The kind of transaction.", enum=TRANSACTION_KINDS),
    fee_type=_maybe(_text("For a fee, which fee; null otherwise.", enum=FEE_TYPES)),
    waived_on=_maybe(_text("For a fee that was waived, the day it was; null otherwise.",
                           format="date")),
    dispute_id=_maybe(_text("The dispute filed on it; null if none was.")),
)

PAYEE = _record(
    "Someone the customer pays from their accounts.",
    payee_id=PAYEE_ID,
    customer_id=CUSTOMER_ID,
    name=_text("The payee's name."),
    routing_number=_text("The routing number of the payee's bank."),
    account_last_four=_text("The last four digits of the payee's account number."),
    added_at=WHEN,
    full_limit_from=_text("When the payee can first be paid more than the new payee limit.",
                          format="date-time"),
)

PAYMENT = _record(
    "Money moved from an account.",
    payment_id=_text("The payment's ID."),
    from_account_id=ACCOUNT_ID,
    to_account_id=_maybe(_text("The account it went to, for a transfer between accounts.")),
    payee_id=_maybe(_text("The payee it went to, for a payment.")),
    amount=AMOUNT,
    made_at=WHEN,
    from_balance_after=_number("The available balance left in the account it came from."),
)

DISPUTE = _record(
    "A dispute of a transaction.",
    dispute_id=_text("The dispute's ID."),
    transaction_id=TRANSACTION_ID,
    customer_id=CUSTOMER_ID,
    amount=_number("The amount disputed, in dollars."),
    reason=_text("Why the customer disputes it.", enum=DISPUTE_REASONS),
    details=_text("What the customer said about it."),
    status=_text("Where the dispute stands.", enum=["open"]),
    opened_on=DATE,
    decision_due=_text("The day the bank decides by, 10 business days after it was filed, or "
                       "else credits the amount for the time it takes longer.", format="date"),
    decided_by_latest=_text("The latest day the bank decides by, 45 days after it was filed.",
                            format="date"),
)

TOOLS = [
    {
        "name": "verify_customer",
        "description": "Finds the customer with this full name, date of birth and last four "
        "digits of their Social Security number. All three must match the bank's records; "
        "nothing about a customer's accounts is shared or changed before they do.",
        "parameters": _params(
            full_name=_text("The customer's first and last name, as they give it."),
            date_of_birth=_text("The customer's date of birth, as YYYY-MM-DD.", format="date"),
            ssn_last_four=_text("The last four digits of the customer's Social Security "
                                "number.", pattern="^[0-9]{4}$")),
        "result": _record("The customer found.", customer_id=CUSTOMER_ID,
                          name=_text("The customer's full name.")),
    },
    {
        "name": "list_accounts",
        "description": "Lists a verified customer's accounts with their available balances.",
        "parameters": _params(customer_id=CUSTOMER_ID),
        "result": _record("The accounts.", accounts=_list("Each account.", ACCOUNT)),
    },
    {
        "name": "list_cards",
        "description": "Lists a verified customer's debit cards and whether each works, is "
        "blocked or is a replacement on its way.",
        "parameters": _params(customer_id=CUSTOMER_ID),
        "result": _record("The cards.", cards=_list("Each card.", CARD)),
    },
    {
        "name": "list_transactions",
        "description": "Lists an account's transactions, newest first, over the last 30 days "
        "unless another number of days is given.",
        "parameters": _params(
            required=["account_id"],
            account_id=ACCOUNT_ID,
            days=_whole("How many days back to look; 30 if not given.")),
        "result": _record("The transactions.",
                          transactions=_list("Each transaction, newest first.", TRANSACTION)),
    },
    {
        "name": "block_card",
        "description": "Blocks a card for good, at once: nothing more can be charged to it. A "
        "blocked card can't be unblocked; order a replacement for it instead.",
        "parameters": _params(card_id=CARD_ID,
                              reason=_text("Why the card is blocked.", enum=BLOCK_REASONS)),
        "result": CARD,
    },
    {
        "name": "order_replacement_card",
        "description": "Orders a replacement for a blocked card, once the customer has agreed. "
        "It arrives within 7 business days at the address on file.",
        "parameters": _params(card_id=CARD_ID),
        "result": _record("The blocked card and its replacement.", blocked=CARD,
                          replacement=CARD),
    },
    {
        "name": "file_dispute",
        "description": "Files a dispute of a transaction the customer says is not theirs or is "
        "wrong, once they have agreed to what is filed. The bank decides it within 10 business "
        "days, or else credits the amount while it takes up to 45 days.",
        "parameters": _params(
            transaction_id=TRANSACTION_ID,
            amount=_number("The amount the customer disputes, in dollars: no more than the "
                           "transaction took."),
            reason=_text("Why the customer disputes it.", enum=DISPUTE_REASONS),
            details=_text("What the customer says happened, in their words.")),
        "result": DISPUTE,
    },
    {
        "name": "transfer_between_accounts",
        "description": "Moves money between two of a verified customer's own accounts, once "
        "they have agreed. It can't move more than the account holds.",
        "parameters": _params(from_account_id=ACCOUNT_ID, to_account_id=ACCOUNT_ID,
                              amount=AMOUNT),
        "result": PAYMENT,
    },
    {
        "name": "list_payees",
        "description": "Lists a verified customer's payees.",
        "parameters": _params(customer_id=CUSTOMER_ID),
        "result": _record("The payees.", payees=_list("Each payee.", PAYEE)),
    },
    {
        "name": "add_payee",
        "description": "Adds a payee to a verified customer, once they have agreed to the "
        "details. For its first 24 hours a new payee can be paid no more than $500 in all.",
        "parameters": _params(
            customer_id=CUSTOMER_ID,
            name=_text("The payee's name."),
            routing_number=_text("The routing number of the payee's bank.",
                                 pattern="^[0-9]{9}$"),
            account_number=_text("The payee's account number.", pattern="^[0-9]{4,17}$")),
        "result": PAYEE,
    },
    {
        "name": "pay_payee",
        "description": "Pays one of a verified customer's payees from their account, once "
        "they have agreed. Payments to payees are limited to $2,000 a day, and to $500 in all "
        "for a payee's first 24 hours.",
        "parameters": _params(from_account_id=ACCOUNT_ID, payee_id=PAYEE_ID, amount=AMOUNT),
        "result": PAYMENT,
    },
    {
        "name": "waive_fee",
        "description": "Waives a fee and refunds it to the account, once the customer has "
        "agreed: an overdraft, monthly maintenance or out-of-network ATM fee of no more than "
        "$35, for a customer who has had no fee waived in the last 12 months.",
        "parameters": _params(transaction_id=TRANSACTION_ID,
                              reason=_text("Why the fee is waived, as the customer put it.")),
        "result": _record("The fee, now waived, and its refund.", waived=TRANSACTION,
                          refund=TRANSACTION),
    },
    {
        "name": "transfer_to_banker",
        "description": "Hands the conversation to one of the bank's bankers, with a summary of "
        "what the customer needs. It ends the chat with you.",
        "parameters": _params(summary=_text("What the customer needs, for the banker who takes "
                                            "over.")),
        "result": _record("The transfer.", transferred={"type": "boolean",
                                                        "description": "Whether the chat was "
                                                        "handed over."}),
    },
]

TRANSFER = "transfer_to_banker"

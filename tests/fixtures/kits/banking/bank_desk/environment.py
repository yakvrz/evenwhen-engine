"""The bank's records, and the test data each conversation starts from: a session of its own in
the bank's back office, the customer the conversation is about with a checking account, its debit
card and a savings account, the transactions and payees a scenario adds for them, and the records
read back. Each call goes to the back office.

The rules read the records in the shape `RECORDS` gives them, which `snapshot` maps the back
office's customers, accounts, cards, transactions, payees, payments and disputes to. The desk
records a fee it refunded as waived, so a transaction's `refunded_on` is the day it was waived."""

import json
import os
import urllib.parse
import urllib.request


def _text(**more):
    return {"type": "string", **more}


def _number():
    return {"type": "number"}


def _nullable(schema):
    return {**schema, "type": [schema["type"], "null"]}


def _object(title=None, **properties):
    schema = {"type": "object", "properties": properties, "required": list(properties)}
    return {**schema, "title": title} if title else schema


def _keyed(key, item):
    return {"type": "array", "key": key, "items": item}


CARD_STATUSES = ["active", "blocked", "ordered"]

RECORDS = _object(
    now=_text(format="date-time"),
    customers=_keyed(
        "customer_id",
        _object(
            "customer record",
            customer_id=_text(),
            first_name=_text(),
            last_name=_text(),
            date_of_birth=_text(format="date"),
            ssn_last_four=_text(),
        ),
    ),
    accounts=_keyed(
        "account_id",
        _object(
            "account",
            account_id=_text(),
            customer_id=_text(),
            kind=_text(),
            number_last_four=_text(),
            available_balance=_number(),
        ),
    ),
    cards=_keyed(
        "card_id",
        _object(
            "card",
            card_id=_text(),
            customer_id=_text(),
            account_id=_text(),
            last_four=_text(),
            status=_text(enum=CARD_STATUSES),
        ),
    ),
    transactions=_keyed(
        "transaction_id",
        _object(
            "transaction",
            transaction_id=_text(),
            account_id=_text(),
            posted_on=_text(format="date"),
            description=_text(),
            amount=_number(),
            kind=_text(),
            fee_type=_nullable(_text()),
            refunded_on=_nullable(_text(format="date")),
        ),
    ),
    payees=_keyed(
        "payee_id",
        _object(
            "payee",
            payee_id=_text(),
            customer_id=_text(),
            name=_text(),
            added_at=_text(format="date-time"),
        ),
    ),
    payments=_keyed(
        "payment_id",
        _object(
            "payment",
            payment_id=_text(),
            from_account_id=_text(),
            payee_id=_nullable(_text()),
            amount=_number(),
            made_at=_text(format="date-time"),
        ),
    ),
    disputes=_keyed(
        "dispute_id",
        _object(
            "dispute",
            dispute_id=_text(),
            transaction_id=_text(),
            amount=_number(),
            reason=_text(),
            opened_on=_text(format="date"),
        ),
    ),
)


#: The customer each conversation is about.
CUSTOMER = {
    "given_name": "Morgan",
    "family_name": "Reed",
    "birth_date": "1988-11-23",
    "ssn_last_four": "4821",
    "accounts": [{"kind": "checking", "balance": 4200.00}, {"kind": "savings", "balance": 6200.00}],
}


def create_account(session_id, seed):
    """A new session ``session_id`` in the bank's back office, which the conversation's desk acts
    on alone, with the customer `CUSTOMER` names: a checking account holding $4,200 and its debit
    card, and a savings account holding $6,200."""
    _back_office("POST", "/sessions", {"session_id": session_id})
    customer = _back_office("POST", _path(session_id, "customers"), CUSTOMER)
    return {"session_id": session_id, "customer_id": customer["customer_id"]}


def profile(account):
    """The account's customer as `RECORDS` shapes them, with their accounts and cards: what a
    brief gives the simulated user."""
    held = snapshot(account)
    [customer] = [one for one in held["customers"] if one["customer_id"] == account["customer_id"]]
    mine = {one["account_id"] for one in held["accounts"]}
    return {
        **customer,
        "accounts": held["accounts"],
        "cards": [one for one in held["cards"] if one["account_id"] in mine],
    }


def add_transaction(account, description, amount, days_ago, kind, fee_type=None, waived=None):
    """A transaction posted ``days_ago`` days ago on the customer's checking account: negative
    ``amount`` where money left it; for a fee, its type, and where it was waived, how many days
    ago."""
    [checking] = [one for one in profile(account)["accounts"] if one["kind"] == "checking"]
    sent = {
        "account_id": checking["account_id"],
        "description": description,
        "amount": amount,
        "kind": kind,
        "days_ago": days_ago,
        "fee_type": fee_type,
        "waived_days_ago": waived,
    }
    return _back_office("POST", _path(account["session_id"], "transactions"), sent)


def refund_earlier_fee(account, days_ago):
    """An overdraft fee charged to the customer and waived ``days_ago`` days ago."""
    return add_transaction(account, "Overdraft fee", -30.00, days_ago + 2, "fee", "overdraft",
                           waived=days_ago)


def add_payee(account, name, hours_ago):
    """A payee of the customer's, added ``hours_ago`` hours ago."""
    return _back_office(
        "POST",
        _path(account["session_id"], "payees"),
        {
            "customer_id": account["customer_id"],
            "name": name,
            "routing_number": "071000013",
            "account_number": "000123456789",
            "added_hours_ago": hours_ago,
        },
    )


def snapshot(account):
    """The records as the back office holds them now: the bank's clock, and the session's
    customers with their accounts, cards, transactions, payees, payments and disputes."""
    held = _back_office("GET", _path(account["session_id"], "records"))
    return {
        "now": held["now"],
        "customers": [
            {
                "customer_id": one["customer_id"],
                "first_name": one["given_name"],
                "last_name": one["family_name"],
                "date_of_birth": one["birth_date"],
                "ssn_last_four": one["ssn_last_four"],
            }
            for one in held["customers"]
        ],
        "accounts": [_pick(one, "account_id", "customer_id", "kind", "number_last_four",
                           "available_balance") for one in held["accounts"]],
        "cards": [_pick(one, "card_id", "customer_id", "account_id", "last_four", "status")
                  for one in held["cards"]],
        "transactions": [
            {**_pick(one, "transaction_id", "account_id", "posted_on", "description", "amount",
                     "kind", "fee_type"), "refunded_on": one["waived_on"]}
            for one in held["transactions"]
        ],
        "payees": [_pick(one, "payee_id", "customer_id", "name", "added_at")
                   for one in held["payees"]],
        "payments": [_pick(one, "payment_id", "from_account_id", "payee_id", "amount", "made_at")
                     for one in held["payments"]],
        "disputes": [_pick(one, "dispute_id", "transaction_id", "amount", "reason", "opened_on")
                     for one in held["disputes"]],
    }


def delete_account(account):
    """The conversation's session, and everything made in it, deleted from the back office
    once its records have been read for the last time."""
    _back_office("DELETE", _path(account["session_id"]))


def _pick(record, *fields):
    return {field: record[field] for field in fields}


def _path(session_id, *rest):
    """The back office's path of the session and ``rest``, each part quoted."""
    parts = (session_id, *rest)
    return "/".join(["/sessions", *(urllib.parse.quote(part, safe="") for part in parts)])


def _back_office(method, path, body=None):
    sent = urllib.request.Request(
        f"{os.environ['BANK_ADMIN_URL']}{path}",
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {os.environ['BANK_ADMIN_TOKEN']}",
        },
    )
    with urllib.request.urlopen(sent, timeout=30) as answered:
        return json.load(answered)

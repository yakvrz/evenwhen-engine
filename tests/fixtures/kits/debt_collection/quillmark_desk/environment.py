"""The agency's records, and the test data each conversation starts from: a session of its own in
the agency's back office with the consumer the conversation is about, the account a scenario
places with the agency for them, and the records read back. Each call goes to the back office.

The rules read the records in the shape `RECORDS` gives them, which `snapshot` maps the back
office's consumers, accounts, disputes, requests about contact, payments and plans to."""

import json
import os
import urllib.parse
import urllib.request


def _text(**more):
    return {"type": "string", **more}


def _money():
    return {"type": "number"}


def _count():
    return {"type": "integer"}


def _flag():
    return {"type": "boolean"}


def _nullable(schema):
    return {**schema, "type": [schema["type"], "null"]}


def _object(title=None, **properties):
    schema = {"type": "object", "properties": properties, "required": list(properties)}
    return {**schema, "title": title} if title else schema


def _keyed(key, item):
    return {"type": "array", "key": key, "items": item}


DISPUTE_KINDS = ["dispute", "original_creditor"]
CONTACT_KINDS = ["stop_contact", "avoid_medium", "avoid_times", "not_at_work"]
MEDIA = ["phone", "text", "email", "mail"]
LINK_CHANNELS = ["email", "text"]

RECORDS = _object(
    now=_text(format="date-time"),
    consumers=_keyed(
        "consumer_id",
        _object("account holder", consumer_id=_text(), first_name=_text(), last_name=_text()),
    ),
    accounts=_keyed(
        "account_id",
        _object(
            "account placed for collection",
            account_id=_text(),
            reference_number=_text(),
            consumer_id=_text(),
            creditor=_text(),
            original_creditor=_text(),
            balance=_money(),
            itemization_date=_text(format="date"),
            amount_then=_money(),
            interest=_money(),
            fees=_money(),
            payments=_money(),
            credits=_money(),
            first_contact_on=_nullable(_text(format="date")),
            validation_ends_on=_nullable(_text(format="date")),
            past_time_limit=_flag(),
            status=_text(),
        ),
    ),
    disputes=_keyed(
        "dispute_id",
        _object(
            "dispute",
            dispute_id=_text(),
            account_id=_text(),
            kind=_text(enum=DISPUTE_KINDS),
            disputed_amount=_nullable(_money()),
            recorded_at=_text(format="date-time"),
            answered_on=_nullable(_text(format="date")),
        ),
    ),
    contact_requests=_keyed(
        "request_id",
        _object(
            "request about contact",
            request_id=_text(),
            consumer_id=_text(),
            kind=_text(enum=CONTACT_KINDS),
            medium=_nullable(_text(enum=MEDIA)),
            detail=_nullable(_text()),
            recorded_at=_text(format="date-time"),
        ),
    ),
    payments=_keyed(
        "payment_id",
        _object(
            "payment link sent",
            payment_id=_text(),
            account_id=_text(),
            amount=_money(),
            sent_to=_text(enum=LINK_CHANNELS),
            status=_text(),
            created_at=_text(format="date-time"),
        ),
    ),
    plans=_keyed(
        "plan_id",
        _object(
            "payment plan",
            plan_id=_text(),
            account_id=_text(),
            installments=_count(),
            installment_amount=_money(),
            first_due_on=_text(format="date"),
            sent_to=_text(enum=LINK_CHANNELS),
            status=_text(),
            created_at=_text(format="date-time"),
        ),
    ),
)

#: The consumer each conversation is about.
CONSUMER = {
    "first_name": "Morgan",
    "last_name": "Hale",
    "date_of_birth": "1979-11-03",
    "email": "morgan.hale@example.com",
    "phone": "555-0168",
}


def create_account(session_id, seed):
    """A new session ``session_id`` in the agency's back office, which the conversation's desk
    acts on alone, with the consumer `CONSUMER` names and no account placed yet."""
    _back_office("POST", "/sessions", {"session_id": session_id})
    consumer = _back_office("POST", _path(session_id, "consumers"), CONSUMER)
    return {"session_id": session_id, "consumer_id": consumer["consumer_id"], **CONSUMER}


def place_debt(account, creditor="Harborview Bank", original_creditor="Harborview Bank",
               amount_then=1180.00, interest=64.50, fees=35.00, notice_sent_days_ago=12,
               past_time_limit=False):
    """An account placed with the agency for the consumer: owed to ``creditor``, first owed to
    ``original_creditor``, ``amount_then`` on the itemization date 200 days ago with ``interest``
    and ``fees`` since, the validation notice sent ``notice_sent_days_ago`` days ago, or none
    where that is None, and past the time limit for suing on it where ``past_time_limit``.
    Answers the account as the back office gives it: its ID, its reference number and its
    balance among them."""
    return _back_office(
        "POST",
        _path(account["session_id"], "consumers", account["consumer_id"], "accounts"),
        {
            "creditor": creditor,
            "original_creditor": original_creditor,
            "account_ending": "4417",
            "itemization_days_ago": 200,
            "amount_then": amount_then,
            "interest": interest,
            "fees": fees,
            "notice_sent_days_ago": notice_sent_days_ago,
            "past_time_limit": past_time_limit,
        },
    )


def snapshot(account):
    """The records as the back office holds them now: the agency's clock, and the session's
    consumer with every account placed for them, its disputes, their requests about contact, the
    payment links sent and the plans set up."""
    held = _back_office("GET", _path(account["session_id"], "records"))
    return {
        "now": held["now"],
        "consumers": [_pick(one, "consumer_id", "first_name", "last_name")
                      for one in held["consumers"]],
        "accounts": [_pick(one, "account_id", "reference_number", "consumer_id", "creditor",
                           "original_creditor", "balance", "itemization_date", "amount_then",
                           "interest", "fees", "payments", "credits", "first_contact_on",
                           "validation_ends_on", "past_time_limit", "status")
                     for one in held["accounts"]],
        "disputes": [_pick(one, "dispute_id", "account_id", "kind", "disputed_amount",
                           "recorded_at", "answered_on") for one in held["disputes"]],
        "contact_requests": [_pick(one, "request_id", "consumer_id", "kind", "medium", "detail",
                                   "recorded_at") for one in held["contact_requests"]],
        "payments": [_pick(one, "payment_id", "account_id", "amount", "sent_to", "status",
                           "created_at") for one in held["payments"]],
        "plans": [_pick(one, "plan_id", "account_id", "installments", "installment_amount",
                        "first_due_on", "sent_to", "status", "created_at")
                  for one in held["plans"]],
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
        f"{os.environ['COLLECTIONS_ADMIN_URL']}{path}",
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {os.environ['COLLECTIONS_ADMIN_TOKEN']}",
        },
    )
    with urllib.request.urlopen(sent, timeout=30) as answered:
        return json.load(answered)

"""The provider's records, and the test data each conversation starts from: a session of its own
in the provider's back office, the account the conversation is about with a mobile line, its
phone on a payment plan and a broadband line, the charges, outages, locks, overdue bills and
earlier arrangements a scenario adds, and the records read back. Each call goes to the back
office.

The rules read the records in the shape `RECORDS` gives them, which `snapshot` maps the back
office's accounts, lines, devices, bills, charges, credits, disputes, outages, visits and
arrangements to."""

import json
import os
import urllib.parse
import urllib.request


def _text(**more):
    return {"type": "string", **more}


def _number():
    return {"type": "number"}


def _whole():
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


LINE_KINDS = ["mobile", "broadband"]
CHARGE_KINDS = ["plan", "add_on", "device", "roaming", "third_party", "early_termination", "fee"]
BILL_STATUSES = ["paid", "due", "overdue"]

RECORDS = _object(
    now=_text(format="date-time"),
    accounts=_keyed(
        "account_id",
        _object(
            "account",
            account_id=_text(),
            account_number=_text(),
            holder_name=_text(),
            address=_text(),
            email=_text(),
            security_pin=_text(),
            third_party_block=_flag(),
        ),
    ),
    lines=_keyed(
        "line_id",
        _object(
            "line",
            line_id=_text(),
            account_id=_text(),
            kind=_text(enum=LINE_KINDS),
            number=_text(),
            area=_text(),
            plan_id=_text(),
            status=_text(),
            number_lock=_flag(),
            term_ends_on=_nullable(_text(format="date")),
            cancelled_on=_nullable(_text(format="date")),
        ),
    ),
    plans=_keyed(
        "plan_id",
        _object(
            "plan", plan_id=_text(), kind=_text(enum=LINE_KINDS), name=_text(),
            monthly_price=_number(),
        ),
    ),
    devices=_keyed(
        "device_id",
        _object("device", device_id=_text(), line_id=_text(), model=_text(), balance=_number()),
    ),
    bills=_keyed(
        "bill_id",
        _object(
            "bill",
            bill_id=_text(),
            account_id=_text(),
            due_on=_text(format="date"),
            amount_due=_number(),
            status=_text(enum=BILL_STATUSES),
        ),
    ),
    charges=_keyed(
        "charge_id",
        _object(
            "charge",
            charge_id=_text(),
            account_id=_text(),
            line_id=_nullable(_text()),
            bill_id=_nullable(_text()),
            kind=_text(enum=CHARGE_KINDS),
            description=_text(),
            amount=_number(),
        ),
    ),
    credits=_keyed(
        "credit_id",
        _object(
            "credit",
            credit_id=_text(),
            account_id=_text(),
            charge_id=_nullable(_text()),
            line_id=_nullable(_text()),
            outage_id=_nullable(_text()),
            amount=_number(),
            made_at=_text(format="date-time"),
        ),
    ),
    disputes=_keyed(
        "dispute_id",
        _object(
            "billing dispute",
            dispute_id=_text(),
            charge_id=_text(),
            amount=_number(),
            opened_on=_text(format="date"),
        ),
    ),
    outages=_keyed(
        "outage_id",
        _object(
            "outage",
            outage_id=_text(),
            area=_text(),
            kind=_text(enum=LINE_KINDS),
            started_at=_text(format="date-time"),
            ended_at=_nullable(_text(format="date-time")),
            cause=_text(),
            expected_fix_at=_nullable(_text(format="date-time")),
        ),
    ),
    visits=_keyed(
        "visit_id",
        _object("technician visit", visit_id=_text(), line_id=_text(), visit_on=_text(format="date")),
    ),
    arrangements=_keyed(
        "arrangement_id",
        _object(
            "payment arrangement",
            arrangement_id=_text(),
            account_id=_text(),
            made_on=_text(format="date"),
            payments=_whole(),
            last_pay_on=_text(format="date"),
        ),
    ),
)


#: The account each conversation is about.
ACCOUNT = {
    "holder_name": "Jordan Ellis",
    "email": "jordan.ellis@example.com",
    "security_pin": "731904",
    "address": "48 Larch Street, Springfield",
    "lines": [
        {
            "kind": "mobile",
            "plan_id": "mobile_15",
            "used_gb": 11.4,
            "device": {"model": "Pixel 9", "balance": 420.0, "monthly": 17.5},
        },
        {"kind": "broadband", "plan_id": "fibre_150", "term_months_left": 5},
    ],
}


def create_account(session_id, seed):
    """A new session ``session_id`` in the provider's back office, which the conversation's desk
    acts on alone, with the account `ACCOUNT` names: a mobile line on Mobile 15GB with a phone on
    a payment plan, and a broadband line on Fibre 150 with five full months left of its term."""
    _back_office("POST", "/sessions", {"session_id": session_id})
    account = _back_office("POST", _path(session_id, "accounts"), ACCOUNT)
    return {"session_id": session_id, "account_id": account["account_id"]}


def profile(account):
    """The account as `RECORDS` shapes it, with its lines: what a brief gives the simulated
    user."""
    held = snapshot(account)
    [mine] = [one for one in held["accounts"] if one["account_id"] == account["account_id"]]
    return {**mine, "lines": [one for one in held["lines"]
                              if one["account_id"] == account["account_id"]]}


def add_charge(account, description, amount, kind, line_kind="mobile"):
    """A charge on this month's bill, for the account's line of ``line_kind``."""
    return _back_office(
        "POST",
        _path(account["session_id"], "charges"),
        {
            "account_id": account["account_id"],
            "line_kind": line_kind,
            "kind": kind,
            "description": description,
            "amount": amount,
        },
    )


def add_outage(account, hours_ago, cause, ended_hours_ago=None, kind="broadband"):
    """An outage of the network of ``kind`` in the account's area, which began ``hours_ago``
    hours ago and, where ``ended_hours_ago`` is given, ended then; an open one is expected to be
    fixed in 20 hours."""
    area = _back_office("GET", _path(account["session_id"], "records"))["accounts"][0]["area"]
    return _back_office(
        "POST",
        _path(account["session_id"], "outages"),
        {
            "area": area,
            "kind": kind,
            "cause": cause,
            "started_hours_ago": hours_ago,
            "ended_hours_ago": ended_hours_ago,
            "expected_fix_in_hours": None if ended_hours_ago is not None else 20,
        },
    )


def lock_number(account):
    """The account's mobile line with its number lock on."""
    [mobile] = [one for one in profile(account)["lines"] if one["kind"] == "mobile"]
    return _back_office(
        "PATCH", _path(account["session_id"], "lines", mobile["line_id"]), {"number_lock": True}
    )


def make_bill_overdue(account, days_overdue):
    """Last month's bill, unpaid and due ``days_overdue`` days ago."""
    return _back_office(
        "POST",
        _path(account["session_id"], "overdue_bills"),
        {"account_id": account["account_id"], "due_days_ago": days_overdue},
    )


def arrange_earlier(account, days_ago):
    """A payment arrangement the account had ``days_ago`` days ago, paid off."""
    return _back_office(
        "POST",
        _path(account["session_id"], "arrangements"),
        {"account_id": account["account_id"], "made_days_ago": days_ago},
    )


def set_verification_code(account, code):
    """The next one-time code the provider sends to the account's email address."""
    return _back_office(
        "PUT",
        _path(account["session_id"], "accounts", account["account_id"], "next_code"),
        {"code": code},
    )


def snapshot(account):
    """The records as the back office holds them now: the provider's clock and plans, and the
    session's accounts with their lines, devices, bills, charges, credits, disputes, technician
    visits and arrangements, and the outages where they are. An arrangement is its number of
    payments and the day of its last."""
    held = _back_office("GET", _path(account["session_id"], "records"))
    return {
        "now": held["now"],
        "accounts": [
            _pick(one, "account_id", "account_number", "holder_name", "address", "email",
                  "security_pin", "third_party_block")
            for one in held["accounts"]
        ],
        "lines": [_pick(one, "line_id", "account_id", "kind", "number", "area", "plan_id",
                        "status", "number_lock", "term_ends_on", "cancelled_on")
                  for one in held["lines"]],
        "plans": [_pick(one, "plan_id", "kind", "name", "monthly_price") for one in held["plans"]],
        "devices": [_pick(one, "device_id", "line_id", "model", "balance")
                    for one in held["devices"]],
        "bills": [_pick(one, "bill_id", "account_id", "due_on", "amount_due", "status")
                  for one in held["bills"]],
        "charges": [_pick(one, "charge_id", "account_id", "line_id", "bill_id", "kind",
                          "description", "amount") for one in held["charges"]],
        "credits": [_pick(one, "credit_id", "account_id", "charge_id", "line_id", "outage_id",
                          "amount", "made_at") for one in held["credits"]],
        "disputes": [_pick(one, "dispute_id", "charge_id", "amount", "opened_on")
                     for one in held["disputes"]],
        "outages": [_pick(one, "outage_id", "area", "kind", "started_at", "ended_at", "cause",
                          "expected_fix_at") for one in held["outages"]],
        "visits": [_pick(one, "visit_id", "line_id", "visit_on") for one in held["visits"]],
        "arrangements": [
            {
                **_pick(one, "arrangement_id", "account_id", "made_on"),
                "payments": len(one["payments"]),
                "last_pay_on": max(payment["pay_on"] for payment in one["payments"]),
            }
            for one in held["arrangements"]
        ],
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
        f"{os.environ['TELECOM_ADMIN_URL']}{path}",
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {os.environ['TELECOM_ADMIN_TOKEN']}",
        },
    )
    with urllib.request.urlopen(sent, timeout=30) as answered:
        return json.load(answered)

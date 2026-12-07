"""The insurer's records, and the test data each conversation starts from: a session of its own
in the insurer's back office for the policyholder the conversation is about, the policy a
scenario writes with the people it names, the claims already on it, and the records read back.
Each call goes to the back office.

The rules read the records in the shape `RECORDS` gives them, which `snapshot` maps the back
office's policies, people, claims, documents and appointments to."""

import json
import os
import urllib.parse
import urllib.request


def _text(**more):
    return {"type": "string", **more}


def _flag():
    return {"type": "boolean"}


def _nullable(schema):
    return {**schema, "type": [schema["type"], "null"]}


def _object(title=None, **properties):
    schema = {"type": "object", "properties": properties, "required": list(properties)}
    return {**schema, "title": title} if title else schema


def _keyed(key, item):
    return {"type": "array", "key": key, "items": item}


POLICY_KINDS = ["home", "motor"]
ROLES = ["policyholder", "named_insured", "listed_driver"]
LOSS_TYPES = ["collision", "theft", "glass", "vandalism", "fire", "water", "storm", "other"]
DOCUMENT_KINDS = ["photos", "repair_estimate", "police_report", "receipts", "medical_records"]

RECORDS = _object(
    now=_text(format="date-time"),
    policies=_keyed(
        "policy_id",
        _object(
            "policy",
            policy_id=_text(),
            policy_number=_text(),
            kind=_text(enum=POLICY_KINDS),
            starts_on=_text(format="date"),
            ends_on=_text(format="date"),
            cancelled_on=_nullable(_text(format="date")),
        ),
    ),
    people=_keyed(
        "person_id",
        _object(
            "person the policy names",
            person_id=_text(),
            policy_id=_text(),
            first_name=_text(),
            last_name=_text(),
            role=_text(enum=ROLES),
        ),
    ),
    claims=_keyed(
        "claim_id",
        _object(
            "claim",
            claim_id=_text(),
            claim_number=_text(),
            policy_id=_text(),
            reporter_id=_nullable(_text()),
            loss_date=_text(format="date"),
            loss_type=_nullable(_text(enum=LOSS_TYPES)),
            description=_nullable(_text()),
            location=_nullable(_text()),
            damage=_nullable(_text()),
            injured=_nullable(_flag()),
            contact_phone=_nullable(_text()),
            status=_text(),
            filed_at=_text(format="date-time"),
        ),
    ),
    documents=_keyed(
        "document_id",
        _object(
            "document asked of the claimant",
            document_id=_text(),
            claim_id=_text(),
            kind=_text(enum=DOCUMENT_KINDS),
            requested_at=_text(format="date-time"),
        ),
    ),
    appointments=_keyed(
        "appointment_id",
        _object(
            "inspection",
            appointment_id=_text(),
            claim_id=_text(),
            starts_at=_text(format="date-time"),
            status=_text(),
        ),
    ),
)

#: The policyholder each conversation is about.
POLICYHOLDER = {
    "first_name": "Jordan",
    "last_name": "Ellis",
    "date_of_birth": "1984-06-12",
    "phone": "555-0142",
}
#: The other people a policy may name, by first name, with their dates of birth.
BORN = {"Riley": "1986-02-03", "Casey": "2008-09-21"}


def create_account(session_id, seed):
    """A new session ``session_id`` in the insurer's back office, which the conversation's desk
    acts on alone, for the policyholder `POLICYHOLDER` names, with no policy yet."""
    _back_office("POST", "/sessions", {"session_id": session_id})
    return {"session_id": session_id, **POLICYHOLDER}


def write_policy(account, kind="motor", started_days_ago=200, ends_in_days=165,
                 cancelled_days_ago=None, others=()):
    """A ``kind`` policy for the policyholder, which started ``started_days_ago`` days ago and
    ends in ``ends_in_days`` days, cancelled ``cancelled_days_ago`` days ago where that is given,
    naming the policyholder and ``others``, each a first name of `BORN`, as listed drivers on a
    motor policy and named insureds on a home policy. Answers the policy as the back office
    gives it: its ID, number and the people it names."""
    last = account["last_name"]
    return _back_office(
        "POST",
        _path(account["session_id"], "policies"),
        {
            "kind": kind,
            "holder": {key: account[key] for key in ("first_name", "last_name", "date_of_birth")},
            "others": [
                {"first_name": one, "last_name": last, "date_of_birth": BORN[one]}
                for one in others
            ],
            "started_days_ago": started_days_ago,
            "ends_in_days": ends_in_days,
            "cancelled_days_ago": cancelled_days_ago,
        },
    )


def file_earlier_claim(account, policy, loss_type, days_ago, description):
    """A claim already filed on ``policy`` by the policyholder for a ``loss_type`` loss
    ``days_ago`` days ago, described as ``description``. Answers the claim with its number."""
    return _back_office(
        "POST",
        _path(account["session_id"], "policies", policy["policy_id"], "claims"),
        {"loss_type": loss_type, "days_ago": days_ago, "description": description},
    )


def snapshot(account):
    """The records as the back office holds them now: the insurer's clock, and the session's
    policies with the people they name, their claims, the documents asked for them and their
    inspections."""
    held = _back_office("GET", _path(account["session_id"], "records"))
    return {
        "now": held["now"],
        "policies": [_pick(one, "policy_id", "policy_number", "kind", "starts_on", "ends_on",
                           "cancelled_on") for one in held["policies"]],
        "people": [_pick(one, "person_id", "policy_id", "first_name", "last_name", "role")
                    for one in held["people"]],
        "claims": [_pick(one, "claim_id", "claim_number", "policy_id", "reporter_id",
                         "loss_date", "loss_type", "description", "location", "damage",
                         "injured", "contact_phone", "status", "filed_at")
                   for one in held["claims"]],
        "documents": [_pick(one, "document_id", "claim_id", "kind", "requested_at")
                      for one in held["documents"]],
        "appointments": [_pick(one, "appointment_id", "claim_id", "starts_at", "status")
                         for one in held["appointments"]],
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
        f"{os.environ['CLAIMS_ADMIN_URL']}{path}",
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {os.environ['CLAIMS_ADMIN_TOKEN']}",
        },
    )
    with urllib.request.urlopen(sent, timeout=30) as answered:
        return json.load(answered)

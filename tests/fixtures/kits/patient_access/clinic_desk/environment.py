"""The clinic's records, and the test data each conversation starts from: a session of its own in
the clinic's back office, the patient the conversation is about, the appointments a scenario books
for them, and the records read back. Each call goes to the back office.

The rules read the records in the shape `RECORDS` gives them, which `snapshot` maps the back
office's patients, providers and appointments to."""

import json
import os
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta


def _text(**more):
    return {"type": "string", **more}


def _nullable(schema):
    return {**schema, "type": [schema["type"], "null"]}


def _object(title=None, **properties):
    schema = {"type": "object", "properties": properties, "required": list(properties)}
    return {**schema, "title": title} if title else schema


def _keyed(key, item):
    return {"type": "array", "key": key, "items": item}


VISIT_TYPES = ["new_patient", "follow_up", "annual_physical"]
STATUSES = ["booked", "cancelled", "rescheduled"]

RECORDS = _object(
    now=_text(format="date-time"),
    patients=_keyed(
        "patient_id",
        _object(
            "patient record",
            patient_id=_text(),
            first_name=_text(),
            last_name=_text(),
            date_of_birth=_text(format="date"),
            insurance_plan=_nullable(_text()),
            last_visit_on=_nullable(_text(format="date")),
            contacts={
                "type": "array",
                "items": _object("contact", name=_text(), relationship=_text()),
            },
        ),
    ),
    providers=_keyed(
        "provider_id",
        _object(
            "provider",
            provider_id=_text(),
            name=_text(),
            location=_text(),
            insurance_plans={"type": "array", "items": _text()},
            new_patients={"type": "boolean"},
        ),
    ),
    appointments=_keyed(
        "appointment_id",
        _object(
            "appointment",
            appointment_id=_text(),
            patient_id=_text(),
            provider_id=_text(),
            visit_type=_text(enum=VISIT_TYPES),
            start=_text(format="date-time"),
            end=_text(format="date-time"),
            location=_text(),
            status=_text(enum=STATUSES),
        ),
    ),
)

#: The provider the scenarios' appointments are booked with, who takes every plan the clinic
#: works with.
PROVIDER = "okafor"
#: The insurance plan the patient is added with, by its ID and its name.
PLAN = ("evergreen-ppo", "Evergreen Health PPO")


def create_account(session_id, seed):
    """A new session ``session_id`` in the clinic's back office, which the conversation's desk
    acts on alone."""
    _back_office("POST", "/sessions", {"session_id": session_id})
    return {"session_id": session_id}


def add_patient(account, last_visit_days_ago=200):
    """Adds the patient the conversation is about, Jordan Ellis, insured with the plan `PLAN`
    names and last seen ``last_visit_days_ago`` days ago, and returns their record as `RECORDS`
    shapes it."""
    today = date.fromisoformat(_records(account)["now"][:10])
    added = _back_office(
        "POST",
        _path(account, "patients"),
        {
            "given_name": "Jordan",
            "family_name": "Ellis",
            "birth_date": "1984-06-02",
            "insurance_plan": PLAN[0],
            "last_visit_date": (today - timedelta(days=last_visit_days_ago)).isoformat(),
        },
    )
    return _patient(added)


def book(account, patient, visit_type, hours_ahead):
    """Books ``patient`` into the first open slot of ``visit_type`` with `PROVIDER` at least
    ``hours_ahead`` hours from now, and returns the appointment."""
    earliest = datetime.fromisoformat(_records(account)["now"]) + timedelta(hours=hours_ahead)
    query = urllib.parse.urlencode(
        {"visit_type": visit_type, "provider_id": PROVIDER, "start_date": earliest.date()}
    )
    slots = _back_office("GET", f"{_path(account, 'slots')}?{query}")["slots"]
    [slot, *_] = [one for one in slots if datetime.fromisoformat(one["start"]) >= earliest]
    return _back_office(
        "POST",
        _path(account, "appointments"),
        {"patient_id": patient["patient_id"], "slot_id": slot["slot_id"], "reason": "A check."},
    )


def snapshot(account):
    """The records as the back office holds them now: the clinic's clock, the session's patients,
    the providers, and the session's appointments."""
    held = _records(account)
    locations = {one["location_id"]: one["name"] for one in held["locations"]}
    return {
        "now": held["now"],
        "patients": [_patient(one) for one in held["patients"]],
        "providers": [_provider(one, locations) for one in held["providers"]],
        "appointments": [_appointment(one) for one in held["appointments"]],
    }


def delete_account(account):
    """The conversation's session, and everything made in it, deleted from the back office
    once its records have been read for the last time."""
    _back_office("DELETE", _path(account))


def _patient(patient):
    return {
        "patient_id": patient["patient_id"],
        "first_name": patient["given_name"],
        "last_name": patient["family_name"],
        "date_of_birth": patient["birth_date"],
        "insurance_plan": patient["insurance_plan"],
        "last_visit_on": patient["last_visit_date"],
        "contacts": patient["proxies"],
    }


def _provider(provider, locations):
    return {
        "provider_id": provider["provider_id"],
        "name": provider["name"],
        "location": locations[provider["location_id"]],
        "insurance_plans": provider["plans"],
        "new_patients": provider["accepting_new_patients"],
    }


def _appointment(appointment):
    start = datetime.fromisoformat(appointment["start"])
    return {
        "appointment_id": appointment["appointment_id"],
        "patient_id": appointment["patient_id"],
        "provider_id": appointment["provider_id"],
        "visit_type": appointment["visit_type"],
        "start": appointment["start"],
        "end": (start + timedelta(minutes=appointment["minutes"])).isoformat(),
        "location": appointment["location_name"],
        "status": appointment["status"],
    }


def _records(account):
    return _back_office("GET", _path(account, "records"))


def _path(account, *rest):
    """The back office's path of the account's session and ``rest``, each part quoted."""
    parts = (account["session_id"], *rest)
    return "/".join(["/sessions", *(urllib.parse.quote(part, safe="") for part in parts)])


def _back_office(method, path, body=None):
    sent = urllib.request.Request(
        f"{os.environ['CLINIC_ADMIN_URL']}{path}",
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {os.environ['CLINIC_ADMIN_TOKEN']}",
        },
    )
    with urllib.request.urlopen(sent, timeout=30) as answered:
        return json.load(answered)

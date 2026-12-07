"""The clinic's scheduling system: its providers and their schedules, and, in each session the
back office starts, that session's patients, appointments, messages to the care team and
transfers to the front desk.

The offices, insurance plans, providers and the day's schedule come from `seed/clinic.json` and
are the same in every session. A provider's slots are the day's schedule on each weekday they
work. The clinic's other patients hold some of them, the same ones in every session, and an
appointment booked in a session holds its slot there. The clinic's clock is fixed, so every
window and notice period holds against it. Sessions live in the service's memory.

The system enforces what belongs to the records:

- a slot is booked only while it is open, in the future and within the 60 days the schedule is
  open for;
- a patient not seen at the clinic in the last 3 years books a new patient visit, and any other
  patient another kind of visit;
- a provider sees a patient only if they take the patient's insurance plan, and a new patient
  only if they are taking new patients;
- a patient holds at most one upcoming appointment of each visit type;
- only the patient, or a proxy their record lists, books, moves or cancels their appointments;
- cancelling or moving an appointment less than 24 hours before it starts charges the $50 late
  cancellation fee.

What depends on the conversation, such as identifying the patient, what they are told and what
they agree to, is the desk's policy, `policy.md`. A tool or back office call the system refuses
raises `Refused`, with a code and a sentence saying why.
"""
from __future__ import annotations

import json
import re
import threading
import zlib
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .logs import event

SEED = Path(__file__).resolve().parent / "seed" / "clinic.json"

BOOKING_WINDOW_DAYS = 60
NEW_PATIENT_AFTER_YEARS = 3
LATE_CANCELLATION_HOURS = 24
LATE_CANCELLATION_FEE = 50
#: Of every ten slots, how many the clinic's other patients hold.
HELD_BY_OTHERS = 3
#: The most slots a search answers.
SEARCH_LIMIT = 10
REPLY_EXPECTED = "within 2 business days"
SELF = "self"
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

_SLOT_ID = re.compile(r"^([a-z]+)-(\d{4}-\d{2}-\d{2})-(\d{2})(\d{2})$")


class Refused(ValueError):
    """A call the clinic refuses: what kind of refusal, why, and the HTTP status the back
    office answers it with."""

    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status

    def as_result(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message}}


def load_seed(path: Path = SEED) -> dict[str, Any]:
    """The clinic's offices, plans, providers, day's schedule and clock."""
    return json.loads(path.read_text(encoding="utf-8"))


def when(start: datetime) -> str:
    """A start time as the patient is told it, such as ``Monday, April 20, 2026 at 9:40 AM``."""
    hour = start.hour % 12 or 12
    half = "AM" if start.hour < 12 else "PM"
    return (f"{DAYS[start.weekday()]}, {start:%B} {start.day}, {start.year} at "
            f"{hour}:{start:%M} {half}")


def _years_before(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year - years)
    except ValueError:
        return day.replace(year=day.year - years, day=28)


@dataclass
class Session:
    """One session's records: its patients, appointments, messages and transfers, each by ID
    where it has one, and the numbers its next IDs take."""

    session_id: str
    patients: dict[str, dict[str, Any]] = field(default_factory=dict)
    appointments: dict[str, dict[str, Any]] = field(default_factory=dict)
    messages: list[dict[str, Any]] = field(default_factory=list)
    transfers: list[dict[str, Any]] = field(default_factory=list)
    numbers: dict[str, int] = field(default_factory=lambda: {"P": 100000, "A": 20000,
                                                             "M": 5000})

    def next_id(self, prefix: str) -> str:
        self.numbers[prefix] += 1
        return f"{prefix}{self.numbers[prefix]}"


class Clinic:
    """The scheduling system over ``seed``: the back office's operations on a session, and the
    desk's tools, run through `call`. One lock keeps every operation whole."""

    def __init__(self, seed: dict[str, Any]) -> None:
        self.name = seed["name"]
        self.zone = ZoneInfo(seed["time_zone"])
        self.now = datetime.fromisoformat(seed["now"]).replace(tzinfo=self.zone)
        self.visit_types = seed["visit_types"]
        self.locations = {one["location_id"]: one for one in seed["locations"]}
        self.plans = {one["plan_id"]: one for one in seed["plans"]}
        self.providers = {one["provider_id"]: one for one in seed["providers"]}
        self.day = [(time.fromisoformat(start), kind) for start, kind in seed["day"]]
        self.sessions: dict[str, Session] = {}
        self.lock = threading.RLock()

    @property
    def open_until(self) -> date:
        """The last day the schedule is open for booking."""
        return self.now.date() + timedelta(days=BOOKING_WINDOW_DAYS)

    # -- sessions --------------------------------------------------------------------------

    def start_session(self, session_id: str) -> dict[str, Any]:
        with self.lock:
            if session_id in self.sessions:
                raise Refused("session_exists", f"a session has the id {session_id!r}")
            self.sessions[session_id] = Session(session_id)
            event("session_started", session=session_id)
            return self.session(session_id)

    def is_session(self, session_id: str) -> bool:
        return session_id in self.sessions

    def session(self, session_id: str) -> dict[str, Any]:
        """The session: its patients' IDs and its transfers to the front desk."""
        held = self._session(session_id)
        return {"session_id": session_id, "patients": sorted(held.patients),
                "transfers": held.transfers}

    def delete_session(self, session_id: str) -> dict[str, Any]:
        with self.lock:
            held = self._session(session_id)
            del self.sessions[session_id]
            event("session_deleted", session=session_id)
            return {"session_id": session_id, "patients": len(held.patients)}

    def _session(self, session_id: str) -> Session:
        if session_id not in self.sessions:
            raise Refused("session_not_found", f"no session has the id {session_id!r}", 404)
        return self.sessions[session_id]

    # -- the back office ---------------------------------------------------------------------

    def add_patient(self, session_id: str, details: dict[str, Any]) -> dict[str, Any]:
        """Adds a patient to the session: ``details`` gives their names, date of birth,
        phone, insurance plan or none, last visit or none, and proxies."""
        with self.lock:
            held = self._session(session_id)
            plan, last = details.get("insurance_plan"), details.get("last_visit_date")
            if plan is not None and plan not in self.plans:
                raise Refused("unknown_plan", f"the clinic knows no plan {plan!r}", 400)
            if last is not None and date.fromisoformat(last) > self.now.date():
                raise Refused("last_visit_in_future", "a last visit can't be after today", 400)
            patient = {"patient_id": held.next_id("P"),
                       "given_name": details["given_name"],
                       "family_name": details["family_name"],
                       "birth_date": details["birth_date"],
                       "phone": details.get("phone") or "555-0100",
                       "insurance_plan": plan, "last_visit_date": last,
                       "proxies": [dict(one) for one in details.get("proxies", [])]}
            held.patients[patient["patient_id"]] = patient
            event("patient_added", session=session_id, patient=patient["patient_id"])
            return patient

    def book_for_patient(self, session_id: str, patient_id: str, slot_id: str,
                         reason: str) -> dict[str, Any]:
        """Books a slot for a patient as the front desk does, under the same rules as the
        desk's booking, recorded as asked for by the patient."""
        with self.lock:
            schedule = Schedule(self, self._session(session_id))
            return schedule.book_appointment(patient_id, slot_id, reason, SELF)

    def open_slots(self, session_id: str, *, visit_type: str | None = None,
                   provider_id: str | None = None, start_date: date | None = None,
                   end_date: date | None = None) -> list[dict[str, Any]]:
        """Every open slot of the session from ``start_date`` to ``end_date``, within the days
        the schedule is open for."""
        with self.lock:
            schedule = Schedule(self, self._session(session_id))
            return schedule.open_slots(visit_type, provider_id, None, start_date, end_date)

    def records(self, session_id: str) -> dict[str, Any]:
        """The session's records, whole, with the clinic's clock, offices, plans and
        providers."""
        with self.lock:
            held = self._session(session_id)
            schedule = Schedule(self, held)
            return {"now": self.now.isoformat(), "time_zone": str(self.zone),
                    "locations": list(self.locations.values()),
                    "plans": list(self.plans.values()),
                    "providers": list(self.providers.values()),
                    "patients": list(held.patients.values()),
                    "appointments": [{**one, **schedule.view(one)}
                                     for one in held.appointments.values()],
                    "care_team_messages": held.messages, "transfers": held.transfers}

    # -- the desk ----------------------------------------------------------------------------

    def call(self, session_id: str, name: str, arguments: dict[str, Any]) -> Any:
        """What the desk's tool ``name`` answers to ``arguments`` on the session's records."""
        with self.lock:
            return getattr(Schedule(self, self._session(session_id)), name)(**arguments)

    def transfer(self, session_id: str, summary: str) -> dict[str, Any]:
        """Hands the session's conversation to the front desk."""
        with self.lock:
            held = self._session(session_id)
            held.transfers.append({"summary": summary, "at": self.now.isoformat(),
                                   "conversation": []})
            event("transferred_to_front_desk", session=session_id, summary=summary)
            return {"transferred": True}

    def record_conversation(self, session_id: str, transcript: list[dict[str, str]]) -> None:
        """Puts the whole conversation on the session's last transfer, for the staff member
        who takes it up."""
        with self.lock:
            self._session(session_id).transfers[-1]["conversation"] = transcript


class Schedule:
    """The desk's tools on one session's records: each method has a tool's name, answers what
    `tools.py` declares and raises `Refused` where the clinic refuses the call."""

    def __init__(self, clinic: Clinic, session: Session) -> None:
        self.clinic, self.session = clinic, session

    # -- the tools ---------------------------------------------------------------------------

    def verify_patient(self, full_name: str, date_of_birth: str) -> dict[str, Any]:
        wanted = " ".join(full_name.split()).casefold()
        for patient in self.session.patients.values():
            if (_full_name(patient).casefold() == wanted
                    and patient["birth_date"] == date_of_birth):
                return {"patient_id": patient["patient_id"], "name": _full_name(patient)}
        raise Refused("no_match", "No patient matches that name and date of birth.")

    def get_patient_profile(self, patient_id: str) -> dict[str, Any]:
        patient = self._patient(patient_id)
        plan = patient["insurance_plan"]
        return {"patient_id": patient_id, "name": _full_name(patient),
                "date_of_birth": patient["birth_date"], "phone": patient["phone"],
                "insurance": None if plan is None else {
                    "plan_id": plan, "plan_name": self.clinic.plans[plan]["name"]},
                "last_visit_date": patient["last_visit_date"],
                "new_patient": self._is_new(patient), "proxies": patient["proxies"]}

    def list_appointments(self, patient_id: str) -> dict[str, Any]:
        self._patient(patient_id)
        return {"appointments": [self.view(one) for one in self._upcoming(patient_id)]}

    def list_providers(self, location_id: str | None = None) -> dict[str, Any]:
        clinic = self.clinic
        return {"providers": [
            {"provider_id": one["provider_id"], "name": one["name"],
             "credentials": one["credentials"], "location_id": one["location_id"],
             "location_name": clinic.locations[one["location_id"]]["name"],
             "plans": [clinic.plans[plan]["name"] for plan in one["plans"]],
             "accepting_new_patients": one["accepting_new_patients"],
             "days": [DAYS[day] for day in one["weekdays"]]}
            for one in clinic.providers.values()
            if location_id is None or one["location_id"] == location_id]}

    def search_open_slots(self, visit_type: str, provider_id: str | None = None,
                          location_id: str | None = None, start_date: str | None = None,
                          end_date: str | None = None) -> dict[str, Any]:
        if provider_id is not None and provider_id not in self.clinic.providers:
            raise Refused("unknown_provider", f"The clinic has no provider {provider_id!r}.")
        first = date.fromisoformat(start_date) if start_date else None
        last = date.fromisoformat(end_date) if end_date else None
        slots = self.open_slots(visit_type, provider_id, location_id, first, last)
        return {"slots": slots[:SEARCH_LIMIT],
                "schedule_open_until": self.clinic.open_until.isoformat()}

    def book_appointment(self, patient_id: str, slot_id: str, reason: str,
                         requested_by: str) -> dict[str, Any]:
        patient = self._patient(patient_id)
        self._check_requester(patient, requested_by, "book")
        slot = self._slot(slot_id)
        self._check_open(slot)
        self._check_may_see(patient, slot)
        self._check_one_of_each(patient, slot["visit_type"])
        return self.view(self._book(patient, slot, reason, requested_by))

    def reschedule_appointment(self, appointment_id: str, new_slot_id: str,
                               requested_by: str) -> dict[str, Any]:
        old = self._booked(appointment_id)
        patient = self._patient(old["patient_id"])
        self._check_requester(patient, requested_by, "move")
        slot = self._slot(new_slot_id)
        if slot["visit_type"] != old["visit_type"]:
            raise Refused("other_visit_type", "An appointment moves only to a slot of the same "
                          f"kind of visit, a {self.clinic.visit_types[old['visit_type']]['name']}.")
        self._check_open(slot)
        self._check_may_see(patient, slot)
        self._end(old, "rescheduled")
        new = self._book(patient, slot, old["reason"], requested_by)
        old["rescheduled_to"] = new["appointment_id"]
        return {"rescheduled": self.view(old), "booked": self.view(new)}

    def cancel_appointment(self, appointment_id: str, reason: str,
                           requested_by: str) -> dict[str, Any]:
        appointment = self._booked(appointment_id)
        self._check_requester(self._patient(appointment["patient_id"]), requested_by, "cancel")
        appointment["cancellation_reason"] = reason
        self._end(appointment, "cancelled")
        return self.view(appointment)

    def message_care_team(self, patient_id: str, topic: str, message: str) -> dict[str, Any]:
        self._patient(patient_id)
        sent = {"message_id": self.session.next_id("M"), "patient_id": patient_id,
                "topic": topic, "message": message, "sent_at": self.clinic.now.isoformat()}
        self.session.messages.append(sent)
        event("care_team_messaged", session=self.session.session_id, patient=patient_id,
              topic=topic)
        return {"message_id": sent["message_id"], "topic": topic,
                "reply_expected": REPLY_EXPECTED}

    # -- the slots ---------------------------------------------------------------------------

    def open_slots(self, visit_type: str | None, provider_id: str | None,
                   location_id: str | None, first: date | None,
                   last: date | None) -> list[dict[str, Any]]:
        """Each open slot from ``first`` to ``last``, soonest first, within the days the
        schedule is open for."""
        clinic = self.clinic
        day = max(first or clinic.now.date(), clinic.now.date())
        last = min(last or clinic.open_until, clinic.open_until)
        found = []
        while day <= last:
            for provider in clinic.providers.values():
                if (day.weekday() not in provider["weekdays"]
                        or provider_id not in (None, provider["provider_id"])
                        or location_id not in (None, provider["location_id"])):
                    continue
                for start, kind in clinic.day:
                    slot = self._slot(_slot_id(provider["provider_id"], day, start))
                    if visit_type in (None, kind) and self._is_open(slot):
                        found.append(slot)
            day += timedelta(days=1)
        return sorted(found, key=lambda slot: (slot["start"], slot["provider_id"]))

    def _slot(self, slot_id: str) -> dict[str, Any]:
        clinic = self.clinic
        matched = _SLOT_ID.match(slot_id)
        provider = clinic.providers.get(matched.group(1)) if matched else None
        if provider is not None:
            day = date.fromisoformat(matched.group(2))
            start = time(int(matched.group(3)), int(matched.group(4)))
            kinds = [kind for at, kind in clinic.day if at == start]
            if kinds and day.weekday() in provider["weekdays"]:
                begins = datetime.combine(day, start, tzinfo=clinic.zone)
                location = clinic.locations[provider["location_id"]]
                return {"slot_id": slot_id, "provider_id": provider["provider_id"],
                        "provider_name": provider["name"], "visit_type": kinds[0],
                        "visit_name": clinic.visit_types[kinds[0]]["name"],
                        "start": begins.isoformat(), "when": when(begins),
                        "minutes": clinic.visit_types[kinds[0]]["minutes"],
                        "location_id": location["location_id"],
                        "location_name": location["name"]}
        raise Refused("no_such_slot", f"There is no slot {slot_id!r} in the schedule.")

    def _is_open(self, slot: dict[str, Any]) -> bool:
        try:
            self._check_open(slot)
        except Refused:
            return False
        return True

    def _check_open(self, slot: dict[str, Any]) -> None:
        clinic = self.clinic
        start = datetime.fromisoformat(slot["start"])
        if start <= clinic.now:
            raise Refused("slot_in_past", "That time has already passed.")
        if start.date() > clinic.open_until:
            raise Refused("beyond_booking_window", "The schedule is open only up to "
                          f"{clinic.open_until.isoformat()}, {BOOKING_WINDOW_DAYS} days ahead; "
                          "later times can't be booked yet.")
        held = zlib.crc32(slot["slot_id"].encode()) % 10 < HELD_BY_OTHERS or any(
            one["slot_id"] == slot["slot_id"] and one["status"] == "booked"
            for one in self.session.appointments.values())
        if held:
            raise Refused("slot_taken", "That slot is no longer open.")

    # -- the checks --------------------------------------------------------------------------

    def _is_new(self, patient: dict[str, Any]) -> bool:
        """Whether the patient needs a new patient visit: not seen at the clinic in the last
        `NEW_PATIENT_AFTER_YEARS` years."""
        last = patient["last_visit_date"]
        cutoff = _years_before(self.clinic.now.date(), NEW_PATIENT_AFTER_YEARS)
        return last is None or date.fromisoformat(last) < cutoff

    def _check_may_see(self, patient: dict[str, Any], slot: dict[str, Any]) -> None:
        clinic = self.clinic
        provider = clinic.providers[slot["provider_id"]]
        new = self._is_new(patient)
        if new and slot["visit_type"] != "new_patient":
            raise Refused("new_patient_visit_needed", "The patient hasn't been seen at the "
                          f"clinic in the last {NEW_PATIENT_AFTER_YEARS} years, so they need a "
                          "new patient visit.")
        if not new and slot["visit_type"] == "new_patient":
            raise Refused("established_patient", "The patient has been seen at the clinic in "
                          f"the last {NEW_PATIENT_AFTER_YEARS} years, so they book a follow-up "
                          "visit or an annual physical, not a new patient visit.")
        plan = patient["insurance_plan"]
        if plan is not None and plan not in provider["plans"]:
            raise Refused("plan_not_taken", f"{provider['name']} doesn't take "
                          f"{clinic.plans[plan]['name']}.")
        if new and not provider["accepting_new_patients"]:
            raise Refused("not_taking_new_patients", f"{provider['name']} isn't taking new "
                          "patients.")

    def _check_one_of_each(self, patient: dict[str, Any], visit_type: str) -> None:
        for held in self._upcoming(patient["patient_id"]):
            if held["visit_type"] == visit_type:
                shown = self.view(held)
                raise Refused("already_booked", "The patient already has an upcoming "
                              f"{shown['visit_name']} ({shown['appointment_id']}, "
                              f"{shown['when']}); reschedule it instead of booking another.")

    def _check_requester(self, patient: dict[str, Any], requested_by: str, action: str) -> None:
        allowed = {SELF, *(proxy["name"].casefold() for proxy in patient["proxies"])}
        if " ".join(requested_by.split()).casefold() not in allowed:
            raise Refused("not_authorised", f"Only the patient, or a proxy listed on their "
                          f"record, can {action} their appointments.")

    # -- the records -------------------------------------------------------------------------

    def _patient(self, patient_id: str) -> dict[str, Any]:
        if patient_id not in self.session.patients:
            raise Refused("patient_not_found", f"No patient has the ID {patient_id!r}.")
        return self.session.patients[patient_id]

    def _booked(self, appointment_id: str) -> dict[str, Any]:
        appointment = self.session.appointments.get(appointment_id)
        if appointment is None:
            raise Refused("appointment_not_found", f"No appointment has the ID "
                          f"{appointment_id!r}.")
        if appointment["status"] != "booked":
            raise Refused("not_booked", f"Appointment {appointment_id} is "
                          f"{appointment['status']}.")
        if datetime.fromisoformat(appointment["start"]) <= self.clinic.now:
            raise Refused("already_started", f"Appointment {appointment_id} has already "
                          "started.")
        return appointment

    def _upcoming(self, patient_id: str) -> list[dict[str, Any]]:
        now = self.clinic.now
        return sorted((one for one in self.session.appointments.values()
                       if one["patient_id"] == patient_id and one["status"] == "booked"
                       and datetime.fromisoformat(one["start"]) > now),
                      key=lambda one: one["start"])

    def _book(self, patient: dict[str, Any], slot: dict[str, Any], reason: str,
              requested_by: str) -> dict[str, Any]:
        appointment = {"appointment_id": self.session.next_id("A"),
                       "patient_id": patient["patient_id"], "provider_id": slot["provider_id"],
                       "slot_id": slot["slot_id"], "visit_type": slot["visit_type"],
                       "start": slot["start"], "minutes": slot["minutes"],
                       "location_id": slot["location_id"], "status": "booked",
                       "reason": reason, "requested_by": requested_by,
                       "late_cancellation_fee": 0}
        self.session.appointments[appointment["appointment_id"]] = appointment
        event("appointment_booked", session=self.session.session_id,
              appointment=appointment["appointment_id"], patient=patient["patient_id"],
              slot=slot["slot_id"])
        return appointment

    def _end(self, appointment: dict[str, Any], status: str) -> None:
        """Cancels or moves ``appointment``, charging the late cancellation fee when it starts
        less than `LATE_CANCELLATION_HOURS` hours from now."""
        hours = (datetime.fromisoformat(appointment["start"]) - self.clinic.now) / timedelta(
            hours=1)
        appointment["status"] = status
        appointment["late_cancellation_fee"] = (
            LATE_CANCELLATION_FEE if hours < LATE_CANCELLATION_HOURS else 0)
        event(f"appointment_{status}", session=self.session.session_id,
              appointment=appointment["appointment_id"],
              late_cancellation_fee=appointment["late_cancellation_fee"])

    def view(self, appointment: dict[str, Any]) -> dict[str, Any]:
        """An appointment as the desk and the back office read it, with its provider's, visit
        type's and office's names and when it starts in words."""
        clinic = self.clinic
        location = clinic.locations[appointment["location_id"]]
        return {"appointment_id": appointment["appointment_id"],
                "patient_id": appointment["patient_id"],
                "provider_id": appointment["provider_id"],
                "provider_name": clinic.providers[appointment["provider_id"]]["name"],
                "visit_type": appointment["visit_type"],
                "visit_name": clinic.visit_types[appointment["visit_type"]]["name"],
                "start": appointment["start"],
                "when": when(datetime.fromisoformat(appointment["start"])),
                "minutes": appointment["minutes"], "location_id": location["location_id"],
                "location_name": location["name"], "location_address": location["address"],
                "status": appointment["status"], "reason": appointment["reason"],
                "requested_by": appointment["requested_by"],
                "late_cancellation_fee": appointment["late_cancellation_fee"]}


def _full_name(patient: dict[str, Any]) -> str:
    return f"{patient['given_name']} {patient['family_name']}"


def _slot_id(provider_id: str, day: date, start: time) -> str:
    return f"{provider_id}-{day.isoformat()}-{start:%H%M}"

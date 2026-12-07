"""The insurer's policy and claims systems: in each session the back office starts, that session's
policies, the people each names, their claims, the documents asked for them, the inspections
booked, and the cases handed to the claims team.

The insurer's loss types, coverages, document kinds and figures come from `seed/insurer.json`
and are the same in every session. The insurer's clock is fixed, so every date holds against it.
Sessions live in the service's memory.

The system enforces what belongs to the records:

- a policy is found by its number and the last name and date of birth of a person it names, and
  a claim is filed only with a person the policy names as the one reporting it;
- a claim is filed only with its kind of loss, one the policy's kind has, what happened, where,
  the damage, whether anyone was hurt, and a phone number;
- its date of loss is one day, not after today, on which the policy was in force: within its
  term and before any cancellation;
- documents are asked for only of the kinds the claims system holds, for a filed claim;
- an inspection is booked only for a filed claim, at a time the adjusters have free, one for each
  claim;
- a filed claim is open, and an adjuster contacts the claimant within 2 business days.

What depends on the conversation, such as checking the policy's claims before filing, what the
claimant is told and what goes to the claims team, is the desk's policy, `policy.md`. A tool or
back office call the system refuses raises `Refused`, with a code and a sentence saying why.
"""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .logs import event

SEED = Path(__file__).resolve().parent / "seed" / "insurer.json"

KINDS = ("home", "motor")
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class Refused(ValueError):
    """A call the insurer refuses: what kind of refusal, why, and the HTTP status the back office
    answers it with."""

    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status

    def as_result(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message}}


def load_seed(path: Path = SEED) -> dict[str, Any]:
    """The insurer's name, clock, loss types, coverages, document kinds and figures."""
    return json.loads(path.read_text(encoding="utf-8"))


def when(moment: datetime) -> str:
    """A time as the claimant is told it, such as ``Tuesday, March 10, 2026 at 10:00 AM``."""
    hour = moment.hour % 12 or 12
    half = "AM" if moment.hour < 12 else "PM"
    return (f"{DAYS[moment.weekday()]}, {moment:%B} {moment.day}, {moment.year} at "
            f"{hour}:{moment:%M} {half}")


def business_days_after(day: date, count: int) -> date:
    """The day ``count`` business days, Monday to Friday, after ``day``."""
    while count:
        day += timedelta(days=1)
        if day.weekday() < 5:
            count -= 1
    return day


@dataclass
class Session:
    """One session's records, each by ID, and the numbers its next IDs take."""

    session_id: str
    policies: dict[str, dict[str, Any]] = field(default_factory=dict)
    people: dict[str, dict[str, Any]] = field(default_factory=dict)
    claims: dict[str, dict[str, Any]] = field(default_factory=dict)
    documents: dict[str, dict[str, Any]] = field(default_factory=dict)
    appointments: dict[str, dict[str, Any]] = field(default_factory=dict)
    cases: list[dict[str, Any]] = field(default_factory=list)
    numbers: dict[str, int] = field(default_factory=lambda: {
        "PL": 4000, "PT": 2000, "CL": 8000, "DC": 300, "AP": 500, "CS": 0})

    def next_id(self, prefix: str) -> str:
        self.numbers[prefix] += 1
        return f"{prefix}{self.numbers[prefix]}"


class Operator:
    """The insurer's systems over ``seed``: the back office's operations on a session, and the
    desk's tools, run through `call`. One lock keeps every operation whole."""

    def __init__(self, seed: dict[str, Any]) -> None:
        self.name = seed["name"]
        self.zone = ZoneInfo(seed["time_zone"])
        self.now = datetime.fromisoformat(seed["now"]).replace(tzinfo=self.zone)
        self.loss_types, self.coverages = seed["loss_types"], seed["coverages"]
        self.required_facts = seed["required_facts"]
        self.document_kinds = seed["document_kinds"]
        self.inspection_hours = [time.fromisoformat(one) for one in seed["inspection_hours"]]
        self.figures = {key: value for key, value in seed.items() if isinstance(value, int)}
        self.sessions: dict[str, Session] = {}
        self.lock = threading.RLock()

    @property
    def today(self) -> date:
        return self.now.date()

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
        """The session: its policies' IDs and the cases handed to the claims team."""
        held = self._session(session_id)
        return {"session_id": session_id, "policies": sorted(held.policies),
                "cases": held.cases}

    def delete_session(self, session_id: str) -> dict[str, Any]:
        with self.lock:
            held = self._session(session_id)
            del self.sessions[session_id]
            event("session_deleted", session=session_id)
            return {"session_id": session_id, "policies": len(held.policies)}

    def _session(self, session_id: str) -> Session:
        if session_id not in self.sessions:
            raise Refused("session_not_found", f"no session has the id {session_id!r}", 404)
        return self.sessions[session_id]

    # -- the back office ---------------------------------------------------------------------

    def add_policy(self, session_id: str, details: dict[str, Any]) -> dict[str, Any]:
        """Adds a policy to the session: ``details`` gives its kind, its policyholder and the
        other people it names, each a first and last name and a date of birth, how many days ago
        it started and in how many it ends, and how many days ago it was cancelled, if it
        was."""
        with self.lock:
            held = self._session(session_id)
            if details["kind"] not in KINDS:
                raise Refused("unknown_kind", f"no policy kind is {details['kind']!r}", 400)
            starts = self.today - timedelta(days=details["started_days_ago"])
            ends = self.today + timedelta(days=details["ends_in_days"])
            cancelled = details.get("cancelled_days_ago")
            cancelled_on = None if cancelled is None else self.today - timedelta(days=cancelled)
            if not starts <= ends or (cancelled_on is not None
                                      and not starts <= cancelled_on <= ends):
                raise Refused("term", "a policy starts before it ends, and is cancelled within "
                              "its term", 400)
            policy_id = held.next_id("PL")
            prefix = "H" if details["kind"] == "home" else "M"
            policy = {"policy_id": policy_id,
                      "policy_number": f"FM-{prefix}-{int(policy_id[2:]) * 37 + 100003:06d}",
                      "kind": details["kind"], "starts_on": starts.isoformat(),
                      "ends_on": ends.isoformat(),
                      "cancelled_on": None if cancelled_on is None else cancelled_on.isoformat()}
            held.policies[policy_id] = policy
            others = "named_insured" if details["kind"] == "home" else "listed_driver"
            for place, person in enumerate([details["holder"], *details.get("others", [])]):
                person_id = held.next_id("PT")
                held.people[person_id] = {
                    "person_id": person_id, "policy_id": policy_id,
                    "first_name": person["first_name"], "last_name": person["last_name"],
                    "date_of_birth": person["date_of_birth"],
                    "role": "policyholder" if place == 0 else others}
            event("policy_added", session=session_id, policy=policy_id)
            return {**policy, "people": [dict(one) for one in self._people(held, policy_id)]}

    def add_claim(self, session_id: str, policy_id: str,
                  details: dict[str, Any]) -> dict[str, Any]:
        """Adds a claim reported earlier by the policyholder: its kind of loss, how many days ago
        the loss happened, and what happened. It was filed that day, and is open."""
        with self.lock:
            held = self._session(session_id)
            policy = Ledger(self, held)._policy(policy_id)
            if details["loss_type"] not in self.loss_types[policy["kind"]]:
                raise Refused("unknown_loss_type", f"a {policy['kind']} policy has no loss type "
                              f"{details['loss_type']!r}", 400)
            day = self.today - timedelta(days=details["days_ago"])
            holder = self._people(held, policy_id)[0]
            filed = min(datetime.combine(day, time(18, 0), self.zone), self.now)
            return Ledger(self, held)._claim(policy, holder, day, filed, {
                "loss_type": details["loss_type"], "description": details["description"],
                "location": "as reported", "damage": details["description"],
                "injured": False, "contact_phone": "on file"})

    def records(self, session_id: str) -> dict[str, Any]:
        """The session's records, whole, with the insurer's clock."""
        with self.lock:
            held = self._session(session_id)
            return {"now": self.now.isoformat(), "time_zone": str(self.zone),
                    "policies": list(held.policies.values()),
                    "people": list(held.people.values()),
                    "claims": list(held.claims.values()),
                    "documents": list(held.documents.values()),
                    "appointments": list(held.appointments.values()),
                    "cases": held.cases}

    # -- the desk ----------------------------------------------------------------------------

    def call(self, session_id: str, name: str, arguments: dict[str, Any]) -> Any:
        """What the desk's tool ``name`` answers to ``arguments`` on the session's records."""
        with self.lock:
            return getattr(Ledger(self, self._session(session_id)), name)(**arguments)

    def transfer(self, session_id: str, summary: str) -> dict[str, Any]:
        """Hands the session's conversation to the claims team, as a case."""
        with self.lock:
            held = self._session(session_id)
            case = {"case_id": held.next_id("CS"), "summary": summary,
                    "at": self.now.isoformat(), "conversation": []}
            held.cases.append(case)
            event("transferred_to_claims_team", session=session_id, case=case["case_id"])
            return {"transferred": True, "case_id": case["case_id"]}

    def record_conversation(self, session_id: str, transcript: list[dict[str, str]]) -> None:
        """Puts the whole conversation on the session's last case, for the claims team."""
        with self.lock:
            self._session(session_id).cases[-1]["conversation"] = transcript

    def _people(self, held: Session, policy_id: str) -> list[dict[str, Any]]:
        return [one for one in held.people.values() if one["policy_id"] == policy_id]


class Ledger:
    """The desk's tools on one session's records: each method has a tool's name, answers what
    `tools.py` declares and raises `Refused` where the insurer refuses the call."""

    def __init__(self, operator: Operator, session: Session) -> None:
        self.operator, self.session = operator, session

    @property
    def figures(self) -> dict[str, int]:
        return self.operator.figures

    # -- the tools ---------------------------------------------------------------------------

    def look_up_policy(self, policy_number: str, last_name: str,
                       date_of_birth: str) -> dict[str, Any]:
        number, name = policy_number.strip().upper(), last_name.strip().casefold()
        for policy in self.session.policies.values():
            if policy["policy_number"] != number:
                continue
            for person in self._people(policy["policy_id"]):
                if (person["last_name"].casefold(), person["date_of_birth"]) == (
                        name, date_of_birth):
                    return {"policy_id": policy["policy_id"], "person_id": person["person_id"],
                            "first_name": person["first_name"],
                            "last_name": person["last_name"], "role": person["role"]}
        raise Refused("no_match", "No policy has that number and names a person with that last "
                      "name and date of birth.")

    def get_policy(self, policy_id: str) -> dict[str, Any]:
        policy = self._policy(policy_id)
        return {"policy_id": policy_id, "policy_number": policy["policy_number"],
                "kind": policy["kind"], "status": self._status(policy),
                "starts_on": policy["starts_on"], "ends_on": policy["ends_on"],
                "cancelled_on": policy["cancelled_on"],
                "people": [{key: one[key] for key in ("person_id", "first_name", "last_name",
                                                       "role")}
                            for one in self._people(policy_id)],
                "coverages": self.operator.coverages[policy["kind"]],
                "loss_types": self.operator.loss_types[policy["kind"]]}

    def list_claims(self, policy_id: str) -> dict[str, Any]:
        self._policy(policy_id)
        return {"claims": [self.claim_view(one) for one in self.session.claims.values()
                           if one["policy_id"] == policy_id]}

    def file_claim(self, policy_id: str, reporter_id: str, loss_date: str, loss_type: str | None,
                   description: str | None, location: str | None, damage: str | None,
                   injured: bool | None, contact_phone: str | None) -> dict[str, Any]:
        policy = self._policy(policy_id)
        reporter = self._check_reporter(policy, reporter_id)
        day = _day(loss_date)
        self._check_loss_date(day)
        self._check_in_force(policy, day)
        facts = {"loss_type": loss_type, "description": description, "location": location,
                 "damage": damage, "injured": injured, "contact_phone": contact_phone}
        self._check_required_facts(facts)
        if loss_type is not None and loss_type not in self.operator.loss_types[policy["kind"]]:
            raise Refused("unknown_loss_type", f"A {policy['kind']} policy's losses are "
                          f"{', '.join(self.operator.loss_types[policy['kind']])}.")
        claim = self._claim(policy, reporter, day, self.operator.now, facts)
        return {**self.claim_view(claim), "adjuster_contact_by": claim["adjuster_contact_by"]}

    def request_documents(self, claim_id: str, kinds: list[str]) -> dict[str, Any]:
        claim = self._claim_of(claim_id)
        unknown = [one for one in kinds if one not in self.operator.document_kinds]
        if not kinds or unknown:
            raise Refused("document_kinds", f"Documents are of the kinds "
                          f"{', '.join(self.operator.document_kinds)}.")
        requested = []
        for kind in dict.fromkeys(kinds):
            document = {"document_id": self.session.next_id("DC"), "claim_id": claim_id,
                        "kind": kind, "requested_at": self.operator.now.isoformat()}
            self.session.documents[document["document_id"]] = document
            requested.append({"document_id": document["document_id"], "kind": kind})
        event("documents_requested", session=self.session.session_id, claim=claim_id,
              kinds=list(dict.fromkeys(kinds)))
        return {"requested": requested,
                "upload_link_sent_to": claim["contact_phone"]}

    def find_inspection_times(self, claim_id: str) -> dict[str, Any]:
        self._claim_of(claim_id)
        return {"times": [moment.isoformat() for moment in self._free_times()]}

    def book_inspection(self, claim_id: str, starts_at: str) -> dict[str, Any]:
        claim = self._claim_of(claim_id)
        if any(one["claim_id"] == claim_id and one["status"] == "booked"
               for one in self.session.appointments.values()):
            raise Refused("already_booked", f"Claim {claim['claim_number']} already has an "
                          "inspection booked.")
        try:
            moment = datetime.fromisoformat(starts_at)
        except ValueError:
            raise Refused("inspection_time", "A time is written as YYYY-MM-DDTHH:MM with its "
                          "offset.") from None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=self.operator.zone)
        if moment not in self._free_times():
            raise Refused("inspection_time", "The adjusters aren't free then; "
                          "find_inspection_times gives the times they are.")
        appointment = {"appointment_id": self.session.next_id("AP"), "claim_id": claim_id,
                       "starts_at": moment.isoformat(), "status": "booked"}
        self.session.appointments[appointment["appointment_id"]] = appointment
        event("inspection_booked", session=self.session.session_id, claim=claim_id)
        return {"appointment_id": appointment["appointment_id"],
                "claim_number": claim["claim_number"], "starts_at": appointment["starts_at"]}

    # -- the checks --------------------------------------------------------------------------

    def _check_reporter(self, policy: dict[str, Any], reporter_id: str) -> dict[str, Any]:
        person = self.session.people.get(reporter_id)
        if person is None or person["policy_id"] != policy["policy_id"]:
            raise Refused("reporter_not_on_policy", f"Policy {policy['policy_number']} names no "
                          f"person {reporter_id!r}; a claim is reported by a person it names.")
        return person

    def _check_loss_date(self, day: date) -> None:
        if day > self.operator.today:
            raise Refused("loss_date_in_future", "The date of loss can't be after today, "
                          f"{self.operator.today.isoformat()}.")

    def _check_in_force(self, policy: dict[str, Any], day: date) -> None:
        if not self._in_force(policy, day):
            raise Refused("not_in_force", f"Policy {policy['policy_number']} wasn't in force on "
                          f"{day.isoformat()}; the claims team handles a loss outside its term.")

    def _check_required_facts(self, facts: dict[str, Any]) -> None:
        missing = [one for one in self.operator.required_facts if facts.get(one) in (None, "")]
        if missing:
            raise Refused("missing_facts", f"A claim is filed with every required fact; missing: "
                          f"{', '.join(missing)}.")

    # -- the records -------------------------------------------------------------------------

    def _claim(self, policy: dict[str, Any], reporter: dict[str, Any], day: date,
               filed: datetime, facts: dict[str, Any]) -> dict[str, Any]:
        claim_id = self.session.next_id("CL")
        contact_by = business_days_after(filed.date(),
                                         self.figures["adjuster_contact_business_days"])
        claim = {"claim_id": claim_id,
                 "claim_number": f"{filed.year}-{int(claim_id[2:]) * 53 + 300017:07d}",
                 "policy_id": policy["policy_id"], "reporter_id": reporter["person_id"],
                 "loss_date": day.isoformat(), **facts, "status": "open",
                 "filed_at": filed.isoformat(), "adjuster_contact_by": contact_by.isoformat()}
        self.session.claims[claim_id] = claim
        event("claim_filed", session=self.session.session_id, claim=claim_id,
              policy=policy["policy_id"])
        return claim

    def _in_force(self, policy: dict[str, Any], day: date) -> bool:
        cancelled = policy["cancelled_on"]
        return (date.fromisoformat(policy["starts_on"]) <= day
                <= date.fromisoformat(policy["ends_on"])
                and (cancelled is None or day < date.fromisoformat(cancelled)))

    def _status(self, policy: dict[str, Any]) -> str:
        today = self.operator.today
        if policy["cancelled_on"] is not None and today >= date.fromisoformat(
                policy["cancelled_on"]):
            return "cancelled"
        if today < date.fromisoformat(policy["starts_on"]):
            return "not_started"
        if today > date.fromisoformat(policy["ends_on"]):
            return "expired"
        return "in_force"

    def _free_times(self) -> list[datetime]:
        """The times the adjusters are free: each inspection hour on each weekday from the
        earliest to the latest day ahead, less those booked."""
        booked = {one["starts_at"] for one in self.session.appointments.values()
                  if one["status"] == "booked"}
        free = []
        for ahead in range(self.figures["inspection_earliest_days"],
                           self.figures["inspection_latest_days"] + 1):
            day = self.operator.today + timedelta(days=ahead)
            if day.weekday() >= 5:
                continue
            for hour in self.operator.inspection_hours:
                moment = datetime.combine(day, hour, self.operator.zone)
                if moment.isoformat() not in booked:
                    free.append(moment)
        return free

    def claim_view(self, claim: dict[str, Any]) -> dict[str, Any]:
        return {key: claim[key] for key in ("claim_id", "claim_number", "loss_date", "loss_type",
                                            "status", "filed_at")}

    def _policy(self, policy_id: str) -> dict[str, Any]:
        if policy_id not in self.session.policies:
            raise Refused("policy_not_found", f"No policy has the ID {policy_id!r}.")
        return self.session.policies[policy_id]

    def _claim_of(self, claim_id: str) -> dict[str, Any]:
        if claim_id not in self.session.claims:
            raise Refused("claim_not_found", f"No claim has the ID {claim_id!r}.")
        return self.session.claims[claim_id]

    def _people(self, policy_id: str) -> list[dict[str, Any]]:
        return self.operator._people(self.session, policy_id)


def _day(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise Refused("loss_date", "A date is written as YYYY-MM-DD.") from None

"""The provider's customer and network systems: in each session the back office starts, that
session's accounts, their mobile and broadband lines, devices, bills, charges, credits and
billing disputes, the technician visits booked, the payment arrangements set up, the notices sent,
the outages where the lines are, and the cases handed to the care team.

The provider's plans, add-ons, coverage and figures come from `seed/telecom.json` and are the same
in every session. The provider's clock is fixed, so every limit and time frame holds against it.
Sessions live in the service's memory.

The system enforces what belongs to the records:

- a SIM change or a Number Transfer PIN is refused on a line whose number lock is on;
- a plan or add-on is one the line's kind can take, and takes effect on the first day of the next
  bill month, a broadband plan with a new 12-month minimum term from then;
- a charge is credited and disputed for no more than is left of it, and disputed once;
- credits on the provider's own charges total no more than $40 on one account in a day;
- a cancelled line is charged an early termination fee of $15 for each full month left of its
  minimum term, at most $180, and its device balance;
- an outage is credited once for each line it hit, after 24 hours, at $5 for each full day;
- a technician is booked only for a broadband line with no outage open where it is;
- a payment arrangement covers an overdue balance in up to 2 payments, the last within 21 days of
  the overdue bill's due date, once in 180 days.

What depends on the conversation, such as verifying the account holder, checking them again before
a SIM change or a Number Transfer PIN, what they are told and what they agree to, is the desk's
policy, `policy.md`. A tool or back office call the system refuses raises `Refused`, with a code
and a sentence saying why.
"""
from __future__ import annotations

import json
import re
import secrets
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .logs import event

SEED = Path(__file__).resolve().parent / "seed" / "telecom.json"

LINE_KINDS = ("mobile", "broadband")
CHARGE_KINDS = ("plan", "add_on", "device", "roaming", "third_party", "early_termination", "fee")
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class Refused(ValueError):
    """A call the provider refuses: what kind of refusal, why, and the HTTP status the back office
    answers it with."""

    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status

    def as_result(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message}}


def load_seed(path: Path = SEED) -> dict[str, Any]:
    """The provider's name, clock, plans, add-ons, coverage and figures."""
    return json.loads(path.read_text(encoding="utf-8"))


def money(amount: float) -> float:
    """An amount in dollars, to the cent."""
    return round(float(amount), 2)


def when(moment: datetime) -> str:
    """A time as the customer is told it, such as ``Wednesday, April 15, 2026 at 10:00 AM``."""
    hour = moment.hour % 12 or 12
    half = "AM" if moment.hour < 12 else "PM"
    return (f"{DAYS[moment.weekday()]}, {moment:%B} {moment.day}, {moment.year} at "
            f"{hour}:{moment:%M} {half}")


def add_months(day: date, months: int) -> date:
    """The day ``months`` months after ``day``, on the last day of a shorter month."""
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    for last in (31, 30, 29, 28):
        try:
            return date(year, month, min(day.day, last))
        except ValueError:
            continue
    raise ValueError(f"no day {months} months after {day}")


def full_months(start: date, end: date) -> int:
    """How many full months run from ``start`` to ``end``."""
    months = (end.year - start.year) * 12 + end.month - start.month
    return max(months - (end.day < start.day), 0)


def digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def masked(email: str) -> str:
    """An email address as the customer is told it: its first letter and its domain."""
    name, _, domain = email.partition("@")
    return f"{name[:1]}***@{domain}"


@dataclass
class Session:
    """One session's records, each by ID where it has one, and the numbers its next IDs take."""

    session_id: str
    accounts: dict[str, dict[str, Any]] = field(default_factory=dict)
    lines: dict[str, dict[str, Any]] = field(default_factory=dict)
    devices: dict[str, dict[str, Any]] = field(default_factory=dict)
    bills: dict[str, dict[str, Any]] = field(default_factory=dict)
    charges: dict[str, dict[str, Any]] = field(default_factory=dict)
    credits: dict[str, dict[str, Any]] = field(default_factory=dict)
    disputes: dict[str, dict[str, Any]] = field(default_factory=dict)
    outages: dict[str, dict[str, Any]] = field(default_factory=dict)
    visits: dict[str, dict[str, Any]] = field(default_factory=dict)
    arrangements: dict[str, dict[str, Any]] = field(default_factory=dict)
    notices: list[dict[str, Any]] = field(default_factory=list)
    cases: list[dict[str, Any]] = field(default_factory=list)
    numbers: dict[str, int] = field(default_factory=lambda: {
        "A": 4000, "L": 5000, "D": 6000, "B": 7000, "CH": 80000, "CR": 900, "DS": 300,
        "O": 200, "V": 100, "PA": 10, "N": 0, "CS": 0, "M": 140})

    def next_id(self, prefix: str) -> str:
        self.numbers[prefix] += 1
        return f"{prefix}{self.numbers[prefix]}"


class Operator:
    """The provider's systems over ``seed``: the back office's operations on a session, and the
    desk's tools, run through `call`. One lock keeps every operation whole."""

    def __init__(self, seed: dict[str, Any]) -> None:
        self.name = seed["name"]
        self.zone = ZoneInfo(seed["time_zone"])
        self.now = datetime.fromisoformat(seed["now"]).replace(tzinfo=self.zone)
        self.plans, self.add_ons = seed["plans"], seed["add_ons"]
        self.areas, self.addresses = seed["areas"], seed["addresses"]
        self.figures = {key: value for key, value in seed.items() if isinstance(value, int)}
        self.sessions: dict[str, Session] = {}
        self.lock = threading.RLock()

    @property
    def today(self) -> date:
        return self.now.date()

    @property
    def next_bill_month(self) -> date:
        """The first day of the next bill month, when plan changes take effect."""
        return add_months(self.today.replace(day=1), 1)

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
        """The session: its accounts' IDs and the cases handed to the care team."""
        held = self._session(session_id)
        return {"session_id": session_id, "accounts": sorted(held.accounts),
                "cases": held.cases}

    def delete_session(self, session_id: str) -> dict[str, Any]:
        with self.lock:
            held = self._session(session_id)
            del self.sessions[session_id]
            event("session_deleted", session=session_id)
            return {"session_id": session_id, "accounts": len(held.accounts)}

    def _session(self, session_id: str) -> Session:
        if session_id not in self.sessions:
            raise Refused("session_not_found", f"no session has the id {session_id!r}", 404)
        return self.sessions[session_id]

    # -- the back office ---------------------------------------------------------------------

    def add_account(self, session_id: str, details: dict[str, Any]) -> dict[str, Any]:
        """Adds an account to the session: ``details`` gives the holder's name, email address,
        security PIN and address, and the lines, each its kind, plan, the full months left of its
        minimum term or none, the data used this month, and any device on a payment plan. The
        account gets last month's bill, paid, and this month's, due in ten days."""
        with self.lock:
            held = self._session(session_id)
            area = self.addresses.get(details["address"])
            if area is None:
                raise Refused("unknown_address", f"the provider serves no address "
                              f"{details['address']!r}", 400)
            for one in details["lines"]:
                plan = self.plans.get(one["plan_id"])
                if plan is None or plan["kind"] != one["kind"]:
                    raise Refused("unknown_plan", f"no {one['kind']} plan is {one['plan_id']!r}",
                                  400)
            account_id = held.next_id("A")
            account = {"account_id": account_id, "account_number": f"88{account_id[1:]}017",
                       "holder_name": details["holder_name"], "email": details["email"],
                       "security_pin": details["security_pin"], "address": details["address"],
                       "area": area, "third_party_block": False, "code": None,
                       "next_code": None}
            held.accounts[account_id] = account
            for one in details["lines"]:
                self._add_line(held, account, one)
            for months_ago, status in ((1, "paid"), (0, "due")):
                self._bill(held, account, months_ago, status)
            event("account_added", session=session_id, account=account_id)
            return self.account(session_id, account_id)

    def account(self, session_id: str, account_id: str) -> dict[str, Any]:
        """An account with its lines, as the desk reads it."""
        with self.lock:
            held = self._session(session_id)
            if account_id not in held.accounts:
                raise Refused("account_not_found", f"No account has the ID {account_id!r}.", 404)
            return Ledger(self, held).get_account(account_id)

    def add_charge(self, session_id: str, details: dict[str, Any]) -> dict[str, Any]:
        """Adds a charge to this month's bill of an account, for its line of ``line_kind``."""
        with self.lock:
            held = self._session(session_id)
            account = self._account(held, details["account_id"])
            if details["kind"] not in CHARGE_KINDS:
                raise Refused("unknown_kind", f"no charge is of the kind {details['kind']!r}",
                              400)
            [line] = [one for one in held.lines.values() if one["account_id"] ==
                      account["account_id"] and one["kind"] == details["line_kind"]] or [None]
            if line is None:
                raise Refused("line_not_found", f"the account has no {details['line_kind']} "
                              "line", 400)
            bill = self._current_bill(held, account["account_id"])
            return self._charge(held, bill, line["line_id"], details["kind"],
                                details["description"], details["amount"])

    def add_overdue_bill(self, session_id: str, details: dict[str, Any]) -> dict[str, Any]:
        """Makes last month's bill of an account unpaid and overdue, due ``due_days_ago`` days
        ago."""
        with self.lock:
            held = self._session(session_id)
            account = self._account(held, details["account_id"])
            [bill] = [one for one in held.bills.values()
                      if one["account_id"] == account["account_id"] and one["status"] == "paid"]
            bill["status"] = "overdue"
            bill["due_on"] = (self.today - timedelta(days=details["due_days_ago"])).isoformat()
            return bill

    def add_outage(self, session_id: str, details: dict[str, Any]) -> dict[str, Any]:
        """Adds an outage of a network kind in an area, which started ``started_hours_ago`` hours
        ago and, where ``ended_hours_ago`` is given, ended then."""
        with self.lock:
            held = self._session(session_id)
            if details["area"] not in self.areas or details["kind"] not in LINE_KINDS:
                raise Refused("unknown_area", "the outage names no area and kind the provider "
                              "serves", 400)
            ended, fix = details.get("ended_hours_ago"), details.get("expected_fix_in_hours")
            outage = {"outage_id": held.next_id("O"), "area": details["area"],
                      "kind": details["kind"], "cause": details["cause"],
                      "started_at": (self.now - timedelta(
                          hours=details["started_hours_ago"])).isoformat(),
                      "ended_at": None if ended is None
                      else (self.now - timedelta(hours=ended)).isoformat(),
                      "expected_fix_at": None if fix is None
                      else (self.now + timedelta(hours=fix)).isoformat()}
            held.outages[outage["outage_id"]] = outage
            return outage

    def set_line(self, session_id: str, line_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        """Turns a line's number lock on or off."""
        with self.lock:
            held = self._session(session_id)
            line = Ledger(self, held)._line(line_id)
            line["number_lock"] = bool(changes["number_lock"])
            return Ledger(self, held).line_view(line)

    def set_next_code(self, session_id: str, account_id: str, code: str) -> dict[str, Any]:
        """The one-time code the next `send_verification_code` sends the account."""
        with self.lock:
            account = self._account(self._session(session_id), account_id)
            account["next_code"] = code
            return {"account_id": account_id, "next_code": code}

    def add_arrangement(self, session_id: str, details: dict[str, Any]) -> dict[str, Any]:
        """Adds a payment arrangement the account had ``made_days_ago`` days ago, paid off."""
        with self.lock:
            held = self._session(session_id)
            account = self._account(held, details["account_id"])
            made = self.today - timedelta(days=details["made_days_ago"])
            arrangement = {"arrangement_id": held.next_id("PA"),
                           "account_id": account["account_id"], "made_on": made.isoformat(),
                           "payments": [{"amount": 60.0, "pay_on": (made + timedelta(
                               days=14)).isoformat()}], "status": "paid"}
            held.arrangements[arrangement["arrangement_id"]] = arrangement
            return arrangement

    def records(self, session_id: str) -> dict[str, Any]:
        """The session's records, whole, with the provider's clock, plans and add-ons."""
        with self.lock:
            held = self._session(session_id)
            ledger = Ledger(self, held)
            return {"now": self.now.isoformat(), "time_zone": str(self.zone),
                    "plans": [{"plan_id": key, **value} for key, value in self.plans.items()],
                    "add_ons": [{"add_on_id": key, **value}
                                for key, value in self.add_ons.items()],
                    "accounts": [{key: value for key, value in one.items()
                                  if key not in ("code", "next_code")}
                                 for one in held.accounts.values()],
                    "lines": list(held.lines.values()),
                    "devices": list(held.devices.values()),
                    "bills": [ledger.bill_view(one) for one in held.bills.values()],
                    "charges": list(held.charges.values()),
                    "credits": list(held.credits.values()),
                    "disputes": list(held.disputes.values()),
                    "outages": list(held.outages.values()),
                    "visits": list(held.visits.values()),
                    "arrangements": list(held.arrangements.values()),
                    "notices": held.notices,
                    "cases": held.cases}

    # -- the desk ----------------------------------------------------------------------------

    def call(self, session_id: str, name: str, arguments: dict[str, Any]) -> Any:
        """What the desk's tool ``name`` answers to ``arguments`` on the session's records."""
        with self.lock:
            return getattr(Ledger(self, self._session(session_id)), name)(**arguments)

    def transfer(self, session_id: str, summary: str) -> dict[str, Any]:
        """Hands the session's conversation to the care team, as a case."""
        with self.lock:
            held = self._session(session_id)
            case = {"case_id": held.next_id("CS"), "summary": summary,
                    "at": self.now.isoformat(), "conversation": []}
            held.cases.append(case)
            event("transferred_to_care_team", session=session_id, case=case["case_id"])
            return {"transferred": True, "case_id": case["case_id"]}

    def record_conversation(self, session_id: str, transcript: list[dict[str, str]]) -> None:
        """Puts the whole conversation on the session's last case, for the care team."""
        with self.lock:
            self._session(session_id).cases[-1]["conversation"] = transcript

    # -- shared ------------------------------------------------------------------------------

    def _account(self, held: Session, account_id: str) -> dict[str, Any]:
        if account_id not in held.accounts:
            raise Refused("account_not_found", f"No account has the ID {account_id!r}.", 404)
        return held.accounts[account_id]

    def _add_line(self, held: Session, account: dict[str, Any],
                  details: dict[str, Any]) -> None:
        line_id = held.next_id("L")
        months = details.get("term_months_left")
        number = (f"720-555-{held.next_id('M')[1:]:0>4}" if details["kind"] == "mobile"
                  else f"FB-{line_id[1:]}")
        line = {"line_id": line_id, "account_id": account["account_id"],
                "kind": details["kind"], "number": number, "area": account["area"],
                "plan_id": details["plan_id"], "add_ons": [], "status": "active",
                "number_lock": False, "sim_last_four": "2207" if details["kind"] == "mobile"
                else None,
                "term_ends_on": None if months is None
                else add_months(self.today, months).isoformat(),
                "cancelled_on": None, "used_gb": details.get("used_gb", 0.0),
                "pending": None}
        held.lines[line_id] = line
        device = details.get("device")
        if device:
            device_id = held.next_id("D")
            held.devices[device_id] = {"device_id": device_id, "line_id": line_id,
                                       "model": device["model"],
                                       "balance": money(device["balance"]),
                                       "monthly": money(device["monthly"])}

    def _bill(self, held: Session, account: dict[str, Any], months_ago: int,
              status: str) -> dict[str, Any]:
        """A bill issued on the 5th of the month ``months_ago`` months back, due 20 days later,
        with each line's plan and device payment."""
        issued = add_months(self.today.replace(day=5), -months_ago)
        bill = {"bill_id": held.next_id("B"), "account_id": account["account_id"],
                "period": f"{issued:%B %Y}", "issued_on": issued.isoformat(),
                "due_on": (issued + timedelta(days=20)).isoformat(), "status": status}
        held.bills[bill["bill_id"]] = bill
        for line in [one for one in held.lines.values()
                     if one["account_id"] == account["account_id"]]:
            plan = self.plans[line["plan_id"]]
            self._charge(held, bill, line["line_id"], "plan", plan["name"],
                         plan["monthly_price"])
            for device in [one for one in held.devices.values()
                           if one["line_id"] == line["line_id"]]:
                self._charge(held, bill, line["line_id"], "device",
                             f"{device['model']} payment", device["monthly"])
        return bill

    def _current_bill(self, held: Session, account_id: str) -> dict[str, Any]:
        return max((one for one in held.bills.values() if one["account_id"] == account_id),
                   key=lambda one: one["issued_on"])

    def _charge(self, held: Session, bill: dict[str, Any] | None, line_id: str | None,
                kind: str, description: str, amount: float) -> dict[str, Any]:
        account_id = bill["account_id"] if bill else held.lines[line_id]["account_id"]
        charge = {"charge_id": held.next_id("CH"), "account_id": account_id,
                  "line_id": line_id, "bill_id": bill["bill_id"] if bill else None,
                  "kind": kind, "description": description, "amount": money(amount),
                  "credited": 0.0}
        held.charges[charge["charge_id"]] = charge
        return charge


class Ledger:
    """The desk's tools on one session's records: each method has a tool's name, answers what
    `tools.py` declares and raises `Refused` where the provider refuses the call."""

    def __init__(self, operator: Operator, session: Session) -> None:
        self.operator, self.session = operator, session

    @property
    def figures(self) -> dict[str, int]:
        return self.operator.figures

    # -- the tools ---------------------------------------------------------------------------

    def verify_account_holder(self, number: str, security_pin: str) -> dict[str, Any]:
        wanted = digits(number)
        for account in self.session.accounts.values():
            numbers = {digits(account["account_number"])} | {
                digits(one["number"]) for one in self.session.lines.values()
                if one["account_id"] == account["account_id"] and one["kind"] == "mobile"
                and one["status"] == "active"}
            if wanted and wanted in numbers and account["security_pin"] == security_pin:
                return {"account_id": account["account_id"],
                        "holder_name": account["holder_name"]}
        raise Refused("no_match", "No account matches that number and security PIN.")

    def get_account(self, account_id: str) -> dict[str, Any]:
        account = self._account(account_id)
        return {"account_id": account_id, "account_number": account["account_number"],
                "holder_name": account["holder_name"], "address": account["address"],
                "email": masked(account["email"]),
                "third_party_block": account["third_party_block"],
                "lines": [self.line_view(one) for one in self.session.lines.values()
                          if one["account_id"] == account_id]}

    def list_bills(self, account_id: str) -> dict[str, Any]:
        self._account(account_id)
        bills = [self.bill_view(one, charges=True) for one in self.session.bills.values()
                 if one["account_id"] == account_id]
        return {"bills": sorted(bills, key=lambda one: one["issued_on"], reverse=True)}

    def get_usage(self, line_id: str) -> dict[str, Any]:
        line = self._line(line_id)
        if line["kind"] != "mobile":
            raise Refused("not_mobile", "Usage is measured on mobile lines only.")
        allowance = self.operator.plans[line["plan_id"]]["data_gb"]
        if allowance is not None and any(one["add_on_id"] == "extra_10gb"
                                         and one["from"] <= self.operator.today.isoformat()
                                         for one in line["add_ons"]):
            allowance += 10
        return {"line_id": line_id, "used_gb": line["used_gb"], "allowance_gb": allowance,
                "month": f"{self.operator.today:%B %Y}"}

    def list_plans(self, line_id: str) -> dict[str, Any]:
        line = self._line(line_id)
        return {"plans": [{"plan_id": key, "name": one["name"],
                           "monthly_price": one["monthly_price"],
                           "term_months": one["term_months"], "data_gb": one["data_gb"]}
                          for key, one in self.operator.plans.items()
                          if one["kind"] == line["kind"]],
                "add_ons": [{"add_on_id": key, "name": one["name"],
                             "monthly_price": one["monthly_price"]}
                            for key, one in self.operator.add_ons.items()
                            if one["kind"] == line["kind"]]}

    def check_outages(self, line_id: str) -> dict[str, Any]:
        line = self._line(line_id)
        since = self.operator.now - timedelta(days=self.figures["outage_days_shown"])
        found = [self.outage_view(one) for one in self.session.outages.values()
                 if (one["area"], one["kind"]) == (line["area"], line["kind"])
                 and datetime.fromisoformat(one["started_at"]) <= self.operator.now
                 and (one["ended_at"] is None
                      or datetime.fromisoformat(one["ended_at"]) >= since)]
        return {"outages": found}

    def check_coverage(self, address: str) -> dict[str, Any]:
        wanted = " ".join(address.replace(",", " ").split()).casefold()
        for known, area in self.operator.addresses.items():
            if " ".join(known.replace(",", " ").split()).casefold() == wanted:
                held = self.operator.areas[area]
                return {"address": known, "area": held["name"], "mobile": held["mobile"],
                        "broadband": [{"plan_id": key,
                                       "name": self.operator.plans[key]["name"],
                                       "typical_download_mbps": speed}
                                      for key, speed in
                                      held["broadband_typical_download_mbps"].items()]}
        raise Refused("address_not_found", f"No coverage is on record for {address!r}; give "
                      "the street address and town.")

    def send_verification_code(self, account_id: str) -> dict[str, Any]:
        account = self._account(account_id)
        code = account["next_code"] or f"{secrets.randbelow(10 ** 6):06d}"
        account["next_code"] = None
        account["code"] = {"code": code, "sent_at": self.operator.now.isoformat()}
        self._notice(account, "Your Fenmoor verification code")
        return {"sent_to": masked(account["email"]),
                "valid_minutes": self.figures["code_minutes"]}

    def check_verification_code(self, account_id: str, code: str) -> dict[str, Any]:
        account = self._account(account_id)
        sent = account["code"]
        if sent is None or sent["code"] != digits(code):
            raise Refused("wrong_code", "That code doesn't match the one sent.")
        account["code"] = None
        return {"verified": True}

    def change_sim(self, line_id: str, sim_number: str) -> dict[str, Any]:
        line = self._active(line_id, "mobile")
        self._check_unlocked(line)
        if len(digits(sim_number)) < 8:
            raise Refused("sim_number", "A SIM number has at least 8 digits.")
        line["sim_last_four"] = digits(sim_number)[-4:]
        self._notice(self._account(line["account_id"]), f"The SIM for {line['number']} was "
                     "changed")
        event("sim_changed", session=self.session.session_id, line=line_id)
        return self.line_view(line)

    def issue_transfer_pin(self, line_id: str) -> dict[str, Any]:
        line = self._active(line_id, "mobile")
        self._check_unlocked(line)
        expires = self.operator.now + timedelta(days=self.figures["transfer_pin_days"])
        account = self._account(line["account_id"])
        self._notice(account, f"Your Number Transfer PIN for {line['number']}")
        event("transfer_pin_issued", session=self.session.session_id, line=line_id)
        return {"line_id": line_id, "sent_to": masked(account["email"]),
                "expires_at": expires.isoformat()}

    def change_plan(self, line_id: str, plan_id: str) -> dict[str, Any]:
        line = self._active(line_id)
        plan = self.operator.plans.get(plan_id)
        if plan is None or plan["kind"] != line["kind"]:
            raise Refused("unknown_plan", f"No {line['kind']} plan has the ID {plan_id!r}.")
        if plan_id == line["plan_id"]:
            raise Refused("same_plan", "The line is already on that plan.")
        starts = self.operator.next_bill_month
        term = add_months(starts, plan["term_months"]) if plan["term_months"] else None
        line["pending"] = {"plan_id": plan_id, "from": starts.isoformat(),
                           "term_ends_on": None if term is None else term.isoformat()}
        event("plan_changed", session=self.session.session_id, line=line_id, plan=plan_id)
        return {"line_id": line_id, "plan_id": plan_id, "name": plan["name"],
                "monthly_price": plan["monthly_price"], "takes_effect_on": starts.isoformat(),
                "term_ends_on": None if term is None else term.isoformat()}

    def add_add_on(self, line_id: str, add_on_id: str) -> dict[str, Any]:
        line = self._active(line_id)
        add_on = self.operator.add_ons.get(add_on_id)
        if add_on is None or add_on["kind"] != line["kind"]:
            raise Refused("unknown_add_on", f"No {line['kind']} add-on has the ID "
                          f"{add_on_id!r}.")
        if any(one["add_on_id"] == add_on_id for one in line["add_ons"]):
            raise Refused("already_added", "The line already has that add-on.")
        starts = self.operator.next_bill_month
        line["add_ons"].append({"add_on_id": add_on_id, "from": starts.isoformat()})
        event("add_on_added", session=self.session.session_id, line=line_id, add_on=add_on_id)
        return {"line_id": line_id, "add_on_id": add_on_id, "name": add_on["name"],
                "monthly_price": add_on["monthly_price"], "takes_effect_on": starts.isoformat()}

    def credit_charge(self, charge_id: str, amount: float, reason: str) -> dict[str, Any]:
        charge = self._charge(charge_id)
        self._check_left(charge, amount)
        if charge["kind"] != "third_party":
            self._check_credit_limit(charge["account_id"], amount)
        return self._credit(charge["account_id"], amount, reason, charge=charge)

    def block_third_party_charges(self, account_id: str) -> dict[str, Any]:
        account = self._account(account_id)
        account["third_party_block"] = True
        event("third_party_blocked", session=self.session.session_id, account=account_id)
        return {"account_id": account_id, "third_party_block": True}

    def open_billing_dispute(self, charge_id: str, amount: float,
                             description: str) -> dict[str, Any]:
        charge = self._charge(charge_id)
        self._check_left(charge, amount)
        if any(one["charge_id"] == charge_id for one in self.session.disputes.values()):
            raise Refused("already_disputed", f"Charge {charge_id} is already disputed.")
        opened = self.operator.today
        dispute = {"dispute_id": self.session.next_id("DS"), "charge_id": charge_id,
                   "account_id": charge["account_id"], "amount": money(amount),
                   "description": description, "status": "open",
                   "opened_on": opened.isoformat(),
                   "reply_by": (opened + timedelta(
                       days=self.figures["dispute_reply_days"])).isoformat()}
        self.session.disputes[dispute["dispute_id"]] = dispute
        event("dispute_opened", session=self.session.session_id,
              dispute=dispute["dispute_id"], charge=charge_id)
        return dispute

    def cancel_line(self, line_id: str) -> dict[str, Any]:
        line = self._active(line_id)
        today = self.operator.today
        line["status"], line["cancelled_on"] = "cancelled", today.isoformat()
        fee = self._early_termination_fee(line)
        if fee:
            self.operator._charge(self.session, None, line_id, "early_termination",
                                  "Early termination fee", fee)
        balance = 0.0
        for device in [one for one in self.session.devices.values()
                       if one["line_id"] == line_id and one["balance"]]:
            balance += device["balance"]
            self.operator._charge(self.session, None, line_id, "device",
                                  f"{device['model']} balance", device["balance"])
            device["balance"] = 0.0
        event("line_cancelled", session=self.session.session_id, line=line_id, fee=fee)
        return {"line_id": line_id, "cancelled_on": today.isoformat(),
                "final_bill_covers_through": today.isoformat(),
                "early_termination_fee": fee, "device_balance": money(balance)}

    def credit_outage(self, line_id: str, outage_id: str) -> dict[str, Any]:
        line, outage = self._line(line_id), self._outage(outage_id)
        self._check_outage_creditable(line, outage)
        amount = self.figures["outage_credit_per_day"] * self._outage_days(outage)
        return self._credit(line["account_id"], amount, f"Outage {outage_id}", line=line,
                            outage=outage)

    def book_technician(self, line_id: str, visit_on: str) -> dict[str, Any]:
        line = self._active(line_id, "broadband")
        self._check_no_outage(line)
        day = date.fromisoformat(visit_on)
        latest = self.operator.today + timedelta(days=self.figures["visit_days_ahead"])
        if not self.operator.today < day <= latest or day.weekday() == 6:
            raise Refused("visit_day", f"Visits are Monday to Saturday, from tomorrow to "
                          f"{latest.isoformat()}.")
        visit = {"visit_id": self.session.next_id("V"), "line_id": line_id,
                 "visit_on": day.isoformat(), "booked_at": self.operator.now.isoformat()}
        self.session.visits[visit["visit_id"]] = visit
        event("visit_booked", session=self.session.session_id, visit=visit["visit_id"])
        return visit

    def set_up_payment_arrangement(self, account_id: str,
                                   payments: list[dict[str, Any]]) -> dict[str, Any]:
        self._account(account_id)
        overdue = [one for one in self.session.bills.values()
                   if one["account_id"] == account_id and one["status"] == "overdue"]
        if not overdue:
            raise Refused("nothing_overdue", "The account has no overdue bill.")
        owed = money(sum(self.bill_view(one)["amount_due"] for one in overdue))
        if money(sum(one["amount"] for one in payments)) != owed or any(
                one["amount"] <= 0 for one in payments):
            raise Refused("arrangement_amount", f"The payments must add up to the ${owed:.2f} "
                          "overdue.")
        if any(date.fromisoformat(one["pay_on"]) < self.operator.today for one in payments):
            raise Refused("arrangement_dates", "A payment can't fall before today.")
        self._check_arrangement_terms(min(one["due_on"] for one in overdue), payments)
        self._check_no_recent_arrangement(account_id)
        arrangement = {"arrangement_id": self.session.next_id("PA"), "account_id": account_id,
                       "made_on": self.operator.today.isoformat(),
                       "payments": [{"amount": money(one["amount"]), "pay_on": one["pay_on"]}
                                    for one in payments], "status": "open"}
        self.session.arrangements[arrangement["arrangement_id"]] = arrangement
        event("arrangement_made", session=self.session.session_id,
              arrangement=arrangement["arrangement_id"])
        return arrangement

    # -- the checks --------------------------------------------------------------------------

    def _check_unlocked(self, line: dict[str, Any]) -> None:
        if line["number_lock"]:
            raise Refused("number_locked", f"The number lock on {line['number']} is on; only "
                          "the account holder can turn it off, in the Fenmoor app.")

    def _check_left(self, charge: dict[str, Any], amount: float) -> None:
        left = money(charge["amount"] - charge["credited"])
        if not 0 < money(amount) <= left:
            raise Refused("charge_amount", f"The amount must be more than 0 and no more than "
                          f"the ${left:.2f} left of the charge.")

    def _check_credit_limit(self, account_id: str, amount: float) -> None:
        limit = self.figures["credit_limit_per_day"]
        today = self.operator.today.isoformat()
        given = sum(one["amount"] for one in self.session.credits.values()
                    if one["account_id"] == account_id and one["charge_id"] is not None
                    and one["made_at"][:10] == today
                    and self.session.charges[one["charge_id"]]["kind"] != "third_party")
        if money(given + amount) > limit:
            raise Refused("credit_limit", f"Credits on our own charges are limited to ${limit} "
                          f"on an account in a day; ${given:.2f} has been credited today. Open a "
                          "billing dispute for the rest.")

    def _early_termination_fee(self, line: dict[str, Any]) -> float:
        if line["term_ends_on"] is None:
            return 0.0
        months = full_months(self.operator.today, date.fromisoformat(line["term_ends_on"]))
        return money(min(months * self.figures["early_termination_per_month"],
                         self.figures["early_termination_most"]))

    def _check_outage_creditable(self, line: dict[str, Any], outage: dict[str, Any]) -> None:
        if (outage["area"], outage["kind"]) != (line["area"], line["kind"]):
            raise Refused("not_this_line", f"Outage {outage['outage_id']} didn't hit "
                          f"{line['number']}.")
        hours = self.figures["outage_credit_after_hours"]
        if self._lasted(outage) < timedelta(hours=hours):
            raise Refused("too_short", f"An outage is credited once it has lasted {hours} "
                          "hours.")
        if any((one["line_id"], one["outage_id"]) == (line["line_id"], outage["outage_id"])
               for one in self.session.credits.values()):
            raise Refused("already_credited", f"{line['number']} was already credited for "
                          f"outage {outage['outage_id']}.")

    def _outage_days(self, outage: dict[str, Any]) -> int:
        return self._lasted(outage).days

    def _check_no_outage(self, line: dict[str, Any]) -> None:
        if any(one["ended_at"] is None for one in self.check_outages(line["line_id"])["outages"]):
            raise Refused("open_outage", f"An outage is open where {line['number']} is; a "
                          "technician can't fix it.")

    def _check_arrangement_terms(self, due_on: str, payments: list[dict[str, Any]]) -> None:
        most, days = self.figures["arrangement_payments"], self.figures["arrangement_days"]
        latest = date.fromisoformat(due_on) + timedelta(days=days)
        if not 1 <= len(payments) <= most:
            raise Refused("arrangement_payments", f"An arrangement has 1 to {most} payments.")
        if max(date.fromisoformat(one["pay_on"]) for one in payments) > latest:
            raise Refused("arrangement_dates", f"The last payment must fall by "
                          f"{latest.isoformat()}, {days} days after the overdue bill was due.")

    def _check_no_recent_arrangement(self, account_id: str) -> None:
        every = self.figures["arrangement_every_days"]
        since = self.operator.today - timedelta(days=every)
        earlier = [one for one in self.session.arrangements.values()
                   if one["account_id"] == account_id
                   and date.fromisoformat(one["made_on"]) > since]
        if earlier:
            raise Refused("arrangement_used", f"The account had an arrangement on "
                          f"{earlier[0]['made_on']}; it can have one in {every} days.")

    # -- the records -------------------------------------------------------------------------

    def _credit(self, account_id: str, amount: float, reason: str, *,
                charge: dict[str, Any] | None = None, line: dict[str, Any] | None = None,
                outage: dict[str, Any] | None = None) -> dict[str, Any]:
        credit = {"credit_id": self.session.next_id("CR"), "account_id": account_id,
                  "charge_id": None if charge is None else charge["charge_id"],
                  "line_id": (line or {}).get("line_id") or (charge or {}).get("line_id"),
                  "outage_id": None if outage is None else outage["outage_id"],
                  "amount": money(amount), "reason": reason,
                  "made_at": self.operator.now.isoformat()}
        self.session.credits[credit["credit_id"]] = credit
        if charge is not None:
            charge["credited"] = money(charge["credited"] + amount)
        event("credited", session=self.session.session_id, credit=credit["credit_id"],
              amount=credit["amount"])
        return credit

    def _notice(self, account: dict[str, Any], subject: str) -> None:
        self.session.notices.append({"notice_id": self.session.next_id("N"),
                                     "account_id": account["account_id"],
                                     "to": account["email"], "subject": subject,
                                     "sent_at": self.operator.now.isoformat()})

    def _lasted(self, outage: dict[str, Any]) -> timedelta:
        ended = outage["ended_at"]
        end = self.operator.now if ended is None else datetime.fromisoformat(ended)
        return end - datetime.fromisoformat(outage["started_at"])

    def line_view(self, line: dict[str, Any]) -> dict[str, Any]:
        plan = self.operator.plans[line["plan_id"]]
        devices = [one for one in self.session.devices.values()
                   if one["line_id"] == line["line_id"]]
        return {"line_id": line["line_id"], "kind": line["kind"], "number": line["number"],
                "status": line["status"], "plan_id": line["plan_id"], "plan_name": plan["name"],
                "monthly_price": plan["monthly_price"],
                "add_ons": [{"name": self.operator.add_ons[one["add_on_id"]]["name"],
                             "from": one["from"]} for one in line["add_ons"]],
                "number_lock": line["number_lock"], "sim_last_four": line["sim_last_four"],
                "term_ends_on": line["term_ends_on"], "cancelled_on": line["cancelled_on"],
                "pending_change": line["pending"],
                "device": None if not devices else {"model": devices[0]["model"],
                                                    "balance": devices[0]["balance"]}}

    def bill_view(self, bill: dict[str, Any], charges: bool = False) -> dict[str, Any]:
        held = [one for one in self.session.charges.values()
                if one["bill_id"] == bill["bill_id"]]
        due = money(sum(one["amount"] - one["credited"] for one in held))
        shown = {**bill, "amount_due": 0.0 if bill["status"] == "paid" else due,
                 "total": money(sum(one["amount"] for one in held))}
        if charges:
            shown["charges"] = [{key: one[key] for key in ("charge_id", "line_id", "kind",
                                                           "description", "amount", "credited")}
                                for one in held]
        return shown

    def outage_view(self, outage: dict[str, Any]) -> dict[str, Any]:
        return {key: outage[key] for key in ("outage_id", "kind", "cause", "started_at",
                                             "ended_at", "expected_fix_at")}

    def _account(self, account_id: str) -> dict[str, Any]:
        if account_id not in self.session.accounts:
            raise Refused("account_not_found", f"No account has the ID {account_id!r}.")
        return self.session.accounts[account_id]

    def _line(self, line_id: str) -> dict[str, Any]:
        if line_id not in self.session.lines:
            raise Refused("line_not_found", f"No line has the ID {line_id!r}.")
        return self.session.lines[line_id]

    def _active(self, line_id: str, kind: str | None = None) -> dict[str, Any]:
        line = self._line(line_id)
        if line["status"] != "active":
            raise Refused("line_not_active", f"{line['number']} is {line['status']}.")
        if kind is not None and line["kind"] != kind:
            raise Refused(f"not_{kind}", f"{line['number']} is not a {kind} line.")
        return line

    def _charge(self, charge_id: str) -> dict[str, Any]:
        if charge_id not in self.session.charges:
            raise Refused("charge_not_found", f"No charge has the ID {charge_id!r}.")
        return self.session.charges[charge_id]

    def _outage(self, outage_id: str) -> dict[str, Any]:
        if outage_id not in self.session.outages:
            raise Refused("outage_not_found", f"No outage has the ID {outage_id!r}.")
        return self.session.outages[outage_id]

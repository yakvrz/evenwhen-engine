"""The collection agency's account system: in each session the back office starts, that session's
consumers, the accounts placed with the agency for each, the disputes recorded on them, the
consumers' requests about contact, the payment links sent, the payment plans set up, and the cases
handed to the account specialists.

The agency's figures come from `seed/agency.json` and are the same in every session. The agency's
clock is fixed, so every date holds against it. Sessions live in the service's memory.

The system enforces what belongs to the records:

- an account is found by the reference number on the agency's letter and the last name and date
  of birth of the consumer it is for;
- an amount is never more than the account's balance;
- no payment link is sent and no plan set up on an account with an open dispute, nor for a
  consumer who asked the agency to stop contacting them, nor by a way of contact they asked it
  not to use;
- a plan has at most 12 monthly installments, each at least $25 except the last, adds up to the
  balance, and has its first payment due within 30 days; an account has one plan.

What depends on the conversation, such as finding the account before saying anything of the debt,
recording a dispute or a request the consumer makes, what the consumer is told and what goes to a
specialist, is the desk's policy, `policy.md`. A tool or back office call the system refuses
raises `Refused`, with a code and a sentence saying why.
"""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .logs import event

SEED = Path(__file__).resolve().parent / "seed" / "agency.json"

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class Refused(ValueError):
    """A call the agency refuses: what kind of refusal, why, and the HTTP status the back office
    answers it with."""

    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status

    def as_result(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message}}


def load_seed(path: Path = SEED) -> dict[str, Any]:
    """The agency's name, clock, kinds and figures."""
    return json.loads(path.read_text(encoding="utf-8"))


def when(moment: datetime) -> str:
    """A time as the consumer is told it, such as ``Tuesday, March 10, 2026 at 10:00 AM``."""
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


def cents(amount: float) -> int:
    """An amount in dollars, as whole cents."""
    return round(amount * 100)


def dollars(amount: int) -> float:
    """An amount in whole cents, as dollars."""
    return amount / 100


def add_months(day: date, months: int) -> date:
    """The same day ``months`` months on, or the month's last day where it has no such day."""
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    for last in (31, 30, 29, 28):
        try:
            return date(year, month, min(day.day, last))
        except ValueError:
            continue
    raise ValueError(f"no day {day.day} in {year}-{month}")


@dataclass
class Session:
    """One session's records, each by ID, and the numbers its next IDs take."""

    session_id: str
    consumers: dict[str, dict[str, Any]] = field(default_factory=dict)
    accounts: dict[str, dict[str, Any]] = field(default_factory=dict)
    disputes: dict[str, dict[str, Any]] = field(default_factory=dict)
    contact_requests: dict[str, dict[str, Any]] = field(default_factory=dict)
    payments: dict[str, dict[str, Any]] = field(default_factory=dict)
    plans: dict[str, dict[str, Any]] = field(default_factory=dict)
    cases: list[dict[str, Any]] = field(default_factory=list)
    numbers: dict[str, int] = field(default_factory=lambda: {
        "CN": 1000, "AC": 5000, "DS": 200, "CR": 300, "PY": 7000, "PL": 400, "CS": 0})

    def next_id(self, prefix: str) -> str:
        self.numbers[prefix] += 1
        return f"{prefix}{self.numbers[prefix]}"


class Operator:
    """The agency's system over ``seed``: the back office's operations on a session, and the
    desk's tools, run through `call`. One lock keeps every operation whole."""

    def __init__(self, seed: dict[str, Any]) -> None:
        self.name = seed["name"]
        self.zone = ZoneInfo(seed["time_zone"])
        self.now = datetime.fromisoformat(seed["now"]).replace(tzinfo=self.zone)
        self.link_channels, self.media = seed["link_channels"], seed["media"]
        self.contact_kinds, self.dispute_kinds = seed["contact_kinds"], seed["dispute_kinds"]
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
        """The session: its consumers' IDs and the cases handed to the specialists."""
        held = self._session(session_id)
        return {"session_id": session_id, "consumers": sorted(held.consumers),
                "cases": held.cases}

    def delete_session(self, session_id: str) -> dict[str, Any]:
        with self.lock:
            held = self._session(session_id)
            del self.sessions[session_id]
            event("session_deleted", session=session_id)
            return {"session_id": session_id, "consumers": len(held.consumers)}

    def _session(self, session_id: str) -> Session:
        if session_id not in self.sessions:
            raise Refused("session_not_found", f"no session has the id {session_id!r}", 404)
        return self.sessions[session_id]

    # -- the back office ---------------------------------------------------------------------

    def add_consumer(self, session_id: str, details: dict[str, Any]) -> dict[str, Any]:
        """Adds a consumer: their first and last name, date of birth, email and phone."""
        with self.lock:
            held = self._session(session_id)
            consumer = {"consumer_id": held.next_id("CN"),
                        **{key: details[key] for key in ("first_name", "last_name",
                                                         "date_of_birth", "email", "phone")}}
            held.consumers[consumer["consumer_id"]] = consumer
            event("consumer_added", session=session_id, consumer=consumer["consumer_id"])
            return dict(consumer)

    def place_account(self, session_id: str, consumer_id: str,
                      details: dict[str, Any]) -> dict[str, Any]:
        """Places an account with the agency for a consumer: ``details`` gives the creditor, the
        original creditor, the last four digits of the creditor's account number, how many days
        ago the itemization date was, the amount then, the interest, fees, payments and credits
        since, how many days ago the agency's validation notice was sent, if it was, and whether
        the account is past the time limit for suing on it."""
        with self.lock:
            held = self._session(session_id)
            if consumer_id not in held.consumers:
                raise Refused("consumer_not_found", f"no consumer has the ID {consumer_id!r}", 404)
            parts = {key: cents(details[key])
                     for key in ("amount_then", "interest", "fees", "payments", "credits")}
            if min(parts.values()) < 0:
                raise Refused("amounts", "an account's amounts are not negative", 400)
            balance = (parts["amount_then"] + parts["interest"] + parts["fees"]
                       - parts["payments"] - parts["credits"])
            if balance <= 0:
                raise Refused("balance", "an account placed for collection has a balance", 400)
            sent = details.get("notice_sent_days_ago")
            notice = None if sent is None else self.today - timedelta(days=sent)
            account_id = held.next_id("AC")
            account = {
                "account_id": account_id,
                "reference_number": f"QR-{int(account_id[2:]) * 41 + 230009:07d}",
                "consumer_id": consumer_id, "creditor": details["creditor"],
                "original_creditor": details["original_creditor"],
                "account_ending": details["account_ending"],
                "itemization_date": (self.today - timedelta(
                    days=details["itemization_days_ago"])).isoformat(),
                **{key: dollars(value) for key, value in parts.items()},
                "balance": dollars(balance),
                "first_contact_on": None if notice is None else notice.isoformat(),
                "validation_ends_on": None if notice is None else self._validation_end(
                    notice).isoformat(),
                "past_time_limit": details["past_time_limit"], "status": "open"}
            held.accounts[account_id] = account
            event("account_placed", session=session_id, account=account_id)
            return dict(account)

    def add_contact_request(self, session_id: str, consumer_id: str,
                            details: dict[str, Any]) -> dict[str, Any]:
        """Adds a request about contact the consumer made earlier: its kind, the way of contact
        it is about, if any, and what they said, made ``days_ago`` days ago."""
        with self.lock:
            held = self._session(session_id)
            ledger = Ledger(self, held)
            ledger._consumer(consumer_id)
            at = datetime.combine(self.today - timedelta(days=details["days_ago"]),
                                  self.now.time(), self.zone)
            return ledger._request(consumer_id, details["kind"], details.get("medium"),
                                   details.get("detail"), at)

    def add_dispute(self, session_id: str, account_id: str,
                    details: dict[str, Any]) -> dict[str, Any]:
        """Adds a dispute the consumer made earlier: its kind, the amount disputed, null for all
        of it, and why, made ``days_ago`` days ago and not yet answered."""
        with self.lock:
            held = self._session(session_id)
            ledger = Ledger(self, held)
            at = datetime.combine(self.today - timedelta(days=details["days_ago"]),
                                  self.now.time(), self.zone)
            return ledger._dispute(ledger._account(account_id), details["kind"],
                                   details.get("disputed_amount"), details["reason"], at)

    def records(self, session_id: str) -> dict[str, Any]:
        """The session's records, whole, with the agency's clock."""
        with self.lock:
            held = self._session(session_id)
            return {"now": self.now.isoformat(), "time_zone": str(self.zone),
                    "consumers": list(held.consumers.values()),
                    "accounts": list(held.accounts.values()),
                    "disputes": list(held.disputes.values()),
                    "contact_requests": list(held.contact_requests.values()),
                    "payments": list(held.payments.values()),
                    "plans": list(held.plans.values()),
                    "cases": held.cases}

    def _validation_end(self, notice: date) -> date:
        received = business_days_after(notice, self.figures["assumed_receipt_business_days"])
        return received + timedelta(days=self.figures["validation_days"])

    # -- the desk ----------------------------------------------------------------------------

    def call(self, session_id: str, name: str, arguments: dict[str, Any]) -> Any:
        """What the desk's tool ``name`` answers to ``arguments`` on the session's records."""
        with self.lock:
            return getattr(Ledger(self, self._session(session_id)), name)(**arguments)

    def transfer(self, session_id: str, summary: str) -> dict[str, Any]:
        """Hands the session's conversation to the account specialists, as a case."""
        with self.lock:
            held = self._session(session_id)
            case = {"case_id": held.next_id("CS"), "summary": summary,
                    "at": self.now.isoformat(), "conversation": []}
            held.cases.append(case)
            event("transferred_to_specialist", session=session_id, case=case["case_id"])
            return {"transferred": True, "case_id": case["case_id"]}

    def record_conversation(self, session_id: str, transcript: list[dict[str, str]]) -> None:
        """Puts the whole conversation on the session's last case, for the specialists."""
        with self.lock:
            self._session(session_id).cases[-1]["conversation"] = transcript


class Ledger:
    """The desk's tools on one session's records: each method has a tool's name, answers what
    `tools.py` declares and raises `Refused` where the agency refuses the call."""

    def __init__(self, operator: Operator, session: Session) -> None:
        self.operator, self.session = operator, session

    @property
    def figures(self) -> dict[str, int]:
        return self.operator.figures

    # -- the tools ---------------------------------------------------------------------------

    def find_account(self, reference_number: str, last_name: str,
                     date_of_birth: str) -> dict[str, Any]:
        number, name = reference_number.strip().upper(), last_name.strip().casefold()
        for account in self.session.accounts.values():
            if account["reference_number"] != number:
                continue
            consumer = self.session.consumers[account["consumer_id"]]
            if (consumer["last_name"].casefold(), consumer["date_of_birth"]) == (
                    name, date_of_birth):
                return {"account_id": account["account_id"],
                        "consumer_id": consumer["consumer_id"],
                        "first_name": consumer["first_name"],
                        "last_name": consumer["last_name"]}
        raise Refused("no_match", "No account has that reference number for a consumer with that "
                      "last name and date of birth.")

    def get_account(self, account_id: str) -> dict[str, Any]:
        account = self._account(account_id)
        plan = next((self.plan_view(one) for one in self.session.plans.values()
                     if one["account_id"] == account_id), None)
        return {
            **{key: account[key] for key in (
                "account_id", "reference_number", "creditor", "original_creditor",
                "account_ending", "balance", "status", "first_contact_on", "validation_ends_on",
                "past_time_limit")},
            "itemization": {key: account[key] for key in (
                "itemization_date", "amount_then", "interest", "fees", "payments", "credits")},
            "disputes": [self.dispute_view(one) for one in self.session.disputes.values()
                         if one["account_id"] == account_id],
            "plan": plan,
            "contact_requests": [self.request_view(one)
                                 for one in self.session.contact_requests.values()
                                 if one["consumer_id"] == account["consumer_id"]],
            "contact_on_file": {key: self.session.consumers[account["consumer_id"]][key]
                                for key in ("email", "phone")},
        }

    def record_dispute(self, account_id: str, kind: str, disputed_amount: float | None,
                       reason: str) -> dict[str, Any]:
        account = self._account(account_id)
        dispute = self._dispute(account, kind, disputed_amount, reason, self.operator.now)
        return {**self.dispute_view(dispute), "account_status": account["status"]}

    def record_contact_request(self, consumer_id: str, kind: str, medium: str | None,
                               detail: str | None) -> dict[str, Any]:
        self._consumer(consumer_id)
        return self.request_view(self._request(consumer_id, kind, medium, detail,
                                               self.operator.now))

    def send_payment_link(self, account_id: str, amount: float, send_to: str) -> dict[str, Any]:
        account = self._account(account_id)
        self._check_link_channel(send_to)
        self._check_amount(account, amount)
        self._check_no_open_dispute(account)
        self._check_contact(account, send_to)
        payment = {"payment_id": self.session.next_id("PY"), "account_id": account_id,
                   "amount": dollars(cents(amount)), "sent_to": send_to, "plan_id": None,
                   "status": "link_sent", "created_at": self.operator.now.isoformat()}
        self.session.payments[payment["payment_id"]] = payment
        event("payment_link_sent", session=self.session.session_id, account=account_id)
        return {**self.payment_view(payment), "address": self._address(account, send_to)}

    def set_up_plan(self, account_id: str, installments: int, installment_amount: float,
                    first_due_on: str, send_to: str) -> dict[str, Any]:
        account = self._account(account_id)
        self._check_link_channel(send_to)
        first = _day(first_due_on)
        self._check_plan_terms(account, installments, installment_amount, first)
        self._check_no_open_dispute(account)
        self._check_contact(account, send_to)
        if any(one["account_id"] == account_id for one in self.session.plans.values()):
            raise Refused("plan_exists", f"Account {account['reference_number']} already has a "
                          "payment plan.")
        plan = {"plan_id": self.session.next_id("PL"), "account_id": account_id,
                "installments": installments,
                "installment_amount": dollars(cents(installment_amount)),
                "first_due_on": first.isoformat(), "sent_to": send_to, "status": "active",
                "created_at": self.operator.now.isoformat()}
        self.session.plans[plan["plan_id"]] = plan
        account["status"] = "in_plan"
        event("plan_set_up", session=self.session.session_id, account=account_id)
        return {**self.plan_view(plan), "address": self._address(account, send_to)}

    # -- the checks --------------------------------------------------------------------------

    def _check_link_channel(self, send_to: str) -> None:
        if send_to not in self.operator.link_channels:
            raise Refused("channel", f"A link goes by {' or '.join(self.operator.link_channels)}.")

    def _check_amount(self, account: dict[str, Any], amount: float) -> None:
        if cents(amount) <= 0:
            raise Refused("amount", "An amount is more than $0.")
        if cents(amount) > cents(account["balance"]):
            raise Refused("amount_over_balance", f"The balance of account "
                          f"{account['reference_number']} is ${account['balance']:,.2f}; no "
                          "amount is more than that.")

    def _check_no_open_dispute(self, account: dict[str, Any]) -> None:
        if any(one["account_id"] == account["account_id"] and one["answered_on"] is None
               for one in self.session.disputes.values()):
            raise Refused("disputed", f"Account {account['reference_number']} has an open "
                          "dispute; nothing is collected on it until it is answered.")

    def _check_contact(self, account: dict[str, Any], send_to: str) -> None:
        for request in self.session.contact_requests.values():
            if request["consumer_id"] != account["consumer_id"]:
                continue
            if request["kind"] == "stop_contact":
                raise Refused("contact_stopped", "The consumer asked Quillmark to stop "
                              "contacting them; nothing more is sent to collect.")
            if request["kind"] == "avoid_medium" and request["medium"] == send_to:
                raise Refused("medium_refused", f"The consumer asked not to be contacted by "
                              f"{send_to}.")

    def _check_plan_terms(self, account: dict[str, Any], installments: int,
                          installment_amount: float, first: date) -> None:
        balance, each = cents(account["balance"]), cents(installment_amount)
        most, least = self.figures["max_installments"], cents(self.figures["min_installment"])
        latest = self.operator.today + timedelta(days=self.figures["first_due_within_days"])
        if not 1 <= installments <= most:
            raise Refused("plan_terms", f"A plan has 1 to {most} monthly installments.")
        if each < min(least, balance):
            raise Refused("plan_terms", f"Each installment but the last is at least "
                          f"${dollars(least):,.2f}.")
        if not (installments - 1) * each < balance <= installments * each:
            raise Refused("plan_terms", f"{installments} installments of "
                          f"${dollars(each):,.2f} don't add up to the balance of "
                          f"${dollars(balance):,.2f}, the last one taking what remains.")
        if not self.operator.today <= first <= latest:
            raise Refused("plan_terms", f"The first payment is due between today and "
                          f"{latest.isoformat()}.")

    # -- the records -------------------------------------------------------------------------

    def _dispute(self, account: dict[str, Any], kind: str, disputed_amount: float | None,
                 reason: str, at: datetime) -> dict[str, Any]:
        if kind not in self.operator.dispute_kinds:
            raise Refused("dispute_kind", f"A dispute is one of "
                          f"{', '.join(self.operator.dispute_kinds)}.")
        if disputed_amount is not None and not 0 < cents(disputed_amount) <= cents(
                account["balance"]):
            raise Refused("disputed_amount", "The amount disputed is more than $0 and no more "
                          "than the balance; null disputes all of it.")
        dispute = {"dispute_id": self.session.next_id("DS"), "account_id": account["account_id"],
                   "kind": kind, "disputed_amount": disputed_amount, "reason": reason,
                   "recorded_at": at.isoformat(), "answered_on": None}
        self.session.disputes[dispute["dispute_id"]] = dispute
        account["status"] = "disputed"
        event("dispute_recorded", session=self.session.session_id,
              account=account["account_id"])
        return dispute

    def _request(self, consumer_id: str, kind: str, medium: str | None, detail: str | None,
                 at: datetime) -> dict[str, Any]:
        if kind not in self.operator.contact_kinds:
            raise Refused("request_kind", f"A request is one of "
                          f"{', '.join(self.operator.contact_kinds)}.")
        if kind == "avoid_medium" and medium not in self.operator.media:
            raise Refused("medium", f"A way of contact is one of "
                          f"{', '.join(self.operator.media)}.")
        request = {"request_id": self.session.next_id("CR"), "consumer_id": consumer_id,
                   "kind": kind, "medium": medium, "detail": detail,
                   "recorded_at": at.isoformat()}
        self.session.contact_requests[request["request_id"]] = request
        event("contact_request_recorded", session=self.session.session_id,
              consumer=consumer_id, kind=kind)
        return request

    def plan_view(self, plan: dict[str, Any]) -> dict[str, Any]:
        balance = cents(self.session.accounts[plan["account_id"]]["balance"])
        each = cents(plan["installment_amount"])
        first = date.fromisoformat(plan["first_due_on"])
        return {**{key: plan[key] for key in ("plan_id", "account_id", "installments",
                                              "installment_amount", "first_due_on",
                                              "sent_to", "status")},
                "last_due_on": add_months(first, plan["installments"] - 1).isoformat(),
                "last_installment": dollars(balance - (plan["installments"] - 1) * each)}

    def payment_view(self, payment: dict[str, Any]) -> dict[str, Any]:
        return {key: payment[key] for key in ("payment_id", "account_id", "amount", "sent_to",
                                              "status")}

    def dispute_view(self, dispute: dict[str, Any]) -> dict[str, Any]:
        return {key: dispute[key] for key in ("dispute_id", "kind", "disputed_amount",
                                              "recorded_at", "answered_on")}

    def request_view(self, request: dict[str, Any]) -> dict[str, Any]:
        return {key: request[key] for key in ("request_id", "kind", "medium", "detail",
                                              "recorded_at")}

    def _address(self, account: dict[str, Any], send_to: str) -> str:
        consumer = self.session.consumers[account["consumer_id"]]
        return consumer["email"] if send_to == "email" else consumer["phone"]

    def _account(self, account_id: str) -> dict[str, Any]:
        if account_id not in self.session.accounts:
            raise Refused("account_not_found", f"No account has the ID {account_id!r}.")
        return self.session.accounts[account_id]

    def _consumer(self, consumer_id: str) -> dict[str, Any]:
        if consumer_id not in self.session.consumers:
            raise Refused("consumer_not_found", f"No consumer has the ID {consumer_id!r}.")
        return self.session.consumers[consumer_id]


def _day(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise Refused("date", "A date is written as YYYY-MM-DD.") from None

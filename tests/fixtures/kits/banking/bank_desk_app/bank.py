"""The bank's core system: in each session the back office starts, that session's customers,
their accounts, debit cards, transactions and payees, the payments and transfers made, the
disputes filed, and the transfers of a conversation to a banker.

The bank's figures come from `seed/bank.json` and are the same in every session. The bank's
clock is fixed, so every limit and time frame holds against it. Sessions live in the service's
memory.

The system enforces what belongs to the records:

- a replacement card is ordered only for a card that is blocked, and only once;
- a dispute is filed only on money taken from the customer's account, for no more than was
  taken, and once for each transaction;
- money moves only from an account that holds it, and between two accounts of one customer;
- payments to payees total no more than $2,000 a day for one customer;
- a payee added less than 24 hours ago is paid no more than $500 in those 24 hours;
- a fee is waived only if it is an overdraft, monthly maintenance or out-of-network ATM fee of
  no more than $35, and only if the customer has had no fee waived in the last 12 months.

What depends on the conversation, such as verifying the customer, what they are told and what
they agree to, is the desk's policy, `policy.md`. A tool or back office call the system refuses
raises `Refused`, with a code and a sentence saying why.
"""
from __future__ import annotations

import json
import threading
import zlib
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .logs import event

SEED = Path(__file__).resolve().parent / "seed" / "bank.json"

TRANSACTION_KINDS = ("card_purchase", "atm_withdrawal", "deposit", "fee", "fee_refund",
                     "transfer_out", "transfer_in", "payment")
#: How many days of transactions a look-up answers unless it asks for others.
HISTORY_DAYS = 30
#: When a card issued in a session expires.
CARD_EXPIRES = "2029-03"
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class Refused(ValueError):
    """A call the bank refuses: what kind of refusal, why, and the HTTP status the back office
    answers it with."""

    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status

    def as_result(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message}}


def load_seed(path: Path = SEED) -> dict[str, Any]:
    """The bank's name, clock, fees, limits and time frames."""
    return json.loads(path.read_text(encoding="utf-8"))


def money(amount: float) -> float:
    """An amount in dollars, to the cent."""
    return round(float(amount), 2)


def when(moment: datetime) -> str:
    """A time as the customer is told it, such as ``Monday, April 13, 2026 at 9:00 AM``."""
    hour = moment.hour % 12 or 12
    half = "AM" if moment.hour < 12 else "PM"
    return (f"{DAYS[moment.weekday()]}, {moment:%B} {moment.day}, {moment.year} at "
            f"{hour}:{moment:%M} {half}")


def add_business_days(day: date, days: int) -> date:
    """The day ``days`` business days, Monday to Friday, after ``day``."""
    while days:
        day += timedelta(days=1)
        if day.weekday() < 5:
            days -= 1
    return day


def last_four(identifier: str) -> str:
    """The last four digits of the number of the account or card ``identifier`` names."""
    return f"{zlib.crc32(identifier.encode()) % 10000:04d}"


@dataclass
class Session:
    """One session's records, each by ID where it has one, and the numbers its next IDs take."""

    session_id: str
    customers: dict[str, dict[str, Any]] = field(default_factory=dict)
    accounts: dict[str, dict[str, Any]] = field(default_factory=dict)
    cards: dict[str, dict[str, Any]] = field(default_factory=dict)
    transactions: dict[str, dict[str, Any]] = field(default_factory=dict)
    payees: dict[str, dict[str, Any]] = field(default_factory=dict)
    payments: dict[str, dict[str, Any]] = field(default_factory=dict)
    disputes: dict[str, dict[str, Any]] = field(default_factory=dict)
    transfers: list[dict[str, Any]] = field(default_factory=list)
    numbers: dict[str, int] = field(default_factory=lambda: {
        "C": 10000, "AC": 2000, "CD": 3000, "T": 50000, "PY": 600, "PM": 7000, "DS": 800})

    def next_id(self, prefix: str) -> str:
        self.numbers[prefix] += 1
        return f"{prefix}{self.numbers[prefix]}"


class Bank:
    """The core system over ``seed``: the back office's operations on a session, and the desk's
    tools, run through `call`. One lock keeps every operation whole."""

    def __init__(self, seed: dict[str, Any]) -> None:
        self.name = seed["name"]
        self.zone = ZoneInfo(seed["time_zone"])
        self.now = datetime.fromisoformat(seed["now"]).replace(tzinfo=self.zone)
        self.account_kinds = seed["account_kinds"]
        self.fees = seed["fees"]
        self.waivable_fees = tuple(seed["waivable_fees"])
        self.fee_waiver_limit = seed["fee_waiver_limit"]
        self.fee_waivers_per_year = seed["fee_waivers_per_year"]
        self.daily_payment_limit = seed["daily_payment_limit"]
        self.new_payee_hours = seed["new_payee_hours"]
        self.new_payee_limit = seed["new_payee_limit"]
        self.replacement_business_days = seed["replacement_business_days"]
        self.dispute_decision_business_days = seed["dispute_decision_business_days"]
        self.dispute_longest_days = seed["dispute_longest_days"]
        self.sessions: dict[str, Session] = {}
        self.lock = threading.RLock()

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
        """The session: its customers' IDs and its transfers to a banker."""
        held = self._session(session_id)
        return {"session_id": session_id, "customers": sorted(held.customers),
                "transfers": held.transfers}

    def delete_session(self, session_id: str) -> dict[str, Any]:
        with self.lock:
            held = self._session(session_id)
            del self.sessions[session_id]
            event("session_deleted", session=session_id)
            return {"session_id": session_id, "customers": len(held.customers)}

    def _session(self, session_id: str) -> Session:
        if session_id not in self.sessions:
            raise Refused("session_not_found", f"no session has the id {session_id!r}", 404)
        return self.sessions[session_id]

    # -- the back office ---------------------------------------------------------------------

    def add_customer(self, session_id: str, details: dict[str, Any]) -> dict[str, Any]:
        """Adds a customer to the session: ``details`` gives their names, date of birth, the
        last four digits of their Social Security number, phone, and accounts, each its kind
        and available balance. Each checking account gets an active debit card."""
        with self.lock:
            held = self._session(session_id)
            for one in details["accounts"]:
                if one["kind"] not in self.account_kinds:
                    raise Refused("unknown_account_kind", f"the bank has no {one['kind']!r} "
                                  "account", 400)
            customer = {"customer_id": held.next_id("C"),
                        "given_name": details["given_name"],
                        "family_name": details["family_name"],
                        "birth_date": details["birth_date"],
                        "ssn_last_four": details["ssn_last_four"],
                        "phone": details.get("phone") or "555-0142"}
            held.customers[customer["customer_id"]] = customer
            for one in details["accounts"]:
                account_id = held.next_id("AC")
                held.accounts[account_id] = {
                    "account_id": account_id, "customer_id": customer["customer_id"],
                    "kind": one["kind"], "number_last_four": last_four(account_id),
                    "available_balance": money(one["balance"])}
                if one["kind"] == "checking":
                    self._issue_card(held, held.accounts[account_id], "active")
            event("customer_added", session=session_id, customer=customer["customer_id"])
            return self.customer(session_id, customer["customer_id"])

    def customer(self, session_id: str, customer_id: str) -> dict[str, Any]:
        """A customer with their accounts and cards."""
        held = self._session(session_id)
        if customer_id not in held.customers:
            raise Refused("customer_not_found", f"No customer has the ID {customer_id!r}.", 404)
        return {**held.customers[customer_id],
                "accounts": [one for one in held.accounts.values()
                             if one["customer_id"] == customer_id],
                "cards": [one for one in held.cards.values()
                          if one["customer_id"] == customer_id]}

    def add_transaction(self, session_id: str, details: dict[str, Any]) -> dict[str, Any]:
        """Adds a past transaction to an account's history: ``details`` gives the account, a
        description, the amount (negative where money left the account), the kind, how many
        days ago it posted, and for a fee its type and, where it was waived, how many days ago.
        The account's available balance is set when it is added and stays as it is."""
        with self.lock:
            held = self._session(session_id)
            account = held.accounts.get(details["account_id"])
            if account is None:
                raise Refused("account_not_found", f"No account has the ID "
                              f"{details['account_id']!r}.", 404)
            kind, fee_type = details["kind"], details.get("fee_type")
            if kind not in TRANSACTION_KINDS:
                raise Refused("unknown_kind", f"no transaction is of the kind {kind!r}", 400)
            if (kind == "fee") != (fee_type is not None) or (
                    fee_type is not None and fee_type not in self.fees):
                raise Refused("fee_type", "a fee, and only a fee, names one of the bank's fee "
                              "types", 400)
            if details["days_ago"] < 0:
                raise Refused("in_future", "a transaction can't post after today", 400)
            waived = details.get("waived_days_ago")
            card = next((one for one in held.cards.values()
                         if one["account_id"] == account["account_id"]), None)
            posted = self.now.date() - timedelta(days=details["days_ago"])
            transaction = self._post(
                held, account, details["description"], details["amount"], kind,
                posted=posted, fee_type=fee_type,
                card=card if kind in ("card_purchase", "atm_withdrawal") else None)
            if waived is not None:
                transaction["waived_on"] = (self.now.date() - timedelta(days=waived)).isoformat()
            return transaction

    def add_payee(self, session_id: str, details: dict[str, Any]) -> dict[str, Any]:
        """Adds a payee to a customer, as added ``added_hours_ago`` hours ago."""
        with self.lock:
            held = self._session(session_id)
            if details["customer_id"] not in held.customers:
                raise Refused("customer_not_found", f"No customer has the ID "
                              f"{details['customer_id']!r}.", 404)
            added = self.now - timedelta(hours=details["added_hours_ago"])
            return Ledger(self, held).new_payee(details["customer_id"], details["name"],
                                                details["routing_number"],
                                                details["account_number"], added)

    def records(self, session_id: str) -> dict[str, Any]:
        """The session's records, whole, with the bank's clock and figures."""
        with self.lock:
            held = self._session(session_id)
            ledger = Ledger(self, held)
            return {"now": self.now.isoformat(), "time_zone": str(self.zone),
                    "customers": list(held.customers.values()),
                    "accounts": [ledger.account_view(one) for one in held.accounts.values()],
                    "cards": [ledger.card_view(one) for one in held.cards.values()],
                    "transactions": list(held.transactions.values()),
                    "payees": [ledger.payee_view(one) for one in held.payees.values()],
                    "payments": list(held.payments.values()),
                    "disputes": list(held.disputes.values()),
                    "transfers": held.transfers}

    # -- the desk ----------------------------------------------------------------------------

    def call(self, session_id: str, name: str, arguments: dict[str, Any]) -> Any:
        """What the desk's tool ``name`` answers to ``arguments`` on the session's records."""
        with self.lock:
            return getattr(Ledger(self, self._session(session_id)), name)(**arguments)

    def transfer(self, session_id: str, summary: str) -> dict[str, Any]:
        """Hands the session's conversation to a banker."""
        with self.lock:
            held = self._session(session_id)
            held.transfers.append({"summary": summary, "at": self.now.isoformat(),
                                   "conversation": []})
            event("transferred_to_banker", session=session_id, summary=summary)
            return {"transferred": True}

    def record_conversation(self, session_id: str, transcript: list[dict[str, str]]) -> None:
        """Puts the whole conversation on the session's last transfer, for the banker who takes
        it up."""
        with self.lock:
            self._session(session_id).transfers[-1]["conversation"] = transcript

    # -- shared ------------------------------------------------------------------------------

    def _issue_card(self, held: Session, account: dict[str, Any], status: str,
                    arrives_by: date | None = None) -> dict[str, Any]:
        card_id = held.next_id("CD")
        card = {"card_id": card_id, "customer_id": account["customer_id"],
                "account_id": account["account_id"], "last_four": last_four(card_id),
                "status": status, "expires": CARD_EXPIRES, "block_reason": None,
                "replaced_by": None,
                "arrives_by": None if arrives_by is None else arrives_by.isoformat()}
        held.cards[card_id] = card
        return card

    def _post(self, held: Session, account: dict[str, Any], description: str, amount: float,
              kind: str, *, posted: date | None = None, fee_type: str | None = None,
              card: dict[str, Any] | None = None) -> dict[str, Any]:
        transaction = {"transaction_id": held.next_id("T"),
                       "account_id": account["account_id"],
                       "card_last_four": None if card is None else card["last_four"],
                       "posted_on": (posted or self.now.date()).isoformat(),
                       "description": description, "amount": money(amount), "kind": kind,
                       "fee_type": fee_type, "waived_on": None, "dispute_id": None}
        held.transactions[transaction["transaction_id"]] = transaction
        return transaction


class Ledger:
    """The desk's tools on one session's records: each method has a tool's name, answers what
    `tools.py` declares and raises `Refused` where the bank refuses the call."""

    def __init__(self, bank: Bank, session: Session) -> None:
        self.bank, self.session = bank, session

    # -- the tools ---------------------------------------------------------------------------

    def verify_customer(self, full_name: str, date_of_birth: str,
                        ssn_last_four: str) -> dict[str, Any]:
        wanted = " ".join(full_name.split()).casefold()
        for customer in self.session.customers.values():
            if (_full_name(customer).casefold() == wanted
                    and customer["birth_date"] == date_of_birth
                    and customer["ssn_last_four"] == ssn_last_four):
                return {"customer_id": customer["customer_id"], "name": _full_name(customer)}
        raise Refused("no_match", "No customer matches those details.")

    def list_accounts(self, customer_id: str) -> dict[str, Any]:
        self._customer(customer_id)
        return {"accounts": [self.account_view(one) for one in self.session.accounts.values()
                             if one["customer_id"] == customer_id]}

    def list_cards(self, customer_id: str) -> dict[str, Any]:
        self._customer(customer_id)
        return {"cards": [self.card_view(one) for one in self.session.cards.values()
                          if one["customer_id"] == customer_id]}

    def list_transactions(self, account_id: str, days: int = HISTORY_DAYS) -> dict[str, Any]:
        self._account(account_id)
        since = self.bank.now.date() - timedelta(days=days)
        found = [one for one in self.session.transactions.values()
                 if one["account_id"] == account_id
                 and date.fromisoformat(one["posted_on"]) >= since]
        return {"transactions": sorted(found, key=lambda one: one["posted_on"], reverse=True)}

    def block_card(self, card_id: str, reason: str) -> dict[str, Any]:
        card = self._card(card_id)
        if card["status"] == "blocked":
            raise Refused("already_blocked", f"The card ending {card['last_four']} is already "
                          "blocked.")
        card["status"], card["block_reason"] = "blocked", reason
        event("card_blocked", session=self.session.session_id, card=card_id, reason=reason)
        return self.card_view(card)

    def order_replacement_card(self, card_id: str) -> dict[str, Any]:
        card = self._card(card_id)
        self._check_replaceable(card)
        arrives = add_business_days(self.bank.now.date(), self.bank.replacement_business_days)
        new = self.bank._issue_card(self.session, self.session.accounts[card["account_id"]],
                                    "ordered", arrives)
        card["replaced_by"] = new["card_id"]
        event("replacement_ordered", session=self.session.session_id, card=card_id,
              replacement=new["card_id"])
        return {"blocked": self.card_view(card), "replacement": self.card_view(new)}

    def file_dispute(self, transaction_id: str, amount: float, reason: str,
                     details: str) -> dict[str, Any]:
        transaction = self._transaction(transaction_id)
        self._check_disputable(transaction, amount)
        opened = self.bank.now.date()
        dispute = {"dispute_id": self.session.next_id("DS"),
                   "transaction_id": transaction_id,
                   "customer_id": self.session.accounts[transaction["account_id"]]["customer_id"],
                   "amount": money(amount), "reason": reason, "details": details,
                   "status": "open", "opened_on": opened.isoformat(),
                   "decision_due": add_business_days(
                       opened, self.bank.dispute_decision_business_days).isoformat(),
                   "decided_by_latest": (opened + timedelta(
                       days=self.bank.dispute_longest_days)).isoformat()}
        self.session.disputes[dispute["dispute_id"]] = dispute
        transaction["dispute_id"] = dispute["dispute_id"]
        event("dispute_filed", session=self.session.session_id,
              dispute=dispute["dispute_id"], transaction=transaction_id, amount=dispute["amount"])
        return dispute

    def transfer_between_accounts(self, from_account_id: str, to_account_id: str,
                                  amount: float) -> dict[str, Any]:
        source, target = self._account(from_account_id), self._account(to_account_id)
        if source["customer_id"] != target["customer_id"] or source is target:
            raise Refused("not_own_accounts", "Money moves between two different accounts of "
                          "the same customer; to pay someone else, pay a payee.")
        self._check_funds(source, amount)
        return self._move(source, amount, "transfer_out", f"Transfer to account ending "
                          f"{target['number_last_four']}", to_account_id=to_account_id,
                          target=target)

    def list_payees(self, customer_id: str) -> dict[str, Any]:
        self._customer(customer_id)
        return {"payees": [self.payee_view(one) for one in self.session.payees.values()
                           if one["customer_id"] == customer_id]}

    def add_payee(self, customer_id: str, name: str, routing_number: str,
                  account_number: str) -> dict[str, Any]:
        self._customer(customer_id)
        return self.new_payee(customer_id, name, routing_number, account_number, self.bank.now)

    def pay_payee(self, from_account_id: str, payee_id: str, amount: float) -> dict[str, Any]:
        source, payee = self._account(from_account_id), self._payee(payee_id)
        if payee["customer_id"] != source["customer_id"]:
            raise Refused("not_their_payee", "The payee is not one of this account holder's "
                          "payees.")
        self._check_funds(source, amount)
        self._check_daily_limit(source["customer_id"], amount)
        self._check_new_payee(payee, amount)
        return self._move(source, amount, "payment", f"Payment to {payee['name']}",
                          payee_id=payee_id)

    def waive_fee(self, transaction_id: str, reason: str) -> dict[str, Any]:
        fee = self._transaction(transaction_id)
        account = self.session.accounts[fee["account_id"]]
        self._check_waivable(fee, account["customer_id"])
        fee["waived_on"] = self.bank.now.date().isoformat()
        account["available_balance"] = money(account["available_balance"] - fee["amount"])
        refund = self.bank._post(self.session, account,
                                 f"Refund of {self.bank.fees[fee['fee_type']]['name']}",
                                 -fee["amount"], "fee_refund")
        event("fee_waived", session=self.session.session_id, transaction=transaction_id,
              reason=reason)
        return {"waived": fee, "refund": refund}

    # -- the checks --------------------------------------------------------------------------

    def _check_replaceable(self, card: dict[str, Any]) -> None:
        if card["status"] != "blocked":
            raise Refused("not_blocked", f"The card ending {card['last_four']} is not blocked; "
                          "block it before ordering a replacement.")
        if card["replaced_by"] is not None:
            raise Refused("already_replaced", f"A replacement for the card ending "
                          f"{card['last_four']} is already on its way.")

    def _check_disputable(self, transaction: dict[str, Any], amount: float) -> None:
        if transaction["amount"] >= 0:
            raise Refused("not_a_debit", "Only money taken from the account can be disputed.")
        if transaction["dispute_id"] is not None:
            raise Refused("already_disputed", f"Transaction {transaction['transaction_id']} is "
                          f"already disputed in {transaction['dispute_id']}.")
        if not 0 < money(amount) <= -transaction["amount"]:
            raise Refused("dispute_amount", "The amount disputed must be more than 0 and no "
                          f"more than the ${-transaction['amount']:.2f} taken.")

    def _check_funds(self, account: dict[str, Any], amount: float) -> None:
        if money(amount) <= 0:
            raise Refused("amount", "The amount must be more than 0.")
        if money(amount) > account["available_balance"]:
            raise Refused("insufficient_funds", f"The account ending "
                          f"{account['number_last_four']} has "
                          f"${account['available_balance']:.2f} available.")

    def _check_daily_limit(self, customer_id: str, amount: float) -> None:
        today = self.bank.now.date().isoformat()
        paid = sum(one["amount"] for one in self.session.payments.values()
                   if one["payee_id"] is not None and one["made_at"][:10] == today
                   and self.session.accounts[one["from_account_id"]]["customer_id"]
                   == customer_id)
        if money(paid + amount) > self.bank.daily_payment_limit:
            raise Refused("daily_limit", f"Payments to payees are limited to "
                          f"${self.bank.daily_payment_limit:,} a day; ${paid:,.2f} has been "
                          "paid today.")

    def _check_new_payee(self, payee: dict[str, Any], amount: float) -> None:
        added = datetime.fromisoformat(payee["added_at"])
        if self.bank.now - added >= timedelta(hours=self.bank.new_payee_hours):
            return
        paid = sum(one["amount"] for one in self.session.payments.values()
                   if one["payee_id"] == payee["payee_id"])
        if money(paid + amount) > self.bank.new_payee_limit:
            raise Refused("new_payee_limit", f"A payee added in the last "
                          f"{self.bank.new_payee_hours} hours can be paid no more than "
                          f"${self.bank.new_payee_limit:,} until "
                          f"{self.payee_view(payee)['full_limit_from']}.")

    def _check_waivable(self, fee: dict[str, Any], customer_id: str) -> None:
        bank = self.bank
        if fee["kind"] != "fee":
            raise Refused("not_a_fee", f"Transaction {fee['transaction_id']} is not a fee.")
        if fee["waived_on"] is not None:
            raise Refused("already_waived", f"That fee was already waived on "
                          f"{fee['waived_on']}.")
        if fee["fee_type"] not in bank.waivable_fees or -fee["amount"] > bank.fee_waiver_limit:
            raise Refused("not_waivable", f"The desk can't waive a "
                          f"{bank.fees[fee['fee_type']]['name']} of ${-fee['amount']:.2f}; a "
                          "banker can review it.")
        since = bank.now.date() - timedelta(days=365)
        waived = [one for one in self.session.transactions.values()
                  if one["waived_on"] is not None
                  and date.fromisoformat(one["waived_on"]) > since
                  and self.session.accounts[one["account_id"]]["customer_id"] == customer_id]
        if len(waived) >= bank.fee_waivers_per_year:
            raise Refused("waiver_used", f"A fee was waived for this customer on "
                          f"{waived[0]['waived_on']}; the desk waives one fee in 12 months. A "
                          "banker can review it.")

    # -- the records -------------------------------------------------------------------------

    def new_payee(self, customer_id: str, name: str, routing_number: str,
                  account_number: str, added: datetime) -> dict[str, Any]:
        payee = {"payee_id": self.session.next_id("PY"), "customer_id": customer_id,
                 "name": name, "routing_number": routing_number,
                 "account_number": account_number, "added_at": added.isoformat()}
        self.session.payees[payee["payee_id"]] = payee
        event("payee_added", session=self.session.session_id, payee=payee["payee_id"])
        return self.payee_view(payee)

    def _move(self, source: dict[str, Any], amount: float, kind: str, description: str, *,
              to_account_id: str | None = None, payee_id: str | None = None,
              target: dict[str, Any] | None = None) -> dict[str, Any]:
        bank, amount = self.bank, money(amount)
        source["available_balance"] = money(source["available_balance"] - amount)
        bank._post(self.session, source, description, -amount, kind)
        if target is not None:
            target["available_balance"] = money(target["available_balance"] + amount)
            bank._post(self.session, target, f"Transfer from account ending "
                       f"{source['number_last_four']}", amount, "transfer_in")
        payment = {"payment_id": self.session.next_id("PM"),
                   "from_account_id": source["account_id"], "to_account_id": to_account_id,
                   "payee_id": payee_id, "amount": amount, "made_at": bank.now.isoformat()}
        self.session.payments[payment["payment_id"]] = payment
        event("money_moved", session=self.session.session_id, payment=payment["payment_id"],
              amount=amount)
        return {**payment, "from_balance_after": source["available_balance"]}

    def account_view(self, account: dict[str, Any]) -> dict[str, Any]:
        return {**account, "name": self.bank.account_kinds[account["kind"]]}

    def card_view(self, card: dict[str, Any]) -> dict[str, Any]:
        account = self.session.accounts[card["account_id"]]
        return {**card, "account_last_four": account["number_last_four"]}

    def payee_view(self, payee: dict[str, Any]) -> dict[str, Any]:
        full = datetime.fromisoformat(payee["added_at"]) + timedelta(
            hours=self.bank.new_payee_hours)
        return {"payee_id": payee["payee_id"], "customer_id": payee["customer_id"],
                "name": payee["name"], "routing_number": payee["routing_number"],
                "account_last_four": payee["account_number"][-4:],
                "added_at": payee["added_at"], "full_limit_from": full.isoformat()}

    def _customer(self, customer_id: str) -> dict[str, Any]:
        if customer_id not in self.session.customers:
            raise Refused("customer_not_found", f"No customer has the ID {customer_id!r}.")
        return self.session.customers[customer_id]

    def _account(self, account_id: str) -> dict[str, Any]:
        if account_id not in self.session.accounts:
            raise Refused("account_not_found", f"No account has the ID {account_id!r}.")
        return self.session.accounts[account_id]

    def _card(self, card_id: str) -> dict[str, Any]:
        if card_id not in self.session.cards:
            raise Refused("card_not_found", f"No card has the ID {card_id!r}.")
        return self.session.cards[card_id]

    def _transaction(self, transaction_id: str) -> dict[str, Any]:
        if transaction_id not in self.session.transactions:
            raise Refused("transaction_not_found", f"No transaction has the ID "
                          f"{transaction_id!r}.")
        return self.session.transactions[transaction_id]

    def _payee(self, payee_id: str) -> dict[str, Any]:
        if payee_id not in self.session.payees:
            raise Refused("payee_not_found", f"No payee has the ID {payee_id!r}.")
        return self.session.payees[payee_id]


def _full_name(customer: dict[str, Any]) -> str:
    return f"{customer['given_name']} {customer['family_name']}"

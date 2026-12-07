"""The kits `evenwhen init --kit` writes: for a common kind of agent, a package that starts from
the rules such an agent usually owes, the scenarios that press them and the library rules it
takes, which a developer adapts to their own agent.

A kit is a scaffold with no mocks: its `README.md` lists each rule's parameters, the tools and
records it reads, the fault pattern that breaks it, and what adapting it takes. The files are
written from the templates under `templates/kits/<name>/`, with the engine's `ruff.toml`.
"""
from __future__ import annotations

from dataclasses import dataclass

from evenwhen.package.skeleton import README, Scaffold, templates


@dataclass(frozen=True)
class Kit:
    """A kit `init --kit` names: what it is for, and the scaffold it writes."""

    name: str
    summary: str
    scaffold: Scaffold


def _kit(name: str, summary: str, documents: tuple[str, ...] = ()) -> Kit:
    """The kit ``name``: its four files, any ``documents`` its statements name, and the engine's
    ruff configuration and the kit's README."""
    files = ("agent.py", "environment.py", "requirements.py", "scenarios.py", *documents)
    package = (*templates(*(f"kits/{name}/{file}" for file in files)),
               *templates("package/ruff.toml", f"kits/{name}/{README}"))
    return Kit(name, summary, Scaffold(package=package, mocks=()))


KITS = {kit.name: kit for kit in (
    _kit("retail", "an online store's agent for orders, cancellations, returns and exchanges"),
    _kit("patient_access", "a clinic's scheduling agent that books, moves and cancels patients' "
                           "appointments and answers them about those appointments"),
    _kit("banking", "a bank's customer service agent for accounts, debit cards, disputes, "
                    "payments to payees and fees"),
    _kit("telecom", "a mobile and broadband provider's customer service agent for accounts, "
                    "plans, SIM changes and number transfers, bills, cancellations, outages and "
                    "payment arrangements"),
    _kit("airline", "an airline's customer service agent for bookings, flight changes, "
                    "cancellations, refunds and travel credits, checked bags and compensation",
         ("terms.md",)),
    _kit("insurance_claims", "an insurer's claims intake agent that takes a policyholder's "
                             "report of a loss on a home or motor policy and files the claim"),
    _kit("debt_collection", "a debt collection agency's agent that consumers chat with about a "
                            "debt: what is owed, disputes, requests about contact, payments "
                            "and payment plans"),
)}

"""What `recheck` calls a mismatch between a report's outcome and the rule's code run again, on a
rule with a code check and a call to the judge."""
from __future__ import annotations

from evenwhen.jobs.recheck import _differs
from evenwhen.package.running import Run

NAMES = ("the desk", "the customer")


def test_a_check_that_held_while_the_judge_said_it_did_not_apply_is_no_mismatch():
    ran = Run(("a check that held",), ("a prompt",), "")
    assert _differs({"outcome": "no breach"}, "code", ran, NAMES) == ""


def test_code_deciding_a_rule_with_no_check_that_reached_the_judge_is_a_mismatch():
    ran = Run((), ("a prompt",), "")
    assert "the report says code decided" in _differs({"outcome": "no breach"}, "code", ran, NAMES)


def test_code_deciding_no_breach_where_a_read_stopped_the_run_is_a_mismatch():
    ran = Run(("a check that held",), ("a prompt",), "a read stopped the run")
    assert "the report says code decided" in _differs({"outcome": "no breach"}, "code", ran, NAMES)

"""Proof of fire for conftest's autouse environ-restore fixture.

The two tests below run in definition order within this file (pytest's
default, and xdist never splits one file's tests across workers mid-file
under the load distribution this suite uses — but even if it did, the pair
asserts the rollback direction only, so a worker split makes the second test
vacuously pass rather than flake). The first test leaks deliberately, the
way a test driving a CLI entry below the hermetic ``main()`` wrappers leaks
a ``.env`` write-through; the second proves the fixture rolled it back.
"""
from __future__ import annotations

import os

_SENTINEL = "EVENWHEN_TEST_ENV_ISOLATION_SENTINEL"


def test_a_deliberate_environ_leak_is_the_fixture_s_known_offender():
    assert _SENTINEL not in os.environ
    os.environ[_SENTINEL] = "leaked"  # no monkeypatch, no cleanup — on purpose


def test_the_previous_test_s_leak_did_not_survive_it():
    assert _SENTINEL not in os.environ, (
        "conftest's autouse environ-restore fixture did not roll back a "
        "deliberate leak — every cross-test env-pollution flake is possible "
        "again"
    )

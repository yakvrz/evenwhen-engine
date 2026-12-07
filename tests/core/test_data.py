"""write_json_object is the shared JSON-object writer; it must write atomically
so a crash or concurrent reader never sees a torn artifact."""
from __future__ import annotations

import json

import pytest

from evenwhen.core.data import write_json_object


def test_write_json_object_round_trips_and_leaves_no_temp(tmp_path):
    path = tmp_path / "out.json"
    write_json_object(path, {"b": 1, "a": 2})
    assert json.loads(path.read_text()) == {"a": 2, "b": 1}  # sorted keys
    # No temp residue from the atomic write.
    assert [p.name for p in tmp_path.iterdir()] == ["out.json"]


def test_write_json_object_failure_keeps_prior_file_and_no_residue(tmp_path):
    path = tmp_path / "out.json"
    write_json_object(path, {"ok": True})
    original = path.read_text()
    # A non-serializable value fails before anything is written; the existing
    # file must be left intact and no temp file left behind.
    with pytest.raises(TypeError):
        write_json_object(path, {"bad": object()})
    assert path.read_text() == original
    assert [p.name for p in tmp_path.iterdir()] == ["out.json"]

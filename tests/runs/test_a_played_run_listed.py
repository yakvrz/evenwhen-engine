"""A run played and not judged, as ``show`` lists it and shows it."""
from __future__ import annotations

import contextlib
import io
import json


def _cli(argv):
    from lab_command import main

    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(argv)
        except SystemExit as exited:
            code, err = exited.code, io.StringIO(str(exited.code))
    return code, out.getvalue(), err.getvalue()


def test_the_list_of_runs_and_the_run_name_the_package_of_a_run_not_judged(tmp_path):
    import order_desk_run as desk

    out = tmp_path / "scratch" / "live1"
    desk.run(tmp_path, out, extra=("--no-judge",))
    code, listed, _ = _cli(["show", "--root", str(tmp_path), "--json"])
    assert code in (0, None)
    [row] = json.loads(listed)
    assert (row["dir"], row["package"], row["judged"]) == ("scratch/live1", "order_desk", "no")
    code, shown, _ = _cli(["show", str(out), "--json"])
    assert json.loads(shown)["package"] == "order_desk"

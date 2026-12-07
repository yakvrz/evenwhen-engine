"""A run played and not judged, as ``ls`` and ``show`` list it."""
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


def test_ls_show_and_the_package_filter_name_the_package_of_a_run_not_judged(tmp_path):
    import order_desk_run as desk

    out = tmp_path / "scratch" / "live1"
    desk.run(tmp_path, out, extra=("--no-judge",))
    code, listed, _ = _cli(["ls", "--root", str(tmp_path), "--json"])
    assert code in (0, None)
    [row] = json.loads(listed)
    assert (row["dir"], row["package"], row["judged"]) == ("scratch/live1", "order_desk", "no")
    code, listed, _ = _cli(["ls", "--root", str(tmp_path), "--package", "order_desk", "--json"])
    assert [one["dir"] for one in json.loads(listed)] == ["scratch/live1"]
    code, shown, _ = _cli(["show", str(out), "--json"])
    assert json.loads(shown)["package"] == "order_desk"

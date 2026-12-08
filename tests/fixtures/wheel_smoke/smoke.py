"""Exercise an installed command outside the checkout, with no provider key:
the scaffold is validated, its run estimated, and the skills written out."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--command", required=True, type=Path)
    args = parser.parse_args()
    command = args.command.resolve(strict=True)
    # No editable checkout or ambient run profile may supply the wheel's imports.
    env = {key: value for key, value in os.environ.items()
           if key != "PYTHONPATH" and not key.startswith("EVENWHEN_")}
    with tempfile.TemporaryDirectory(prefix="evenwhen-wheel-") as directory:
        cwd = Path(directory)

        def invoke(*arguments: str, expected: int = 0) -> str:
            result = subprocess.run([str(command), *arguments], cwd=cwd, env=env,
                                    capture_output=True, text=True, timeout=30)
            if result.returncode != expected:
                raise RuntimeError(f"{arguments}: exit {result.returncode}\n"
                                   f"{result.stdout}\n{result.stderr}")
            return result.stdout

        print(invoke("--version").strip())
        invoke("init", "first_package")
        validated = json.loads(invoke("validate", "--package", "first_package", "--json"))
        assert validated["status"] == "passed", validated
        assert all(row["status"] == "passed" for row in validated["rows"]), validated
        for checking in (("verify", "runs/none"),
                         ("recheck", "runs/none", "--package", "first_package")):
            invoke(*checking, expected=1)
        estimate = ("run", "--package", "first_package", "--agent-version", "smoke",
                    "--out-dir", "runs/first_package/first", "--estimate")
        assert invoke(*estimate).startswith("2 conversations to play\n")
        estimated = json.loads(invoke(*estimate, "--json"))
        assert estimated["estimate"]["conversations"] == 2, estimated
        invoke("skills", "--out-dir", "skills")
        written = sorted(path.parent.name for path in (cwd / "skills").glob("*/SKILL.md"))
        assert written == ["operator-contract", "package-authoring", "running-a-package"], written
        print(f"Installed workflow passed {len(validated['rows'])} validation rows; verify "
              "and recheck refused a run that is not there; the scaffold's run was estimated "
              "and the skills written, without a key.")

if __name__ == "__main__":
    main()

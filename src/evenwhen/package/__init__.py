"""A package loaded: its four files read and checked before any episode is
played, and what is computed from the package with nothing played.

A package of four files, its requirements plain Python run on the episode's
real values, is loaded by `loader.py`, which checks it before any episode is
played. Every requirement runs on synthetic episodes made from the package's
schemas (`synthetic.py`), with no model (`dry_run.py`), through the same run
of a requirement on a recorded episode that evaluation uses (`running.py`).
A loaded package is plain data (`loaded.py`) and a handle on the host its
Python runs in (`host.py`): this process (`in_process.py`) or a child process
(`child_process.py`, which starts `child.py`). A spoken episode's timing and turns
are read from its recording (`spoken.py`); a text used as a name the schemas do not
declare is found in the source (`undeclared.py`). The types the schemas give are
written as a stub for the author's editor (`stub.py`), and `wiring.py` is
the verdict `validate` prints. `modules.py` imports the package's own
modules from its directory; `tools.py` writes ``TOOLS`` from a file of
function schemas; `skeleton.py` writes what ``init`` writes, from the
templates under `templates/`.

Nothing here spends: no model call and no I/O beyond loading the package and
writing what the author asked for.
"""

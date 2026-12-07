"""The jobs a caller runs, as library functions: playing and judging a run (`play`), judging a
run again (`judge_again`), comparing runs (`compare`), writing a run's results page (`report`),
measuring judged runs (`calibrate`) and checking a package (`validate`).

Each takes a typed request and returns a typed result. A request names the files and
directories the job reads or writes, the package's records among them
(:class:`~evenwhen.evaluation.package_records.PackageRecords`), how the package is loaded,
where the job loads one (:class:`~evenwhen.package.loader.PackageLoading`), the lookup of the
variables the package names, the model clients it calls
(:class:`~evenwhen.core.model_clients.ModelClients`) and the observer it tells what it does
(:class:`~evenwhen.core.observer.Observer`). A job prints
nothing, reads no argument, environment variable or current directory, and raises a
:class:`~evenwhen.core.refusal.Refusal` for a stop the operator is meant to read. The
operator's rate card is the one the caller declares for the process
(:func:`~evenwhen.core.model_rates.declared_by`). A run played and judged, or judged again, may
be held to a limit on its customer's price, charged at a rate card of its own, and copied by its
caller at each point it can be finished from (:class:`~evenwhen.jobs.play_settings.RunControls`);
its caller may stop it part way (:class:`~evenwhen.episodes.deadline.Deadline`).
`tests/test_library_boundary.py` holds every module outside `cli/` to that.

Layer 8: above everything it runs, and below the command line, which builds a request from its
arguments and prints what comes back.
"""

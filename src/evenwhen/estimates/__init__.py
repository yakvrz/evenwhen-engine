"""What a run or a judging pass will cost, estimated before it starts.

A run buys the counterpart's turns and the pages its requirements put to the
judge: one for each requirement on each episode whose code reaches ``judge()``
and records no check that was no. For a run, the pages an episode asks are
counted by running each requirement's code, with no model, on synthetic
episodes as long as ``--max-turns`` allows, or, for a spoken run, on the spoken
ones the load's dry run makes: the most any of them asks. Each is priced on the
page as long as the page-token priors below make it
(:func:`~evenwhen.estimates.pages.page_tokens`). Once the judge's call logs on
this package's recorded runs hold judged episodes, the pages an episode asked
there take over from that ceiling, weighed against it
(:func:`~evenwhen.estimates.pages.pages_of_a_run`). Judging a run already
played counts the pages exactly, by running each requirement's code with no
model on its recorded episodes, prices each as it is written, and pays only for
the pages the judge has not answered beside the run
(:func:`~evenwhen.estimates.pages.pages_of_a_pass`).

A reply whose quote is not found is asked again once, so each stage's pages are
priced with a call more for the share of them asked again: the share this
package's recorded runs measured, weighed against a prior
(:func:`~evenwhen.estimates.pages.asked_again_share`).

Before a pass asks any page, each model it is set with answers the trial's two
pages (`evaluation/trial.py`), so where the pass asks any model anything, each
model's calls are priced with the trial's two pages, each as it is written, and
its reserve and its figure at the token cap with the most the trial can ask
(:func:`~evenwhen.estimates.pages.with_the_trial`). The trial's calls are
marked in the call log, and no figure measured from recorded runs counts them.

Each figure is the likely cost, ``usd_projected``. What the grant gate
reserves, ``usd_reserved``, is each stage's projection raised by the spread of
billed over projected its recorded passes measured
(``spread.spread_multiplier``), and each pass that completes records its
estimate so that later estimates measure it
(:func:`~evenwhen.estimates.pass_estimate.record_the_pass_estimate`). A page on a
prefix no recorded call at its model holds is priced at the cold cache
(:func:`~evenwhen.estimates.judging.new_prefix_share`).

A run carried from a recording (`evaluation/carried.py`) is priced from the
calls its source recorded, since they were asked on these conversations; and
the pass's ``wall_clock`` is its calls at the seconds those calls took, at the
``--max-parallelism`` it asks at
(:func:`~evenwhen.estimates.pass_estimate._wall_clock`).
"""

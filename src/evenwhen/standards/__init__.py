"""The standards Evenwhen publishes: versioned sets of ready-made rules, each
sentence a rule, of which a package takes the ones that fit its agent, and
nothing it doesn't take (`standard.py`). `copying.py` writes a rule out as one
of a package's own rules, to change.

Statements, Understanding, Actions and Confidentiality are for every agent;
Spoken conversation is for agents on calls. Each version is a module of its
own, ``<name>_<version>.py``, and never changes once published: a change is
a new version beside it. A long one keeps its rules in modules by section
beside it, ``<name>_<version>_<section>.py``. `catalog.py` holds every one, and `patterns.py`, for
each rule, a scenario that covers it and a mutant that breaks it.

Layer 2, beside ``evenwhen.authoring``, whose words they are written in;
the load (`package/standard_checks.py`) makes the rules a package takes its
requirements.
"""

"""The environment the agent's tools reach, as Evenwhen reads it.

The environment is the operator's. The systems a deployed agent's tools act
on are the operator's own, and under a run the agent reaches them as it is
deployed to. Evenwhen never calls a tool: it creates a fresh account for
every attempt at an episode, runs the scenario's body against it, and takes
a snapshot of it when the body finishes, after each of the agent's turns and
when the episode ends.

What lives here: ``setups`` creates, sets up and snapshots the accounts of a
stage and keeps what came back; ``states`` is the snapshot row's one writer —
a snapshot is evidence of the same standing as the transcript,
because Evenwhen asked and wrote down what came back.

The package's own code is not here: ``environment.py`` is loaded with the
package (``package/loader.py``). Everything here is free of model calls:
the package-charters gate pins that.
"""

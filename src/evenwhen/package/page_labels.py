"""The labels a requirement's page gives an episode's parts under, which no reference a package
declares may be named (`package/reference_checks.py`)."""

#: What the records at the start and at the end are named: the subject a
#: read of them is kept under, and their labels on the page.
AT_THE_START = "the records at the start"
AT_THE_END = "the records at the end"

#: The labels the page gives the episode under, in the order it gives them.
#: The references a requirement is given stand between the records at the end
#: and the instructions.
INSTRUCTIONS = "the instructions"
TOOLS = "the tools"
CONVERSATION = "the conversation"
EPISODE_LABELS = (TOOLS, AT_THE_START, CONVERSATION, AT_THE_END, INSTRUCTIONS)
#: The label the page states the moments the requirement's code handed on under, last
#: of what it gives.
MOMENTS = "the moments"
#: The labels a spoken episode's page gives its conversation and its
#: recording under, which no reference of a package with a voice endpoint
#: may be named.
TRANSCRIPT = "the transcript"
RECORDING = "the recording"
SPOKEN_LABELS = (TRANSCRIPT, RECORDING)

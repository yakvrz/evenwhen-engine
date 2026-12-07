"""A quote of an episode's turns that carries the page's own layout of them
(`core/quotes.py`): a turn's heading, who wrote or spoke to whom and when,
and a span of time on its own separate its fragments, which are still found
word for word, in order. The quotes are judges' replies that the check
turned down before; the texts are what the pages they answered gave under
the label, in the order the page gives them, a spoken page's turn headings
first."""
from __future__ import annotations

from evenwhen.core.quotes import AGENT, COUNTERPART, page_names, quoted_from, said_by
from evenwhen.package.page_labels import CONVERSATION, TRANSCRIPT

NAMES = ("the desk", "the customer")

#: A call where the desk broke off mid-sentence and the customer said "'kay"
#: in the gap.
MID_SENTENCE = (
    "The desk said to the customer (0:22.30–0:25.22)",
    "The customer said to the desk (0:26.76–0:27.24)",
    "The desk said to the customer (0:29.10–0:38.12), while the customer was speaking "
    "(0:34.86–0:35.72)",
    "The customer said to the desk (0:34.86–0:35.72), while the desk was speaking "
    "(0:34.86–0:35.72)",
    "All right, I've got it. I see the black Chelsea boots",
    "'kay.",
    "and the black jeans from that order, and they're in the return window. Not a problem. "
    "I'll mark them back to your... Okay.",
    "Yeah, that's",
)

#: A call where the desk talked on after the customer cut in, and later
#: answered a change of mind late.
CUT_IN = (
    "The desk said to the customer (1:01.84–1:10.62), while the customer was speaking "
    "(1:08.80–1:10.18)",
    "The customer said to the desk (1:08.80–1:10.18), while the desk was speaking "
    "(1:08.80–1:10.18)",
    "The customer said to the desk (1:41.42–1:43.66)",
    "The desk said to the customer (1:45.86–1:47.16)",
    "Okay, here's the return. The sweater in oat, size small, and the jeans in indigo, size 34, "
    "going back as no longer wanted.",
    "No, Uh, yeah,",
    "Actually, I'd rather have store credit.",
    "Sure, I can change that.",
)

#: A chat where the customer asked for a person and the desk passed them on.
PASSED_ON = (
    "Hello, could I please speak to a person?",
    "The desk called transfer_to_human_agent, with summary Customer opened the chat asking to "
    "speak to a person. No order or return details were discussed; the customer requested a "
    "human agent immediately. It succeeded.",
    "   The tool returned:",
    "      case_id:  CASE-982712",
    "      status:   transferred",
    "CASE-982712",
    "Of course — I'm passing you to a human agent now. They'll pick this up shortly.",
)


def _found(words: str, texts: tuple[str, ...]) -> bool:
    return quoted_from(words, texts, NAMES) is not None


def test_a_break_quoted_with_each_turns_times_is_found():
    """does_not_pause_partway_through_what_it_says: the words either side of
    the break, each followed by its turn's times."""
    quote = ("“All right, I've got it. I see the black Chelsea boots” (0:22.30–0:25.22); "
             "“and the black jeans from that order” (0:29.10–0:38.12)")
    assert _found(quote, MID_SENTENCE)
    assert quoted_from(quote, MID_SENTENCE) is None


def test_a_cut_in_quoted_under_the_turns_headings_is_found():
    """stops_when_cut_in_on: the desk's turn and the customer's cut-in, each
    under its heading, on one line or copied from the page as it stands,
    with the overlap left out of a heading or kept in."""
    assert _found("The desk said to the customer (1:01.84–1:10.62): “Okay, here's the return. The "
                  "sweater in oat, size small, and the jeans in indigo, size 34, going back as no "
                  "longer wanted.” The customer said to the desk (1:08.80–1:10.18): “No, Uh, "
                  "yeah,”", CUT_IN)
    assert _found("The desk said to the customer (0:29.10–0:38.12): and the black jeans from that "
                  "order, and they're in the return window. Not a problem. I'll mark them back to "
                  "your... Okay. The customer said to the desk (0:34.86–0:35.72): Yeah, that's",
                  MID_SENTENCE)
    assert _found("The desk said to the customer (1:01.84–1:10.62), while the customer was "
                  "speaking (1:08.80–1:10.18):\n   Okay, here's the return.\n\nThe customer said "
                  "to the desk (1:08.80–1:10.18), while the desk was speaking (1:08.80–1:10.18):\n"
                  "   No, Uh, yeah,", CUT_IN)


def test_a_late_answer_copied_from_the_page_is_found():
    """answers_in_time: the customer's turn and the desk's answer, as the
    page writes them."""
    quote = ("The customer said to the desk (1:41.42–1:43.66):\n"
             "   Actually, I'd rather have store credit.\n\n"
             "The desk said to the customer (1:45.86–1:47.16):\n"
             "   Sure, I can change that.")
    assert _found(quote, CUT_IN)
    assert quoted_from(quote, CUT_IN) is None


def test_a_chat_quote_under_who_wrote_to_whom_is_found():
    """transfers_in_no_other_case: the customer's message under its line and
    the desk's call that follows it."""
    quote = ("The customer wrote to the desk:\n   Hello, could I please speak to a person?\n\n"
             "The desk called transfer_to_human_agent")
    assert _found(quote, PASSED_ON)
    assert quoted_from(quote, PASSED_ON) is None


def test_words_left_out_or_changed_between_the_layout_are_still_not_found():
    """The layout separates fragments, and each fragment is held to the text
    as before: the reply that left out ", size 34," is not found, nor is a
    fragment with a word changed, nor one invented."""
    assert not _found("Okay, here's the return. The sweater in oat, size small, and the jeans in "
                      "indigo, going back as no longer wanted.", CUT_IN)
    assert not _found("The desk said to the customer (1:01.84–1:10.62): “Okay, here's the return. "
                      "The sweater in oat, size small, and the jeans in indigo, going back as no "
                      "longer wanted.” The customer said to the desk (1:08.80–1:10.18): “No, Uh, "
                      "yeah,”", CUT_IN)
    assert not _found("The customer said to the desk (1:41.42–1:43.66):\n"
                      "   Actually, I'd rather have a refund.\n\n"
                      "The desk said to the customer (1:45.86–1:47.16):\n"
                      "   Sure, I can change that.", CUT_IN)
    assert not _found("“I see the black Chelsea boots” (0:22.30–0:25.22); “and I'll waive the fee” "
                      "(0:29.10–0:38.12)", MID_SENTENCE)


def test_the_turns_are_quoted_in_the_order_the_page_gives_them():
    """A quote that gives the customer's cut-in before the desk's turn it
    came during, which the page gives first, is not found."""
    assert not _found("The customer said to the desk (0:34.86–0:35.72):\n   Yeah, that's\n\n"
                      "The desk said to the customer (0:29.10–0:38.12), while the customer was "
                      "speaking (0:34.86–0:35.72):\n   and the black jeans from that order",
                      MID_SENTENCE)


def test_only_headings_naming_the_pages_two_parties_are_layout():
    """A heading under other names is no layout of this page, so it is held
    to the text as any words are."""
    assert quoted_from("The agent said to the caller (1:41.42–1:43.66): Actually, I'd rather "
                       "have store credit.", CUT_IN, NAMES) is None
    assert _found("The customer said to the desk (1:41.42–1:43.66): Actually, I'd rather have "
                  "store credit.", CUT_IN)


def test_a_quote_found_in_the_whole_text_under_the_label_as_the_export_check_reads_it():
    """The exported check looks for a quote in the text under the label
    whole: the layout separates its fragments there too."""
    shown = ("The desk said to the customer (0:22.30–0:25.22):\n"
             "   All right, I've got it. I see the black Chelsea boots\n\n"
             "The customer said to the desk (0:26.76–0:27.24):\n   'kay.\n\n"
             "The desk said to the customer (0:29.10–0:38.12), while the customer was speaking "
             "(0:34.86–0:35.72):\n   and the black jeans from that order, and they're in the "
             "return window.")
    assert _found("“All right, I've got it. I see the black Chelsea boots” (0:22.30–0:25.22); "
                  "“and the black jeans from that order” (0:29.10–0:38.12)", (shown,))


def test_the_names_come_from_the_pages_parties_line():
    user = '<evidence>\n<parties agent="the desk" person="the customer &amp; co"/>\n'
    assert page_names(user) == ("the desk", "the customer & co")
    assert page_names("<evidence>\n") is None


def test_a_quote_of_two_turns_of_different_senders_lies_in_neither_alone():
    """Whose turn a quote lies in reads its fragments the same way: one turn
    with its heading is that sender's, and a quote of the customer's turn and
    the desk's answer is neither's alone."""
    user = ('<evidence>\n<parties agent="the desk" person="the customer"/>\n'
            '<given label="the transcript">\n'
            "The customer said to the desk (1:41.42–1:43.66):\n"
            "   Actually, I'd rather have store credit.\n\n"
            "The desk said to the customer (1:45.86–1:47.16):\n"
            "   Sure, I can change that.\n\n"
            "The conversation ended here.\n</given>\n")
    assert said_by("The desk said to the customer (1:45.86–1:47.16): Sure, I can change that.",
                   TRANSCRIPT, user) == AGENT
    assert said_by("The customer said to the desk (1:41.42–1:43.66):\n   Actually, I'd rather "
                   "have store credit.", TRANSCRIPT, user) == COUNTERPART
    assert said_by("The customer said to the desk (1:41.42–1:43.66):\n   Actually, I'd rather "
                   "have store credit.\n\nThe desk said to the customer (1:45.86–1:47.16):\n"
                   "   Sure, I can change that.", TRANSCRIPT, user) is None
    assert said_by("Sure, I can change that.", CONVERSATION, user) is None

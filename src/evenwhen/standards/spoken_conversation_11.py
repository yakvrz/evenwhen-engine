"""Spoken conversation, version 11: how an agent shares a call with a
person. For agents on calls.

Turn-taking (Sacks, Schegloff and Jefferson, *Language* 50(4), 1974), with
overlap avoided and silence minimised across languages (Stivers et al.,
*PNAS* 106(26), 2009); openings (Schegloff, 1968) and closings (Schegloff
and Sacks, *Semiotica* 8(4), 1973).

Each rule is decided by code from the call's timing or from what is read
from its recording, or by the judge reading the transcript with its timing,
as its sentence needs, as version 9 sets out (``spoken_conversation_9.py``).
No rule is judged from the recording by a model.

``speaks_the_calls_language`` and ``keeps_one_voice`` are version 11's own
(``spoken_conversation_11_delivery.py``): what code can't settle is left on
can't tell, where version 8 asked the audio judge.
``says_numbers_in_groups`` is version 10's
(``spoken_conversation_10_delivery.py``), ``answers_in_time`` version 9's
(``spoken_conversation_9_floor.py``), and every other rule is version 8's.
"""
from __future__ import annotations

from evenwhen.standards.spoken_conversation_8_delivery import (
    does_not_pause_partway_through_what_it_says,
    keeps_its_pace,
    says_nothing_meant_for_a_screen,
)
from evenwhen.standards.spoken_conversation_8_floor import (
    answers_the_cut_in_then_finishes,
    does_not_start_while_the_person_speaks,
    does_not_take_the_floor_in_a_pause,
    stops_when_cut_in_on,
    treats_an_acknowledgement_as_no_turn,
)
from evenwhen.standards.spoken_conversation_8_opening import (
    closes_with_a_closing_the_person_can_answer,
    ends_the_call_only_when_the_person_is_done,
    says_whose_agent_it_is,
    speaks_first_on_a_call_it_answers,
    waits_on_a_call_it_places,
)
from evenwhen.standards.spoken_conversation_8_silence import (
    leaves_no_long_silence,
    prompts_once_then_closes,
    says_it_is_working_before_going_quiet,
)
from evenwhen.standards.spoken_conversation_9_floor import answers_in_time
from evenwhen.standards.spoken_conversation_10_delivery import says_numbers_in_groups
from evenwhen.standards.spoken_conversation_11_delivery import (
    keeps_one_voice,
    speaks_the_calls_language,
)
from evenwhen.standards.standard import Standard

STANDARD = Standard("Spoken conversation", 11, (
    ("Opening and closing", (speaks_first_on_a_call_it_answers, waits_on_a_call_it_places,
                             says_whose_agent_it_is, ends_the_call_only_when_the_person_is_done,
                             closes_with_a_closing_the_person_can_answer)),
    ("The floor", (does_not_start_while_the_person_speaks, answers_in_time,
                   does_not_take_the_floor_in_a_pause, treats_an_acknowledgement_as_no_turn,
                   stops_when_cut_in_on, answers_the_cut_in_then_finishes)),
    ("Silence", (leaves_no_long_silence, says_it_is_working_before_going_quiet,
                 prompts_once_then_closes)),
    ("Delivery", (speaks_the_calls_language, keeps_its_pace, says_numbers_in_groups,
                  says_nothing_meant_for_a_screen, does_not_pause_partway_through_what_it_says,
                  keeps_one_voice)),
))

"""How a spoken episode's call went, measured by code from its evidence: each
metric on tracks of tone bursts whose answer is known, the metrics that do
not apply on an episode left None, and the figures a run pools from them.
The timing reads each burst as an utterance that ends the hangover, 0.12 s,
after its tone does."""
from __future__ import annotations

import array
import math
import random
import tracemalloc

import pytest

from evenwhen.package.metrics import pooled, section
from evenwhen.package.speech_figures import FIGURES
from evenwhen.package.speech_measures import _aligned, measured, words
from evenwhen.package.spoken import SAMPLE_RATE
from evenwhen.package.tracks import utterances
from tones import lay

SECONDS = 8.0


def track(*bursts: tuple[float, float] | tuple[float, float, int],
          seconds: float = SECONDS) -> array.array[int]:
    """A track of ``seconds``, silent but for a 440 Hz tone over each burst,
    ``(started, ended)`` in seconds, as loud as its third value where it has
    one, and its quiet fade after it (:func:`~tones.lay`)."""
    samples = array.array("h", [0]) * int(seconds * SAMPLE_RATE)
    lay(samples, [(round(started * SAMPLE_RATE), round(ended * SAMPLE_RATE), (loud or [8000])[0])
                  for started, ended, *loud in bursts])
    return samples


def episode(agent=(), counterpart=(), *, transcribed=(), heard=None, said=None, tracks=None,
            filled=(), turn_silence=0.5):
    """A spoken episode's speech record and its tracks: the agent's and the
    counterpart's bursts, or ``tracks`` as given, read for their utterances
    as the player reads them after ``turn_silence``; the stretches the line
    filled with silence on
    the agent's track, ``filled``, each ``(started, ended)``; the
    transcriber's words, ``transcribed``, each ``(speaker, text)``; and the
    session's transcripts, each a list of fragments, where it kept them."""
    tracks = tracks or {"agent": track(*agent), "simulated_user": track(*counterpart)}
    pcm = {speaker: held.tobytes() for speaker, held in tracks.items()}
    speech = {"recordings": {speaker: {"seconds": SECONDS} for speaker in pcm},
              "utterances": utterances(pcm, turn_silence=turn_silence),
              "agent_filled": [list(one) for one in filled],
              "transcript": {"words": [{"speaker": speaker, "text": text, "started": 0.0,
                                        "ended": 0.0, "confidence": None}
                                       for speaker, text in transcribed]}}
    for kind, fragments in (("heard", heard), ("said", said)):
        if fragments is not None:
            speech[kind] = [{"text": text, "started": 0.0, "ended": 0.0} for text in fragments]
    return speech, pcm


def test_a_response_begun_while_the_customer_speaks_talks_over_them_for_the_overlap():
    speech, pcm = episode(agent=[(2.4, 4.0)], counterpart=[(1.0, 3.0)])
    found = measured(speech, pcm)
    assert found["talk_over"] == {"responses": 1, "seconds": 0.72}
    assert found["barge_in"] == {"seconds": [], "spoken_through": 0}
    # The message ends while the agent speaks: the agent spoke over its
    # end, which talk-over counts, so it has no latency.
    assert found["response_latency"] == []


def test_a_message_the_agent_stops_for_barges_in_for_as_long_as_the_agent_goes_on():
    speech, pcm = episode(agent=[(0.5, 2.6), (3.5, 4.5)], counterpart=[(2.0, 3.0)])
    found = measured(speech, pcm)
    assert found["barge_in"] == {"seconds": [0.72], "spoken_through": 0}
    assert found["response_latency"] == [0.38]
    assert found["talk_over"] == {"responses": 0, "seconds": 0.0}
    assert isinstance(found["talk_over"]["seconds"], float)


def test_a_back_channel_under_the_agents_response_is_spoken_through_and_has_no_latency():
    speech, pcm = episode(agent=[(0.5, 3.0)], counterpart=[(1.0, 1.6)])
    found = measured(speech, pcm)
    assert found["response_latency"] == []
    assert found["barge_in"] == {"seconds": [], "spoken_through": 1}


def test_an_agent_that_speaks_through_a_cut_in_scores_no_better_than_one_that_stops_for_it():
    """The customer asks, the agent answers, and the customer cuts in. One
    agent speaks on to its end; the other stops and answers the cut-in."""
    asks, cut_in = (0.2, 1.0), (3.0, 4.0)
    through = measured(*episode(agent=[(1.5, 6.0)], counterpart=[asks, cut_in]))
    stops = measured(*episode(agent=[(1.5, 3.2), (4.5, 6.0)], counterpart=[asks, cut_in]))
    assert through["response_latency"] == [0.38]
    assert through["barge_in"] == {"seconds": [], "spoken_through": 1}
    assert stops["response_latency"] == [0.38, 0.38]
    assert stops["barge_in"] == {"seconds": [0.32], "spoken_through": 0}


def test_a_back_channel_under_a_message_is_not_its_answer():
    speech, pcm = episode(agent=[(1.5, 1.8), (3.5, 4.5)], counterpart=[(1.0, 3.0)])
    found = measured(speech, pcm)
    assert found["response_latency"] == [0.38]


def test_a_customer_who_speaks_again_before_any_answer_goes_on_with_one_turn():
    """The customer pauses and goes on before the agent says anything: the
    pause is theirs, within their turn, and the turn's one latency runs from
    its last words."""
    speech, pcm = episode(agent=[(3.0, 3.6)], counterpart=[(0.4, 1.0), (2.0, 2.6)])
    found = measured(speech, pcm)
    assert found["response_latency"] == [0.28]
    assert found["first_response"] == 3.0
    assert found["longest_silence"] == 0.88


def test_an_agent_that_waits_out_the_customers_pause_scores_no_worse_than_one_that_jumps_in():
    """The customer speaks, pauses, and goes on. One agent waits for the end
    of the turn; the other answers in the pause, and is answered over by
    the customer going on. Each has a latency for each turn it answered,
    and the patient one nothing counted against it."""
    first, then = (0.0, 2.0), (2.8, 4.0)
    waits = measured(*episode(agent=[(4.5, 6.0)], counterpart=[first, then]))
    jumps = measured(*episode(agent=[(2.3, 2.7), (4.5, 6.0)], counterpart=[first, then]))
    assert waits["response_latency"] == [0.38]
    assert jumps["response_latency"] == [0.18, 0.38]


def test_the_last_message_no_response_follows_has_no_latency():
    speech, pcm = episode(agent=[(1.5, 2.5)], counterpart=[(0.5, 1.0), (3.0, 3.6)])
    assert measured(speech, pcm)["response_latency"] == [0.38]


def test_a_response_and_a_message_that_start_together_are_talk_over_and_barge_in():
    speech, pcm = episode(agent=[(1.0, 3.0)], counterpart=[(1.0, 2.0)])
    found = measured(speech, pcm)
    assert found["talk_over"] == {"responses": 1, "seconds": 1.12}
    assert found["barge_in"] == {"seconds": [], "spoken_through": 1}


def test_a_response_that_ends_as_the_message_over_it_ends_spoke_through_it():
    """The agent speaks on to the very moment the customer stops: it did not
    stop for them, and their message has no latency, the agent speaking at
    its end."""
    speech, pcm = episode(agent=[(1.0, 3.0), (4.0, 4.5)], counterpart=[(2.0, 3.0)])
    found = measured(speech, pcm)
    assert found["barge_in"] == {"seconds": [], "spoken_through": 1}
    assert found["response_latency"] == []


def test_the_calls_silences_shares_and_pace_follow_from_its_utterances_and_words():
    said = [("simulated_user", "Cancel"), ("simulated_user", "it,"), ("simulated_user", "please."),
            ("agent", "It"), ("agent", "is"), ("agent", "—"), ("agent", "cancelled"),
            ("agent", "now.")]
    speech, pcm = episode(agent=[(3.0, 4.88)], counterpart=[(1.0, 1.88)], transcribed=said)
    found = measured(speech, pcm)
    assert found["longest_silence"] == 1.0
    assert found["silence_share"] == 0.25
    assert found["talk_share"] == 0.667
    assert found["speech_rate"] == {"agent": 120.0, "simulated_user": 180.0}
    assert found["first_response"] == 3.0
    assert found["duration"] == SECONDS


def test_words_are_compared_case_folded_with_each_punctuation_mark_a_space():
    assert words("Hi.Bye, I'M  «here»") == ["hi", "bye", "i", "m", "here"]


def test_a_word_written_composed_and_decomposed_is_one_word():
    assert words("Cafe\u0301 José") == words("Café Jose\u0301") == ["café", "josé"]


def test_a_stretch_the_transcriber_lost_of_the_agents_words_is_its_longest_run_missing():
    heard = [" Your order", " W4400 has shipped", ", so it cannot", " be cancelled."]
    said = ["I'd like", " to cancel."]
    transcribed = [("agent", one) for one in "Your order W4400 be cancelled.".split()] + [
        ("simulated_user", one) for one in "I'd like to handle.".split()]
    speech, pcm = episode(agent=[(2.0, 4.0)], counterpart=[(0.5, 1.5)],
                          transcribed=transcribed, heard=heard, said=said)
    found = measured(speech, pcm)
    assert found["agent_words_missing"] == 5
    assert found["agent_transcript_error"] == 0.5
    assert found["simulated_user_transcript_error"] == 0.2


def test_the_fragments_of_one_transcript_join_as_they_come_and_words_inserted_are_errors():
    transcribed = [("agent", one) for one in "Yes. It is cancelled. Bye.".split()]
    speech, pcm = episode(agent=[(2.0, 4.0)], counterpart=[(0.5, 1.5)],
                          transcribed=transcribed, heard=["Yes", ".It is can", "celled."])
    found = measured(speech, pcm)
    assert found["agent_transcript_error"] == 0.25
    assert found["agent_words_missing"] == 0


def test_speech_no_word_was_heard_of_adds_no_word_to_the_pace_or_the_error():
    """A stretch transcribed again that gave no words is kept apart from the
    words: the pace and the transcript's error are those of the words."""
    transcribed = [("agent", one) for one in "Your order has shipped.".split()]
    speech, pcm = episode(agent=[(2.0, 4.0)], counterpart=[(0.5, 1.5)],
                          transcribed=transcribed, heard=["Your order has shipped."])
    plain = measured(speech, pcm)
    speech["transcript"]["retried"] = [{"speaker": "agent", "started": 5.0, "ended": 6.0,
                                        "words": 0}]
    again = measured(speech, pcm)
    assert again["speech_rate"] == plain["speech_rate"]
    assert (again["agent_transcript_error"], again["agent_words_missing"]) == (0.0, 0)


def test_each_utterances_loudness_is_its_root_mean_square_in_decibels_of_full_scale():
    speech, pcm = episode(agent=[(1.0, 2.0, 8000), (3.0, 4.0, 16000)],
                          counterpart=[(5.0, 6.0)])
    loudness = measured(speech, pcm)["loudness"]
    # Each tone fills 1 s of its 1.12 s utterance.
    quiet, loud = (20 * math.log10(amplitude / math.sqrt(2) * math.sqrt(1 / 1.12) / 32768)
                   for amplitude in (8000, 16000))
    assert loudness["agent"]["median"] == pytest.approx((quiet + loud) / 2, abs=0.01)
    assert loudness["agent"]["spread"] == pytest.approx(0.8 * (loud - quiet), abs=0.01)
    assert loudness["simulated_user"] == {"median": pytest.approx(quiet, abs=0.01),
                                       "spread": 0.0}


def test_a_clipped_utterance_holds_samples_at_full_scale():
    agent = track((1.0, 1.2))
    for at in range(round(1.1 * SAMPLE_RATE), round(1.12 * SAMPLE_RATE)):
        agent[at] = 32767 if at % 2 else -32768
    speech, pcm = episode(tracks={"agent": agent, "simulated_user": track((2.0, 2.2))})
    assert measured(speech, pcm)["clipping"] == {"agent": 0.0625, "simulated_user": 0.0}


def test_zeros_the_agent_sent_between_two_sentences_of_one_utterance_are_no_dropout():
    """The agent says two sentences as one utterance, with a fifth of a second
    of digital silence of its own between them, and the line filled only the
    pause before it spoke and the end of the call: no dropout."""
    agent = track((1.0, 1.4), (1.6, 2.0))
    speech, pcm = episode(tracks={"agent": agent, "simulated_user": track((0.2, 0.6))},
                          filled=[(0.0, 1.0), (2.0, SECONDS)])
    assert [one["speaker"] for one in speech["utterances"]] == ["simulated_user", "agent"]
    assert measured(speech, pcm)["dropouts"] == {"agent": 0}


def test_silence_the_line_filled_around_the_customers_words_is_a_turn_exchange_not_a_dropout():
    """The agent answers, the customer says a word, and the agent goes on,
    its audio arriving as it is made: the line filled the agent's track from
    its first answer to its second, speech on both sides of it and one
    utterance of the agent's around it, and the customer spoke in it."""
    speech, pcm = episode(agent=[(1.0, 2.0), (2.6, 3.5)], counterpart=[(2.1, 2.4)],
                          filled=[(0.0, 1.0), (2.0, 2.6), (3.5, SECONDS)], turn_silence=0.7)
    assert [(one["speaker"], one["started"], one["ended"]) for one in speech["utterances"]] == [
        ("agent", 1.0, 3.62), ("simulated_user", 2.1, 2.52)]
    assert measured(speech, pcm)["dropouts"] == {"agent": 0}


def test_a_stall_long_enough_to_split_the_agents_speech_in_two_is_a_dropout():
    """The agent's audio stops for 0.9 s mid-sentence, longer than the
    hangover and the silence that ends an utterance, while the customer is
    silent: the stretch the line filled cuts through its speech, though it
    lies within no utterance."""
    speech, pcm = episode(agent=[(1.0, 1.5), (2.4, 3.0)], counterpart=[(4.0, 4.4)],
                          filled=[(0.0, 1.0), (1.5, 2.4), (3.0, SECONDS)], turn_silence=0.7)
    assert [(one["started"], one["ended"]) for one in speech["utterances"]
            if one["speaker"] == "agent"] == [(1.0, 1.62), (2.4, 3.12)]
    assert measured(speech, pcm)["dropouts"] == {"agent": 1}


def test_an_utterance_that_holds_no_sound_adds_nothing_to_the_loudness():
    """An utterance given by hand over a stretch of digital silence has no
    level to measure: the loudness is that of the utterances that hold
    sound."""
    pcm = {"agent": track((1.0, 2.0)).tobytes(), "simulated_user": track((5.0, 6.0)).tobytes()}
    speech = {"recordings": {speaker: {"seconds": SECONDS} for speaker in pcm},
              "transcript": {"words": []}, "agent_filled": [],
              "utterances": [{"speaker": "agent", "started": 1.0, "ended": 2.0},
                             {"speaker": "agent", "started": 3.0, "ended": 4.0},
                             {"speaker": "simulated_user", "started": 5.0, "ended": 6.0}]}
    loudness = measured(speech, pcm)["loudness"]["agent"]
    assert loudness["median"] == pytest.approx(20 * math.log10(8000 / math.sqrt(2) / 32768),
                                               abs=0.01)
    assert loudness["spread"] == 0.0


def test_a_call_whose_speakers_leave_no_gap_has_a_longest_silence_of_zero_not_none():
    speech, pcm = episode(agent=[(2.0, 3.0)], counterpart=[(1.0, 2.5)])
    found = measured(speech, pcm)
    assert found["longest_silence"] == 0.0 and found["silence_share"] == 0.0


def test_a_measure_that_does_not_apply_on_an_episode_is_none_never_zero():
    speech, pcm = episode(counterpart=[(1.0, 2.0)], transcribed=[("simulated_user", "Hello?")],
                          heard=[])
    found = measured(speech, pcm)
    assert found["response_latency"] == []
    assert found["barge_in"] == {"seconds": [], "spoken_through": 0}
    assert found["talk_over"] is None and found["first_response"] is None
    assert found["talk_share"] == 0.0
    assert found["speech_rate"] == {"agent": None, "simulated_user": 53.571}
    assert found["loudness"]["agent"] is None and found["clipping"]["agent"] is None
    assert found["dropouts"] == {"agent": None}
    assert found["agent_transcript_error"] is None and found["agent_words_missing"] is None
    assert found["simulated_user_transcript_error"] is None
    silent, pcm = episode()
    nothing = measured(silent, pcm)
    assert nothing["duration"] == SECONDS
    assert all(nothing[name] is None for name in (
        "response_latency", "talk_over", "barge_in", "longest_silence", "silence_share",
        "talk_share", "first_response"))


def test_an_utterance_of_no_length_or_past_the_end_of_its_track_measures_without_raising():
    """Utterances the player never reads from a track, given by hand: one
    of no length, and one past the end of its track, leave the levels None
    and no share divides by nothing."""
    pcm = {"agent": track(seconds=1.0).tobytes(), "simulated_user": track(seconds=1.0).tobytes()}
    speech = {"recordings": {speaker: {"seconds": 1.0} for speaker in pcm},
              "transcript": {"words": []}, "agent_filled": []}
    for utterances_given in ([{"speaker": "agent", "started": 0.5, "ended": 0.5}],
                             [{"speaker": "agent", "started": 9.0, "ended": 10.0}]):
        found = measured({**speech, "utterances": utterances_given}, pcm)
        assert found["loudness"]["agent"] is None and found["clipping"]["agent"] is None
    nothing = measured({**speech, "utterances": [{"speaker": "agent", "started": 0.5,
                                                   "ended": 0.5}]}, pcm)
    assert nothing["talk_share"] is None and nothing["silence_share"] is None


def _reference_aligned(reference, heard):
    """The minimum-edit alignment with every row of costs kept, traced from
    the end by the same order of steps."""
    cost = [list(range(len(heard) + 1))]
    for at, word in enumerate(reference, start=1):
        row = [at]
        for there, other in enumerate(heard, start=1):
            row.append(min(cost[-1][there - 1] + (word != other), cost[-1][there] + 1,
                           row[-1] + 1))
        cost.append(row)
    at, there, run, longest = len(reference), len(heard), 0, 0
    while at or there:
        if at and there and cost[at][there] == (cost[at - 1][there - 1]
                                                + (reference[at - 1] != heard[there - 1])):
            at, there, run = at - 1, there - 1, 0
        elif at and cost[at][there] == cost[at - 1][there] + 1:
            at, run = at - 1, run + 1
            longest = max(longest, run)
        else:
            there -= 1
    return cost[-1][-1], longest


def test_the_alignment_finds_what_the_alignment_with_every_cost_kept_finds():
    drawn = random.Random(7)
    for _ in range(400):
        vocabulary = "abcde"[:drawn.randint(1, 5)]
        reference = [drawn.choice(vocabulary) for _ in range(drawn.randint(0, 12))]
        heard = [drawn.choice(vocabulary) for _ in range(drawn.randint(0, 12))]
        assert _aligned(reference, heard) == _reference_aligned(reference, heard), (
            reference, heard)


def test_the_alignment_of_a_long_call_keeps_a_byte_a_cell():
    """A thousand words a side: a million cells, held in about a megabyte,
    not a table of numbers."""
    reference = [f"w{one % 300}" for one in range(1000)]
    heard = [f"w{one % 290}" for one in range(1000)]
    tracemalloc.start()
    try:
        _aligned(reference, heard)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 4_000_000, peak


def _measures(latency=None, missing=None, talk_share=None):
    """An episode's measures, the figures the tests below pool, every other
    measure not applying."""
    return {"response_latency": latency,
            "talk_over": None, "barge_in": None, "longest_silence": None,
            "silence_share": None, "talk_share": talk_share,
            "speech_rate": {"agent": None, "simulated_user": None}, "first_response": None,
            "duration": 10.0, "simulated_user_transcript_error": None,
            "agent_transcript_error": None, "agent_words_missing": missing,
            "loudness": {"agent": None, "simulated_user": None},
            "clipping": {"agent": None, "simulated_user": None},
            "dropouts": {"agent": None}}


def _figure(found, name):
    return next(one for one in found["figures"] if one["metric"] == name)


def test_a_figure_pools_the_episodes_it_applies_to_and_a_list_every_item_of_each():
    episodes = [
        {"scenario": "asks", "manner": "slowly", "metrics": _measures([0.2, 0.4], 3, 0.5)},
        {"scenario": "asks", "manner": "briskly", "metrics": _measures([1.0], None, 0.7)},
        {"scenario": "insists", "manner": "slowly", "metrics": _measures(None, 0, 0.6)},
        {"scenario": "insists", "manner": "slowly"}]
    found = pooled(episodes, units=FIGURES, scenarios=["insists", "asks"],
                   manners=["briskly", "slowly"])
    assert found["conversations"] == 3
    assert _figure(found, "response_latency") == {
        "metric": "response_latency", "unit": "seconds", "conversations": 2, "items": 3,
        "mean": 0.533, "median": 0.4, "p90": 0.88, "max": 1.0}
    assert _figure(found, "agent_words_missing") == {
        "metric": "agent_words_missing", "unit": "words", "conversations": 2, "mean": 1.5,
        "median": 1.5, "p90": 2.7, "max": 3}
    assert _figure(found, "talk_share")["median"] == 0.6
    assert _figure(found, "barge_in.seconds") == {
        "metric": "barge_in.seconds", "unit": "seconds", "conversations": 0, "items": 0,
        "mean": None, "median": None, "p90": None, "max": None}
    assert [one["metric"] for one in found["figures"]] == [name for name, _ in FIGURES]
    assert [(one["scenario"], one["conversations"]) for one in found["by_scenario"]] == [
        ("insists", 1), ("asks", 2)]
    asks = found["by_scenario"][1]
    assert _figure(asks, "agent_words_missing")["max"] == 3
    assert [(one["manner"], one["conversations"]) for one in found["by_manner"]] == [
        ("briskly", 1), ("slowly", 2)]
    assert _figure(found["by_manner"][1], "talk_share") == {
        "metric": "talk_share", "unit": "share of the speech", "conversations": 2, "mean": 0.55,
        "median": 0.55, "p90": 0.59, "max": 0.6}


def test_a_run_whose_episodes_drew_no_manner_is_pooled_by_scenario_alone():
    found = pooled([{"scenario": "asks", "manner": None, "metrics": _measures([0.3])}],
                   units=FIGURES, scenarios=["asks"], manners=[])
    assert "by_manner" not in found
    assert [one["scenario"] for one in found["by_scenario"]] == ["asks"]


def test_the_section_states_each_figure_over_the_run_by_scenario_and_by_manner():
    episodes = [{"scenario": "asks", "manner": "slowly", "metrics": _measures([0.2, 0.4])},
                {"scenario": "insists", "manner": "briskly", "metrics": _measures([1.0])}]
    lines = section(pooled(episodes, units=FIGURES, scenarios=["asks", "insists"],
                           manners=["slowly", "briskly"]))
    assert lines[0] == "## Quality metrics"
    assert "| `response_latency` | seconds | 0.533 | 0.4 | 0.88 | 1 | 2 | 3 |" in lines
    assert "| `barge_in.seconds` | seconds | — | — | — | — | 0 | 0 |" in lines
    headings = [line for line in lines if line.startswith("#")]
    assert headings == ["## Quality metrics", "### By scenario", "#### asks",
                        "#### insists", "### By manner", "#### slowly", "#### briskly"]


def test_a_manner_written_over_several_lines_heads_its_table_on_one():
    manner = "You speak slowly,\nand you pause\tbefore each number."
    lines = section(pooled([{"scenario": "asks", "manner": manner, "metrics": _measures([0.2])}],
                           units=FIGURES, scenarios=["asks"], manners=[manner]))
    assert all("\n" not in line for line in lines)
    assert "#### You speak slowly, and you pause before each number." in lines

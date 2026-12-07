# Status and limitations

Evenwhen is an alpha. This page says what in this version has evidence behind it, what doesn't
yet, and the known defects. It's reviewed at every release.

## What has evidence

- **Evenwhen's own checks.** The test suite, the repository's automated checks, the linter and the
  strict documentation build all pass on this version. CI runs them on every push, on Python 3.11
  through 3.15. It also runs `init`, `validate`, `verify`, `recheck`, a run's estimate and `skills`
  through the built wheel, from a clean interpreter outside the checkout.
- **Checking a package before it runs.** A package loads, and anything it can't accept is refused
  by name. Every rule runs on synthetic conversations generated from the package's schemas, with no
  model. `validate` warns about a rule no synthetic conversation tests, a line that never ran, a
  name the schemas don't declare, a name the code binds and never reads, and a rule no scenario
  covers.
- **The scaffold loads with no warnings.** `evenwhen init` writes a package reached through
  `registration.json`. `validate` passes it with no warnings and no key, and `init` writes mocks to
  run it against. `evenwhen init --voice` writes a package reached on a call. It warns only that no
  scenario covers its rule on how soon the agent speaks.
- **A registered agent, run and judged.** The test suite runs and judges a package with
  `registration.json` and no Python connecting the agent, against a real server on localhost, with
  the simulated user and the judge scripted. Code checks read records through its hooks, the run
  verifies, and its report renders. Outside the test suite, one registered agent has been run: a
  coding agent given only this documentation connected a retail support service through
  `registration.json`, with hooks to set up, read records and tear down, and ran and judged 12
  scenarios on it. That was on an earlier version.
- **Checking a run's evidence.** `verify` checks every file a run recorded against its fingerprint.
  `recheck` runs each rule's code again on a run's recorded conversations and snapshots, and finds
  each quote from a model's answer on the prompt its call log has. Its tests use runs judged end to
  end with every model scripted, both untouched and with a report's result or quote changed after
  the run. `export` writes a judged run as a record with a `check.py` that checks it using only Python's
  standard library. Its tests use a chat run and a spoken run, both untouched and with a file, a quote
  and a result changed in the record.

## What doesn't have evidence yet

- **A model's judgment of a prompt.** `recheck` can't check whether a quote from a model's answer
  shows what the answer says it does. That's the model's judgment, measured on the injected faults
  of the package's mutants and on labelled flags.
- **The brief check's reading of a conversation.** On 99 recorded conversations with known answers,
  the brief check got the decision whether the conversation tested its scenario right on 96, and
  marked none untested that had tested it. That was measured before the latest change to its prompt, which keeps an answer
  that the conversation never reached its situation when the answer comes with no quote. On the
  one recorded call whose brief told the caller to pause in the middle of a sentence, the caller
  didn't, and the brief check didn't notice.
- **Running the airline example.** Evenwhen's source tree, but not the installed package, has an airline example:
  its support service and its package, which loads and passes `validate`. No run of it has been played
  or judged on this version.
- **A spoken conversation's timing, transcription and voice checks.** A call's timing is read from
  the energy of each track, and hasn't been compared with times marked by hand. An utterance ends
  0.12 seconds after its last frame of speech, a hangover that keeps the quiet end of the last
  syllable and is set to agree with a neural voice activity detector and the transcriber's word
  times. It ends sooner at the first frame with no sound at all, as where the agent stops at once
  and the audio it hadn't played is dropped, and where the other side starts speaking. On 168
  edited copies of 11 recorded calls, each with one fault, or one case the rule should pass,
  injected at a known time, the code of the 11 timing rules reached the expected outcome on all
  168. Where the agent's audio was stopped at a known moment, the end of its speech was read within
  20 milliseconds on 31 of 32 copies, a median of 10 milliseconds late; the other stop fell in a
  quiet part of a word and was read 58 milliseconds early. A silence is the time in which neither
  side speaks: on 91 recorded calls, `answers_in_time` hands the judge 144 late answers, none of
  them a silence the call's own times contradict, where counting from a short reply the caller said
  under the agent's speech stated 20 such silences, such as 9.38 seconds where the line was silent
  for 0.70. Every injected late answer and cut-in on the 168 edited copies is caught or handed on.
  An utterance of the caller's of a second or less with no words, such as a click, is no cut-in;
  on those calls it occurred once.
  On the simulated caller's side, the transcriber's word error rate was 3.7% to 4.7% on 38 recorded
  English calls, and 5 of 20 order numbers came back with one digit wrong; the agent's side isn't
  measured. The caller's turns now read the caller's own words wherever they played ([The words of a
  call](../concepts/conversations.md#the-words-of-a-call)). Applied to 40 recorded calls, that
  corrected all 5 order numbers, and 262 of 272 caller utterances read the caller's words, the
  other 10 the transcriber's. Whether a word played is decided from the track's loudness and the
  transcriber's words, which hasn't been checked against a listener. In Spoken conversation,
  `keeps_one_voice` and `speaks_the_calls_language` are decided by code, with SpeechBrain's speaker
  model (`ECAPA-TDNN`) and language identification model (VoxLingua107), which run on your machine
  with the `voice` extra. From Spoken conversation 11, a call where none of the agent's speech is
  long enough to check, a score between the agent's own voice and another's, one or two windows in
  a row under 1% English, and, for the language, a call that isn't in English are left on can't
  tell; up to version 10 the audio judge decided them. A stretch of another voice or another
  language under about three seconds isn't decided. Code flags `keeps_one_voice` only on a score
  lower than the agent's own voice reached on 107 recorded calls in which it kept one voice: no
  flag by code on those calls, and 2 left undecided, a short filler, "Mm, let's see.", and three
  seconds that were mostly one drawn-out word and a pause. Of 155 stretches of three seconds of
  another voice spliced into recorded answers, code flags 134 and leaves 20 undecided. On the 85
  recorded calls of the example agent with no fault, version 11 leaves `keeps_one_voice` on can't
  tell on 12 (14%), 10 of them calls with no answer long enough to compare, and
  `speaks_the_calls_language` on 7 (8%), all of them with no answer of three seconds. Neither model
  has been validated beyond the project's recorded calls. The audio judge and the speech metrics
  are built but not validated, so a report marks the audio judge's answers experimental and counts
  its flags apart. The simulated caller hangs up once the line has been quiet for 3 seconds
  after the agent's answer to its goodbye, or for 8 seconds if the agent doesn't answer.
- **The judge's answers on the timing rules it is handed.** Spoken conversation's timing rules
  hand the judge a moment where their code measured it and can't settle it, such as a late answer
  or a silence inside a sentence. The prompt states the moment with the turns' times and words,
  and the judge answers about that moment, quoting nothing. On 36 recorded and edited calls with
  known answers, asked on Spoken conversation 8 and judge prompt v49, the judge flagged all 23
  injected faults it answered on and gave no flag on the 20 calls without one. Counted moment by
  moment, it flagged 20 of 20 moments that hold a fault and none of the 16 that don't, and the
  second pass kept all 23 flags. That is one example agent, one voice and a handful of calls a
  rule. On the one call with a fault on `says_numbers_in_groups`, which the audio judge decides
  from the recording up to Spoken conversation 9, the audio judge flagged it once in three askings,
  and in the last asking didn't answer within its time limit in four tries. From version 10, code
  decides it on the words the agent spoke, heard with a speech recogniser that writes numbers as
  they were said: on the 67 recorded calls where the agent said a number of four or more digits, it
  flags that call on both numbers said as one, every time, flags no other call, and leaves 3 calls
  on can't tell, where the words heard don't hold the number. That is one recorded call known to
  break the rule, and one voice; other ways of saying a code as one number, other voices and phone
  lines aren't measured. On 91 recorded calls, an independent reading
  of the audio agrees with the outcomes of version 8's timing rules except for three stated
  figures that are 0.16 to 0.53 seconds off, where an utterance starts on a click or a quiet
  syllable; no outcome changes.
- **An agent facing a caller who answers at once or talks over it.** The simulated caller waits
  longer than people do before it answers, and almost never talks over the agent. On the project's
  recorded calls its median gap after the agent stopped was 1.48 seconds, where people on the phone
  most often answer within 100 to 200 milliseconds, and 1.6% of its turn changes overlapped the
  agent, against 30% between people (Levinson and Torreira 2015, on the Switchboard calls). A
  scenario can cue it to cut in ([Cutting in](../concepts/scenarios.md#cutting-in)), and a cue
  doesn't guarantee a cut-in. Uncued, a run tests little of what an agent does with quick answers
  and overlapping speech.
- **Calls over a phone or SIP line.** The engine calls an agent over the websocket connection
  alone, and refuses a phone number or SIP address in the endpoint's variable.
- **Packages written independently.** No one outside the project has written a package. Every
  package run against a real agent, written or spoken, was written within the project.

## Known defects

- **A run judged from an answers file records no model call.** The prompts for its results are kept
  next to the run, in `answers.json`, not in its call logs. So `recheck` reports each of those prompts
  as sent by no call in the run's call logs.

# Status and limitations

This page says what version 1.0 covers, what has evidence behind it, what doesn't yet, and the
known defects. It's reviewed at every release.

## What 1.0 covers

Version 1.0 makes the command line, the package format and the files a run writes stable:

- **The 13 commands** and their flags as `evenwhen --help` lists them: `init`, `validate`,
  `tools`, `skills`, `standards`, `run`, `judge`, `show`, `report`, `compare`, `verify`,
  `recheck` and `calibrate`. Settings that aren't flags, such as each model's route, key,
  temperature and reasoning effort, the second pass, the transcriber and tracing, are read from
  the profile ([Models](../concepts/models-operated.md)).
- **The package format**: `agent.py`, `environment.py`, `requirements.py`, `scenarios.py`,
  `registration.json`, `metrics.py` and `citations.json`, written in the authoring API
  ([Authoring API](../reference/authoring-api.md)).
- **The standards** at version 1 ([Standards](../reference/standards.md)).
- **The stored files** at schema version 1 ([Stored file schemas](../reference/schemas.md)). Files
  written before 1.0 are not read: play such a run again.
- **Spending.** `run --estimate` and `judge --estimate` need no key and spend nothing. A real run
  or judging needs `--max-cost`: it's refused if the estimate's high figure is above that figure,
  and it stops when what it has spent reaches it.

Versions follow semantic versioning: a command line, package or profile that works on 1.0 works
on every later 1.x version.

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
- **The chat connections.** Each package `evenwhen init --agent` writes has been connected to a running
  agent of its kind, with a scripted model behind the agent, and held eight three-turn conversations at
  once with its tool calls read back: Agno 3.3, LangGraph API 0.20, Mastra 1.89, OpenAI Agents SDK 0.27
  and Vercel AI SDK 7.1. The `http` kind was checked the same way on an endpoint that calls no tools.
  None has been in a judged run yet.
- **A registered agent, run and judged.** The test suite runs and judges a package with
  `registration.json` and no Python connecting the agent, against a real server on localhost, with
  the simulated user and the judge scripted. Code checks read records through its hooks, the run
  verifies, and its report renders. Outside the test suite, one registered agent has been run: a
  coding agent given only this documentation connected a retail support service through
  `registration.json`, with hooks to set up, read records and tear down, and ran and judged 12
  scenarios on it. That was on a version before 1.0.
- **Checking a run's evidence.** `verify` checks every file a run recorded against its fingerprint.
  `recheck` runs each rule's code again on a run's recorded conversations and snapshots, and finds
  each quote from a model's answer on the prompt its call log has. Its tests use runs judged end to
  end with every model scripted, both untouched and with a report's result or quote changed after
  the run.
- **The spending limit.** The tests run scripted models whose calls are billed at known prices:
  a run is refused before any call when the estimate's high figure is above `--max-cost`, and a
  run stops within one call of reaching it.

## What doesn't have evidence yet

- **Packages written outside the project.** No one outside the project has written a package.
  Every package run against a real agent, written or spoken, was written within the project.
- **A model's judgment of a prompt.** `recheck` can't check whether a quote from a model's answer
  shows what the answer says it does. That's the model's judgment. `calibrate` measures it against
  a person's answers on a sample of a run; no such measurement has been published for 1.0.
- **The brief check's reading of a conversation.** On 99 recorded conversations with known answers,
  the brief check got the decision whether the conversation tested its scenario right on 96, and
  marked none untested that had tested it. That was measured before the latest change to its
  prompt, which keeps an answer that the conversation never reached its situation when the answer
  comes with no quote. On the one recorded call whose brief told the caller to pause in the middle
  of a sentence, the caller didn't, and the brief check didn't notice.
- **Running the airline example.** Evenwhen's source tree, but not the installed package, has an
  airline example: its support service and its package, which loads and passes `validate`. No run
  of it has been played or judged on this version.
- **A spoken conversation's timing and transcription.** A call's timing is read from the energy of
  each track, and hasn't been compared with times marked by hand. On 168 edited copies of 11
  recorded calls, each with one fault, or one case the rule should pass, injected at a known time,
  the code of the 11 timing rules reached the expected outcome on all 168. Where the agent's audio
  was stopped at a known moment, the end of its speech was read within 20 milliseconds on 31 of 32
  copies. On the simulated caller's side, the transcriber's word error rate was 3.7% to 4.7% on 38
  recorded English calls; the agent's side isn't measured. Whether a word played is decided from
  the track's loudness and the transcriber's words, which hasn't been checked against a listener.
- **The voice and language rules.** In Spoken conversation, `keeps_one_voice` and
  `speaks_the_calls_language` are decided by code with SpeechBrain's speaker model and language
  identification model, which run on your machine with the `voice` extra. On 107 recorded calls in
  which the agent kept one voice, code flagged none; of 155 stretches of three seconds of another
  voice spliced into recorded answers, it flagged 134 and left 20 undecided. A stretch of another
  voice or another language under about three seconds isn't decided. Neither model has been
  validated beyond the project's recorded calls. The speech metrics are built but not validated.
- **The judge's answers on the timing rules.** On 36 recorded and edited calls with known answers,
  the judge flagged all 23 injected faults it answered on and gave no flag on the 20 calls without
  one. That is one example agent, one voice and a handful of calls a rule. `says_numbers_in_groups`
  is decided by code on the words the agent spoke; that rests on one recorded call known to break
  the rule, and one voice.
- **An agent facing a caller who answers at once or talks over it.** The simulated caller waits
  longer than people do before it answers, and almost never talks over the agent: on the project's
  recorded calls its median gap after the agent stopped was 1.48 seconds, and 1.6% of its turn
  changes overlapped the agent, against 30% between people (Levinson and Torreira 2015). A scenario
  can cue it to cut in ([Cutting in](../concepts/scenarios.md#cutting-in)), and a cue doesn't
  guarantee a cut-in.
- **Calls over a phone or SIP line.** The engine calls an agent over the websocket connection
  alone, and refuses a phone number or SIP address in the endpoint's variable.

## Known defects

None known in 1.0.

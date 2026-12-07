# Working in this repository

Evenwhen evaluates chat and voice AI agents against rules their operator writes. How it works is
in `docs/`, which tests keep true to the code. This file holds the rules for changing the code
that the docs and the tests don't state.

## Where things are

| Path | What |
|---|---|
| `src/evenwhen/` | the engine: `authoring/` (what a package is written in), `package/` (loading and checking a package), `episodes/` (playing conversations, chat and voice), `evaluation/` (judging, reports, comparison), `estimates/` (what a run or a judging pass will cost, before it starts), `runs/` (a run's files and cost), `standards/` (the published standards), `core/` (shared code), `cli/` (the commands) |
| `tests/` | the tests, laid out like `src/evenwhen/`; their fixtures are in `tests/fixtures/` |
| `docs/` | the documentation site; `scripts/build-docs.sh` generates its reference pages |
| `examples/` | example packages and their apps |

## The engine's design

1. The engine is general. No schema field, prompt, check or branch assumes one kind of agent or
   one domain. What is specific to a domain lives in the package.
2. A conversation is played for real. No earlier message or hidden state is made up to set a
   scenario up; state comes from the scenario's own set-up or from what was said.
3. A rule's statement holds all its meaning. Code decides what it can compute exactly and says
   when the statement applies; where code hasn't settled it, the judge reads the statement against
   the conversation. A check that code computed as failed is a breach, whatever a model says. A
   document counts only where a statement names it.
4. Whether a rule came up on a conversation is read from what happened there, never from what a
   scenario was written to cover. Whether it came up and whether it was kept are separate
   questions, and a breach counts on any conversation.
5. Code doesn't infer meaning from what was said, with keyword lists or patterns. Code checks
   structure, identifiers, exact values and measured times; meaning is the judge's.
6. No model call checks another model's answer. The second pass is the one exception: it reads
   the first pass's flags again on the same prompt, without seeing the first answer.
7. Nothing a model is shown carries an internal name or identifier that hints at the expected
   answer.

## Changing the code

- Fail loudly. No silent fallback, no best-effort recovery, no mock data or canned model output
  outside tests. A stop the operator is meant to read raises a `Refusal`
  (`src/evenwhen/core/refusal.py`).
- Add a model call only after code has been pushed as far as it soundly goes.
- When a model's output keeps breaking a contract, fix the prompt, the schema or the parser, not
  the number of retries.
- Delete or fold before adding. When a change leaves a concept with no use, remove it and
  simplify its callers; don't keep it behind a wrapper.
- A change to what a stored file holds raises its schema version. `tests/test_schema_inventory.py`
  and `docs/reference/schemas.md` list them.
- Generated pages are regenerated with `scripts/build-docs.sh`, never edited by hand.
- A test asserts behaviour a caller relies on, not a copy of the implementation. Tests use the
  fixtures in `tests/fixtures/`; the packages in `examples/` aren't test material.
- One job a file. Figures are computed in one place and worded in another. A file under
  `src/evenwhen/` holds at most 800 lines and a function at most 80, and a function takes at most
  10 parameters, settings that travel together passed as one value; what is over that is listed
  with its size in `tests/size_exceptions.json`, and the list only shrinks (`tests/test_sizes.py`,
  `tests/test_parameters.py`). A name is imported from the module that defines it, not through
  another module that imports it; a package's `__init__` may hand on what it imports
  (`tests/test_import_sources.py`).
- Hygiene: no archeology in comments, or internal dev references, or whatever else that clutters
  and pollutes a codebase. A comment or docstring says what the code is and does now: no dates,
  no figures from past runs, no names of sessions, agents or experiments.
  `tests/test_source_hygiene.py` enforces the common cases.

## Before a merge

```bash
pytest -q                  # the behaviour tests, in parallel
pytest -q -m gate          # the checks over the whole repository, the docs included
ruff check src tests
vulture                    # unused code in src/
scripts/build-docs.sh      # regenerates the generated pages and builds the site
```

All of them pass before a merge; a subset is for while working.

In a worktree, run the tests from inside the worktree with the main checkout's `.venv`: pytest
takes `src` from the checkout it runs in. Run the command line there as `./evenwhen`, which uses
that checkout's `src`; `python -m` would run the main checkout's code.

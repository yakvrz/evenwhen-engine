# Contributing

Evenwhen is a language for writing what an AI agent owes as requirements
its conversations are checked against, and the means to check a package before
anything runs and a run's evidence after.

## Development install

Python ≥ 3.11.

```bash
pip install -e '.[dev]'    # runtime deps + pytest, pytest-xdist, ruff, httpx
pip install -e '.[docs]'   # mkdocs + theme; the documentation gate below needs it
```

Nothing here calls a model, so the suite runs offline and needs no key.

## Verification

Run all five before opening a pull request — they are what CI runs
(`.github/workflows/ci.yml`), in the same order, on every supported Python.
CI additionally builds the wheel and drives the keyless first run through the
installed command from a clean interpreter:

```bash
ruff check src/ tests/ examples/   # examples/ too: an example package is Python an annotator copies
pytest -q -n auto                  # behaviour tier: everything a code change can move
pytest -q -m gate                  # the repo-wide invariant scans; clear before any merge
mkdocs build --strict              # a broken nav entry or dead internal link fails the build
git diff --check                   # trailing whitespace and conflict markers
```

`mkdocs build --strict` needs the docs extras (`pip install -e '.[docs]'`).

The behaviour tier is the default and takes two to three minutes. The gate tier
is change-independent — run it once, at the landing boundary. While iterating,
run the one directory you touched (`pytest tests/package`); a scoped run is
never the basis for "the suite is green".

If you touched package loading, load a whole package too:

```bash
dir=$(mktemp -d) && ./evenwhen init $dir/order_desk && ./evenwhen validate --package $dir/order_desk
```

## The `./evenwhen` launcher

`./evenwhen` runs the CLI over **this** checkout's `src/`. `python -m evenwhen...`
resolves instead to whichever checkout is pip-installed, silently running
different code than the tests do (pytest pins `pythonpath = ["src"]`). Use
`./evenwhen` for every hand check inside the repository. It is the contributor's
launcher and needs the source tree — a clone, not a wheel; `evenwhen` is
the installed entry point that users get, and the one every docs page names.

## Three rules that shape the code

**Fail fast; no silent compatibility path.** A refactor is a clean break: bump
the schema, refuse any other shape loudly, re-run. Broad fallbacks, hidden
migrations and best-effort recovery hide the defect instead of fixing it.
Retries and permissive parsing are not fixes either — when output keeps
violating a contract, tighten the representation, the prompt or the parser.

**Deterministic code never infers meaning from prose.** Code decides structure:
schema fields, ids, exact equality to authored facts. Deciding what a sentence
means belongs to a model under a plain contract, or to a human. English string
matching, domain regexes and keyword lists are not admissible as a semantic
decision — they satisfy the text they were written for and quietly mis-decide
the rest.

**The engine decides nothing the author did not write.** Every hard judgment
is an authored text or a model's judgment of one against original evidence.
An addition to the engine that substitutes for that judgment — a role name, a
default behaviour, a heuristic a later author would have to work around — is
refused, however helpful it looks.

## Where things live

```
src/evenwhen/         the library and the CLI
src/evenwhen/skills/  the skills shipped for a coding agent (`evenwhen skills`)
tests/                the suite; specimens live in tests/fixtures/
examples/             a complete example: an airline's support service
docs/                 the documentation site (mkdocs; scripts/build-docs.sh)
profiles/             a provider profile naming the default lineup
scripts/              build and maintainers' helpers
```

Tests own their subjects: a specimen belongs under `tests/fixtures/`, and
what is under `examples/` is example input rather than test material. The few
gates whose subject *is* that corpus, and the suite of the example's app, are
listed in `tests/test_source_hygiene.py`.

## Branches and commits

- One topic branch off `main` per change, with a plain name (`ci-page`, not
  `feature/ci-page-v2`). Keep several open in worktrees rather than by
  switching one checkout: `git worktree add ../evenwhen-<topic> -b <topic>`.
- Run every gate above before each commit. A pipe that ends in `tail` hides
  a red gate unless the shell has `set -o pipefail`.
- Stage by explicit path, not `git add -A`; one cohesive commit per landed
  change. The message says what changed and, in a few lines, why, in plain
  English. If a model wrote the commit, its trailer names that model.
- Rebase onto `main` before opening the pull request; the history is
  linear, without merge commits. `main` is never force-pushed.
- Never `git stash` in a shared checkout; set work aside as a commit on your
  branch.

## Maintainer and support

Evenwhen is maintained by one person (yakvrz). Issues and pull requests are
read weekly, in a batch. There is no service-level agreement and no turnaround
to hold anyone to: an issue may sit for a while, and a pull request that
changes what a run measures will sit longer than one that does not.

That is also why a report that carries its version, its exact command and
what `evenwhen show <run>` prints of the run gets further than one that does
not — it can be placed without a round trip.

Vulnerabilities do not go in the tracker. `SECURITY.md` names the private
reporting path and what to say in a report.

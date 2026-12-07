## What this changes

What the change does, and what made it necessary. If it changes what a run
measures rather than how the code is arranged, say so here — that is the part a
reader cannot recover from the diff.

## Gates

The five from [CONTRIBUTING.md](../CONTRIBUTING.md), which are what CI runs, in
the same order:

```bash
ruff check src/ tests/ examples/   # examples/ too: an example package is Python a reader copies
pytest -q -n auto                  # behaviour tier: everything a code change can move
pytest -q -m gate                  # the repo-wide invariant scans; clear before any merge
mkdocs build --strict              # a broken nav entry or dead internal link fails the build
git diff --check                   # trailing whitespace and conflict markers
```

- [ ] `ruff check src/ tests/ examples/`
- [ ] `pytest -q -n auto`
- [ ] `pytest -q -m gate`
- [ ] `mkdocs build --strict`
- [ ] `git diff --check`

`mkdocs build --strict` needs the docs extras (`pip install -e '.[docs]'`).

If you touched package loading or a run's flow, a whole package validates too:

- [ ] `dir=$(mktemp -d) && ./evenwhen init $dir/order_desk && ./evenwhen validate --package $dir/order_desk`
- [ ] Not applicable — this change touches neither

## Anything a reviewer should push back on

The weakest part of the change, stated by the person who wrote it.

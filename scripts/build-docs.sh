#!/usr/bin/env bash
#
# Build the Evenwhen documentation site.
#
# reference/authoring-api.md is a generated artifact emitted from the authoring
# surface, and reference/standards.md one emitted from the standards — never
# hand-edit either. Tests assert each committed copy equals the generator
# output, so this script regenerates them first, then builds the MkDocs site
# over the docs/ tree.
#
# Usage:
#   scripts/build-docs.sh          # regenerate API docs + mkdocs build
#   scripts/build-docs.sh serve    # regenerate API docs + mkdocs serve (live)
#
set -euo pipefail
cd "$(dirname "$0")/.."

PYTHON="${PYTHON:-python3}"

# Regenerate the drift-proof API reference (and the worked package spliced into
# guides/init.md). PYTHONPATH=src, because in a worktree the bare module path
# resolves to whichever checkout is pip-installed; "${PYTHON}", because a
# machine with only `python3` on `PATH` has no `python`.
PYTHONPATH=src "${PYTHON}" -m evenwhen.cli.api_reference

# Build (or serve) the site. mkdocs-material is the `docs` optional dependency.
# --strict, because the tree builds clean under it: a warning here is a real
# defect and failing on it is the point. Note what strict does not cover — a
# dead `#anchor` is an `INFO`, so `tests/test_docs_site.py` gates those.
case "${1:-build}" in
  serve) "${PYTHON}" -m mkdocs serve ;;
  build) "${PYTHON}" -m mkdocs build --strict ;;
  *)     "${PYTHON}" -m mkdocs "$@" ;;
esac

# Check a run's evidence

A run keeps its evidence in its own directory: every conversation as played, every snapshot of the
records, every model call with its prompt and reply, the report, and the lineage that records each
file's sha256 ([Artifact schemas](../reference/schemas.md)). Two commands check it, with no model and
no key. `verify` shows the files are the ones the run recorded. `recheck` shows the report says what
those files say, except for a model's judgment of a prompt.

```bash
evenwhen verify <run>
evenwhen recheck <run> --package <package>
```

A `<run>` is a run's directory, or its run ID under the current directory (`--root` sets another).
The package is the one the run's report was judged under.

## The files match what the run recorded

`verify` re-reads every file the run's lineage records, compares it with the sha256 in the lineage,
and names any evidence file the lineage doesn't record. It prints one of three results:

- **verified**: every recorded file was read and matched; it exits 0.
- **mismatch**: a file's bytes differ from what the run recorded, or an evidence file wasn't
  recorded; it exits 1.
- **unverifiable**: nothing contradicts the lineage, but a file couldn't be read, or another process
  is working on the run; it exits 2.

Call logs, the second pass's `labels.jsonl` and its `samples.jsonl` are only ever appended to. The
bytes the run recorded must still be there, and anything after them must be whole rows, which
`verify` counts as appended.

## The report matches the files

Someone could rewrite a report and record its sha256 again, and `verify` would pass it. `recheck`
compares the report with the evidence instead:

1. **It verifies the run first** and refuses it if its files don't all verify.
2. **It picks the report judged under the package you give,** by the fingerprint each report
   records, and refuses a package no report of the run was judged under, naming each report and the
   version it needs. After a rule is rewritten and judged again, give the package as it is now.
3. **It runs each rule's code again** on each judged conversation, on the conversation, snapshots
   and recording the run recorded, as judging runs it before any model is asked ([How a rule's
   outcome is decided](../concepts/language.md#what-a-requirement-comes-to)).
4. **It compares the results with the report.** A result code decided must come out the same: a
   failed check is a flag, a read no snapshot shows is can't tell, a check that ran is no flag, and
   no check and no `judge()` means the rule didn't apply. A result a model decided must be one where
   the code called `judge()` and recorded no failed check. Where the model answered moment by
   moment, the code must hand on the same moments. On a truncated conversation, each answer counts
   or is undecided as the conversation's recorded ending says.
5. **It finds each quote behind a model's flag** in the turns of whoever the report says said it,
   with the same matching judging used ([A flag quotes its
   evidence](../concepts/models.md#a-flag-quotes-its-evidence)). A quote of a call the agent made,
   of what a tool returned, of the records or of a document is counted as the judge found it, not
   checked. A flag for something left out, or on a moment the rule's code handed on, has no quote.
6. **On a spoken conversation, it rebuilds the timing**: the utterances from the recording, the
   words from the transcript, and the turns from both, and checks they match the conversation's row.
7. **It works out each conversation's quality metrics again** and checks they match the report.

It prints one line for each check, and every mismatch with its conversation, its rule and what
differs. It exits 0 only if nothing mismatched; `--json` prints the summary as JSON.

## What can't be checked

A model's judgment of a prompt: whether the words an answer quotes show what it says they do, and
whether a prompt the model didn't flag really shows no problem. No code can decide that, and
`recheck` says so. On a call, what the transcriber heard isn't checked either. What measures the
judge is how far it agrees with a person, which `calibrate` scores ([What measures the
judging](../concepts/models.md#what-measures-the-judging)).

So a run's results rest on three things you can check separately: the package, open to read; the
evidence, which `verify` checks against its sha256s; and every answer except the models' judgment,
which `recheck` works out again.

## Read next

- [What a run says](../concepts/results.md): the report, result by result.
- [The models](../concepts/models.md): what each model is shown and asked.
- [Command line](../reference/cli.md): `show`, `verify` and `recheck`.

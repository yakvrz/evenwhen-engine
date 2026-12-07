# Check a run's evidence

A run leaves its evidence in its own directory: every conversation as played, every snapshot of the
records, every model call with its prompt and reply, the report, and the lineage that records each
file's fingerprint ([Artifact schemas](../reference/schemas.md)). Two commands check it, with no
model and no key. `verify` proves the files are the ones the run recorded. `recheck` proves the
report says what those files say, except for a model's judgment of a prompt. A third, `export`,
writes the run out as a record anyone can check with plain Python and no Evenwhen.

```bash
evenwhen verify <run>
evenwhen recheck <run> --package <package>
evenwhen export <run> --out <dir>
```

A `<run>` is a run's directory, or its run ID under the current directory. The package is the one
the run's report was judged under, from its author's copy.

## The files match what the run recorded

`verify` re-reads every file the run's lineage records, compares it with the fingerprint in the
lineage, and lists any evidence file the lineage doesn't record. Its result is one of three values,
never a bare yes:

- **verified**: every recorded file was read, and every one matched;
- **mismatch**: a file's bytes differ from what the run recorded, which suggests an edit, and it
  exits 1;
- **unverifiable**: nothing contradicts the lineage, but a file couldn't be read, or the lineage
  records none, and it exits 2.

A call log is only ever appended to. The bytes the run recorded must still be there, and every byte
after them must be a whole call log row, from a call a later pass made, which `verify` counts as
appended. A second pass's label table and samples are checked the same way.

## The report matches the files

Someone could rewrite a report and record its fingerprint again, and `verify` would pass it.
`recheck` compares the report with the evidence instead:

1. **It audits the run first,** the way `verify` does, and refuses a run if its files don't all
   verify, because nothing read from it could be trusted.
2. **It checks the report judged under the package you give,** by the fingerprint each report
   records, and refuses a package no report of the run was judged under, naming each report and the
   version it needs. A rule's result comes from its code and its statement, and another package has
   different rules.
3. **It runs each rule's code again** on each judged conversation, using the conversation and
   snapshots the run recorded, the same way judging runs it before any model is asked ([How a rule's
   outcome is decided](../concepts/language.md#what-a-requirement-comes-to)).
4. **It compares that with the report.** A result the report says code decided must come out the
   same again: a failed check is a flag, a read no snapshot shows is can't tell, a check that ran is
   no flag, and no check and no `judge()` means the rule didn't apply. A result the report says a
   model decided must be one where the code, run again, called `judge()` and recorded no failed
   check, because a model is only asked there. Where the model answered moment by moment, the
   code, run again, hands on the same moments.
5. **It finds each quote of the conversation in the conversation.** A model's answer that the
   agent broke a rule quotes the words it rests on, or, for something the agent left out, says
   what was left out and quotes nothing; a flag on a moment the rule's code handed on rests on that
   moment and quotes nothing either. `recheck` looks for a quote of the conversation in the turns
   of whoever the report says said it, using the same matching judging used when it accepted the
   answer ([A flag quotes its evidence](../concepts/models.md#a-flag-quotes-its-evidence)), and for
   a quote of a call's recording among the words of those turns at the times given. A quote of a
   call the agent made, of what a tool returned, of the records or of a document quotes them as
   the judge was shown them, so it's counted as the judge found it and not checked.

It prints one line for each check, and every mismatch with its conversation, its rule and what
differs. It exits 0 only if nothing mismatched ([recheck](../reference/cli.md#recheck)).

## A record anyone can check

`export` writes a judged run into a new folder, plain JSON and Markdown, for someone with Python 3
and nothing from Evenwhen: an auditor, a customer's reviewer, a buyer. It refuses a partial report,
and, like `recheck`, a run if its files don't verify.

| Path | What's in it |
| --- | --- |
| `run/` | The run's own files, byte for byte as it recorded them: its lineage, its package snapshot, its planned conversations, its conversations and snapshots, the exported report and its rendered version, each call's recording, and, for a run with a second pass, that pass's report, its label table and its sample. The record of each model call, with the judge's prompts and replies, isn't the customer's result, and no export holds it |
| `package/` | The files of the package the report was judged under, each with the bytes the report fingerprints, read from `--package` or from where the report says the package was. A file not found that way is left out and listed, because a run stores its package's fingerprints, not its files |
| `manifest.json` | The sha256 of every other file, the run's files the record leaves out (`files_left_out`), which report the record is for, where each of the package's files is, and each standard the package takes rules from, by the sha256 of its text and its code |
| `check.py` | The check, using only Python's standard library |
| `quotes.py` | How Evenwhen finds a quote in a text, used by `check.py`: the same code the judge's quotes were checked with |
| `endings.py` | How a conversation's ending affects its judging, used by `check.py`: the same code the run judged each conversation with, so a truncated conversation is judged on what came before the stop |
| `README.md` | What the record is for, each cited rule's document and passage, what's in the folder, how to check it, and what a check can't establish |

`python3 check.py` in the folder runs these checks and prints one line for each:

- **files**: every file matches its sha256 in the manifest, and the folder has no other files.
- **run**: each of the run's files matches the run's lineage, and each of the package's files
  matches the sha256 in the report. Each standard the package takes rules from is identified by the sha256 of
  its text and its code, which the package's fingerprint covers along with each tool's, and every
  rule the report judges from a standard belongs to one of them. The report, the lineage and the
  package snapshot all refer to the same package.
- **answers**: the report has a schema the check reads, and every answer the audio judge gave is
  marked experimental, with each of its flags, and no other answer is.
- **quotes**: every quote of the conversation behind a flag appears word for word in the turns of
  whoever the report says said it or, for a call's recording, among the words of those turns at the
  times given. A quote of a call the agent made, of what a tool returned, of the records or of a
  document is counted as the judge found it, and not checked.
- **code**: every result from a code check follows from what the code recorded: no prompt was sent,
  and there's a flag for each failed check, with the check's line and the values the code read. If
  the export includes the file, that line is a `check` in the package's code.
- **counts**: each conversation is judged according to how it ended. A truncated conversation is
  judged on what came before the stop, and each answer on it counts or is undecided as `endings.py`
  decides. If the report re-judged the run, each re-judged rule on a conversation has an outcome on
  it and the last answer the report records for it. What the report leaves
  undecided and its counts by
  rule and scenario follow from its conversations and their answers, including each scenario's brief
  check answers and the conversations it wasn't tested on. The scenarios that cover each rule follow
  from what the report says each scenario covers.
- **second pass**, if the record has one: its report's **quotes** are checked the same way as
  the run's own, each flag it re-read was asked on the same prompt as the run's judge, by the
  prompt's sha256, and each of its answers has the same value in its label table. Its **labels**
  tell whether each flag from a model was confirmed, rejected or not re-read. A second pass that
  stopped partway wrote no report, so its labels go with the flags whose prompt they answered. If
  the run was judged more than once, the report of a second pass taken against another judging
  isn't in the record, and the README and this line say how many were left out and why.

It exits 0 if every check passes, and 1 with a line for each problem otherwise. `export` prints the
sha256 of `manifest.json`. Store that separately from the folder: it shows the folder is the one
written, because the manifest detects a file changed after it was written, but not a manifest
written again.

A record shows what the run concluded, not that each answer was right, and `check.py` says so. It
holds the judge's results, not its prompts or replies. It also lists everything else it can't establish:

- whether each check the code made came out as recorded, which needs the code run again (`recheck`);
- on a call, what the transcriber heard;
- the code of a standard's rules, which is Evenwhen's, identified by its sha256 and not included;
- the package's files the export doesn't include;
- for a report that re-judged the run, the reports from the run's earlier judging, which the record
  doesn't include, so each re-judged rule's last judging, and when the answer that settles its
  question was recorded, are as the report records them.

A rule rests on its statement and on the references its prompts give in full. The run doesn't record
which passage of a reference a rule relied on.

## What can't be checked

A model's judgment of a prompt. Whether the words an answer quotes show what the answer says they
do, and whether a prompt the model didn't flag really shows no problem, is the model's judgment. No
code can decide that, and `recheck` says so. What measures it is whether the judging detects the
injected faults in the package's mutants, and what it flags on an unmodified agent, with agreement
with a named annotator next to those ([What measures the
judging](../concepts/models.md#what-measures-the-judging)).

So a run's claim rests on three things, each of which you can check separately: the package, open to
read; the evidence, which `verify` checks against its fingerprints; and every answer except the
models' judgment, which `recheck` recomputes. The models' judgment rests on its measured error.

## Read next

- [What a run says](../concepts/results.md): the report, result by result.
- [The models](../concepts/models.md): what each model is shown and asked.
- [Command line](../reference/cli.md): `ls`, `show`, `verify`, `recheck` and `export`.

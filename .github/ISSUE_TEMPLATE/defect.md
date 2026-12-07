---
name: Defect report
about: A command did something other than what it says it does
title: ''
labels: defect
assignees: ''
---

Four things make a defect reproducible here. Without the first three it cannot
be placed, and the fourth saves you the wait.

## Version

Output of `evenwhen --version`:

```
```

## The command

The exact command, as you ran it — flags, paths and all:

```
```

Say what you expected it to do, and what it did instead.

## What the run itself says

For a run that got far enough to write a directory, paste the output of
`evenwhen show <run>` — it is free, makes no model calls, and writes
nothing:

```
```

If the command failed before a run directory existed, paste the failing stage's
summary line and the traceback instead.

## Is it already known

Check the status page — it lists the defects this build ships with:
<https://github.com/yakvrz/evenwhen-engine/blob/main/docs/getting-started/status.md>

- [ ] The status page already names this one
- [ ] The status page does not name it

If it names it and what you saw differs from the description there, say how.

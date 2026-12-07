"""Numbers as words write them, read by a fixed procedure: which words say a number, the digits
they say, and whether they say them as one number or digit by digit and in small groups. It
reads both a transcriber's words, which may write a number as figures, and a recogniser's, which
writes every number in words as it was spoken.

**Tokens.** Each word is lower-cased, a hyphen between letters read as a space. A figure is a
run of digits in which a comma or a full stop followed directly by more digits is part of it, as
in "322,000"; its digits are its characters less those. The number words are zero and oh, and o
right after another digit word, for the digit 0; one to nine; ten to nineteen; twenty to ninety;
hundred; thousand and million; and double and triple before a digit word, which repeat it.
"and" is part of a number only right after hundred or thousand and before another number word.
"to", "too" and "for" between two digit words are the digits two and four, as a recogniser that
writes words as they sound writes them. Every other word ends a number.

**Groups.** The number words in a row are split into groups where the next word can't continue
a number: a digit word continues only a bare tens word, as in twenty two; a teen or a tens word
continues only after hundred, thousand or million; hundred continues a group worth 1 to 99 that
has no hundred yet; thousand or million continues any group with a value; and a 0 always stands
alone. Each group's digits are those of its value: three hundred twenty two thousand is 322000.
A figure is a group of its own.

**What is not a code.** An amount of money, which the transcriber writes with a currency sign,
and a year in a date, four digits right after a month's name or after a month's name and a day
of the month, are said as numbers in ordinary speech.

**How a number is said.** As one number where a group of words holds thousand or million, or is
worth 1,000 or more, as twenty three hundred is; otherwise digit by digit, or in small groups of
up to three digits, as ninety three seventy one is. A figure of four or more digits says nothing
of how it was spoken.
"""
from __future__ import annotations

import re

#: The digit words, by their digit.
DIGIT_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
               "eight": 8, "nine": 9}
#: The words for the digit 0.
ZERO_WORDS = ("zero", "oh")
TEEN_WORDS = {"ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
              "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19}
TENS_WORDS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
              "eighty": 80, "ninety": 90}
SCALE_WORDS = {"thousand": 1_000, "million": 1_000_000}
#: The words that say the digit word after them more than once, by how many times.
REPEAT_WORDS = {"double": 2, "triple": 3}
#: The words a recogniser writes for a digit word it heard between two others.
SOUNDS_LIKE_DIGITS = {"to": 2, "too": 2, "for": 4}
#: The signs a transcriber writes before an amount of money. Reading one reads how the
#: transcriber wrote the value, as a figure's thousands separator is read, not what was meant.
CURRENCY_SIGNS = ("$", "€", "£", "¥", "₹")
#: The names of the months, lower-cased. Reading one before a year reads how the transcriber
#: wrote a date, the written form of the value, not what the agent meant by it.
MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august",
          "september", "october", "november", "december")
#: A figure or a word, in a lower-cased word.
_PIECE = re.compile(r"\d+(?:[,.]\d+)*|[a-z']+")


def number_tokens(words):
    """The tokens of ``words``, in order, each ``(kind, value, at)``, ``at`` the index of the
    word it is in. The kinds are ``figure``, ``zero``, ``digit``, ``teen``, ``tens``,
    ``hundred``, ``scale``, ``repeat``, ``and`` and ``word``."""
    found = []
    for at, said in enumerate(words):
        for piece in _PIECE.findall(re.sub(r"(?<=[a-z])-(?=[a-z])", " ", said.lower())):
            found.append((*_kind(piece, found), at))
    for index in range(1, len(found) - 1):
        kind, value, at = found[index]
        if (kind == "word" and value in SOUNDS_LIKE_DIGITS
                and found[index - 1][0] in ("digit", "zero")
                and found[index + 1][0] in ("digit", "zero")):
            found[index] = ("digit", SOUNDS_LIKE_DIGITS[value], at)
    return found


def _kind(piece, before):
    """What one piece of a word is, and its value, given the tokens ``before`` it."""
    if piece[0].isdigit():
        return "figure", piece
    if piece in ZERO_WORDS or (piece == "o" and before and before[-1][0] in ("digit", "zero")):
        return "zero", 0
    for kind, held in (("digit", DIGIT_WORDS), ("teen", TEEN_WORDS), ("tens", TENS_WORDS),
                       ("scale", SCALE_WORDS), ("repeat", REPEAT_WORDS)):
        if piece in held:
            return kind, held[piece]
    if piece == "hundred":
        return "hundred", 100
    if piece == "and":
        return "and", None
    return "word", piece


def number_runs(tokens):
    """Each run of number tokens in ``tokens``, in order: a list of its groups, each a dict of
    its ``digits``, whether it is a ``figure``, its ``value`` and whether it holds a ``scale``
    word, where it is words, and the indexes of its ``first`` and ``last`` words. A token of the
    kind ``break`` ends a run, as any word that is not a number does."""
    found, run, group, repeat = [], [], None, 1
    for index, (kind, value, at) in enumerate(tokens):
        following = tokens[index + 1][0] if index + 1 < len(tokens) else None
        if kind == "and" and group is not None and group["state"] in ("hundred", "scale") \
                and following in ("digit", "teen", "tens"):
            group["state"] = "and"
            continue
        if kind == "repeat" and following in ("digit", "zero"):
            repeat = value
            continue
        if kind in ("and", "repeat", "word", "break"):
            if group is not None:
                run.append(group)
            if run:
                found.append(run)
            run, group = [], None
            continue
        if kind == "figure" or (repeat > 1 and kind in ("digit", "zero")) \
                or group is None or not _continues(group, kind):
            if group is not None:
                run.append(group)
            group = _group(kind, value, at)
            if kind == "figure" or repeat > 1:
                run += [group] + [_group(kind, value, at) for _ in range(repeat - 1)]
                group, repeat = None, 1
            continue
        _add(group, kind, value, at)
    if group is not None:
        run.append(group)
    if run:
        found.append(run)
    return [[_done(one) for one in held] for held in found]


def _group(kind, value, at):
    """A group begun with the token ``(kind, value)`` of the word ``at``."""
    group = {"total": 0, "part": 0, "state": None, "hundred": False, "scale": False,
             "figure": None, "first": at, "last": at}
    if kind == "figure":
        group["figure"], group["state"] = value, "figure"
    else:
        _add(group, kind, value, at)
    return group


def _continues(group, kind):
    """Whether a token of ``kind`` continues ``group``, as the module says."""
    state = group["state"]
    if group["figure"] is not None or state == "zero" or kind == "zero":
        return False
    if kind == "digit":
        return state in ("tens", "hundred", "scale", "and")
    if kind in ("teen", "tens"):
        return state in ("hundred", "scale", "and")
    if kind == "hundred":
        return 1 <= group["part"] <= 99 and not group["hundred"] and state in ("digit", "teen",
                                                                                "tens")
    if kind == "scale":
        return group["part"] > 0 and state != "scale"
    return False


def _add(group, kind, value, at):
    """Add the token ``(kind, value)`` of the word ``at`` to ``group``."""
    group["last"] = at
    if kind == "zero":
        group["figure"], group["state"] = "0", "zero"
        return
    if kind in ("digit", "teen", "tens"):
        group["part"] += value
    elif kind == "hundred":
        group["part"] *= 100
        group["hundred"] = True
    elif kind == "scale":
        group["total"] += group["part"] * value
        group["part"] = 0
        group["hundred"] = False
        group["scale"] = True
    group["state"] = kind


def _done(group):
    """A group as a run holds it: its digits, whether it is a figure, its value and whether it
    holds a scale word, and its first and last words."""
    figure = group["figure"] is not None and group["state"] != "zero"
    value = group["total"] + group["part"]
    digits = re.sub(r"[,.]", "", group["figure"]) if group["figure"] is not None else str(value)
    return {"digits": digits, "figure": figure, "value": value, "scale": group["scale"],
            "first": group["first"], "last": group["last"]}


def run_digits(run):
    """The digits a run of groups says, in order."""
    return "".join(group["digits"] for group in run)


def said_as_one_number(run):
    """Whether a run of groups says a number as one number: a group of words holds thousand or
    million, or is worth 1,000 or more."""
    return any(not group["figure"] and (group["scale"] or group["value"] >= 1_000)
               for group in run)


def holds_a_long_figure(run):
    """Whether a run of groups holds a figure of four or more digits, which says nothing of how
    the number was spoken."""
    return any(group["figure"] and len(group["digits"]) >= 4 for group in run)


def an_amount(transcribed):
    """Whether a number the transcriber wrote as ``transcribed`` is an amount of money: it
    begins with a currency sign."""
    return transcribed.startswith(CURRENCY_SIGNS)


def a_year_in_a_date(before, digits):
    """Whether the number ``digits``, after the transcriber's words ``before``, is a year in a
    date: four digits right after a month's name, or after a month's name and a day of the
    month."""
    words = [re.sub(r"[^\w]", "", word).lower() for word in before.split()]
    if len(digits) != 4 or not words:
        return False
    if words[-1] in MONTHS:
        return True
    return (len(words) >= 2 and words[-2] in MONTHS
            and re.fullmatch(r"(?:[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?", words[-1]) is not None)

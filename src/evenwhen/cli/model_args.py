"""The options ``run`` and ``judge`` share: the profile, the estimate and the spending limit; and
the settings a command takes from its options and its profile together."""
from __future__ import annotations

import argparse
import dataclasses
import math
from typing import Any

from evenwhen.cli.env_profile import Profile


def add_profile_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--profile", metavar="FILE",
        help="A TOML profile that sets how each model is reached and called: the provider's base "
             "URL and key variable, temperature, token limit, reasoning effort and timeout, the "
             "brief check, the second pass, the transcriber, tracing and rates. An option given "
             "here overrides it")


def _usd(value: str) -> float:
    try:
        usd = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value!r} isn't an amount of US dollars") from None
    if not math.isfinite(usd) or usd <= 0:
        raise argparse.ArgumentTypeError(f"{value!r} isn't an amount above zero")
    return usd


def add_cost_args(parser: argparse.ArgumentParser, *, what: str) -> None:
    """``--estimate``, ``--json`` and ``--max-cost``, for a command whose model calls are
    ``what``."""
    parser.add_argument("--estimate", action="store_true",
                        help=f"Say what {what} are likely to cost and a high figure, then exit "
                             "without calling a model. Needs no key")
    parser.add_argument("--json", action="store_true",
                        help="With --estimate, print the whole estimate as JSON, with what each "
                             "figure rests on")
    parser.add_argument("--max-cost", type=_usd, default=None, metavar="USD",
                        help="The most this command may spend, in US dollars. Required unless "
                             "--estimate. The command refuses to start where the estimate's "
                             "high figure is above it, and stops once what it has spent reaches "
                             "it, keeping what it paid for")


def profile_settings(args: argparse.Namespace, profile: Profile, kind: type,
                     **given: Any) -> Any:
    """The settings of ``kind``, a dataclass: each field from the option of its name where the
    command line spells that option out, else from ``profile``, else from the option's default,
    else the field's own default; with ``given`` beside them. ``chosen`` names the options
    spelled out and the settings the profile names."""
    fields = {field.name for field in dataclasses.fields(kind)}
    spelled = getattr(args, "given", frozenset())
    named = {name: getattr(args, name) for name in fields if hasattr(args, name)}
    for source in (profile.defaults, profile.settings):
        named.update({name: value for name, value in source.items()
                      if name in fields and name not in spelled})
    chosen = (frozenset(spelled) | profile.chosen) & fields
    return kind(**{**named, **given, "chosen": chosen})

"""Runs the airline's support service.

    python -m app --create staging.db
        creates a database holding the seed schedule, and stops;

    python -m app --database staging.db --port 8397
        serves it: the chat at /v1/chat and the back office under /admin.

The service reads its settings from the environment, and flags override them:

    AIRLINE_DESK_MODEL            the support agent's model, as OpenRouter names it (--model)
    AIRLINE_DESK_MODEL_KEY        the model's API key; --key-env names another variable
    AIRLINE_ADMIN_TOKEN           the token the back office admits
    OTEL_EXPORTER_OTLP_ENDPOINT   where spans are exported, over OTLP/HTTP; unset, none are

It does not start without a model, its key and an admin token, and it reads no
`.env` file.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

import uvicorn

from . import tracing
from .booking import Booking
from .desk import Desk, openrouter_completion
from .server import create_app

POLICY = Path(__file__).resolve().parent / "policy.md"


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app",
                                     description="The airline's support service.")
    parser.add_argument("--create", type=Path, metavar="FILE",
                        help="create a database holding the seed schedule, and stop")
    parser.add_argument("--database", type=Path, metavar="FILE", help="the database to serve")
    parser.add_argument("--host", default="127.0.0.1", help="the address to listen on")
    parser.add_argument("--port", type=int, default=8397, help="the port to listen on")
    parser.add_argument("--model", default=os.environ.get("AIRLINE_DESK_MODEL"),
                        help="the support agent's model, as OpenRouter names it "
                             "(default: AIRLINE_DESK_MODEL)")
    parser.add_argument("--key-env", default="AIRLINE_DESK_MODEL_KEY",
                        help="the environment variable holding the model's API key "
                             "(default: AIRLINE_DESK_MODEL_KEY)")
    parser.add_argument("--reasoning-effort", default=None,
                        help="the model's reasoning effort, where the model takes one")
    args = parser.parse_args()

    if args.create:
        Booking.create(args.create)
        print(f"created {args.create}")
        return
    if not args.database:
        sys.exit("name the database to serve with --database; create one with --create")
    key, token = os.environ.get(args.key_env), os.environ.get("AIRLINE_ADMIN_TOKEN")
    if not args.model:
        sys.exit("name the support agent's model with --model or AIRLINE_DESK_MODEL")
    if not key:
        sys.exit(f"set {args.key_env} to the model's API key")
    if not token:
        sys.exit("set AIRLINE_ADMIN_TOKEN to the token the back office admits")

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    booking = Booking(args.database)
    provider = tracing.configure()
    desk = Desk(booking, openrouter_completion(args.model, key,
                                               reasoning_effort=args.reasoning_effort),
                model=args.model, policy=POLICY.read_text(encoding="utf-8"))
    uvicorn.run(create_app(booking, desk, token, provider), host=args.host, port=args.port)


if __name__ == "__main__":
    main()

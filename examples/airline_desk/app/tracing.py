"""Tracing, as the OpenTelemetry SDK does it.

Where `OTEL_EXPORTER_OTLP_ENDPOINT` is set, the service installs the SDK's
tracer provider with the standard OTLP/HTTP exporter, which reads that
variable (and the rest of the `OTEL_EXPORTER_OTLP_*` family) itself. Where it
is not, the OpenTelemetry API's tracer records nothing and exports nothing.

The spans follow OpenTelemetry's GenAI semantic conventions: one
`invoke_agent` span for each message the desk answers, in the trace of the
request's W3C `traceparent`; under it, a `chat` span for each model call,
carrying the messages it was sent, the system prompt first, as its input, and
the definitions of the tools it was given, and an `execute_tool` span for each
tool call, carrying the tool's arguments and its result. `flush()` exports
what has ended before the answer goes back, so a caller reading the trace
finds every span of a reply once it has the reply.
"""
from __future__ import annotations

import os
from collections.abc import Mapping

from opentelemetry import propagate, trace
from opentelemetry.context import Context

SERVICE_NAME = "airline-desk"


def configure() -> trace.TracerProvider | None:
    """Installs the SDK's tracer provider, exporting over OTLP/HTTP, where
    `OTEL_EXPORTER_OTLP_ENDPOINT` names a collector; None where it names
    none."""
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return None
    try:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError as missing:
        raise RuntimeError(
            "OTEL_EXPORTER_OTLP_ENDPOINT is set, and exporting spans needs the OpenTelemetry "
            "SDK and its OTLP/HTTP exporter: pip install opentelemetry-sdk "
            f"opentelemetry-exporter-otlp-proto-http ({missing})") from missing
    provider = TracerProvider(resource=Resource.create({"service.name": SERVICE_NAME}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    return provider


def incoming(headers: Mapping[str, str]) -> Context:
    """The trace context a request carries in its `traceparent` header."""
    return propagate.extract(dict(headers))


def flush(provider: trace.TracerProvider | None) -> None:
    """Exports every span that has ended."""
    if provider is not None and hasattr(provider, "force_flush"):
        provider.force_flush()

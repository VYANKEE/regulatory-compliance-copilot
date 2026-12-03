"""
OpenTelemetry tracing setup.

Tracing and logging solve different problems. Logging records what
happened in a request (discrete events); tracing shows where the request's
time went. A request that passes through several modules of this monolith
(retrieval -> LLM call -> DB write) produces a trace rendered as a
waterfall/flame graph, where every span has its own start, end and duration
in a parent-child hierarchy. That is what reveals "80% of latency was the
LLM call, only 5% the DB" -- which is hard to work out from logs alone.

If `otlp_endpoint` is not set in config (the local-dev default), no external
collector is needed: spans are created but not exported (no span processor
is attached), so this function never crashes whether or not
Jaeger/Tempo/etc. is running."""

from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from .config import get_settings


def configure_tracing(app: FastAPI) -> None:
    settings = get_settings()

    resource = Resource(attributes={SERVICE_NAME: "compliance-copilot-api"})
    provider = TracerProvider(resource=resource)

    if settings.otlp_endpoint:
        exporter = OTLPSpanExporter(endpoint=settings.otlp_endpoint)
        provider.add_span_processor(BatchSpanProcessor(exporter))

    trace.set_tracer_provider(provider)
    FastAPIInstrumentor.instrument_app(app)

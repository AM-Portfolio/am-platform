"""OpenTelemetry set-up and the few helpers a service needs. Nothing here may ever break the caller."""

from __future__ import annotations

import contextlib
import contextvars
import logging
import os
from collections.abc import Callable, Iterator, Mapping, MutableMapping, Sequence
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import Event, ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SpanExporter,
    SpanExportResult,
)
from opentelemetry.sdk.trace.sampling import (
    Decision,
    ParentBased,
    Sampler,
    SamplingResult,
    TraceIdRatioBased,
)
from opentelemetry.trace import SpanKind, Status, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

log = logging.getLogger(__name__)

_NAME = "am_platform_observability"
_propagator = TraceContextTextMapPropagator()  # ids only: baggage from outside is not passed on
_provider: TracerProvider | None = None

_URLS = {"http.url", "url.full", "http.target"}
_DROPPED = {"url.query", "exception.message", "exception.stacktrace"}


# ---------------------------------------------------------------- set-up

def trace_endpoint() -> str:
    exact = (os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT") or "").strip()
    base = (os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT") or "").strip()
    return exact or (f"{base.rstrip('/')}/v1/traces" if base else "")


def tracing_enabled() -> bool:
    return _provider is not None


def setup_tracing(service: str, *, exporter: SpanExporter | None = None) -> bool:
    """Start sending traces, if an address for them is set. exporter is for tests."""
    global _provider
    if _provider is not None:
        return True
    off = (os.getenv("OTEL_SDK_DISABLED") or "").strip().lower() in {"1", "true", "yes"}
    if off or not (exporter or trace_endpoint()):
        log.info("tracing is off: no OTLP endpoint is set")
        return False
    try:
        if exporter is None:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
                OTLPSpanExporter,
            )

            exporter = OTLPSpanExporter(endpoint=trace_endpoint(), timeout=5)
        provider = TracerProvider(
            resource=Resource.create({
                "service.name": service,
                "application": service,
                "deployment.environment.name": os.getenv("APP_ENV") or os.getenv("ENVIRONMENT") or "unknown",
            }),
            sampler=ParentBased(_NoLonelyCalls(_ratio())),
        )
        provider.add_span_processor(BatchSpanProcessor(_CleanExporter(exporter)))
        trace.set_tracer_provider(provider)
        _provider = provider
    except Exception:  # a service must start without its traces
        log.exception("tracing could not be started")
        return False
    log.info("tracing is on", extra={"endpoint": clean_url(trace_endpoint())})
    return True


def _ratio() -> float:
    try:
        return max(0.0, min(1.0, float(os.getenv("OTEL_TRACES_SAMPLER_ARG") or 1)))
    except ValueError:
        return 1.0


class _NoLonelyCalls(Sampler):
    """Drops outgoing calls that no request or job asked for, such as a crawler's thousands of page fetches."""

    def __init__(self, ratio: float) -> None:
        self._rest = TraceIdRatioBased(ratio)

    def should_sample(self, parent_context, trace_id, name, kind=None, attributes=None, links=None, trace_state=None):
        if kind == SpanKind.CLIENT and not name.startswith(("StartWorkflow", "SignalWorkflow")):
            return SamplingResult(Decision.DROP)
        return self._rest.should_sample(parent_context, trace_id, name, kind, attributes, links)

    def get_description(self) -> str:
        return "NoLonelyCalls"


# ---------------------------------------------------------------- what may leave the process

def clean_url(url: str) -> str:
    """The address without its query, fragment or user: those can carry keys."""
    try:
        parts = urlsplit(url)
        return urlunsplit((parts.scheme, parts.netloc.rpartition("@")[2], parts.path, "", ""))
    except ValueError:
        return ""


def _clean(attributes: Mapping[str, Any] | None) -> dict[str, Any]:
    return {k: clean_url(v) if k in _URLS and isinstance(v, str) else v
            for k, v in (attributes or {}).items() if k not in _DROPPED}


class _CleanExporter(SpanExporter):
    """Last stop before the collector, so it also covers spans that FastAPI, httpx and Temporal make themselves."""

    def __init__(self, inner: SpanExporter) -> None:
        self._inner = inner

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        return self._inner.export([self._copy(s) for s in spans])

    @staticmethod
    def _copy(s: ReadableSpan) -> ReadableSpan:
        why = (s.status.description or "").split(":", 1)[0][:80]  # "ValueError: the text" -> "ValueError"
        return ReadableSpan(
            name=s.name, context=s.context, parent=s.parent, resource=s.resource, attributes=_clean(s.attributes),
            events=[Event(e.name, _clean(e.attributes), e.timestamp) for e in s.events], links=s.links, kind=s.kind,
            instrumentation_scope=s.instrumentation_scope, start_time=s.start_time, end_time=s.end_time,
            status=Status(s.status.status_code, why if s.status.status_code == StatusCode.ERROR else None),
        )

    def shutdown(self) -> None:
        self._inner.shutdown()

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        return self._inner.force_flush(timeout_millis)


# ---------------------------------------------------------------- helpers

def current_ids() -> tuple[str, str]:
    """(trace_id, span_id) in hex, or two empty strings."""
    ctx = trace.get_current_span().get_span_context()
    return (format(ctx.trace_id, "032x"), format(ctx.span_id, "016x")) if ctx.is_valid else ("", "")


@contextlib.contextmanager
def _started(name: str, kind: SpanKind, context: Any, attrs: Mapping[str, Any]) -> Iterator[trace.Span]:
    with trace.get_tracer(_NAME).start_as_current_span(
        name, context=context, kind=kind, attributes={k: v for k, v in attrs.items() if v not in (None, "")},
        record_exception=False, set_status_on_exception=False,
    ) as current:
        try:
            yield current
        except BaseException as exc:
            current.set_attribute("error.type", type(exc).__name__)
            current.set_status(Status(StatusCode.ERROR, type(exc).__name__))
            raise


def span(name: str, **attrs: Any) -> contextlib.AbstractContextManager[trace.Span]:
    """A step of the work. Attributes are ids and counts, never text that people or models wrote."""
    return _started(name, SpanKind.INTERNAL, None, attrs)


@contextlib.contextmanager
def server_span(headers: Mapping[str, str], name: str, *, record: bool = True, **attrs: Any) -> Iterator[trace.Span]:
    """A request that came in. It joins the caller's trace.

    record=False makes no span, for calls that would bury the rest; log lines still carry the caller's trace_id.
    """
    given = {k: v for k in ("traceparent", "tracestate") if (v := headers.get(k))}
    context = _propagator.extract(given, context=otel_context.Context())
    if record:
        with _started(name, SpanKind.SERVER, context, attrs) as current:
            yield current
        return
    token = otel_context.attach(context)
    try:
        yield trace.get_current_span()
    finally:
        otel_context.detach(token)


def inject(headers: MutableMapping[str, str]) -> MutableMapping[str, str]:
    """Add the current trace to the headers of an outgoing call."""
    _propagator.inject(headers)
    return headers


def carry(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Threads start with no trace. Thread(target=carry(fn)) gives it the one of the code that starts it."""
    context = contextvars.copy_context()
    return lambda *args, **kwargs: context.run(fn, *args, **kwargs)


@contextlib.contextmanager
def untraced() -> Iterator[None]:
    """Outgoing calls in here make no spans. Use inject() to still hand over the trace_id."""
    from opentelemetry.instrumentation.utils import suppress_instrumentation

    with suppress_instrumentation():
        yield


# ---------------------------------------------------------------- frameworks

def instrument_fastapi(app: Any, *, skip: Sequence[str] = ("health", "ready", "metrics")) -> None:
    """A span per request. skip: parts of paths that get none."""
    if not tracing_enabled():
        return
    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(app, excluded_urls=",".join(skip), exclude_spans=["receive", "send"])
    except Exception:
        log.exception("FastAPI requests will not be traced")


def instrument_httpx() -> None:
    if not tracing_enabled():
        return
    try:
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

        HTTPXClientInstrumentor().instrument()
    except Exception:
        log.exception("httpx calls will not be traced")


def temporal_interceptors() -> list[Any]:
    """For Client.connect. Workers made from that client use it too, so do not also pass it to Worker."""
    if not tracing_enabled():
        return []
    try:
        from temporalio.contrib.opentelemetry import TracingInterceptor

        return [TracingInterceptor()]
    except Exception:
        log.exception("Temporal work will not be traced")
        return []

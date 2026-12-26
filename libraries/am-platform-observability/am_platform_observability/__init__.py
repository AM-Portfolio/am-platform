"""JSON logs and OpenTelemetry traces for AM Python services. See README.md."""

from am_platform_observability.logs import JsonFormatter, setup_logging
from am_platform_observability.tracing import (
    carry,
    clean_url,
    current_ids,
    inject,
    instrument_fastapi,
    instrument_httpx,
    server_span,
    setup_tracing,
    span,
    temporal_interceptors,
    tracing_enabled,
    untraced,
)

__all__ = [
    "JsonFormatter",
    "carry",
    "clean_url",
    "current_ids",
    "inject",
    "instrument_fastapi",
    "instrument_httpx",
    "server_span",
    "setup_logging",
    "setup_observability",
    "setup_tracing",
    "span",
    "temporal_interceptors",
    "tracing_enabled",
    "untraced",
]


def setup_observability(service: str, *, logs: bool = True) -> bool:
    """Call once at start-up. logs=False keeps the service's own log format. True when traces are being sent."""
    if logs:
        setup_logging(service)
    return setup_tracing(service)

# am-platform-observability

One trace ID from an HTTP request through Temporal to the last background thread, in Tempo and on every log line.

```python
from am_platform_observability import setup_observability, span

setup_observability("my-service")          # once, at start-up

with span("reel.render", pack_id=pack_id):
    log.info("drawing")                    # the line carries trace_id and span_id
```

Traces are sent only when `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` (or `OTEL_EXPORTER_OTLP_ENDPOINT`) is set.
Without it, every helper still works and nothing leaves the process. A collector that is down never fails a request.

| Need | Use |
|---|---|
| FastAPI | `instrument_fastapi(app)` |
| Another web server | `with server_span(headers, "POST /mcp"):` |
| httpx calls | `instrument_httpx()` |
| Any other HTTP client | `inject(headers)` |
| A new thread | `Thread(target=carry(fn))` |
| Temporal | `Client.connect(..., interceptors=temporal_interceptors())`; workers inherit it |
| Calls that would bury the trace, such as status polling | `with untraced():` |

What is kept out of traces: query strings (they can carry API keys), exception messages and stack traces
(they can carry prompts or addresses), and HTTP calls that no request or job asked for. Exceptions stay in the logs.
Put IDs and counts in span attributes, never text that people or models wrote.

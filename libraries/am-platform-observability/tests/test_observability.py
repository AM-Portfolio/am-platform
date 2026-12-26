import json
import logging
import threading
import time
from datetime import timedelta

import httpx
import pytest
from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode
from temporalio import workflow

import am_platform_observability as obs
from am_platform_observability import tracing

TRACE = "0af7651916cd43dd8448eb211c80319c"
CALLER = {"traceparent": f"00-{TRACE}-b7ad6b7169203331-01"}
_memory = InMemorySpanExporter()


@workflow.defn(name="Reel")
class Reel:
    @workflow.run
    async def run(self) -> str:
        return await workflow.execute_activity("draw", result_type=str, start_to_close_timeout=timedelta(seconds=10))


@pytest.fixture
def spans():
    """Call it to get the spans that were sent so far."""
    assert obs.setup_tracing("test-service", exporter=_memory)
    tracing._provider.force_flush()
    _memory.clear()

    def sent():
        tracing._provider.force_flush()
        return {s.name: s for s in _memory.get_finished_spans()}
    return sent


def hex_id(span):
    return format(span.context.trace_id, "032x")


def test_joins_the_callers_trace_and_passes_it_on(spans):
    with obs.server_span(CALLER, "POST /mcp"):
        with obs.span("draw", render_id="r1", empty=None):
            assert obs.current_ids()[0] == TRACE
            out = obs.inject({})
    got = spans()
    assert hex_id(got["draw"]) == hex_id(got["POST /mcp"]) == TRACE
    assert got["draw"].parent.span_id == got["POST /mcp"].context.span_id
    assert dict(got["draw"].attributes) == {"render_id": "r1"}
    assert out["traceparent"].split("-")[1:3] == [TRACE, format(got["draw"].context.span_id, "016x")]


def test_a_bad_header_starts_a_new_trace(spans):
    with obs.server_span({"traceparent": "nonsense"}, "POST /mcp"):
        assert obs.current_ids()[0] not in ("", TRACE)
    assert spans()["POST /mcp"].parent is None


def test_unrecorded_request_keeps_the_id_for_logs(spans):
    with obs.server_span(CALLER, "GET /status", record=False):
        assert obs.current_ids()[0] == TRACE
    assert obs.current_ids() == ("", "")
    assert spans() == {}


def test_thread_keeps_the_trace_after_the_request_ended(spans):
    go, seen = threading.Event(), []

    def work():
        go.wait(5)
        with obs.span("late"):
            seen.append(obs.current_ids()[0])

    with obs.server_span(CALLER, "POST /start"):
        thread = threading.Thread(target=obs.carry(work))
        thread.start()
    go.set()
    thread.join(5)
    assert seen == [TRACE]
    assert hex_id(spans()["late"]) == TRACE


def test_errors_keep_their_type_and_lose_their_text(spans):
    with pytest.raises(ValueError):
        with obs.span("own"):
            raise ValueError("the secret prompt")
    with pytest.raises(ValueError):  # how FastAPI and Temporal record theirs
        with trace.get_tracer("other").start_as_current_span("theirs"):
            raise ValueError("the secret prompt")
    got = spans()
    assert got["own"].status.status_code == got["theirs"].status.status_code == StatusCode.ERROR
    assert got["own"].status.description == got["theirs"].status.description == "ValueError"
    assert "secret" not in "".join(s.to_json() for s in got.values())


@pytest.mark.parametrize("url, clean", [
    ("https://api.test/v3/videos?key=SECRET&id=1#x", "https://api.test/v3/videos"),
    ("https://me:SECRET@api.test:8443/a", "https://api.test:8443/a"),
    ("/mkt/v1/packs?token=SECRET", "/mkt/v1/packs"),
])
def test_clean_url(url, clean):
    assert obs.clean_url(url) == clean


async def test_fastapi_and_httpx(spans):
    app = FastAPI()

    @app.get("/packs")
    async def packs():
        async with httpx.AsyncClient() as client:
            try:
                await client.get("http://127.0.0.1:9/videos?key=SECRET")
            except httpx.HTTPError:
                pass
            with obs.untraced():
                try:
                    await client.get("http://127.0.0.1:9/poll")
                except httpx.HTTPError:
                    pass
        return {"trace": obs.current_ids()[0]}

    @app.get("/health")
    async def health():
        return {}

    obs.instrument_fastapi(app)
    obs.instrument_httpx()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://app") as client:
        assert (await client.get("/packs?token=SECRET", headers=CALLER)).json() == {"trace": TRACE}
        await client.get("/health")
    async with httpx.AsyncClient() as client:  # nobody asked for this one
        with pytest.raises(httpx.HTTPError):
            await client.get("http://127.0.0.1:9/crawl")

    tracing._provider.force_flush()
    sent = _memory.get_finished_spans()
    assert sorted(s.name for s in sent) == ["GET", "GET /packs"]
    assert {hex_id(s) for s in sent} == {TRACE}
    assert "SECRET" not in "".join(s.to_json() for s in sent)


async def test_temporal_keeps_one_trace(spans):
    from temporalio import activity
    from temporalio.client import Client
    from temporalio.testing import WorkflowEnvironment
    from temporalio.worker import UnsandboxedWorkflowRunner, Worker

    @activity.defn(name="draw")
    async def draw() -> str:
        with obs.span("inside"):
            return obs.current_ids()[0]

    async with await WorkflowEnvironment.start_time_skipping() as env:
        client = Client(env.client.service_client, namespace=env.client.namespace,
                        interceptors=obs.temporal_interceptors())
        async with Worker(client, task_queue="q", workflows=[Reel], activities=[draw],
                          workflow_runner=UnsandboxedWorkflowRunner()):
            with obs.server_span(CALLER, "POST /factory"):
                handle = await client.start_workflow("Reel", id="fae-factory-1", task_queue="q")
            assert await handle.result() == TRACE
    got = spans()
    assert {"StartWorkflow:Reel", "StartActivity:draw", "RunActivity:draw", "inside"} <= set(got)
    assert {hex_id(s) for s in got.values()} == {TRACE}
    assert got["RunActivity:draw"].attributes["temporalWorkflowID"] == "fae-factory-1"


def test_log_line_has_ids_and_extras(spans):
    record = logging.makeLogRecord({"name": "studio", "levelname": "INFO", "msg": "drew %s", "args": ("a",),
                                    "render_id": "r1", "msecs": 1})
    with obs.server_span(CALLER, "POST /mcp"):
        line = json.loads(obs.JsonFormatter("studio").format(record))
    assert (line["trace_id"], line["msg"], line["render_id"]) == (TRACE, "drew a", "r1")
    assert len(line["span_id"]) == 16 and "args" not in line
    assert "trace_id" not in json.loads(obs.JsonFormatter("studio").format(record))


def test_off_without_an_endpoint(monkeypatch):
    monkeypatch.setattr(tracing, "_provider", None)
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", raising=False)
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    assert obs.setup_tracing("quiet") is False
    assert obs.temporal_interceptors() == []


def test_collector_down_does_not_fail_or_slow_the_caller():
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider()
    provider.add_span_processor(BatchSpanProcessor(tracing._CleanExporter(
        OTLPSpanExporter(endpoint="http://127.0.0.1:9/v1/traces", timeout=1))))
    began = time.monotonic()
    for _ in range(200):
        with provider.get_tracer("t").start_as_current_span("work"):
            pass
    assert time.monotonic() - began < 1
    threading.Thread(target=provider.shutdown, daemon=True).start()

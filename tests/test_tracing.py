"""Call traces (app/tracing.py): what a call records for Phoenix."""

from __future__ import annotations

import asyncio

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app import config, tracing
from app.memory import Memory
from app.session import CallSession

_exporter = InMemorySpanExporter()


@pytest.fixture()
def spans(monkeypatch):
    # The global provider can be set only once per process; later calls are ignored.
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(_exporter))
    trace.set_tracer_provider(provider)
    _exporter.clear()

    async def no_wait(_seconds):
        return None

    monkeypatch.setattr("app.session.speech_pause", no_wait)
    return _exporter


class Slow:
    """Offers a price, then keeps talking until the caller cuts in."""
    timing = {"model_calls": 2}

    def __init__(self, call):
        self.call = call

    async def respond(self, text):
        self.call._dispatch("caller_offer", {"amount": 50})
        yield "Fifty? "
        if "slow" in text:
            await asyncio.sleep(10)
        yield "Ninety-nine, my friend."

    def note_interruption(self, heard):
        pass


def run_call(lines, interrupt=False, sid="CAt1", caller="client:web-abc"):
    async def go():
        async def send(_message):
            pass

        tracing.mark_twiml(sid)
        call = CallSession(send, Memory(":memory:"), require_token=False)
        await call.handle({"type": "setup", "callSid": sid, "from": caller,
                           "customParameters": {"opponent": "merchant"}})
        call.llm = Slow(call)
        for line in lines:
            await call.handle({"type": "prompt", "voicePrompt": line, "last": True})
            if interrupt and "slow" in line:
                await asyncio.sleep(0.05)
                await call.handle({"type": "interrupt", "utteranceUntilInterrupt": "Fifty?"})
            else:
                await call._turn
        await call.close()
        return call

    return asyncio.run(go())


def by_name(exporter, name):
    return [s for s in exporter.get_finished_spans() if s.name == name]


def test_a_call_is_one_trace_of_turns_and_tool_calls(spans):
    run_call(["fifty dollars", "fifty, final"])
    (call,) = by_name(spans, "call")
    turns = by_name(spans, "turn")
    tools = by_name(spans, "caller_offer")
    assert call.parent is None and call.attributes["session.id"] == "CAt1"
    assert call.attributes["haggle.persona"] == "merchant"
    assert call.attributes["haggle.channel"] == "browser"
    assert call.attributes["haggle.turns"] == 2 and call.attributes["haggle.status"] == "no_deal"
    assert call.attributes["haggle.connect_s"] >= 0
    assert "user.id" in call.attributes and "client:" not in call.attributes["user.id"]  # hashed
    assert len(turns) == 2 and all(t.parent.span_id == call.context.span_id for t in turns)
    assert {t.context.trace_id for t in turns + tools} == {call.context.trace_id}
    first = min(turns, key=lambda t: t.start_time)
    assert first.attributes["input.value"] == "fifty dollars"
    assert first.attributes["output.value"] == "Fifty? Ninety-nine, my friend."
    assert first.attributes["haggle.first_word_s"] >= 0 and not first.attributes["haggle.interrupted"]
    assert tools[0].parent.span_id in {t.context.span_id for t in turns}
    assert tools[0].attributes["haggle.decision"] and '"amount": 50' in tools[0].attributes["input.value"]


def test_an_interrupted_turn_says_so_and_what_was_heard(spans):
    run_call(["slow, fifty", "okay, sixty"], interrupt=True)
    (call,) = by_name(spans, "call")
    cut, after = sorted(by_name(spans, "turn"), key=lambda t: t.start_time)
    assert cut.attributes["haggle.interrupted"] and cut.attributes["haggle.heard"] == "Fifty?"
    assert cut.attributes["output.value"] == "Fifty?"  # only what was sent before the cut
    assert not after.attributes["haggle.interrupted"]
    assert call.attributes["haggle.interruptions"] == 1


def test_phone_calls_are_marked_and_untimed_connects_left_out(spans):
    async def go():
        async def send(_message):
            pass

        call = CallSession(send, Memory(":memory:"), require_token=False)
        await call.handle({"type": "setup", "callSid": "CAnever", "from": "+15550001111",
                           "customParameters": {}})
        await call.close()

    asyncio.run(go())
    (call,) = by_name(spans, "call")
    assert call.attributes["haggle.channel"] == "phone"
    assert "haggle.connect_s" not in call.attributes  # no TwiML was served for it


def test_tracing_is_off_without_an_endpoint(monkeypatch):
    monkeypatch.setattr(config, "PHOENIX_COLLECTOR_ENDPOINT", "")
    monkeypatch.setattr(tracing, "_provider", None)
    tracing.setup()
    assert tracing._provider is None


def test_the_greeting_pause_is_left_out_of_the_connect_time():
    tracing.mark_twiml("CApause", delay=1)
    assert tracing.connect_seconds("CApause") == 0  # connected "before" the pause ended

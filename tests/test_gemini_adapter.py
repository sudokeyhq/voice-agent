"""The Gemini adapter's tool loop, checked against a fake client (no network)."""

import asyncio

import pytest
from google.genai import types

from app import config, llm
from app.engine import Negotiation
from app.opponents import MERCHANT


class FakeModels:
    def __init__(self, turns):
        self.turns = list(turns)
        self.requests = []

    async def generate_content_stream(self, *, model, contents, config):
        self.requests.append(list(contents))
        parts = self.turns.pop(0)

        async def stream():
            for part in parts:
                await asyncio.sleep(0)
                yield types.GenerateContentResponse(
                    candidates=[types.Candidate(content=types.Content(role="model", parts=[part]))]
                )

        return stream()


def make(monkeypatch, turns):
    monkeypatch.setattr(config, "GOOGLE_API_KEY", "test-key")
    negotiation = Negotiation(MERCHANT)
    model = llm.GeminiLLM("system", negotiation.tool_specs(), negotiation.dispatch, negotiation.state_line)
    fake = FakeModels(turns)
    model._client = type("C", (), {"aio": type("A", (), {"models": fake})()})()
    return model, negotiation, fake


def call(name, **args):
    return types.Part(function_call=types.FunctionCall(name=name, args=args), thought_signature=b"sig")


async def collect(model, text):
    return "".join([chunk async for chunk in model.respond(text)])


def test_tool_call_runs_the_engine_then_speaks(monkeypatch):
    model, negotiation, fake = make(monkeypatch, [
        [call("caller_offer", amount=40)],
        [types.Part(text="99 dollars, "), types.Part(text="and I am weeping.")],
    ])
    said = asyncio.run(collect(model, "forty"))
    assert said == "99 dollars, and I am weeping."
    assert negotiation.caller_last == 40 and negotiation.standing == 99
    # Second request carried the call (signature intact) and its result.
    second = fake.requests[1]
    assert second[-2].parts[0].thought_signature == b"sig"
    assert second[-1].parts[0].function_response.response["your_price"] == 99
    assert [c.role for c in model._history] == ["user", "model", "user", "model"]


def test_reaction_before_the_tool_is_spoken_first_and_spaced(monkeypatch):
    model, _, _ = make(monkeypatch, [
        [types.Part(text="Forty dollars, you say."), call("caller_offer", amount=40)],
        [types.Part(text="99 dollars, and that is a gift.")],
    ])

    async def run():
        chunks = [chunk async for chunk in model.respond("forty")]
        return chunks

    chunks = asyncio.run(run())
    assert chunks[0] == "Forty dollars, you say."  # heard after one model call
    assert "".join(chunks) == "Forty dollars, you say. 99 dollars, and that is a gift."
    assert model.timing["model_calls"] == 2 and model.timing["tool_calls"] == 1
    assert len(model.timing["model_first_output"]) == 2


def test_thinking_level_is_passed_through(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_THINKING_LEVEL", "low")
    model, _, _ = make(monkeypatch, [])
    assert model._config.thinking_config.thinking_level == types.ThinkingLevel.LOW


def test_state_line_is_sent_with_the_caller_words(monkeypatch):
    model, _, fake = make(monkeypatch, [[types.Part(text="Hello.")]])
    asyncio.run(collect(model, "hi"))
    assert fake.requests[0][0].parts[0].text.startswith("[state: your price 120 dollars")


def test_interruption_keeps_history_well_formed(monkeypatch):
    model, _, _ = make(monkeypatch, [
        [types.Part(text="This compass "), types.Part(text="sailed with "), types.Part(text="a captain.")],
    ])

    async def run():
        gen = model.respond("tell me more")
        first = await gen.__anext__()
        await gen.aclose()  # what cancelling the turn does
        return first

    assert asyncio.run(run()) == "This compass "
    assert [c.role for c in model._history] == ["user", "model"]
    model.note_interruption("This compass")
    assert "cut in" in model._history[-1].parts[0].text


def test_missing_key_is_a_clear_error(monkeypatch):
    monkeypatch.setattr(config, "GOOGLE_API_KEY", "")
    with pytest.raises(RuntimeError, match="GOOGLE_API_KEY"):
        llm.GeminiLLM("s", [], lambda n, a: {}, lambda: "")

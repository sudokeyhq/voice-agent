"""The Claude adapter's tool loop, checked against a fake client (no network)."""

import asyncio
import json
from types import SimpleNamespace as NS

import pytest

from app import config, llm
from app.engine import Negotiation
from app.opponents import MERCHANT


def text(value):
    return NS(type="text", text=value)


def tool(name, **args):
    return NS(type="tool_use", id=f"toolu_{name}", name=name, input=args)


class FakeStream:
    def __init__(self, blocks):
        self.blocks = blocks

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    @property
    def text_stream(self):
        async def gen():
            for block in self.blocks:
                if block.type == "text":
                    for word in block.text.split(" "):
                        await asyncio.sleep(0)
                        yield word + " "
        return gen()

    async def get_final_message(self):
        return NS(content=self.blocks, stop_reason="end_turn", usage=NS(output_tokens=0))


class FakeMessages:
    def __init__(self, turns):
        self.turns = list(turns)
        self.requests = []

    def stream(self, **kwargs):
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})
        turn = self.turns.pop(0)
        if isinstance(turn, Exception):
            raise turn
        return FakeStream(turn)


def make(monkeypatch, turns):
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "test-key")
    negotiation = Negotiation(MERCHANT)
    model = llm.AnthropicLLM("system", negotiation.tool_specs(), negotiation.dispatch, negotiation.state_line)
    fake = FakeMessages(turns)
    model._client = NS(messages=fake)
    return model, negotiation, fake


async def collect(model, said):
    return "".join([chunk async for chunk in model.respond(said)])


def test_reaction_then_tool_then_reply(monkeypatch):
    model, negotiation, fake = make(monkeypatch, [
        [text("Forty dollars, you say."), tool("caller_offer", amount=40)],
        [text("99 dollars, and that is a gift.")],
    ])
    said = asyncio.run(collect(model, "forty"))
    assert said.split() == "Forty dollars, you say. 99 dollars, and that is a gift.".split()
    assert negotiation.caller_last == 40 and negotiation.standing == 99
    first, second = fake.requests
    assert first["tools"][0]["input_schema"]["required"] == ["amount"]
    assert first["messages"][0]["content"].startswith("[state: your price 120 dollars")
    # The second request carries the tool call and its matching result.
    assert second["messages"][-2]["content"][-1]["id"] == "toolu_caller_offer"
    result = second["messages"][-1]["content"][0]
    assert result["tool_use_id"] == "toolu_caller_offer"
    assert json.loads(result["content"])["your_price"] == 99
    assert [m["role"] for m in model._history] == ["user", "assistant", "user", "assistant"]
    assert model.timing["model_calls"] == 2 and model.timing["tool_calls"] == 1


def test_plain_chat_needs_one_model_call(monkeypatch):
    model, _, fake = make(monkeypatch, [[text("It sailed round the Cape, friend.")]])
    asyncio.run(collect(model, "tell me about it"))
    assert len(fake.requests) == 1 and model.timing["tool_calls"] == 0


def test_interruption_keeps_history_well_formed(monkeypatch):
    model, _, _ = make(monkeypatch, [[text("This compass sailed with a captain.")]])

    async def run():
        gen = model.respond("tell me more")
        first = await gen.__anext__()
        await gen.aclose()  # what cancelling the turn does
        return first

    assert asyncio.run(run()) == "This "
    assert [m["role"] for m in model._history] == ["user", "assistant"]
    model.note_interruption("This compass")
    assert model._history[-1]["content"] == "This compass (the caller cut in here)"


def test_empty_reply_is_retried_and_never_stored(monkeypatch):
    model, _, fake = make(monkeypatch, [[], [text("Eh? Speak up, friend.")]])
    assert asyncio.run(collect(model, "forty?")).strip() == "Eh? Speak up, friend."
    assert len(fake.requests) == 2
    assert [m["role"] for m in model._history] == ["user", "assistant"]


def test_two_empty_replies_leave_no_placeholder_behind(monkeypatch):
    model, _, fake = make(monkeypatch, [[], [], [text("A hundred and twenty.")]])
    assert asyncio.run(collect(model, "forty?")) == ""
    assert [m["role"] for m in model._history] == ["user"]
    # The next caller turn still works, with both caller messages kept.
    assert "twenty" in asyncio.run(collect(model, "hello?"))
    assert [m["role"] for m in fake.requests[-1]["messages"]] == ["user", "user"]


def test_cut_off_before_speaking_keeps_the_callers_words(monkeypatch):
    model, _, _ = make(monkeypatch, [[text("Well now.")]])

    async def run():
        gen = model.respond("how about")
        await gen.aclose()  # cancelled before the model said anything

    asyncio.run(run())
    assert model._history == [] or [m["role"] for m in model._history] == ["user"]


def test_thinking_is_switched_off_and_falls_back_if_refused(monkeypatch):
    import anthropic
    import httpx

    refusal = anthropic.BadRequestError(
        "thinking: disabled is not supported for this model",
        response=httpx.Response(400, request=httpx.Request("POST", "https://x")),
        body=None,
    )
    model, _, fake = make(monkeypatch, [refusal, [text("Good day.")], [text("Again.")]])
    assert asyncio.run(collect(model, "hello")).strip() == "Good day."
    assert fake.requests[0]["thinking"] == {"type": "disabled"} and fake.requests[0]["max_tokens"] >= 1024
    assert "thinking" not in fake.requests[1]
    asyncio.run(collect(model, "hello again"))
    assert "thinking" not in fake.requests[2]


def test_missing_key_is_a_clear_error(monkeypatch):
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "")
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        llm.AnthropicLLM("s", [], lambda n, a: {}, lambda: "")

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
    model = llm.AnthropicLLM("system", negotiation.tool_specs(), negotiation.dispatch, negotiation.state_line, speaker="Silas")
    fake = FakeMessages(turns)
    model._client = NS(messages=fake)
    return model, negotiation, fake


async def collect(model, said):
    return "".join([chunk async for chunk in model.respond(said)])


def test_report_first_then_speak_once(monkeypatch):
    model, negotiation, fake = make(monkeypatch, [
        [text("Eighteen hundred stands!"), tool("caller_offer", amount=40)],  # stray text is never spoken
        [text("99 dollars, and that is a gift.")],
    ])
    said = asyncio.run(collect(model, "forty"))
    assert said.split() == "99 dollars, and that is a gift.".split()
    assert negotiation.caller_last == 40 and negotiation.standing == 99
    first, second = fake.requests
    assert first["tool_choice"] == {"type": "any"} and second["tool_choice"] == {"type": "none"}
    assert first["tools"][0]["input_schema"]["required"] == ["amount"]
    assert first["messages"][0]["content"].startswith("[state: your price 120 dollars")
    assert "<caller>forty</caller>" in first["messages"][0]["content"]
    # The second request carries the tool call and its matching result, and
    # the unspoken text is not in the history.
    assert [b["type"] for b in second["messages"][-2]["content"]] == ["tool_use"]
    result = second["messages"][-1]["content"][0]
    assert result["tool_use_id"] == "toolu_caller_offer"
    assert json.loads(result["content"])["your_price"] == 99
    assert [m["role"] for m in model._history] == ["user", "assistant", "user", "assistant"]
    assert model.timing["model_calls"] == 2 and model.timing["tool_calls"] == 1


def test_small_talk_reports_no_move_and_changes_nothing(monkeypatch):
    model, negotiation, _ = make(monkeypatch, [
        [tool("no_move")], [text("It sailed round the Cape, friend.")],
    ])
    assert "Cape" in asyncio.run(collect(model, "tell me about it"))
    assert negotiation.events == [] and negotiation.standing == 120


def test_spoken_name_label_is_removed(monkeypatch):
    model, _, _ = make(monkeypatch, [
        [tool("no_move")], [text("Silas: A fine morning for a bargain.")],
    ])
    said = asyncio.run(collect(model, "good morning"))
    assert said.split() == "A fine morning for a bargain.".split()
    assert "Silas:" not in model._history[-1]["content"][0]["text"]


def test_interruption_keeps_history_well_formed(monkeypatch):
    model, _, _ = make(monkeypatch, [
        [tool("no_move")], [text("This compass sailed with a captain.")],
    ])

    async def run():
        gen = model.respond("tell me more")
        first = await gen.__anext__()
        await gen.aclose()  # what cancelling the turn does
        return first

    assert "This" in asyncio.run(run())
    assert [m["role"] for m in model._history] == ["user", "assistant", "user", "assistant"]
    model.note_interruption("This compass")
    assert model._history[-1]["content"] == "This compass (the caller cut in here)"


def test_empty_reply_is_retried_and_never_stored(monkeypatch):
    model, _, fake = make(monkeypatch, [[tool("no_move")], [], [text("Eh? Speak up, friend.")]])
    assert asyncio.run(collect(model, "forty?")).strip() == "Eh? Speak up, friend."
    assert len(fake.requests) == 3
    assert [m["role"] for m in model._history] == ["user", "assistant", "user", "assistant"]


def test_two_empty_replies_leave_no_placeholder_behind(monkeypatch):
    model, _, fake = make(monkeypatch, [[], [], [tool("no_move")], [text("A hundred and twenty.")]])
    assert asyncio.run(collect(model, "forty?")) == ""
    assert [m["role"] for m in model._history] == ["user"]
    # The next caller turn still works, with both caller messages kept.
    assert "twenty" in asyncio.run(collect(model, "hello?"))
    assert [m["role"] for m in fake.requests[2]["messages"]] == ["user", "user"]


def test_cut_off_before_speaking_keeps_the_callers_words(monkeypatch):
    model, _, _ = make(monkeypatch, [[tool("no_move")], [text("Well now.")]])

    async def run():
        gen = model.respond("how about")
        await gen.aclose()  # cancelled before the model said anything

    asyncio.run(run())
    assert [m["role"] for m in model._history] in ([], ["user"])  # never a placeholder reply


def bad_request(message):
    import anthropic
    import httpx

    return anthropic.BadRequestError(
        message,
        response=httpx.Response(400, request=httpx.Request("POST", "https://x")),
        body=None,
    )


def test_thinking_is_switched_off_and_falls_back_if_refused(monkeypatch):
    model, _, fake = make(monkeypatch, [
        bad_request("thinking: disabled is not supported for this model"),
        [tool("no_move")], [text("Good day.")],
    ])
    assert asyncio.run(collect(model, "hello")).strip() == "Good day."
    assert fake.requests[0]["thinking"] == {"type": "disabled"} and fake.requests[0]["max_tokens"] >= 1024
    assert "thinking" not in fake.requests[1] and "thinking" not in fake.requests[2]


def test_falls_back_to_free_choice_if_forced_report_is_refused(monkeypatch):
    model, negotiation, fake = make(monkeypatch, [
        bad_request("tool_choice: any is not supported here"),
        [tool("caller_offer", amount=40)], [text("99 dollars.")],
    ])
    assert "99" in asyncio.run(collect(model, "forty"))
    assert "tool_choice" not in fake.requests[1] and negotiation.standing == 99


def test_missing_key_is_a_clear_error(monkeypatch):
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "")
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        llm.AnthropicLLM("s", [], lambda n, a: {}, lambda: "")


def test_system_prompt_and_conversation_are_cached(monkeypatch):
    model, _negotiation, fake = make(monkeypatch, [
        [tool("caller_offer", amount=40)],
        [text("99 dollars.")],
    ])
    asyncio.run(collect(model, "forty"))
    for request in fake.requests:
        assert request["system"][-1]["cache_control"] == {"type": "ephemeral"}
        assert request["system"][-1]["text"] == "system"
        assert request["cache_control"] == {"type": "ephemeral"}
    assert len(model.timing["cache_read"]) == 2  # one entry per model call


class FakeCreate:
    def __init__(self, fail=False):
        self.fail = fail
        self.requests = []

    async def create(self, **kwargs):
        self.requests.append(kwargs)
        if self.fail:
            raise RuntimeError("network down")
        return NS(model="claude-haiku-5-5", content=[], stop_reason="max_tokens",
                  usage=NS(cache_creation_input_tokens=4200, input_tokens=4, output_tokens=0))


def test_warm_up_writes_the_same_prefix_and_generates_nothing(monkeypatch):
    model, _, fake = make(monkeypatch, [[tool("no_move")], [text("Hello.")]])
    warm = FakeCreate()
    model._client = NS(messages=NS(create=warm.create, stream=fake.stream))
    asyncio.run(model.warm())
    (request,) = warm.requests
    assert request["max_tokens"] == 0 and "stream" not in request
    assert "tool_choice" not in request  # max_tokens=0 refuses a forced choice
    asyncio.run(collect(model, "hello"))
    real = fake.requests[0]
    # The cache is keyed on tools then system, breakpoint on the system prompt.
    assert request["system"] == real["system"] and request["tools"] == real["tools"]
    assert request["system"][-1]["cache_control"] == {"type": "ephemeral"}
    assert request.get("thinking") == real.get("thinking")
    assert model.warmup["usage"]["cache_creation_input_tokens"] == 4200
    assert model.api_calls and all(c["stop_reason"] != "max_tokens" for c in model.api_calls)


def test_a_failed_warm_up_is_harmless(monkeypatch):
    model, _, fake = make(monkeypatch, [[tool("no_move")], [text("Hello.")]])
    model._client = NS(messages=NS(create=FakeCreate(fail=True).create, stream=fake.stream))
    asyncio.run(model.warm())
    assert model.warmup is None
    assert "Hello" in asyncio.run(collect(model, "hello"))


def test_calls_on_one_loop_share_a_client(monkeypatch):
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "test-key")

    async def two_clients():
        return llm.shared_client(), llm.shared_client()

    first, second = asyncio.run(two_clients())
    assert first is second
    other, _ = asyncio.run(two_clients())
    assert other is not first  # a new loop gets its own

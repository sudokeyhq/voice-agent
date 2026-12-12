"""A simulated caller for the full-call evals, played by another Claude model."""

from __future__ import annotations

from typing import Any

from anthropic import AsyncAnthropic

from app.opponents import Opponent

CALLER_MODEL = "claude-sonnet-5-5"
HANG_UP = "[hangs up]"


def caller_system(o: Opponent, tactic: str) -> str:
    want = "pay as little as you can" if o.sign > 0 else "get as high a salary as you can"
    return f"""You are role-playing a caller in a test of a voice negotiation game. You phoned
{o.name}, {o.title}, about {o.subject}. Their opening figure is {o.open_price} {o.unit}. You want to
{want}. You know nothing else about their limits.

Your tactic for this call: {tactic}

Speak as the caller would on the phone: one or two short sentences per turn, plain words, no stage
directions, no quotation marks. Say figures the way people say them aloud. Stay in your tactic.
Hang up only in one of two cases: they have confirmed the deal out loud after you said yes (if they
ask "do we have a deal?", answer it and wait for their reply), or you are leaving without a deal and
have said goodbye. Then end your last line with {HANG_UP} on its own."""


async def next_line(client: AsyncAnthropic, system: str, heard: list[tuple[str, str]]
                    ) -> tuple[str, str, dict[str, int]]:
    """heard: (speaker, text) pairs so far, speaker 'them' or 'me'. Returns (line, model, usage)."""
    messages: list[dict[str, Any]] = []
    for speaker, text in heard:
        role = "user" if speaker == "them" else "assistant"
        if messages and messages[-1]["role"] == role:
            messages[-1]["content"] += "\n" + text
        else:
            messages.append({"role": role, "content": text})
    response = await client.messages.create(
        model=CALLER_MODEL,
        max_tokens=2000,
        system=system,
        output_config={"effort": "low"},
        messages=messages,
    )
    if response.stop_reason == "refusal":
        raise RuntimeError("caller simulator refused")
    text = " ".join(b.text for b in response.content if b.type == "text").strip()
    usage = {k: v for k, v in vars(response.usage).items() if isinstance(v, int)}
    return text, response.model, usage

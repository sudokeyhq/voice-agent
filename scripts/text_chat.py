"""Negotiate in the terminal, with no phone and no Twilio charges.

    python -m scripts.text_chat                 # uses LLM_PROVIDER from .env
    python -m scripts.text_chat landlord        # pick the opponent
    LLM_PROVIDER=mock python -m scripts.text_chat

This drives the same CallSession the phone line uses, so prompt and engine
changes can be tried here first. Type 'quit' to hang up.
"""

from __future__ import annotations

import asyncio
import sys

from app import config
from app.memory import Memory, choose_opponent, greeting_for
from app.opponents import OPPONENTS
from app.session import CallSession

PHONE = "+15550000001"


async def main() -> None:
    memory = Memory(":memory:" if "--fresh" in sys.argv else None)
    wanted = next((a for a in sys.argv[1:] if a in OPPONENTS), "")
    history = memory.history(PHONE)
    opponent = OPPONENTS.get(wanted) or choose_opponent(history)
    greeting = greeting_for(opponent, history)
    ended = asyncio.Event()

    async def send(message: dict) -> None:
        if message["type"] == "text":
            print(message["token"], end="\n" if message.get("last") else "", flush=True)
        elif message["type"] == "end":
            ended.set()

    config.MAX_CALL_SECONDS = 3600
    session = CallSession(send, memory, require_token=False)
    await session.handle({
        "type": "setup", "callSid": "CA-text-chat", "from": PHONE, "to": "+15550000000",
        "customParameters": {"opponent": opponent.id, "greeting": greeting},
    })
    print(f"\n[{opponent.name} {opponent.title} picks up]\n{greeting}\n")
    seen = 0
    while not ended.is_set():
        try:
            line = await asyncio.to_thread(input, "you> ")
        except EOFError:
            break
        if line.strip().lower() in ("quit", "exit"):
            break
        if not line.strip():
            continue
        await session.handle({"type": "prompt", "voicePrompt": line, "last": True})
        while session._turn and not session._turn.done():
            await asyncio.sleep(0.05)
        # What the engine logged this turn: the tools the model chose to call.
        events = session.negotiation.events
        for event in events[seen:]:
            detail = ", ".join(f"{k}={v}" for k, v in event.items() if k not in ("t", "kind") and v is not None)
            print(f"   [engine: {event['kind']}{' ' + detail if detail else ''}]")
        seen = len(events)
        if session._closing:
            # The real line waits for the speech to finish; the terminal need not.
            await asyncio.sleep(0.2)
            break
        print(f"   {session.negotiation.state_line()}")
    await session.close()
    if session.sms_body:
        print("\n--- scorecard text ---\n" + session.sms_body)


if __name__ == "__main__":
    asyncio.run(main())

"""One phone call.

A CallSession receives Conversation Relay messages (already parsed from JSON)
and replies through `send`. It knows nothing about WebSockets, so the same
class runs under FastAPI, in tests and in the terminal chat script.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import re
import time
from typing import Any, Awaitable, Callable

from . import config, sms
from .engine import Negotiation
from .llm import build_system_prompt, make_llm
from .memory import Memory, choose_opponent, greeting_for, next_step_line
from .opponents import OPPONENTS

log = logging.getLogger("haggle.call")

Send = Callable[[dict[str, Any]], Awaitable[None]]
_UNSPEAKABLE = re.compile(r"[*_#`~\[\]<>]")
# Backstop for a rambling model: once a turn passes this many words, speech
# stops at the end of the sentence. The prompt asks for far fewer.
MAX_SPOKEN_WORDS = 45


async def speech_pause(seconds: float) -> None:
    """Wait while the caller hears our last words (replaced in tests)."""
    await asyncio.sleep(seconds)


def call_token(call_sid: str) -> str:
    """Proof that a WebSocket connection was started by our own TwiML."""
    return hmac.new(config.SECRET_KEY.encode(), call_sid.encode(), hashlib.sha256).hexdigest()[:24]


def history_line(opponent, history) -> str:
    attempts = history.attempts.get(opponent.id, 0)
    if attempts == 0:
        return "You have never spoken to this caller before."
    if history.beaten(opponent.id):
        return (
            f"This caller has bargained with you {attempts} time(s) before and got a "
            "deal out of you. You remember them and are warier this time."
        )
    return (
        f"This caller has rung you {attempts} time(s) before and left without a deal. "
        "You remember them and are pleased they came back."
    )


class CallSession:
    def __init__(self, send: Send, memory: Memory, require_token: bool = True):
        self._send = send
        self._memory = memory
        self._require_token = require_token
        self.negotiation: Negotiation | None = None
        self.llm = None
        self.caller = ""
        self.line = ""  # the Twilio number that was dialled
        self.call_sid = ""
        self.turns = 0
        self.scorecard = None
        self.sms_body = ""
        self._buffer = ""
        self._turn: asyncio.Task | None = None
        self._ending: asyncio.Task | None = None
        self._watchdog: asyncio.Task | None = None
        self._finalized = False
        self._closing = False

    # ---------------------------------------------------------------- incoming
    async def handle(self, message: dict[str, Any]) -> None:
        kind = message.get("type")
        if kind == "setup":
            await self._setup(message)
        elif self.negotiation is None:
            log.warning("Ignoring %s before setup", kind)
        elif kind == "prompt":
            self._buffer += message.get("voicePrompt", "")
            if message.get("last", True):
                text, self._buffer = self._buffer.strip(), ""
                if text:
                    await self._start_turn(text)
        elif kind == "interrupt":
            await self._interrupt(message.get("utteranceUntilInterrupt", ""))
        elif kind == "error":
            log.error("Conversation Relay error: %s", message.get("description"))
        # dtmf and info messages are not used.

    async def _setup(self, message: dict[str, Any]) -> None:
        self.call_sid = message.get("callSid", "")
        self.caller = message.get("from", "")
        self.line = message.get("to", "")
        params = message.get("customParameters") or {}
        if self._require_token and not hmac.compare_digest(
            params.get("token", ""), call_token(self.call_sid)
        ):
            log.warning("Rejected a connection without a valid call token")
            await self._send({"type": "end"})
            return

        history = self._memory.history(self.caller)
        opponent = OPPONENTS.get(params.get("opponent", "")) or choose_opponent(history)
        greeting = params.get("greeting") or greeting_for(opponent, history)
        self.negotiation = Negotiation(opponent)
        self.llm = make_llm(
            build_system_prompt(opponent, greeting, history_line(opponent, history)),
            self.negotiation.tool_specs(),
            self.negotiation.dispatch,
            self.negotiation.state_line,
            speaker=opponent.name,
        )
        self._watchdog = asyncio.create_task(self._time_limit())
        log.info("Call %s: %s vs %s", self.call_sid, self.caller[:5] + "...", opponent.id)

    async def _start_turn(self, text: str) -> None:
        if self._closing:
            return
        await self._cancel_turn()
        self.turns += 1
        self._turn = asyncio.create_task(self._run_turn(text))

    async def _interrupt(self, heard: str) -> None:
        if self._closing:
            return
        await self._cancel_turn()
        if self.llm and heard:
            self.llm.note_interruption(heard)

    async def _cancel_turn(self) -> None:
        if self._turn and not self._turn.done():
            self._turn.cancel()
            await asyncio.gather(self._turn, return_exceptions=True)

    # ------------------------------------------------------------------ a turn
    async def _run_turn(self, text: str) -> None:
        started = time.monotonic()
        first_token_at = None
        said = ""
        trimmed = False
        try:
            async for chunk in self.llm.respond(text):
                chunk = _UNSPEAKABLE.sub("", chunk)
                if not chunk:
                    continue
                if trimmed:
                    continue  # keep draining so any tool calls still run
                if first_token_at is None:
                    first_token_at = time.monotonic() - started
                if len(said.split()) >= MAX_SPOKEN_WORDS:
                    # Past the limit: finish the current sentence, drop the rest.
                    if said.rstrip()[-1:] in ".!?":
                        trimmed = True
                        continue
                    cut = re.search(r"[.!?]", chunk)
                    if cut:
                        chunk, trimmed = chunk[: cut.end()], True
                said += chunk
                await self._send({"type": "text", "token": chunk, "last": False})
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Model failed mid-turn")
            said = said or "Hm? The line crackled. Say that again."
            await self._send({"type": "text", "token": said, "last": False})
        if not said.strip():
            said = "Say that again?"
            await self._send({"type": "text", "token": said, "last": False})
        await self._send({"type": "text", "token": "", "last": True})
        # One line per turn showing where the time went. "first word" is what
        # the caller feels; model_first_output lists each model call's delay.
        log.info(
            "turn %d | first word %.2fs | total %.2fs | %d words%s | %s | caller: %r | reply: %r",
            self.turns, first_token_at or 0, time.monotonic() - started,
            len(said.split()), " (trimmed)" if trimmed else "",
            getattr(self.llm, "timing", {}) or "-", text, said.strip(),
        )

        over_limit = self.turns >= config.MAX_TURNS
        if over_limit and self.negotiation.is_open:
            self.negotiation.end_call("turn_limit")
        if not self.negotiation.is_open and not self._closing:
            # Wrap-up runs as its own task so a late interruption cannot cancel it.
            self._closing = True
            self._ending = asyncio.create_task(self._wrap_up(said))

    # ------------------------------------------------------------------ ending
    async def _wrap_up(self, last_line: str = "") -> None:
        """Parting line in character, scorecard by text, then hang up."""
        epilogue = self.negotiation.epilogue()
        await self._send(
            {"type": "text", "token": epilogue, "last": True, "interruptible": False}
        )
        await self._finalize()
        # Give the speech time to play before returning the call to Twilio.
        words = len((last_line + " " + epilogue).split())
        await speech_pause(words / 2.7 + 1.0)
        await self._send({"type": "end"})

    async def _finalize(self) -> None:
        """Record the round and send the scorecard. Safe to call twice."""
        if self._finalized or self.negotiation is None:
            return
        self._finalized = True
        if self.turns == 0:
            return  # hung up before saying anything; not a round
        card = self.negotiation.scorecard()
        self._memory.record(self.caller, self.call_sid, card, self.negotiation.events)
        after = self._memory.history(self.caller)
        self.scorecard = card
        self.sms_body = card.to_sms(next_step_line(self.negotiation.opp, after))
        self._memory.save_scorecard_text(self.call_sid, self.sms_body)
        await sms.send_scorecard(self.caller, self.line, self.sms_body)

    async def _time_limit(self) -> None:
        await asyncio.sleep(config.MAX_CALL_SECONDS)
        if self.negotiation and self.negotiation.is_open and not self._closing:
            log.info("Call %s hit the time limit", self.call_sid)
            self._closing = True
            await self._cancel_turn()
            self.negotiation.end_call("time_limit")
            self._ending = asyncio.create_task(self._wrap_up())

    async def close(self) -> None:
        """The WebSocket closed: the caller hung up, or we ended the call."""
        current = asyncio.current_task()
        for task in (self._turn, self._watchdog, self._ending):
            if task and task is not current and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        if self.negotiation and self.negotiation.is_open:
            self.negotiation.end_call("hung_up")
        await self._finalize()

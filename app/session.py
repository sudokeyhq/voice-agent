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

from openinference.instrumentation import using_session
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

from . import config, live, sms, tracing
from .engine import Negotiation
from .llm import build_system_prompt, make_llm
from .memory import Memory, caller_key, choose_opponent, greeting_for, next_step_line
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


def call_token(call_sid: str, caller: str) -> str:
    """Proof that a WebSocket connection was started by our own TwiML.

    It covers the caller's number as well as the call, so a token issued for
    one call cannot be replayed with someone else's number in the setup message.
    """
    message = f"{call_sid}\n{caller}".encode()
    return hmac.new(config.SECRET_KEY.encode(), message, hashlib.sha256).hexdigest()[:32]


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
    def __init__(
        self, send: Send, memory: Memory, require_token: bool = True, live_hub: live.LiveHub | None = None
    ):
        self._send = send
        self._live = live_hub or live.hub
        self._published = 0  # engine events already sent to the live view
        self._price_seen = 0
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
        self._warming: asyncio.Task | None = None
        self._finalized = False
        self._texted = False
        self._coach_line = ""  # the debrief, while it waits to be spoken in the coach's voice
        self._next_line = ""  # what calling back gets you, once the round is scored
        self._closing = False
        self._spoken = ""  # what the current turn has sent so far
        self._deadline = 0.0  # monotonic time the call is ended at
        # Tracing (app/tracing.py): one span for the call, one per turn.
        self._call_span: trace.Span | None = None
        self._call_ctx = None
        self._started_at = 0.0
        self._interruptions = 0
        self._heard: str | None = None  # set by an interruption, read by the turn it cut off
        self._turn_stats: dict[str, Any] = {}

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
            if self._coach_line:
                # Most likely the coach's voice was refused: say it in the call's own voice.
                line, self._coach_line = self._coach_line, ""
                await self._send({"type": "text", "token": line, "last": True, "interruptible": False})
        # dtmf and info messages are not used.

    async def _setup(self, message: dict[str, Any]) -> None:
        self.call_sid = message.get("callSid", "")
        self.caller = message.get("from", "")
        self.line = message.get("to", "")
        params = message.get("customParameters") or {}
        if self._require_token and not hmac.compare_digest(
            params.get("token", ""), call_token(self.call_sid, self.caller)
        ):
            log.warning("Rejected a connection without a valid call token")
            await self._send({"type": "end"})
            return

        history = self._memory.history(self.caller)
        opponent = OPPONENTS.get(params.get("opponent", "")) or choose_opponent(history)
        greeting = params.get("greeting") or greeting_for(opponent, history)
        self.negotiation = Negotiation(opponent)
        self._price_seen = self.negotiation.standing
        self.llm = make_llm(
            build_system_prompt(opponent, greeting, history_line(opponent, history)),
            self.negotiation.tool_specs(),
            self._dispatch,
            self.negotiation.state_line,
            speaker=opponent.name,
        )
        self._start_call_span(opponent, greeting)
        if config.PREWARM_CACHE and hasattr(self.llm, "warm"):
            # Runs while Twilio speaks the greeting, before the caller can answer.
            # Started inside the call's trace, so its request shows under the call.
            with trace.use_span(self._call_span, end_on_exit=False):
                self._warming = asyncio.create_task(self.llm.warm())
        self._deadline = time.monotonic() + config.MAX_CALL_SECONDS
        self._watchdog = asyncio.create_task(self._time_limit())
        self._publish()
        log.info("Call %s: %s vs %s", self.call_sid, self.caller[:5] + "...", opponent.id)

    # ----------------------------------------------------------------- tracing
    def _start_call_span(self, opponent, greeting: str) -> None:
        self._started_at = time.monotonic()
        self._call_span = tracing.tracer.start_span("call", attributes=tracing.clean({
            tracing.KIND: "AGENT",
            tracing.SESSION: self.call_sid,
            tracing.USER: caller_key(self.caller) if self.caller else None,
            tracing.INPUT: greeting,
            "haggle.persona": opponent.id,
            "haggle.category": opponent.category,
            "haggle.channel": "browser" if self.caller.startswith("client:") else "phone",
            "haggle.open_price": opponent.open_price,
            "haggle.connect_s": tracing.connect_seconds(self.call_sid),
            "haggle.llm_provider": config.LLM_PROVIDER,
        }))
        self._call_ctx = trace.set_span_in_context(self._call_span)

    def _end_call_span(self) -> None:
        span, self._call_span = self._call_span, None
        if span is None:
            return
        n = self.negotiation
        card = self.scorecard
        warm = getattr(self.llm, "warmup", None) or {}
        span.set_attributes(tracing.clean({
            tracing.OUTPUT: self.sms_body or None,
            "haggle.status": n.status,
            "haggle.end_reason": n.end_reason or None,
            "haggle.final_price": n.final,
            "haggle.score": card.total if card else None,
            "haggle.score_label": card.label if card else None,
            "haggle.turns": self.turns,
            "haggle.interruptions": self._interruptions,
            "haggle.interests_found": len(n.discovered),
            "haggle.tactics_used": ",".join(n.tactics_used) or None,
            "haggle.call_s": round(time.monotonic() - self._started_at, 1),
            "haggle.warmup_s": warm.get("seconds"),
        }))
        span.end()

    # --------------------------------------------------------------- live view
    def _dispatch(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Run the model's tool call, then show the browser page what changed."""
        with tracing.tracer.start_as_current_span(name, attributes={
            tracing.KIND: "TOOL", tracing.TOOL_NAME: name, tracing.INPUT: tracing.as_json(args),
        }) as span:
            result = self.negotiation.dispatch(name, args)
            span.set_attributes(tracing.clean({
                tracing.OUTPUT: tracing.as_json(result),
                "haggle.decision": result.get("decision"),
                "haggle.standing": self.negotiation.standing,
            }))
        self._publish()
        return result

    def _publish(self, ended: bool = False) -> None:
        if self.negotiation is None or not self.call_sid:
            return
        events = self.negotiation.events[self._published:]
        self._published = len(self.negotiation.events)
        state = self.negotiation.snapshot()
        # Once the warning is out, the page counts down to the time limit.
        state["seconds_left"] = (
            max(0, round(self._deadline - time.monotonic()))
            if self.negotiation.time_short and self.negotiation.is_open else None
        )
        if self.scorecard is not None:
            # The round is over: now the page may show what was possible.
            card = self.scorecard
            state["reveal"] = {"floor": card.best_floor, "score": card.total, "label": card.label}
        found = live.moments(events, self.negotiation.opp, self._price_seen, state["price"])
        self._price_seen = state["price"]
        self._live.publish(self.call_sid, state, found, ended=ended)

    async def _start_turn(self, text: str) -> None:
        if self._closing:
            return
        await self._cancel_turn()
        if self._closing:
            return  # the turn we just cut off had already closed the deal
        self.turns += 1
        # Logged now as well as at the end of the turn: a turn the caller
        # talks over never reaches its end-of-turn log line.
        log.info("turn %d | caller: %r", self.turns, text)
        self._turn = asyncio.create_task(self._run_turn(text))

    async def _interrupt(self, heard: str) -> None:
        if self._closing:
            return
        self._heard = heard
        await self._cancel_turn()
        self._heard = None
        if self.llm and heard:
            self.llm.note_interruption(heard)

    async def _cancel_turn(self) -> None:
        if self._turn and not self._turn.done():
            self._turn.cancel()
            await asyncio.gather(self._turn, return_exceptions=True)

    # ------------------------------------------------------------------ a turn
    async def _run_turn(self, text: str) -> None:
        self._turn_stats = {}
        with tracing.tracer.start_as_current_span(
            "turn", context=self._call_ctx, record_exception=False, set_status_on_exception=False,
            attributes={tracing.KIND: "CHAIN", tracing.SESSION: self.call_sid,
                        tracing.INPUT: text, "haggle.turn": self.turns},
        ) as span, using_session(self.call_sid):  # tags Claude's spans with the call
            cut_off = False
            try:
                await self._speak_turn(text, time.monotonic())
            except asyncio.CancelledError:
                # The caller talked over us (or said something new before we spoke).
                cut_off = True
                self._interruptions += 1
                raise
            finally:
                # What the caller heard: all of it, or up to where they cut in.
                self.negotiation.note_spoken(self._heard if cut_off and self._heard else self._spoken)
                self._record_turn(span, cut_off)
                # Runs even when the caller cut in: if the engine closed the round
                # during this turn, the call must still be wrapped up, or it stays
                # open in silence (the time limit only watches open rounds).
                self._after_turn(self._spoken)

    def _record_turn(self, span: trace.Span, cut_off: bool) -> None:
        stats = self._turn_stats
        n = self.negotiation
        span.set_attributes(tracing.clean({
            tracing.OUTPUT: self._spoken.strip() or None,
            "haggle.first_word_s": stats.get("first_word_s"),
            "haggle.total_s": stats.get("total_s"),
            "haggle.words": len(self._spoken.split()),
            "haggle.trimmed": stats.get("trimmed"),
            "haggle.model_error": stats.get("error", False),
            "haggle.interrupted": cut_off,
            # What the caller heard before cutting in; None if a new prompt replaced the turn.
            "haggle.heard": self._heard if cut_off else None,
            "haggle.standing": n.standing,
            "haggle.status": n.status,
            "haggle.pending_deal": n.pending_deal,
            "haggle.model_calls": (getattr(self.llm, "timing", {}) or {}).get("model_calls"),
        }))
        if stats.get("error"):
            span.set_status(Status(StatusCode.ERROR, "model failed mid-turn"))

    async def _speak_turn(self, text: str, started: float) -> None:
        first_token_at = None
        said = ""
        trimmed = False
        self._spoken = ""
        self.negotiation.begin_turn()
        try:
            async for chunk in self.llm.respond(text):
                chunk = _UNSPEAKABLE.sub("", chunk)
                if not chunk:
                    continue
                if trimmed:
                    continue  # keep draining so any tool calls still run
                if first_token_at is None:
                    first_token_at = time.monotonic() - started
                    self._turn_stats["first_word_s"] = round(first_token_at, 3)
                if len(said.split()) >= MAX_SPOKEN_WORDS:
                    # Past the limit: finish the current sentence, drop the rest.
                    if said.rstrip()[-1:] in ".!?":
                        trimmed = True
                        continue
                    cut = re.search(r"[.!?]", chunk)
                    if cut:
                        chunk, trimmed = chunk[: cut.end()], True
                said += chunk
                self._spoken = said
                await self._send({"type": "text", "token": chunk, "last": False})
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Model failed mid-turn")
            self._turn_stats["error"] = True
            said = said or "Hm? The line crackled. Say that again."
            await self._send({"type": "text", "token": said, "last": False})
        if not said.strip():
            said = "Say that again?"
            await self._send({"type": "text", "token": said, "last": False})
        await self._send({"type": "text", "token": "", "last": True})
        self._turn_stats.update(total_s=round(time.monotonic() - started, 3), trimmed=trimmed)
        # One line per turn showing where the time went. "first word" is what
        # the caller feels; model_first_output lists each model call's delay.
        log.info(
            "turn %d | first word %.2fs | total %.2fs | %d words%s | %s | caller: %r | reply: %r",
            self.turns, first_token_at or 0, time.monotonic() - started,
            len(said.split()), " (trimmed)" if trimmed else "",
            getattr(self.llm, "timing", {}) or "-", text, said.strip(),
        )
        self._spoken = said

    def _after_turn(self, said: str) -> None:
        """End the round if it is over: by deal, walk-out or the turn limit."""
        if self._closing:
            return
        if self.turns >= config.MAX_TURNS and self.negotiation.is_open:
            self.negotiation.end_call("turn_limit")
            self._publish()
        if not self.negotiation.is_open:
            # Wrap-up runs as its own task so a late interruption cannot cancel it.
            self._closing = True
            self._ending = asyncio.create_task(self._wrap_up(said))

    # ------------------------------------------------------------------ ending
    async def _wrap_up(self, last_line: str = "") -> None:
        """Parting line in character, scorecard by text, then hang up."""
        closing = self.negotiation.epilogue()
        self._record()
        await self._send(
            {"type": "text", "token": closing, "last": True, "interruptible": False}
        )
        debrief = self._debrief()
        if debrief:
            message = {"type": "text", "token": debrief, "last": True, "interruptible": False}
            if config.coach_has_voice():
                message["lang"] = config.COACH_LANGUAGE  # said in the coach's voice
                self._coach_line = debrief
            await self._send(message)
        await self._finalize()
        # Give the speech time to play before returning the call to Twilio.
        words = len(" ".join((last_line, closing, debrief)).split())
        await speech_pause(words / 2.7 + 1.0)
        await self._send({"type": "end"})

    def _record(self) -> None:
        """Score the round and remember it. Safe to call twice."""
        if self._finalized or self.negotiation is None:
            return
        self._finalized = True
        if self.turns == 0:
            return  # hung up before saying anything; not a round
        card = self.negotiation.scorecard()
        self._memory.record(self.caller, self.call_sid, card, self.negotiation.events)
        after = self._memory.history(self.caller)
        self.scorecard = card
        self._publish()  # reveals the floor and score on the page
        self._next_line = next_step_line(self.negotiation.opp, after)
        self.sms_body = card.to_sms(self._next_line)
        # The page has room for the tactics used on the caller; the text message does not.
        page = "\n\n".join(x for x in (self.sms_body, card.tactics_text()) if x)
        self._memory.save_scorecard_text(self.call_sid, page)

    async def _finalize(self) -> None:
        """Record the round and text the scorecard, once."""
        self._record()
        if self.sms_body and not self._texted:
            self._texted = True
            await sms.send_scorecard(self.caller, self.line, self.sms_body)

    def _debrief(self) -> str:
        """The coach's spoken debrief, after the character has said goodbye.

        Everyone hears it: phone callers often get no text (SMS needs a
        registered sender for US numbers), and on the page it is the friendly
        voice that explains the card.
        """
        if not config.COACH_ENABLED or self.scorecard is None:
            return ""
        return self.scorecard.debrief(config.COACH_NAME, self._next_line)

    async def _time_limit(self) -> None:
        warning = config.CALL_WARNING_SECONDS
        if 0 < warning < config.MAX_CALL_SECONDS:
            await asyncio.sleep(config.MAX_CALL_SECONDS - warning)
            # The character says so on its next line (the state line tells it),
            # and the browser page starts a countdown.
            if self.negotiation and self.negotiation.is_open and not self._closing:
                log.info("Call %s: %ds left, warning the character", self.call_sid, warning)
                self.negotiation.warn_time()
                self._publish()
        await asyncio.sleep(max(0.0, self._deadline - time.monotonic()))
        # Ends the call whatever the round's state, so no call can outlive this.
        if self.negotiation and not self._closing:
            log.info("Call %s hit the time limit", self.call_sid)
            self._closing = True
            await self._cancel_turn()
            self.negotiation.end_call("time_limit")  # no-op if already closed
            self._publish()
            self._ending = asyncio.create_task(self._wrap_up())

    async def close(self) -> None:
        """The WebSocket closed: the caller hung up, or we ended the call."""
        self._closing = True  # nothing may start a wrap-up on a closed socket
        current = asyncio.current_task()
        for task in (self._turn, self._watchdog, self._ending, self._warming):
            if task and task is not current and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        if self.negotiation and self.negotiation.is_open:
            self.negotiation.end_call("hung_up")
        await self._finalize()
        self._publish(ended=True)
        self._end_call_span()

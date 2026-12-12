"""The live view: each call's negotiation, pushed to the browser page as it happens.

A CallSession publishes the engine's state and the moments that changed it
(an offer, a price drop, a hidden interest found). The page follows one call
over Server-Sent Events at GET /live?call=CA...

Everything runs on the server's single event loop, so no locks are needed.
"""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

from .opponents import Opponent
from .playbooks import playbook

MAX_MOMENTS = 40  # kept per call, so a page that joins late sees the story so far


@dataclass
class _Channel:
    state: dict[str, Any] | None = None
    moments: list[dict[str, str]] = field(default_factory=list)
    queues: set[asyncio.Queue] = field(default_factory=set)
    ended: bool = False
    created: float = field(default_factory=time.monotonic)
    updated: float = field(default_factory=time.monotonic)


class LiveHub:
    def __init__(self, max_channels: int = 500, keep_seconds: float = 600, max_age: float = 3600):
        self._channels: OrderedDict[str, _Channel] = OrderedDict()
        self._max_channels = max_channels
        self._keep_seconds = keep_seconds  # an idle channel is dropped after this
        self._max_age = max_age  # and any channel after this, watched or not

    def _prune(self) -> None:
        now = time.monotonic()
        for sid, ch in list(self._channels.items()):
            idle = not ch.queues and now - ch.updated > self._keep_seconds
            if idle or now - ch.created > self._max_age:
                del self._channels[sid]

    def _channel(self, call_sid: str) -> _Channel | None:
        self._prune()
        ch = self._channels.get(call_sid)
        if ch is not None:
            return ch
        if len(self._channels) >= self._max_channels:
            unwatched = next((sid for sid, c in self._channels.items() if not c.queues), None)
            if unwatched is None:
                return None
            del self._channels[unwatched]
        ch = self._channels[call_sid] = _Channel()
        return ch

    def publish(
        self, call_sid: str, state: dict[str, Any], moments: list[dict[str, str]] = (), ended: bool = False
    ) -> None:
        ch = self._channel(call_sid)
        if ch is None:
            return
        ch.state = state
        ch.moments.extend(moments)
        del ch.moments[:-MAX_MOMENTS]
        ch.ended = ch.ended or ended
        ch.updated = time.monotonic()
        message = {"state": state, "moments": list(moments), "ended": ch.ended}
        for queue in ch.queues:
            queue.put_nowait(message)

    def subscribe(self, call_sid: str, keepalive: float = 15.0) -> AsyncIterator[dict | None] | None:
        """Messages for one call: the story so far, then each update.

        Yields None every `keepalive` seconds of quiet, so the caller can send
        a heartbeat. Returns None if the hub is full.
        """
        ch = self._channel(call_sid)
        if ch is None:
            return None
        queue: asyncio.Queue = asyncio.Queue()
        if ch.state is not None:
            queue.put_nowait({"state": ch.state, "moments": list(ch.moments), "ended": ch.ended})
        ch.queues.add(queue)
        return self._follow(ch, queue, keepalive)

    async def _follow(self, ch: _Channel, queue: asyncio.Queue, keepalive: float) -> AsyncIterator[dict | None]:
        try:
            while True:
                try:
                    message = await asyncio.wait_for(queue.get(), keepalive)
                except asyncio.TimeoutError:
                    yield None
                    continue
                yield message
                if message["ended"]:
                    return
        finally:
            ch.queues.discard(queue)
            ch.updated = time.monotonic()


hub = LiveHub()


# ------------------------------------------------------------------ moments
_MOVES = {
    "asked_open_question": ("good", "You asked what is behind the price"),
    "gave_reason": ("good", "You backed your number with a reason"),
    "showed_empathy": ("good", "You acknowledged their side"),
    "threatened_walk_away": ("move", "You threatened to walk away"),
    "hedged_or_apologised": ("warn", "You softened your own offer"),
    "was_rude": ("warn", "That was rude: the mood drops"),
}
_ENDINGS = {
    "caller_left": "You walked away",
    "caller_said_goodbye": "You said goodbye",
    "opponent_walked_out": "{name} ended the haggle",
    "hung_up": "The call ended",
    "time_limit": "Out of time",
    "turn_limit": "Out of turns",
}


def _tactic(opp: Opponent, tactic_id: str):
    return next((t for t in playbook(opp.category) if t.id == tactic_id), None)


def moments(events: list[dict[str, Any]], opp: Opponent, price_before: int, price_now: int) -> list[dict[str, str]]:
    """Turn new engine events into short lines for the page.

    kind is one of: offer, drop, found, good, move, warn, deal, end, tactic.
    """
    name = opp.name
    out: list[dict[str, str]] = []
    for event in events:
        kind = event["kind"]
        if kind == "caller_offer":
            out.append({"kind": "offer", "text": f"You offered {event['amount']}"})
        elif kind == "reread_number":
            heard = f"{event['heard']:g}"
            out.append({"kind": "move", "text": f"Heard \u201c{heard}\u201d, took it as {event['amount']}"})
        elif kind == "confirm_number":
            out.append({"kind": "move", "text": f"{name} did not trust “{event['amount']}” and asked again"})
        elif kind == "bid_against_self":
            out.append({"kind": "warn", "text": f"You raised your own offer while {name} stood still"})
        elif kind == "absurd_offer":
            out.append({"kind": "warn", "text": f"{name} took that as an insult"})
        elif kind == "move" and event.get("move") in _MOVES:
            tone, text = _MOVES[event["move"]]
            out.append({"kind": tone, "text": text})
        elif kind == "discovered":
            interest = opp.interest(event["interest"])
            if interest:
                out.append({"kind": "found", "text": f"Hidden interest found: {interest.label}"})
        elif kind == "trade":
            interest = opp.interest(event["interest"])
            if interest:
                out.append({"kind": "found", "text": f"Trade accepted: {interest.trade}"})
        elif kind == "unclear":
            out.append({"kind": "move", "text": f"{name} did not catch that and asked again"})
        elif kind == "deal_proposed":
            out.append({"kind": "offer", "text": f"{name} would take {event['price']}: waiting for your yes"})
        elif kind == "deal_declined":
            out.append({"kind": "move", "text": f"Not agreed at {event['price']}: the haggle goes on"})
        elif kind == "deal":
            out.append({"kind": "deal", "text": f"Deal at {event['price']}"})
        elif kind == "past_their_figure":
            beyond = "asked for less than" if opp.sign < 0 else "offered more than"
            out.append({"kind": "warn", "text": f"You {beyond} {name}'s own {event['standing']}"})
        elif kind == "tactic":
            tactic = _tactic(opp, event["tactic"])
            if tactic:
                out.append({"kind": "tactic", "text": (
                    f"{name} used a tactic: {tactic.name}. Beat it: {tactic.counter}")})
        elif kind == "time_warning":
            out.append({"kind": "warn", "text": f"About a minute left: {name} wants an answer"})
        elif kind == "ended":
            text = _ENDINGS.get(event.get("reason", ""), "The round is over")
            out.append({"kind": "end", "text": text.format(name=name)})
    if opp.sign * price_now < opp.sign * price_before:
        # Before the deal line, if there is one: the move is what led to it.
        verb = "comes down to" if opp.sign > 0 else "goes up to"
        drop = {"kind": "drop", "text": f"{name} {verb} {price_now}"}
        at = next((i for i, m in enumerate(out) if m["kind"] in ("deal", "end")), len(out))
        out.insert(at, drop)
    return out

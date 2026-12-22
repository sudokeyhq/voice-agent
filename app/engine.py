"""The negotiation engine: the server owns the truth.

The language model plays the character but cannot move the price. It reports
what the caller did through three tools, and this engine decides what the
opponent is allowed to do next. Every decision is deterministic and logged,
which is what makes the scorecard trustworthy.

Two directions are supported. A seller (merchant, landlord) wants a HIGH
number and the caller a LOW one; an employer offering a salary is the
reverse. The rules are identical either way: every comparison is made on
`sign * amount`, where sign is +1 for a seller and -1 for an employer, so
"better for the opponent" always means "larger".
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Any

from .opponents import Opponent
from .playbooks import playbook

MAX_CONCESSIONS = 6
MOVES = (
    "asked_open_question",
    "offered_trade",
    "gave_reason",
    "threatened_walk_away",
    "hedged_or_apologised",
    "showed_empathy",
    "was_rude",
)


class Negotiation:
    def __init__(self, opponent: Opponent):
        self.opp = opponent
        self._s = opponent.sign
        self._noun = opponent.noun
        # Which way the opponent must never go: a seller lower, an employer higher.
        self._beyond = "lower" if self._s > 0 else "higher"
        self.standing = opponent.open_price  # opponent's current figure
        self.caller_last: int | None = None
        self.first_offer: int | None = None
        self.mood = opponent.start_mood
        self.time_short = False  # the call is about to hit its time limit
        self.past_their_figure = False  # the caller went beyond the opponent's own figure
        self.status = "open"  # open | deal | no_deal
        self.end_reason = ""
        self.final: int | None = None
        self.discovered: list[str] = []
        self.traded: list[str] = []
        self.events: list[dict[str, Any]] = []
        self.concessions = 0
        self.walk_threats = 0
        self.hedges = 0
        self.hedge_quote = ""  # the caller's own words, for the scorecard
        self.reasons = 0
        self.open_questions = 0
        self.bid_against_self = 0
        self.absurd_offers = 0
        # A concession is full-size only if the caller did something new
        # since the last one. Repeating a number earns half.
        self._fresh_move = True
        self._hedge_penalty = False
        self._reason_bonus = False
        self._moved_since_caller_offer = True
        self._unconfirmed: int | None = None
        # Caller turns, counted when the call session says one has begun. A
        # number is only confirmed by the caller saying it in a later turn:
        # seen with the real model, it sent the same number twice in one turn,
        # which passed the check without the caller repeating anything.
        self._turn = 0
        self._unconfirmed_turn = 0
        # A price both sides seem to agree on, waiting for the caller's clear
        # yes. Nothing is agreed until then: speech recognition can turn
        # "a hundred and ten?" into "A $110." and the model can take it as yes.
        self.pending_deal: int | None = None
        # Playbook tactics the character used, in order, for the caller's scorecard.
        self.tactics_used: list[str] = []
        # What the character actually said when it first used each tactic, so
        # the scorecard can show the trick in the caller's own call.
        self.tactic_lines: dict[str, str] = {}
        self._tactic_turn = -1  # the caller turn the last tactic was used on
        self._turn_start = 0  # index into events where this caller turn began
        self._last_decision: tuple[int, str, bool] = (0, "", False)  # turn, decision, final
        # Every result in one caller turn must agree. The figure the latest
        # result named, and the turn a deal was last proposed in.
        self._turn_figure: int | None = None
        self._proposed_turn = -1
        # The caller's last number was just agreeing to ours, not a figure of their own.
        self._caller_took_ours = False

    # ------------------------------------------------------------------ helpers
    @property
    def limit(self) -> int:
        """The furthest the opponent will go right now."""
        return self.opp.reserve_price - self._s * sum(
            self.opp.interest(t).value for t in self.traded
        )

    @property
    def is_open(self) -> bool:
        return self.status == "open"

    def _log(self, kind: str, **data: Any) -> None:
        self.events.append({"t": round(time.time(), 2), "kind": kind, **data})

    def _round_up(self, price: float) -> int:
        """Round to a speakable figure, in the opponent's favour."""
        unit = self.opp.round_to
        return self._s * int(math.ceil(self._s * price / unit) * unit)

    def _next_standing(self) -> int:
        """Where the opponent's price goes if they concede once more."""
        s = self._s
        span = s * (self.opp.open_price - self.limit)
        step = 0.35 * span * (0.6**self.concessions)
        if not self._fresh_move:
            step *= 0.5
        if self._hedge_penalty:
            step *= 0.5
        if self._reason_bonus:
            step *= 1.25
        step = max(step, self.opp.round_to)
        if self.concessions >= MAX_CONCESSIONS:
            return self.standing
        target = self._round_up(self.standing - s * step)
        return target if s * target > s * self.limit else self.limit

    def _concede_to(self, price: int) -> None:
        if self._s * price < self._s * self.standing:
            self.standing = price
            self.concessions += 1
            self._moved_since_caller_offer = True
        self._fresh_move = False
        self._hedge_penalty = False
        self._reason_bonus = False

    def _mood_word(self) -> str:
        if self.mood >= 70:
            return "warm, enjoying this"
        if self.mood >= 40:
            return "businesslike"
        if self.mood >= 15:
            return "irritated"
        return "one remark away from ending the conversation"

    def _propose(self, price: int, note: str = "") -> dict[str, Any]:
        """The opponent would accept this price; the caller must say yes first."""
        self.pending_deal = price
        self._proposed_turn = self._turn
        self._log("deal_proposed", price=price)
        return {
            "decision": "confirm_deal",
            "price": price,
            "instruction": (
                f"You would accept {price} {self.opp.unit}, but nothing is agreed "
                "until they say yes. Speech recognition may have misheard their "
                "number, so in character say the figure back in full and clearly, "
                "and ask plainly whether you have a deal. Do not say it is done."
                + (f" {note}" if note else "")
            ),
        }

    def _deal(self, price: int) -> dict[str, Any]:
        self.status = "deal"
        self.final = price
        self.pending_deal = None
        self._log("deal", price=price)
        return {
            "decision": "deal",
            "price": price,
            "instruction": (
                f"The deal is done at {price} {self.opp.unit}. Agree out loud "
                "in one short sentence, in character. Do not negotiate further."
            ),
        }

    def _counter(self, note: str = "") -> dict[str, Any]:
        at_limit = (
            self._s * self.standing <= self._s * self.limit
            or self.concessions >= MAX_CONCESSIONS
        )
        self._last_decision = (self._turn, "counter", at_limit)
        return {
            "decision": "counter",
            "your_price": self.standing,
            "is_final_price": at_limit,
            "mood": self._mood_word(),
            "instruction": (
                f"Your new {self._noun} is {self.standing} {self.opp.unit}. Give it in "
                f"your own words, in character; never go {self._beyond}."
                + (f" It is your last {self._noun}; make that plain." if at_limit else "")
                + (f" {note}" if note else "")
            ),
        }

    def _reaches_caller(self, price: int) -> bool:
        """Would this figure be as good for the caller as the number they asked for, or better?

        Only a figure of the caller's own counts: a caller who just agreed to our
        price and then offers a trade still earns a better price for it.
        """
        return (
            self.caller_last is not None
            and not self._caller_took_ours
            and self._s * price <= self._s * self.caller_last
        )

    def _meet_caller(self, note: str) -> dict[str, Any]:
        """Settle at the caller's own number: never give them more than they asked."""
        price = self.caller_last
        self._concede_to(price)
        return self._propose(price, (
            f"{note} Their own {self._noun} of {price} now works for you. Never offer "
            "more than they asked for."
        ))

    def _proposed_now(self) -> bool:
        """A deal was proposed earlier in this same turn and still waits for a yes."""
        return self.pending_deal is not None and self._proposed_turn == self._turn

    def _hold(self, note: str) -> dict[str, Any]:
        self._last_decision = (self._turn, "hold", False)
        if self._proposed_now():
            # Seen in the evals: "would take 600" then "unchanged at 650" in one
            # turn, and the character read the contradiction aloud.
            return {
                "decision": "hold",
                "your_price": self.pending_deal,
                "mood": self._mood_word(),
                "instruction": (
                    f"You are still ready to agree at {self.pending_deal} {self.opp.unit}, "
                    f"waiting for their plain yes. {note}"
                ),
            }
        return {
            "decision": "hold",
            "your_price": self.standing,
            "mood": self._mood_word(),
            "instruction": (
                f"Your {self._noun} is unchanged at {self.standing} {self.opp.unit}; "
                f"go no {self._beyond}, and do not recite the figure unless asked. {note}"
            ),
        }

    def _closed(self) -> dict[str, Any]:
        return {
            "decision": "closed",
            "instruction": "The negotiation is over. Say goodbye in character.",
        }

    # -------------------------------------------------------------------- tools
    def caller_offer(self, amount: float) -> dict[str, Any]:
        """The caller named a price, or agreed to the opponent's price."""
        if not self.is_open:
            return self._closed()
        try:
            amount = float(amount)
        except (TypeError, ValueError):
            return self._hold("You did not catch the number. Ask them to repeat it.")
        amount = self._reread(amount)
        amount = int(round(amount))
        if self.pending_deal is not None and amount != self.pending_deal:
            already = self.events and self.events[-1] == {
                **self.events[-1], "kind": "deal_declined", "price": self.pending_deal
            }
            if not already:  # "No, wait. Ninety." is one decline, not two
                self._log("deal_declined", price=self.pending_deal)
            self.pending_deal = None  # a different number: back to haggling
        if self.pending_deal is not None:
            if amount == self.pending_deal:
                # Saying the figure back ("a hundred and ten?") is not a yes.
                # Only answer_deal(accepted=true) closes a deal.
                return {
                    "decision": "confirm_deal",
                    "price": amount,
                    "instruction": (
                        f"They repeated {amount} but did not clearly say yes. "
                        "Ask them, in character, for a plain yes or no."
                    ),
                }
        if amount <= 0:
            return self._hold("That was not a serious number. Ask for a real offer.")
        # Speech recognition mangles numbers ("sixteen seventy" -> "$15.70").
        # A figure far outside the range, or one that moves away from the
        # opponent after the caller's own last number, is checked once with
        # the caller before it counts.
        s = self._s
        out_of_range = amount < self.opp.sane_min or (
            self.opp.sane_max and amount > self.opp.sane_max
        )
        backwards = self.caller_last is not None and s * amount < s * self.caller_last
        same_turn = self._turn > 0 and self._unconfirmed_turn == self._turn
        if (out_of_range or backwards) and (self._unconfirmed != amount or same_turn):
            self._unconfirmed = amount
            self._unconfirmed_turn = self._turn
            self._log("confirm_number", amount=amount)
            return {
                "decision": "confirm",
                "your_price": self.standing,
                "instruction": (
                    f"You heard {amount}, which does not fit the conversation, so "
                    "you probably misheard. It does not count yet. Ask them, in "
                    "character, to say their number once more."
                ),
            }
        self._unconfirmed = None

        gave_ground = self.caller_last is not None and s * amount > s * self.caller_last
        if gave_ground and not self._moved_since_caller_offer:
            self.bid_against_self += 1
            self._log("bid_against_self", amount=amount, previous=self.caller_last)
        if gave_ground:
            self._fresh_move = True  # the caller gave ground; reciprocity applies
        if self.first_offer is None:
            self.first_offer = amount
        self._log("caller_offer", amount=amount, standing=self.standing)
        self.caller_last = amount
        self._caller_took_ours = amount == self.standing
        self._moved_since_caller_offer = False

        # From here on, larger is better for the opponent whichever way round.
        offer, standing, limit = s * amount, s * self.standing, s * self.limit
        span = max(s * self.opp.open_price - limit, 1)
        if offer > standing:
            # Past the opponent's own figure: less than the employer offered,
            # more than the seller asked. Any real opponent takes that gladly,
            # and the scorecard shows what it cost.
            self.past_their_figure = True
            self._log("past_their_figure", amount=amount, standing=self.standing)
            return self._propose(amount, (
                f"Their number is better for you than your own {self._noun} of "
                f"{self.standing}. Take it gladly. Never point that out, never "
                f"mention {self.standing}, and never improve their number for them."
            ))
        if offer == standing:
            return self._propose(self.standing)

        if offer >= limit:
            # A timid number, nearer the opponent's figure than their limit, is
            # snapped up at once. The parting line then shows what it cost.
            timid = offer >= limit + 0.5 * (standing - limit)
            close_enough = standing - offer <= 0.10 * span
            # Persistence alone is not enough: late in the haggle an in-range
            # number is accepted only if the caller has done something new.
            earned = self.concessions >= 3 and self._fresh_move
            if timid or close_enough or earned:
                return self._propose(amount)
            nxt = max(s * self._next_standing(), offer)
            if nxt >= standing:
                return self._hold(
                    f"You will not move further for nothing. Say this is your last "
                    f"{self._noun}, and hint that the number is not the only thing you care about."
                )
            if nxt - offer <= 0.05 * span:
                return self._propose(amount)
            self._concede_to(s * nxt)
            return self._counter("Their number is in range. Make them work for the rest.")

        # Beyond the limit.
        if offer < limit - self.opp.insult_margin * span:
            self.absurd_offers += 1
            self.mood -= 15
            self._log("absurd_offer", amount=amount)
            if self.mood <= 0:
                return self._walk_out()
            return self._hold("That number is far out of reach. Say so, briefly.")
        nxt = s * self._next_standing()
        if nxt >= standing:
            return self._hold(
                f"You have nothing more to give on the number alone. Say this is your "
                f"last {self._noun}. You may hint that the number is not the only thing you care about."
            )
        self._concede_to(s * nxt)
        return self._counter("Their number is too far from yours to accept.")

    def begin_turn(self) -> None:
        """The caller has spoken again (called by the session, once a turn)."""
        self._turn += 1
        self._turn_start = len(self.events)
        self._turn_figure = None

    def moments(self) -> set[str]:
        """Where the negotiation stands this turn, for choosing a playbook tactic."""
        if self._proposed_now():
            # Agreeing to a figure: no time to argue for another one. Seen in the
            # evals: "top of the band" in the same breath as accepting 82k.
            return {"closing"} | ({"time_short"} if self.time_short else set())
        found: set[str] = set()
        this_turn = [e["kind"] for e in self.events[self._turn_start:]]
        offers = sum(1 for e in self.events if e["kind"] == "caller_offer")
        if self._turn <= 1 or ("caller_offer" in this_turn and offers == this_turn.count("caller_offer")):
            found.add("opening")
        turn, decision, final = self._last_decision
        if turn == self._turn:
            if decision == "hold":
                found.add("holding")
            elif decision == "counter":
                found.add("final" if final else "conceding")
        if self._s * self.standing <= self._s * self.limit or self.concessions >= MAX_CONCESSIONS:
            found.add("final")
        if "absurd_offer" in this_turn:
            found.add("insulted")
        if self.pending_deal is not None:
            found.add("closing")
        if self.time_short:
            found.add("time_short")
        return found

    def use_tactic(self, tactic_id: str) -> dict[str, Any]:
        """The character picked a playbook tactic for this turn's reply."""
        if not self.is_open:
            return self._closed()
        tactics = {t.id: t for t in playbook(self.opp.category)}
        tactic = tactics.get(tactic_id)

        def refuse(why: str) -> dict[str, Any]:
            self._log("tactic_refused", tactic=tactic_id, why=why)
            return {"decision": "no_tactic", "instruction": f"{why} Reply without a tactic."}

        if tactic is None:
            return refuse(f"{tactic_id or 'That'} is not in your playbook.")
        if self._tactic_turn == self._turn:
            return refuse("You already chose a tactic this turn.")
        if self._tactic_turn == self._turn - 1:
            return refuse("You used a tactic on your last reply; vary it.")
        now = self.moments()
        if not now & set(tactic.fits):
            fitting = [t.id for t in tactics.values() if now & set(t.fits)]
            return refuse(
                f"{tactic.name} does not fit this moment ({', '.join(sorted(now)) or 'none'})."
                + (f" These would: {', '.join(fitting)}." if fitting else "")
            )
        self._tactic_turn = self._turn
        self.tactics_used.append(tactic.id)
        self._log("tactic", tactic=tactic.id)
        return {
            "decision": "tactic",
            "tactic": tactic.id,
            "instruction": (
                f"Use \"{tactic.name}\" in your reply, in your own words: {tactic.how} "
                f"For example: \"{tactic.example}\" It shapes how you argue, never the figure: "
                "say no number other than those in your other results. Never name the tactic."
            ),
        }

    def _reread(self, amount: float) -> float:
        """Scale back up a price that speech recognition shrank.

        "Fifteen hundred" often arrives as 15, "$15.70" as 15.7 and "sixteen
        fifty" as 165. For an opponent whose prices are said in hundreds, a
        number that fits the range only once multiplied by 100 or 10 is taken
        as that, and logged so the live view can say so.
        """
        opp = self.opp
        if not opp.spoken_in_hundreds or amount <= 0 or amount >= opp.sane_min:
            return amount
        fits = [
            amount * factor
            for factor in (100, 10)
            if opp.sane_min <= amount * factor <= opp.open_price * 1.25
        ]
        if len(fits) != 1:
            return amount
        self._log("reread_number", heard=amount, amount=int(round(fits[0])))
        return fits[0]

    def note_move(
        self, move: str, trade_id: str | None = None, quote: str | None = None
    ) -> dict[str, Any]:
        """The caller did something other than name a price."""
        if not self.is_open:
            return self._closed()
        if move not in MOVES:
            # Seen on a live call: the model sent note_move with no move at all.
            return {
                "decision": "error",
                "instruction": (
                    "note_move needs a move. Call it again with move set to one of: "
                    + ", ".join(MOVES)
                    + ". If none fits, reply in character without a tool."
                ),
            }
        self._log("move", move=move, trade_id=trade_id)

        if move == "asked_open_question":
            self.open_questions += 1
            self._fresh_move = True
            self.mood = min(100, self.mood + 5)
            for interest in self.opp.interests:
                if interest.id not in self.discovered:
                    self.discovered.append(interest.id)
                    self._log("discovered", interest=interest.id)
                    return {
                        "decision": "reveal",
                        "instruction": (
                            "They asked a good question. Let this slip, in your "
                            f"own words, as a complaint: \"{interest.slip}\" "
                            "Your price has not changed; no need to repeat it."
                        ),
                    }
            return self._hold("You have nothing more to reveal. Answer in character.")

        if move == "offered_trade":
            interest = self.opp.interest(trade_id or "")
            if interest is None or interest.id in self.traded:
                return self._hold(
                    "That offer does nothing for you. Say so, in character."
                )
            self.traded.append(interest.id)
            if interest.id not in self.discovered:
                self.discovered.append(interest.id)
            self._log("trade", interest=interest.id, value=interest.value)
            target = self._round_up(self.standing - self._s * interest.value)
            if self._s * target < self._s * self.limit:
                target = self.limit
            self._fresh_move = True
            self.mood = min(100, self.mood + 10)
            if self._reaches_caller(target):
                # Seen in the evals: asked 85k with a condition, offered 88k back.
                return self._meet_caller(
                    f"They offered {interest.trade}, which you value. Accept that condition gladly."
                )
            self.pending_deal = None  # the price is about to change
            self._concede_to(target)
            return self._counter(
                f"They offered {interest.trade}, which you value. Accept that "
                f"condition gladly and give this better {self._noun} in exchange."
            )

        if move == "gave_reason":
            self.reasons += 1
            self._fresh_move = True
            self._reason_bonus = True
            return self._hold(
                "Their argument has some weight; admit it grudgingly. Ask what "
                "figure they are proposing."
            )

        if move == "threatened_walk_away":
            self.walk_threats += 1
            if self._proposed_now():
                # Already agreeing to their figure: nothing to call them back for.
                return self._hold("They threaten to leave, but you have just agreed to their number.")
            if self.walk_threats == 1 and self._s * self.standing > self._s * self.limit:
                self._fresh_move = True
                nxt = self._next_standing()
                if self._reaches_caller(nxt):
                    return self._meet_caller("They are about to leave.")
                self._concede_to(nxt)
                return self._counter("Call them back before they leave.")
            return self._hold(
                "You have heard this threat already. Let them go if they wish."
            )

        if move == "hedged_or_apologised":
            self.hedges += 1
            if quote and not self.hedge_quote:
                self.hedge_quote = " ".join(str(quote).split())[:40]
            self._hedge_penalty = True
            return self._hold("You sense they are unsure of themselves. Press your advantage.")

        if move == "showed_empathy":
            self.mood = min(100, self.mood + 10)
            self._fresh_move = True
            return self._hold("They understand you. Warm to them slightly.")

        # was_rude
        self.mood -= 25
        if self.mood <= 0:
            return self._walk_out()
        return self._hold("They were rude. Turn colder.")

    def answer_deal(self, accepted: bool, amount: float | None = None) -> dict[str, Any]:
        """The caller answered "do we have a deal?".

        `amount` is any figure they said with their answer. Seen on a live
        call: 120k was misheard as 100000, the character proposed 100000, and
        the caller's reply was taken as a yes. A yes with a different figure
        is not a yes to this deal: it is a new number.
        """
        if not self.is_open:
            return self._closed()
        if self.pending_deal is None:
            if amount is not None:
                return self.caller_offer(amount)
            return self._hold(
                "No deal is waiting for an answer. Respond to what they said."
            )
        if amount is not None:
            try:
                said = int(round(self._reread(float(amount))))
            except (TypeError, ValueError):
                said = None
            if said is not None and said != self.pending_deal:
                return self.caller_offer(said)  # declines the proposal, then haggles
        if accepted:
            return self._deal(self.pending_deal)
        # Not a yes. The offer stays on the table, so a yes later still
        # closes it; a new number from either side replaces it.
        price = self.pending_deal
        self._log("deal_declined", price=price)
        return self._hold(
            f"They have not agreed to {price}. Nothing is settled, but your "
            f"offer of {price} still stands. Ask, in character, what they want to do."
        )

    def ask_to_repeat(self) -> dict[str, Any]:
        """The caller's words did not make sense; nothing is assumed from them."""
        if not self.is_open:
            return self._closed()
        self._log("unclear")
        return {
            "decision": "unclear",
            "your_price": self.standing,
            "instruction": (
                "You could not make sense of what they said, so nothing has "
                "changed. Ask them, in character and briefly, to say it again. "
                "Do not guess at a number."
            ),
        }

    def warn_time(self) -> None:
        """The call is close to its time limit: the character must start closing."""
        if self.is_open and not self.time_short:
            self.time_short = True
            self._log("time_warning")

    def end_call(self, reason: str = "caller_left") -> dict[str, Any]:
        """The caller is leaving without a deal, or said goodbye."""
        if self.is_open:
            self.status = "no_deal"
            self.end_reason = reason
            self.pending_deal = None
            self._log("ended", reason=reason)
        return self._closed()

    def _walk_out(self) -> dict[str, Any]:
        self.status = "no_deal"
        self.pending_deal = None
        self.end_reason = "opponent_walked_out"
        self._log("ended", reason=self.end_reason)
        return {
            "decision": "walk_out",
            "instruction": "You have had enough. End the conversation in one curt sentence.",
        }

    # ------------------------------------------------------------- model-facing
    def dispatch(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Run a tool call from the model. Unknown tools are refused, not guessed."""
        if name == "caller_offer":
            result = self.caller_offer(args.get("amount"))
        elif name == "note_move":
            result = self.note_move(
                str(args.get("move", "")), args.get("trade_id"), args.get("quote")
            )
        elif name == "answer_deal":
            accepted = args.get("accepted")
            if not isinstance(accepted, bool):
                return {
                    "decision": "error",
                    "instruction": "answer_deal needs accepted set to true or false.",
                }
            result = self.answer_deal(accepted, args.get("amount"))
        elif name == "ask_to_repeat":
            result = self.ask_to_repeat()
        elif name == "end_call":
            result = self.end_call(str(args.get("reason", "caller_left")))
        elif name == "use_tactic":
            result = self.use_tactic(str(args.get("tactic", "")))
        elif name == "no_move":
            result = self._closed() if not self.is_open else self._hold(
                "Answer what they said, in character."
            ) if self._proposed_now() else {
                "decision": "chat",
                "your_price": self.standing,
                "mood": self._mood_word(),
                "instruction": (
                    "Nothing has changed. Answer what they said, in character. "
                    "Your price is unchanged; do not offer less."
                ),
            }
        else:
            return {"decision": "error", "instruction": f"No such tool: {name}."}
        if result.get("decision") != "error":
            named = result.get("price", result.get("your_price"))
            if named is not None:
                if self._turn_figure is not None and named != self._turn_figure:
                    result["instruction"] = (
                        f"{result.get('instruction', '')} This replaces the {self._turn_figure} "
                        f"in your earlier result this turn: say only {named}."
                    ).strip()
                self._turn_figure = named
            # Repeated next to every result, where the model heeds it most.
            result["how_to_say_it"] = (
                "One sentence, 18 words at most, in character. Do not repeat "
                "the reaction you already gave."
            )
        return result

    def snapshot(self) -> dict[str, Any]:
        """What the live view on the browser page may show while the round is open.

        Never the limit or the floor: those are revealed only after the round,
        in the scorecard, so the page cannot be used to cheat.
        """
        opp = self.opp
        return {
            "opponent": opp.name,
            "title": opp.title,
            "unit": opp.unit,
            "open": opp.open_price,
            "gauge_end": opp.gauge_end,
            "direction": opp.direction,
            "noun": self._noun,
            "price": self.standing,
            "your_offer": self.caller_last,
            "mood": max(0, min(100, self.mood)),
            "mood_word": self._mood_word(),
            "interests_found": len(set(self.discovered) | set(self.traded)),
            "interests_total": len(opp.interests),
            "status": self.status,
            "final": self.final,
            "pending_deal": self.pending_deal,
        }

    def state_line(self) -> str:
        """A one-line reminder sent with every caller turn."""
        last = "none yet" if self.caller_last is None else str(self.caller_last)
        waiting = (
            f"; you asked if they agree to {self.pending_deal}, waiting for their yes or no"
            if self.pending_deal is not None else ""
        )
        hurry = (
            "; TIME IS NEARLY UP, about a minute left: if you have not said so yet, "
            "tell the caller in character that you have to go very soon, and press "
            "them for their final number"
            if self.time_short and self.is_open else ""
        )
        return (
            f"[state: your {self._noun} {self.standing} {self.opp.unit}; caller's last "
            f"number {last}; your mood: {self._mood_word()}{waiting}{hurry}]"
        )

    def tool_specs(self) -> list[dict[str, Any]]:
        trades = [i.id for i in self.opp.interests]
        trade_help = "; ".join(f"{i.id} = {i.trade}" for i in self.opp.interests)
        return [
            {
                "name": "caller_offer",
                "description": (
                    "Call whenever the caller clearly names a price or agrees to "
                    "your price. The result tells you whether you would take it "
                    "or what your price is now. You may never state a price "
                    "that did not come from a tool result."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "amount": {
                            "type": "number",
                            "description": f"The caller's number in {self.opp.unit}, for exactly what is on the table and nothing more. If they accept your price, pass your price.",
                        }
                    },
                    "required": ["amount"],
                },
            },
            {
                "name": "note_move",
                "description": (
                    "Call when the caller does something other than name a "
                    "price. asked_open_question: asks about you, your "
                    "situation or why the price is what it is. offered_trade: "
                    "commits to a condition instead of money (set trade_id); a "
                    "vague promise does not count. "
                    "gave_reason: gives evidence or a comparison for a lower "
                    "price. threatened_walk_away: says they will leave or go "
                    "elsewhere. hedged_or_apologised: apologises for asking, "
                    "asks permission for their own offer, or softens their "
                    "number with 'sorry', 'if it's okay', 'maybe', 'I feel' "
                    "(set quote). "
                    "showed_empathy: acknowledges your position or feelings. "
                    "was_rude: insults you."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "move": {"type": "string", "enum": list(MOVES)},
                        "trade_id": {
                            "type": "string",
                            "enum": trades,
                            "description": f"Only with offered_trade. {trade_help}.",
                        },
                        "quote": {
                            "type": "string",
                            "description": "Only with hedged_or_apologised: the caller's hedging words, verbatim, six words at most.",
                        },
                    },
                    "required": ["move"],
                },
            },
            {
                "name": "no_move",
                "description": (
                    "Call when nothing the caller said changes the negotiation: "
                    "small talk, an unfinished sentence, a request to repeat, or "
                    "a question about a condition they have not committed to."
                ),
                "parameters": {"type": "object", "properties": {}},
            },
            {
                "name": "ask_to_repeat",
                "description": (
                    "Call when any part of the caller's words, as transcribed, "
                    "makes no sense, or you cannot tell what number or answer "
                    "they mean. Speech recognition garbles words, so a sentence "
                    "with nonsense in it is unreliable even if it contains a "
                    "number: ask, never guess."
                ),
                "parameters": {"type": "object", "properties": {}},
            },
            {
                "name": "answer_deal",
                "description": (
                    "Call only right after you asked whether you have a deal. "
                    "accepted=true only for a clear yes ('yes', 'deal', 'done', "
                    "'agreed'). A no, a hesitation, a question, or repeating the "
                    "number back as a question is accepted=false. If they said "
                    "any figure in their answer, pass it as amount, in full."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "accepted": {"type": "boolean"},
                        "amount": {
                            "type": "number",
                            "description": f"Any figure they said in their answer, in {self.opp.unit}. Leave it out if they said none.",
                        },
                    },
                    "required": ["accepted"],
                },
            },
            {
                "name": "end_call",
                "description": "Call when the caller says goodbye or leaves without a deal.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "reason": {
                            "type": "string",
                            "enum": ["caller_left", "caller_said_goodbye"],
                        }
                    },
                    "required": ["reason"],
                },
            },
        ] + self._tactic_spec()

    def _tactic_spec(self) -> list[dict[str, Any]]:
        tactics = playbook(self.opp.category)
        if not tactics:
            return []
        return [{
            "name": "use_tactic",
            "description": (
                "Optional. Choose one tactic from your playbook for the reply you are about "
                "to give. Call it last, after reporting what the caller did. At most every "
                "other reply, and only where it fits the moment."
            ),
            "parameters": {
                "type": "object",
                "properties": {"tactic": {"type": "string", "enum": [t.id for t in tactics]}},
                "required": ["tactic"],
            },
        }]

    # ---------------------------------------------------------------- scorecard
    def scorecard(self) -> "Scorecard":
        opp = self.opp
        s = self._s
        span = max(s * (opp.open_price - opp.best_floor), 1)
        deal_pct = 0
        if self.status == "deal" and self.final is not None:
            deal_pct = round(100 * min(max(s * (opp.open_price - self.final) / span, 0), 1))

        opening_pts = 0
        if self.first_offer is not None:
            ambition = s * (opp.open_price - self.first_offer) / span
            opening_pts = 15 if ambition >= 1.0 else 10 if ambition >= 0.7 else 5 if ambition >= 0.4 else 0
        found = len(set(self.discovered) | set(self.traded))
        discovery_pts = round(15 * found / max(len(opp.interests), 1))
        discipline_pts = 0 if self.past_their_figure else max(10 - 5 * self.bid_against_self, 0)
        clarity_pts = max(10 - 4 * self.hedges, 0)
        total = round(0.5 * deal_pct + opening_pts + discovery_pts + discipline_pts + clarity_pts)

        notes: list[str] = []
        if self.past_their_figure:
            beyond = "less than they offered" if s < 0 else "more than they asked"
            notes.append(f"- You asked for {beyond}" if s < 0 else f"- You offered {beyond}")
        if self.first_offer is None:
            notes.append("- You never named a number of your own")
        elif opening_pts >= 10:
            notes.append(f"+ Strong first offer ({self.first_offer})")
        else:
            notes.append(f"- Timid first offer ({self.first_offer})")
        notes.append(
            f"{'+' if found else '-'} Found {found} of {len(opp.interests)} hidden interests"
        )
        if self.hedges:
            said = f': "{self.hedge_quote}"' if self.hedge_quote else ""
            notes.append(f"- Hedged {self.hedges}x{said}")
        if self.bid_against_self:
            notes.append("- Raised your own offer while they stood still")
        if not self.hedges and not self.bid_against_self:
            notes.append("+ Asked plainly and held your ground")

        if self.past_their_figure:
            tip = (
                "Their first offer is your floor. Never ask for less than they already offered."
                if s < 0 else
                "Their asking price is your ceiling. Never offer more than they asked."
            )
        elif self.first_offer is None:
            tip = "Name a number. Silence on price means accepting theirs."
        elif self.hedges >= 2:
            tip = "Say your number, then stop talking. No 'sorry'."
        elif found == 0:
            tip = "Ask 'what makes it worth that?' to learn what they want besides money."
        elif opening_pts < 10:
            tip = "Open bolder. Your first number sets the range."
        elif self.bid_against_self:
            tip = "After an offer, wait. Don't improve it until they move."
        elif len(self.traded) < len(opp.interests):
            tip = "You heard what they wanted. Trade it for a better deal."
        else:
            tip = "Nothing to fix. Try the next opponent."

        if opening_pts >= 10:
            praise = f"Your first offer of {self.first_offer} was bold, and that set the range."
        elif found:
            praise = f"You found out what {opp.name} wanted besides money. That's the hard part."
        elif not self.hedges and not self.bid_against_self and self.first_offer is not None:
            praise = "You said your numbers plainly, without apologising."
        else:
            praise = "You stayed in the conversation, and that's where every negotiation starts."

        label = "Shark" if total >= 85 else "Sharp" if total >= 65 else "Getting there" if total >= 40 else "Soft touch"
        return Scorecard(
            opponent_id=opp.id,
            opponent_name=opp.name,
            opponent_title=opp.title,
            unit=opp.unit,
            deal=self.status == "deal",
            final=self.final,
            open_price=opp.open_price,
            best_floor=opp.best_floor,
            deal_pct=deal_pct,
            total=total,
            label=label,
            notes=notes[:3],
            tip=tip,
            tactics=self._tactics_for_card(),
            praise=praise,
        )

    def note_spoken(self, said: str) -> None:
        """The character's reply this turn (what the caller heard of it)."""
        said = " ".join(said.split())
        if said and self.tactics_used and self._tactic_turn == self._turn:
            self.tactic_lines.setdefault(self.tactics_used[-1], said)

    def _tactics_for_card(self) -> list[dict[str, str]]:
        by_id = {t.id: t for t in playbook(self.opp.category)}
        out: list[dict[str, str]] = []
        for tid in dict.fromkeys(self.tactics_used):  # first use order, no repeats
            t = by_id[tid]
            out.append({"id": t.id, "name": t.name, "technique": t.technique,
                        "counter": t.counter, "source": t.source,
                        "said": self.tactic_lines.get(tid, "")})
        return out

    def epilogue(self) -> str:
        """The opponent's parting line, in character, revealing what was possible."""
        opp = self.opp
        if self.status == "deal" and self.final is not None:
            if self._s * self.final > self._s * opp.open_price:
                missed = (
                    f"My own {self._noun} was {opp.open_price}, and I had {opp.best_floor} in me."
                )
            elif self._s * self.final <= self._s * opp.best_floor:
                missed = "You got everything I had to give."
            elif untold := [i for i in opp.interests if i.id not in self.traded and i.id in self.discovered]:
                # He told them what he wanted and they did not offer it.
                missed = f"I had {opp.best_floor} in me, {untold[0].regret}."
            elif any(i.id not in self.traded for i in opp.interests):
                missed = (
                    f"I had {opp.best_floor} in me, if you had worked out what "
                    "else I wanted."
                )
            else:
                missed = f"I would have gone to {opp.best_floor} if you had pushed once more."
            return opp.epilogue_deal.format(final=self.final, floor=opp.best_floor, missed_line=missed)
        return opp.epilogue_no_deal.format(floor=opp.best_floor)


@dataclass
class Scorecard:
    opponent_id: str
    opponent_name: str
    opponent_title: str
    unit: str
    deal: bool
    final: int | None
    open_price: int
    best_floor: int
    deal_pct: int
    total: int
    label: str
    notes: list[str] = field(default_factory=list)
    tip: str = ""
    # Playbook tactics used on the caller, each with how to beat it. Shown on
    # the browser page, not in the text message, which has no room.
    tactics: list[dict[str, str]] = field(default_factory=list)
    praise: str = ""  # one thing the caller did well, for the coach to say

    def tactics_text(self) -> str:
        if not self.tactics:
            return ""
        lines = [f"Tactics {self.opponent_name} used on you:"]
        for t in self.tactics:
            lines.append(f"- {t['name']}. Beat it: {t['technique']}. {t['counter']} ({t['source']})")
            if t.get("said"):
                lines.append(f'  {self.opponent_name} said: "{t["said"]}"')
        return "\n".join(lines)

    def debrief(self, coach: str, next_line: str = "") -> str:
        """The coach's spoken debrief after the call: kind, short, and one lesson.

        Said in a different, warmer voice than the character's (see
        config.COACH_VOICE), so the caller hears that the game is over.
        """
        who = self.opponent_name
        parts = [f"Hi, I'm {coach}, your negotiation coach. You scored {self.total} out of 100: {self.label}."]
        if self.deal and self.final is not None:
            if self.deal_pct >= 100:
                parts.append(f"You settled at {self.final}, the best anyone could get from {who}.")
            else:
                parts.append(f"You settled at {self.final}, and {who} could have gone to {self.best_floor}.")
        else:
            parts.append(f"No deal this time, though {who} could have gone to {self.best_floor}.")
        if self.praise:
            parts.append(self.praise)
        example = next((t for t in self.tactics if t.get("said")), None)
        if example:
            parts.append(
                f'One trick to notice. When {who} said, "{_first_words(example["said"])}", '
                f'that was a tactic called {example["name"]}. To beat it: {example["counter"]}'
            )
        if self.tip.startswith("Nothing to fix"):
            parts.append("Honestly, there's nothing to fix this time.")
        else:
            parts.append(f"My tip for next time: {self.tip}")
        if next_line:
            parts.append(next_line)
        return " ".join(parts)

    def to_sms(self, next_line: str = "") -> str:
        """Plain ASCII so the text stays in cheap GSM-7 segments."""
        head = f"Haggle Line: {self.opponent_name} {self.opponent_title}"
        if self.deal:
            result = (
                f"Deal at {self.final}. Opened at {self.open_price}, true limit {self.best_floor}."
            )
        else:
            result = f"No deal. Opened at {self.open_price}, true limit {self.best_floor}."
        notes = list(self.notes)
        while True:
            lines = [head, result, f"Score: {self.total}/100 ({self.label})", *notes, f"Tip: {self.tip}"]
            if next_line:
                lines.append(next_line)
            text = "\n".join(lines)
            # Stay within two SMS segments (306 characters) by dropping a note.
            if len(text) <= 306 or not notes:
                return text
            notes.pop()

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


def _first_words(text: str, limit: int = 25) -> str:
    """A quote short enough to say back: the whole reply, or its first `limit` words."""
    words = text.split()
    if len(words) > limit:
        return " ".join(words[:limit]) + "..."
    return " ".join(words).rstrip(".")

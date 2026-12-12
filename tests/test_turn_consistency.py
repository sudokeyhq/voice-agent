"""Results within one caller turn must agree.

Seen in the evals: when one turn produced results naming different figures
("you'd accept 85000", then "your new offer is 88000"), the character talked
about its tool results aloud. Each test here replays one of those turns.
"""

from __future__ import annotations

from app.engine import Negotiation
from app.opponents import BIKE_SELLER, HR_DIRECTOR, LANDLORD


def turn(n: Negotiation, *calls: tuple[str, dict]) -> list[dict]:
    n.begin_turn()
    return [n.dispatch(name, dict(args)) for name, args in calls]


def figure(result: dict) -> int | None:
    return result.get("price", result.get("your_price"))


def test_a_trade_never_lifts_the_offer_past_what_the_caller_asked():
    # Diane: the caller asks 85k and commits to a condition in the same breath.
    n = Negotiation(HR_DIRECTOR)
    turn(n, ("caller_offer", {"amount": 90000}))
    turn(n, ("caller_offer", {"amount": 87000}))
    offer, trade = turn(
        n, ("caller_offer", {"amount": 85000}),
        ("note_move", {"move": "offered_trade", "trade_id": "before_freeze"}),
    )
    assert "before_freeze" in n.traded
    # Never more than they asked for, and both results name the same figure.
    assert all(-1 * figure(r) >= -1 * 85000 for r in (offer, trade) if figure(r))
    assert n.pending_deal == 85000
    assert trade["decision"] == "confirm_deal"


def test_a_trade_alone_still_stops_at_the_callers_own_number():
    n = Negotiation(LANDLORD)
    turn(n, ("caller_offer", {"amount": 1700}))  # counter, 1740
    result = turn(n, ("note_move", {"move": "offered_trade", "trade_id": "long_lease"}))[0]
    # The lease is worth 50 a month; 1740 - 50 would undercut the caller's own 1700.
    assert result["decision"] == "confirm_deal"
    assert result["price"] == 1700
    assert n.standing >= 1700


def test_after_proposing_a_deal_a_hold_does_not_contradict_it():
    # Jess: "would you maybe take 600? Sorry..." -> would take 600, then a hedge.
    n = Negotiation(BIKE_SELLER)
    offer, hedge = turn(
        n, ("caller_offer", {"amount": 600}),
        ("note_move", {"move": "hedged_or_apologised", "quote": "sorry"}),
    )
    assert offer["decision"] == "confirm_deal" and offer["price"] == 600
    assert figure(hedge) == 600
    assert "650" not in hedge["instruction"]
    assert n.pending_deal == 600


def test_small_talk_after_a_proposal_keeps_the_proposed_figure():
    n = Negotiation(BIKE_SELLER)
    offer, chat = turn(n, ("caller_offer", {"amount": 600}), ("no_move", {}))
    assert figure(chat) == 600


def test_a_second_figure_in_one_turn_says_it_replaces_the_first():
    # Grant: the offer earns a counter, then the walk-away threat a better one.
    n = Negotiation(LANDLORD)
    first, second = turn(
        n, ("caller_offer", {"amount": 1500}),
        ("note_move", {"move": "threatened_walk_away"}),
    )
    assert figure(first) != figure(second)
    assert f"replaces the {figure(first)}" in second["instruction"]
    assert "replaces" not in first["instruction"]


def test_the_note_resets_each_turn():
    n = Negotiation(LANDLORD)
    turn(n, ("caller_offer", {"amount": 1500}))
    result = turn(n, ("caller_offer", {"amount": 1550}))[0]
    assert "replaces" not in result["instruction"]


def test_an_employer_calls_back_a_caller_who_threatens_to_walk():
    # The walk-away concession compared prices as if every opponent were a seller.
    n = Negotiation(HR_DIRECTOR)
    turn(n, ("caller_offer", {"amount": 95000}))
    before = n.standing
    result = turn(n, ("note_move", {"move": "threatened_walk_away"}))[0]
    assert result["decision"] == "counter"
    assert n.standing > before


def test_no_arguing_tactic_while_agreeing_to_a_figure():
    # Diane accepted the caller's 82k and reached for "top of the band" in the same turn.
    n = Negotiation(HR_DIRECTOR)
    hedge, offer, tactic = turn(
        n, ("note_move", {"move": "hedged_or_apologised", "quote": "sorry"}),
        ("caller_offer", {"amount": 82000}), ("use_tactic", {"tactic": "band_ceiling"}),
    )
    assert offer["decision"] == "confirm_deal"
    assert tactic["decision"] == "no_tactic"
    assert n.tactics_used == []


def test_a_threat_to_walk_does_not_undo_an_agreement_made_this_turn():
    # Diane agreed to the caller's 85k, then the threat in the same breath made her offer 84k.
    n = Negotiation(HR_DIRECTOR)
    turn(n, ("caller_offer", {"amount": 90000}))
    turn(n, ("caller_offer", {"amount": 87000}))
    offer, threat = turn(n, ("caller_offer", {"amount": 85000}),
                         ("note_move", {"move": "threatened_walk_away"}))
    assert offer["decision"] == "confirm_deal"
    assert figure(threat) == 85000 and n.pending_deal == 85000

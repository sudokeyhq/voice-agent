"""The negotiation playbooks and the use_tactic tool."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app import live
from app.engine import Negotiation
from app.llm import build_system_prompt, dispatch_in_order
from app.opponents import ALL_PERSONAS, HR_DIRECTOR, LANDLORD, MERCHANT
from app.playbooks import FAVOURITES, MOMENTS, PLAYBOOKS, playbook


def test_every_persona_has_a_playbook_and_known_favourites():
    for opp in ALL_PERSONAS:
        ids = {t.id for t in playbook(opp.category)}
        assert ids, opp.id
        most, rarely = FAVOURITES[opp.id]
        assert set(most) <= ids and set(rarely) <= ids, opp.id
        assert not set(most) & set(rarely), opp.id


@pytest.mark.parametrize("category", sorted(PLAYBOOKS))
def test_tactics_are_well_formed(category):
    ids = [t.id for t in PLAYBOOKS[category]]
    assert len(ids) == len(set(ids))
    for t in PLAYBOOKS[category]:
        assert t.fits and set(t.fits) <= set(MOMENTS), t.id
        assert len(t.example.split()) < 12, t.id  # replies already run long
        assert not any(ch.isdigit() for ch in t.example + t.how), t.id  # never a figure
        assert t.technique and t.counter and t.source, t.id


def turn(n: Negotiation, *calls: tuple[str, dict]) -> list[dict]:
    n.begin_turn()
    return [n.dispatch(name, dict(args)) for name, args in calls]


def test_a_fitting_tactic_is_used_and_logged():
    n = Negotiation(MERCHANT)
    offer, tactic = turn(n, ("caller_offer", {"amount": 6}), ("use_tactic", {"tactic": "flinch"}))
    assert offer["decision"] == "hold"  # far out of reach: insulted
    assert tactic["decision"] == "tactic"
    assert "never the figure" in tactic["instruction"]
    assert n.tactics_used == ["flinch"]
    assert n.events[-1]["kind"] == "tactic"


def test_a_tactic_that_does_not_fit_the_moment_is_refused():
    n = Negotiation(MERCHANT)
    turn(n, ("no_move", {}))
    turn(n, ("no_move", {}))
    # Nothing has happened that makes this the last word.
    result = turn(n, ("use_tactic", {"tactic": "take_it_or_leave_it"}))[0]
    assert result["decision"] == "no_tactic"
    assert "does not fit" in result["instruction"]
    assert n.tactics_used == []


def test_tactics_are_spaced_out_and_one_per_turn():
    n = Negotiation(LANDLORD)
    low = ("caller_offer", {"amount": 1460})  # far out of reach: insulted, holding
    first = turn(n, low, ("use_tactic", {"tactic": "rise_is_normal"}))[1]
    assert first["decision"] == "tactic"
    again = n.dispatch("use_tactic", {"tactic": "start_with_no"})
    assert again["decision"] == "no_tactic" and "this turn" in again["instruction"]
    second = turn(n, low, ("use_tactic", {"tactic": "start_with_no"}))[1]
    assert second["decision"] == "no_tactic" and "last reply" in second["instruction"]
    turn(n, ("no_move", {}))
    third = turn(n, low, ("use_tactic", {"tactic": "start_with_no"}))[1]
    assert third["decision"] == "tactic"
    assert n.tactics_used == ["rise_is_normal", "start_with_no"]


def test_a_tactic_from_another_playbook_is_refused():
    n = Negotiation(HR_DIRECTOR)
    result = turn(n, ("use_tactic", {"tactic": "flinch"}))[0]
    assert result["decision"] == "no_tactic"
    assert "not in your playbook" in result["instruction"]


def test_a_tactic_never_moves_the_price():
    n = Negotiation(HR_DIRECTOR)
    turn(n, ("caller_offer", {"amount": 90000}))
    before = (n.standing, n.limit, n.mood)
    turn(n, ("caller_offer", {"amount": 90000}), ("use_tactic", {"tactic": "band_ceiling"}))
    plain = Negotiation(HR_DIRECTOR)
    turn(plain, ("caller_offer", {"amount": 90000}))
    turn(plain, ("caller_offer", {"amount": 90000}))
    assert (n.standing, n.limit, n.mood) == (plain.standing, plain.limit, plain.mood)
    assert before[1] == n.limit


def test_the_tool_lists_only_this_playbook():
    spec = next(t for t in Negotiation(LANDLORD).tool_specs() if t["name"] == "use_tactic")
    assert set(spec["parameters"]["properties"]["tactic"]["enum"]) == {t.id for t in playbook("rent")}


def test_the_prompt_carries_the_playbook_and_its_rules():
    prompt = build_system_prompt(HR_DIRECTOR, "Hello.", "")
    assert "YOUR PLAYBOOK" in prompt
    assert "band_ceiling: Top of the band (a favourite of yours)" in prompt
    assert "never the figure" in prompt


def test_tactics_run_after_the_move_they_go_with():
    n = Negotiation(MERCHANT)
    n.begin_turn()
    calls = [SimpleNamespace(name="use_tactic", input={"tactic": "flinch"}),
             SimpleNamespace(name="caller_offer", input={"amount": 6})]
    results = dispatch_in_order(n.dispatch, calls, lambda c: c.input)
    # Written first by the model, run second: the insult is known when it is judged.
    assert results[0]["decision"] == "tactic"
    assert results[1]["decision"] == "hold"


def test_the_scorecard_and_page_name_each_tactic_and_its_counter():
    n = Negotiation(MERCHANT)
    turn(n, ("caller_offer", {"amount": 6}), ("use_tactic", {"tactic": "flinch"}))
    card = n.scorecard()
    assert [t["id"] for t in card.tactics] == ["flinch"]
    text = card.tactics_text()
    assert "The flinch" in text and "Beat it: Don't bid against yourself" in text
    assert "Shell" in text
    assert "flinch" not in card.to_sms().lower()  # the text message has no room
    found = live.moments(n.events, MERCHANT, 120, 120)
    assert any(m["kind"] == "tactic" and "The flinch" in m["text"] for m in found)
    json.dumps(card.to_dict())


def test_the_scorecard_quotes_the_line_where_each_tactic_was_used():
    n = Negotiation(MERCHANT)
    n.begin_turn()
    n.dispatch("caller_offer", {"amount": 60})
    fitting = next(t for t in playbook("purchase") if n.moments() & set(t.fits))
    assert n.dispatch("use_tactic", {"tactic": fitting.id})["decision"] == "tactic"
    n.note_spoken("Sixty? Another fellow offered ninety this morning. Ninety-nine, friend.")
    n.begin_turn()
    n.dispatch("no_move", {})
    n.note_spoken("Still ninety-nine.")  # no tactic this turn: not quoted
    card = n.scorecard()
    assert card.tactics[0]["said"] == "Sixty? Another fellow offered ninety this morning. Ninety-nine, friend."
    assert 'Silas said: "Sixty? Another fellow' in card.tactics_text()
    coach = card.debrief("Nora", "Call back for a rematch with Silas.")
    assert (f'When Silas said, "Sixty? Another fellow offered ninety this morning. Ninety-nine, friend", '
            f'that was a tactic called {fitting.name}.') in coach
    assert fitting.counter in coach and "Still ninety-nine" not in coach


def test_the_coach_skips_the_trick_when_none_was_used():
    n = Negotiation(MERCHANT)
    n.begin_turn()
    n.dispatch("caller_offer", {"amount": 60})
    n.note_spoken("Ninety-nine, and that's generous.")
    coach = n.scorecard().debrief("Nora")
    assert coach.startswith("Hi, I'm Nora") and "trick" not in coach
    assert "No deal this time, though Silas could have gone to 45." in coach


def test_a_perfect_round_gets_no_tip_read_as_a_tip():
    n = Negotiation(MERCHANT)
    for name, args in [("note_move", {"move": "asked_open_question"}), ("caller_offer", {"amount": 40}),
                       ("note_move", {"move": "offered_trade", "trade_id": "cash_today"}),
                       ("note_move", {"move": "asked_open_question"}),
                       ("note_move", {"move": "offered_trade", "trade_id": "no_returns"}),
                       ("caller_offer", {"amount": 60}), ("answer_deal", {"accepted": True})]:
        n.begin_turn()
        n.dispatch(name, args)
    coach = n.scorecard().debrief("Nora")
    assert "nothing to fix this time" in coach and "My tip" not in coach

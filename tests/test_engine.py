"""The engine's promises: the model can never get a price the server would not give."""

from app.engine import Negotiation
from app.opponents import LANDLORD, MERCHANT


def test_opponents_are_coherent():
    for opp in (MERCHANT, LANDLORD):
        assert opp.best_floor < opp.reserve_price < opp.open_price
        assert opp.reserve_price % opp.round_to == 0


def test_accepting_the_asking_price_closes_at_that_price():
    n = Negotiation(MERCHANT)
    result = n.caller_offer(120)
    assert result["decision"] == "confirm_deal" and n.is_open  # asks first
    assert n.answer_deal(True)["decision"] == "deal" and n.final == 120
    assert n.scorecard().deal_pct == 0


def test_price_never_drops_below_limit_however_long_the_caller_pushes():
    n = Negotiation(MERCHANT)
    for _ in range(30):
        if not n.is_open:
            break
        n.caller_offer(30)
        assert n.standing >= MERCHANT.reserve_price
    assert n.is_open  # 30 is below his limit, so no deal
    assert n.standing >= MERCHANT.reserve_price


def test_concessions_shrink():
    n = Negotiation(MERCHANT)
    prices = [n.standing]
    for _ in range(4):
        n.note_move("gave_reason")
        n.caller_offer(30)
        prices.append(n.standing)
    drops = [a - b for a, b in zip(prices, prices[1:])]
    assert drops == sorted(drops, reverse=True) and drops[0] > drops[-1]


def test_repeating_a_number_earns_less_than_making_a_new_move():
    stubborn, skilled = Negotiation(MERCHANT), Negotiation(MERCHANT)
    for _ in range(3):
        stubborn.caller_offer(40)
        skilled.note_move("gave_reason")
        skilled.caller_offer(40)
    assert skilled.standing < stubborn.standing


def test_hedging_costs_the_caller():
    plain, hedged = Negotiation(MERCHANT), Negotiation(MERCHANT)
    plain.caller_offer(40)
    hedged.note_move("hedged_or_apologised")
    hedged.caller_offer(40)
    assert hedged.standing > plain.standing
    assert hedged.scorecard().total < plain.scorecard().total


def test_open_question_reveals_interest_and_trade_lowers_the_limit():
    n = Negotiation(MERCHANT)
    reveal = n.note_move("asked_open_question")
    assert reveal["decision"] == "reveal" and n.discovered == ["cash_today"]
    before_limit, before_price = n.limit, n.standing
    result = n.note_move("offered_trade", "cash_today")
    assert result["decision"] == "counter"
    assert n.limit == before_limit - 8 and n.standing < before_price
    # The same trade cannot be cashed in twice.
    assert n.note_move("offered_trade", "cash_today")["decision"] == "hold"
    assert n.limit == before_limit - 8


def test_unknown_trade_is_refused():
    n = Negotiation(MERCHANT)
    assert n.note_move("offered_trade", "free_money")["decision"] == "hold"
    assert n.limit == MERCHANT.reserve_price


def test_walk_away_works_once():
    n = Negotiation(MERCHANT)
    first = n.note_move("threatened_walk_away")
    price = n.standing
    second = n.note_move("threatened_walk_away")
    assert first["decision"] == "counter" and price < MERCHANT.open_price
    assert second["decision"] == "hold" and n.standing == price


def test_rudeness_ends_the_conversation():
    n = Negotiation(LANDLORD)
    results = [n.note_move("was_rude")["decision"] for _ in range(2)]
    assert results[-1] == "walk_out" and n.status == "no_deal"
    assert n.caller_offer(1800)["decision"] == "closed"


def test_a_perfect_run_reaches_the_best_floor():
    n = Negotiation(LANDLORD)
    n.note_move("asked_open_question")
    n.note_move("offered_trade", "long_lease")
    n.note_move("asked_open_question")
    n.note_move("offered_trade", "low_hassle")
    for _ in range(12):
        if not n.is_open:
            break
        n.note_move("gave_reason")
        n.caller_offer(LANDLORD.best_floor)
        if n.pending_deal is not None:
            n.answer_deal(True)
    assert n.status == "deal" and n.final == LANDLORD.best_floor
    card = n.scorecard()
    assert card.deal_pct == 100 and card.total >= 85


def test_bidding_against_yourself_is_caught():
    n = Negotiation(MERCHANT)
    n.caller_offer(5)  # absurd: he does not move
    n.caller_offer(10)  # caller raises anyway
    assert n.bid_against_self == 1


def test_scorecard_text_is_plain_ascii_and_short():
    n = Negotiation(MERCHANT)
    n.note_move("hedged_or_apologised")
    n.caller_offer(70)
    n.caller_offer(n.standing)
    n.answer_deal(True)
    text = n.scorecard().to_sms("Call back to face Mr. Russo the landlord.")
    assert text.isascii() and len(text) <= 480
    assert "Deal at" in text and "Score:" in text


def test_hedge_quote_reaches_the_scorecard():
    n = Negotiation(MERCHANT)
    n.dispatch("note_move", {"move": "hedged_or_apologised", "quote": "I feel 70 would be apt"})
    n.caller_offer(70)
    assert '- Hedged 1x: "I feel 70 would be apt"' in n.scorecard().notes


def test_parting_line_names_what_was_heard_but_not_offered():
    n = Negotiation(LANDLORD)
    n.note_move("asked_open_question")  # hears about the empty flat
    n.caller_offer(1800)
    n.answer_deal(True)
    assert "if you had signed for longer" in n.epilogue()
    quiet = Negotiation(LANDLORD)
    quiet.caller_offer(1800)
    quiet.answer_deal(True)
    assert "worked out what else I wanted" in quiet.epilogue()


def test_note_move_without_a_move_asks_the_model_to_try_again():
    n = Negotiation(MERCHANT)
    result = n.dispatch("note_move", {})
    assert result["decision"] == "error" and "asked_open_question" in result["instruction"]
    assert n.events == []


def test_every_result_reminds_the_model_to_be_brief():
    n = Negotiation(MERCHANT)
    assert "One sentence" in n.dispatch("caller_offer", {"amount": 40})["how_to_say_it"]
    assert "One sentence" in n.dispatch("note_move", {"move": "gave_reason"})["how_to_say_it"]


def test_misheard_numbers_are_checked_once_before_they_count():
    n = Negotiation(LANDLORD)
    n.caller_offer(1650)
    price = n.standing
    # "sixteen seventy" heard as 1570: lower than their own last offer.
    assert n.caller_offer(1570)["decision"] == "confirm"
    assert n.caller_last == 1650 and n.standing == price
    # Said again, it is taken at face value.
    assert n.caller_offer(1570)["decision"] != "confirm" and n.caller_last == 1570
    # "$16.50" is far outside any rent, but fits once read as hundreds: 1650.
    reread = Negotiation(LANDLORD)
    assert reread.caller_offer(16.5)["decision"] != "confirm" and reread.caller_last == 1650
    # A number that fits no reading is still checked with the caller.
    assert Negotiation(LANDLORD).caller_offer(2)["decision"] == "confirm"


def test_no_move_changes_nothing():
    n = Negotiation(MERCHANT)
    result = n.dispatch("no_move", {})
    assert result["decision"] == "chat" and n.events == [] and n.standing == 120
    assert "no_move" in [t["name"] for t in n.tool_specs()]


def test_dispatch_refuses_unknown_tools():
    assert Negotiation(MERCHANT).dispatch("set_price", {"amount": 1})["decision"] == "error"


def test_setup_script_accepts_a_pasted_url():
    from scripts.twilio_setup import clean_host

    assert clean_host("https://abc.ngrok-free.dev") == "abc.ngrok-free.dev"
    assert clean_host("abc.ngrok-free.dev/") == "abc.ngrok-free.dev"
    assert clean_host("https://abc.ngrok-free.dev/twiml") == "abc.ngrok-free.dev"
    assert clean_host("localhost") == ""


def test_a_rent_said_in_hundreds_is_scaled_back_up():
    """Seen on a live call: "fifteen hundred" reached the model as 15, the
    engine asked the caller to repeat it, and the caller hung up."""
    for heard, meant in ((15, 1500), (15.7, 1570), (16.5, 1650), (165, 1650)):
        n = Negotiation(LANDLORD)
        result = n.caller_offer(heard)
        assert result["decision"] != "confirm" and n.caller_last == meant, heard
        assert n.events[0] == {**n.events[0], "kind": "reread_number", "amount": meant}


def test_only_numbers_that_fit_one_way_are_scaled():
    n = Negotiation(LANDLORD)
    assert n.caller_offer(3)["decision"] == "confirm"  # 300 and 30 both fit nothing
    m = Negotiation(MERCHANT)  # Silas's prices are small: 3 means 3
    assert m.caller_offer(3)["decision"] == "confirm" and m.caller_last is None


# ------------------------------------------------- a deal needs a clear yes
def test_a_deal_is_only_proposed_until_the_caller_says_yes():
    """Seen on a live call: "A $110." (a question, or the caller repeating his
    price) closed the deal at once, with no chance to say no."""
    n = Negotiation(MERCHANT)
    n.caller_offer(20)
    assert n.caller_offer(n.standing)["decision"] == "confirm_deal"
    price = n.pending_deal
    assert n.is_open and n.final is None and "waiting for their yes" in n.state_line()
    # Saying the number back is not a yes.
    assert n.caller_offer(price)["decision"] == "confirm_deal" and n.is_open
    assert n.answer_deal(True)["decision"] == "deal" and n.final == price


def test_saying_no_keeps_the_haggle_going_and_the_offer_standing():
    n = Negotiation(MERCHANT)
    n.caller_offer(n.standing)
    result = n.answer_deal(False)
    assert result["decision"] == "hold" and n.is_open and n.final is None
    assert [e["kind"] for e in n.events][-1] == "deal_declined"
    # Seen with the real model: after a hesitant reply the character asked
    # again, and the later "yes" must still close the deal.
    assert n.answer_deal(True)["decision"] == "deal" and n.final == 120


def test_a_trade_withdraws_the_proposed_price():
    n = Negotiation(MERCHANT)
    n.caller_offer(n.standing)
    n.note_move("offered_trade", "cash_today")
    assert n.pending_deal is None and n.standing < 120


def test_a_new_number_replaces_the_proposed_deal():
    n = Negotiation(MERCHANT)
    n.caller_offer(50)
    n.caller_offer(n.standing)  # "99?" -> "99, then. Do we have a deal?"
    n.caller_offer(70)  # "No, 70."
    assert n.pending_deal is None and n.is_open and n.final is None
    assert "deal_declined" in [e["kind"] for e in n.events]


def test_answer_deal_with_nothing_on_the_table_changes_nothing():
    n = Negotiation(MERCHANT)
    assert n.answer_deal(True)["decision"] == "hold" and n.is_open
    assert n.dispatch("answer_deal", {})["decision"] == "error"


def test_garbled_words_change_nothing():
    n = Negotiation(MERCHANT)
    result = n.dispatch("ask_to_repeat", {})
    assert result["decision"] == "unclear" and "say it again" in result["instruction"]
    assert n.caller_last is None and n.standing == 120 and n.events[-1]["kind"] == "unclear"


def test_no_then_a_new_number_is_one_decline():
    n = Negotiation(MERCHANT)
    n.caller_offer(110)  # proposed
    n.answer_deal(False)
    n.caller_offer(115)
    assert [e["kind"] for e in n.events].count("deal_declined") == 1


# ------------------------------------------------- the reverse direction: salary
from app.opponents import MANAGER  # noqa: E402


def test_manager_sheet_is_coherent():
    assert MANAGER.open_price < MANAGER.reserve_price < MANAGER.best_floor == 122000


def test_salary_never_goes_above_her_limit_however_long_the_caller_pushes():
    n = Negotiation(MANAGER)
    for _ in range(30):
        if not n.is_open:
            break
        n.note_move("gave_reason")
        n.caller_offer(135000)
        assert n.standing <= MANAGER.reserve_price
    assert n.is_open and 95000 < n.standing <= 110000


def test_salary_offers_rise_in_shrinking_steps():
    n = Negotiation(MANAGER)
    offers = [n.standing]
    for _ in range(4):
        n.note_move("gave_reason")
        n.caller_offer(130000)
        offers.append(n.standing)
    rises = [b - a for a, b in zip(offers, offers[1:])]
    assert all(r > 0 for r in rises) and rises == sorted(rises, reverse=True)
    assert all(o % 1000 == 0 for o in offers)


def test_a_timid_salary_ask_is_accepted_on_the_spot():
    n = Negotiation(MANAGER)
    assert n.caller_offer(98000)["decision"] == "confirm_deal" and n.pending_deal == 98000
    assert n.answer_deal(True)["decision"] == "deal" and n.final == 98000
    assert "122000" in n.epilogue()
    assert n.scorecard().deal_pct == round(100 * 3000 / 27000)


def test_accepting_her_opening_offer_scores_nothing_on_the_deal():
    n = Negotiation(MANAGER)
    assert n.caller_offer(95000)["decision"] == "confirm_deal"
    assert n.answer_deal(True)["decision"] == "deal"
    assert n.scorecard().deal_pct == 0


def test_hedging_costs_salary_too():
    plain, hedged = Negotiation(MANAGER), Negotiation(MANAGER)
    plain.caller_offer(125000)
    hedged.note_move("hedged_or_apologised", quote="sorry to ask but")
    hedged.caller_offer(125000)
    assert hedged.standing < plain.standing


def test_salary_trades_raise_her_limit_and_a_perfect_run_reaches_it():
    n = Negotiation(MANAGER)
    n.note_move("asked_open_question")
    assert n.note_move("offered_trade", "start_soon")["decision"] == "counter"
    assert n.limit == 116000
    n.note_move("asked_open_question")
    n.note_move("offered_trade", "quick_yes")
    assert n.limit == 122000
    for _ in range(12):
        if not n.is_open:
            break
        n.note_move("gave_reason")
        n.caller_offer(122000)
        if n.pending_deal is not None:
            n.answer_deal(True)
    assert n.status == "deal" and n.final == 122000
    card = n.scorecard()
    assert card.deal_pct == 100 and card.total >= 85
    assert "everything I had" in n.epilogue()


def test_salary_numbers_that_do_not_fit_are_checked():
    n = Negotiation(MANAGER)
    assert n.caller_offer(120)["decision"] == "confirm"  # "one twenty" heard as 120
    n.caller_offer(120000)
    # Asking for more than they just asked for is moving backwards.
    assert n.caller_offer(125000)["decision"] == "confirm"
    assert n.caller_last == 120000


def test_instructions_use_the_right_words_for_each_direction():
    seller, employer = Negotiation(MERCHANT), Negotiation(MANAGER)
    assert "never go lower" in seller.caller_offer(40)["instruction"]
    assert "never go higher" in employer.caller_offer(130000)["instruction"]
    assert employer.state_line().startswith("[state: your offer ")


def test_a_yes_with_a_different_figure_is_a_new_number_not_a_yes():
    """Seen on a live call: "120k" was misheard as 100000, Anika proposed
    100000, and the caller's correction was taken as a yes."""
    from app.opponents import MANAGER

    n = Negotiation(MANAGER)
    assert n.caller_offer(100000)["decision"] == "confirm_deal"
    result = n.dispatch("answer_deal", {"accepted": True, "amount": 120000})
    assert n.final is None and n.is_open and n.pending_deal is None
    # Asking for more than their last number is checked once with them...
    assert result["decision"] == "confirm" and "120000" in result["instruction"]
    # ...and counts when they say it again.
    assert n.caller_offer(120000)["decision"] != "confirm" and n.caller_last == 120000
    # The matching figure with a yes still closes it.
    m = Negotiation(MANAGER)
    m.caller_offer(100000)
    assert m.dispatch("answer_deal", {"accepted": True, "amount": 100000})["decision"] == "deal"


def test_a_no_with_a_figure_haggles_on_from_that_figure():
    n = Negotiation(MERCHANT)
    n.caller_offer(110)  # proposed at 110
    n.dispatch("answer_deal", {"accepted": False, "amount": 100})
    assert n.pending_deal is None and n.is_open
    assert n.events[-1]["kind"] in ("caller_offer", "confirm_number")


def test_a_number_said_twice_in_one_turn_is_still_checked_with_the_caller():
    from app.opponents import MANAGER

    n = Negotiation(MANAGER)
    n.begin_turn()
    n.caller_offer(100000)
    n.begin_turn()
    assert n.caller_offer(120000)["decision"] == "confirm"  # backwards: check it
    assert n.caller_offer(120000)["decision"] == "confirm"  # same turn: not a repeat
    n.begin_turn()
    assert n.caller_offer(120000)["decision"] != "confirm"  # said again: counts


# ------------------------------------------------------------ the whole cast
import pytest  # noqa: E402

from app.opponents import ALL_PERSONAS, CATEGORIES, LADDER  # noqa: E402


@pytest.mark.parametrize("opp", ALL_PERSONAS, ids=lambda o: o.id)
def test_every_persona_is_playable(opp):
    """Sane numbers, a voice, a group, and a deal at the best floor is reachable."""
    assert opp.category in {c[0] for c in CATEGORIES} and opp.pitch
    assert opp.voice or opp.id == "merchant"  # Silas keeps the provider default voice
    s = opp.sign
    # Opening figure, limit, best floor and gauge end run one way.
    assert s * opp.open_price > s * opp.reserve_price > s * opp.best_floor > s * opp.gauge_end
    assert opp.sane_min < min(opp.best_floor, opp.open_price) and opp.sane_max > max(opp.open_price, opp.gauge_end)
    for text in (opp.epilogue_deal, opp.epilogue_no_deal):
        text.format(final=1, floor=2, missed=3, missed_line="x")
    # Every trade is offered, then the caller names the best floor and says yes.
    n = Negotiation(opp)
    for interest in opp.interests:
        n.note_move("asked_open_question")
        n.note_move("offered_trade", interest.id)
    for _ in range(12):
        if not n.is_open:
            break
        n.note_move("gave_reason")
        n.caller_offer(opp.best_floor)
        if n.pending_deal is not None:
            n.answer_deal(True)
    assert n.status == "deal" and n.final == opp.best_floor


def test_phone_ladder_keeps_one_headliner_per_group():
    assert [o.id for o in LADDER] == ["merchant", "landlord", "manager"]
    assert [o.category for o in LADDER] == [c[0] for c in CATEGORIES]


# ------------------------------------------------------------ going past their figure
@pytest.mark.parametrize("opp_id, amount", [("manager", 80000), ("hr_director", 60000), ("merchant", 150)])
def test_a_number_past_their_own_figure_is_taken_as_said(opp_id, amount):
    """Asking an employer for less than it offered (or offering a seller more
    than they asked) is a gift: the opponent takes it, and does not bargain
    the caller back up."""
    from app.opponents import OPPONENTS

    opp = OPPONENTS[opp_id]
    n = Negotiation(opp)
    n.begin_turn()
    result = n.caller_offer(amount)
    assert result["decision"] == "confirm_deal" and result["price"] == amount
    assert str(opp.open_price) in result["instruction"] and "never improve" in result["instruction"].lower()
    assert n.standing == opp.open_price  # no counter towards the caller
    n.begin_turn()
    n.answer_deal(True)
    assert n.status == "deal" and n.final == amount
    card = n.scorecard()
    assert "Never" in card.tip and card.total <= 10
    assert f"was {opp.open_price}" in n.epilogue()


def test_matching_their_figure_still_just_agrees_to_it():
    n = Negotiation(MERCHANT)
    n.begin_turn()
    assert n.caller_offer(MERCHANT.open_price)["price"] == MERCHANT.open_price
    assert not n.past_their_figure

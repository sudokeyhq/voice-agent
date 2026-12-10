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
    assert result["decision"] == "deal" and n.final == 120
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
    assert "if you had signed for longer" in n.epilogue()
    quiet = Negotiation(LANDLORD)
    quiet.caller_offer(1800)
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

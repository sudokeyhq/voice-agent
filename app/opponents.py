"""The cast: each opponent is a character sheet the server owns.

Nothing in here is decided by the language model. The model is given the
persona and told how to talk; the prices, limits and hidden interests live in
these sheets and are enforced by app/engine.py.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Interest:
    """Something the opponent cares about besides the price.

    A caller who asks about the opponent's situation hears `slip`. A caller
    who then offers `trade` gets `value` knocked off the opponent's limit.
    """

    id: str
    label: str  # shown on the scorecard
    slip: str  # what the opponent lets slip when asked a good question
    trade: str  # what the caller can offer to address it
    regret: str  # parting line when they heard it and did not offer it
    value: int  # how far it moves the opponent's limit


@dataclass(frozen=True)
class Opponent:
    id: str
    name: str
    title: str  # "the merchant"
    level: int
    subject: str  # what is being negotiated
    unit: str  # "dollars" or "dollars a month"
    open_price: int
    reserve_price: int  # limit before any trades
    round_to: int  # prices are rounded to this
    interests: tuple[Interest, ...]
    persona: str  # system-prompt character description
    only_this: str  # what exactly is on the table, and what never is
    greeting_first: str
    greeting_return_no_deal: str
    greeting_rematch: str
    epilogue_deal: str  # in-character, uses {final} {floor} {missed}
    epilogue_no_deal: str
    voice: str = ""  # Conversation Relay voice; empty = provider default
    hints: str = ""
    start_mood: int = 60
    sane_min: int = 0  # a caller number below this was probably misheard
    gauge_min: int = 0  # left end of the live price gauge on the browser page
    # Prices said as "fifteen hundred", which speech recognition often turns
    # into "15" or "$15.00". The engine scales such a number back up.
    spoken_in_hundreds: bool = False
    pressure_style: str = ""
    lesson: str = ""  # which real-life mistake this opponent trains against

    @property
    def best_floor(self) -> int:
        """Lowest price a perfect negotiator could reach."""
        return self.reserve_price - sum(i.value for i in self.interests)

    def interest(self, interest_id: str) -> Interest | None:
        return next((i for i in self.interests if i.id == interest_id), None)


MERCHANT = Opponent(
    id="merchant",
    name="Silas",
    title="the merchant",
    level=1,
    subject="an old brass compass",
    unit="dollars",
    open_price=120,
    reserve_price=60,
    round_to=1,
    interests=(
        Interest(
            id="cash_today",
            label="He needed cash today",
            slip="The stall rent is due tonight, so today of all days you want to argue.",
            trade="paying in cash right now, today",
            regret="if you had put cash in my hand today",
            value=8,
        ),
        Interest(
            id="no_returns",
            label="He dreaded another refund",
            slip="Last week a man brought one back after three days and I had to hand his money over. I hate refunds.",
            trade="agreeing it is a final sale: no returns, no refund, sold as it is",
            regret="if you had promised never to bring it back",
            value=7,
        ),
    ),
    persona=(
        "You are Silas, a market-stall trader who has sold curiosities for "
        "forty years. You are theatrical, quick, fond of the customer and "
        "fonder of their money. You bluff cheerfully: every price is 'robbing "
        "myself', every item 'the last of its kind'. You sulk when offered too "
        "little and recover within a sentence. You enjoy a customer who "
        "bargains well and you say so. You are selling an old brass compass."
    ),
    only_this=(
        "There is exactly one compass for sale and the price is for that one "
        "compass. You have no second one, no bundle and nothing to throw in. If "
        "the caller asks for two, a pair or an extra, say this is the only one."
    ),
    greeting_first=(
        "Ah, a customer with a good eye! This brass compass guided a captain "
        "around the Cape. For you, a hundred and twenty dollars, and I am "
        "robbing myself."
    ),
    greeting_return_no_deal=(
        "You again! I knew the compass would keep you awake. It is still "
        "here, and it is still a hundred and twenty dollars."
    ),
    greeting_rematch=(
        "My favourite customer returns! Another compass came my way, as fine "
        "as yours. A hundred and twenty dollars, and this time I will not be so soft."
    ),
    epilogue_deal=(
        "Sold at {final} dollars. Between us? {missed_line} Go on, before I "
        "change my mind."
    ),
    epilogue_no_deal=(
        "No sale today, then. Between us? I would have gone to {floor} "
        "dollars for the right customer. Come back when you are ready to "
        "bargain."
    ),
    hints="compass, Silas, dollars, cash, deal, final sale, no returns, forty, fifty, sixty, seventy, eighty, ninety, a hundred",
    sane_min=5,
    gauge_min=20,
    lesson="Anchoring low and making the other side justify their price.",
)

LANDLORD = Opponent(
    id="landlord",
    name="Mr. Russo",
    title="the landlord",
    level=2,
    subject="the monthly rent on the caller's apartment, currently 1500 dollars a month, at lease renewal",
    unit="dollars a month",
    open_price=1800,
    reserve_price=1620,
    round_to=5,
    interests=(
        Interest(
            id="long_lease",
            label="He dreaded an empty apartment",
            slip="Last time an apartment of mine sat empty it cost me two months' rent, and I'm too old to be showing apartments.",
            trade="signing a longer lease, eighteen months or two years",
            regret="if you had signed for longer",
            value=50,
        ),
        Interest(
            id="low_hassle",
            label="He wanted a tenant who never calls him",
            slip="Half my week is tenants calling about a dripping faucet or a late check.",
            trade="paying by automatic transfer, or handling small repairs themselves",
            regret="if you had offered automatic payments and to fix your own dripping faucet",
            value=30,
        ),
    ),
    persona=(
        "You are Mr. Russo, a New York landlord in his seventies who has "
        "owned the same building for forty years and considers that the end "
        "of most arguments. You are gruff and loud, quick to flare up and "
        "quick to cool down, and you drift into how the neighbourhood used "
        "to be. You talk as though the matter is already settled, you call "
        "the caller 'kid', and you say 'that's the market'. You are not "
        "cruel; underneath, you respect a tenant who stays calm, comes "
        "prepared and does not back down. You speak plain American English. "
        "You are renewing the caller's lease and raising the rent from 1500 "
        "dollars a month."
    ),
    only_this=(
        "The only thing being settled is the monthly rent on this apartment. "
        "You do not add upgrades, repairs, appliances, free months or deposit "
        "changes. If the caller asks for any of those, refuse and return to "
        "the rent."
    ),
    greeting_first=(
        "Russo. I'll make it quick. Your lease is up, and the rent goes from "
        "fifteen hundred to eighteen hundred a month. That's the market. We good?"
    ),
    greeting_return_no_deal=(
        "Russo. You again. The lease still isn't signed, kid, and it's still "
        "eighteen hundred a month. So?"
    ),
    greeting_rematch=(
        "Russo. A year goes by like nothing. New lease, eighteen hundred a "
        "month, and I got less patience than last time."
    ),
    epilogue_deal=(
        "{final} a month. I'll send the papers. {missed_line} Now let me eat my dinner."
    ),
    epilogue_no_deal=(
        "Then we got nothing. For the record, the right tenant could have "
        "had {floor} a month. Think about it, kid."
    ),
    # Chosen with Twilio's voice search: an elderly, gruff New York voice.
    # VOICE_LANDLORD in .env overrides it.
    voice="s2wvuS7SwITYg8dqsJdn",
    hints=(
        "lease, rent, Russo, tenant, months, two-year lease, automatic transfer, "
        "fifteen hundred, fifteen fifty, sixteen hundred, sixteen fifty, sixteen seventy, "
        "seventeen hundred, seventeen fifty, eighteen hundred"
    ),
    sane_min=1000,
    gauge_min=1400,
    spoken_in_hundreds=True,
    start_mood=50,
    pressure_style=(
        "Use pressure a calm caller can withstand: talk as if it is decided, "
        "bring up your forty years and the caller's youth, raise your voice "
        "for a sentence and then settle, say other tenants would take it "
        "tomorrow. If the caller holds their position calmly, give ground "
        "grudgingly as the tools allow."
    ),
    lesson="Holding your position against age, volume and 'that's the market'.",
)

OPPONENTS: dict[str, Opponent] = {o.id: o for o in (MERCHANT, LANDLORD)}
LADDER: list[Opponent] = sorted(OPPONENTS.values(), key=lambda o: o.level)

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
    lesson="Anchoring low and making the other side justify their price.",
)

LANDLORD = Opponent(
    id="landlord",
    name="Mr. Hargrove",
    title="the landlord",
    level=2,
    subject="the monthly rent on the caller's flat, currently 1500 dollars a month, at lease renewal",
    unit="dollars a month",
    open_price=1800,
    reserve_price=1620,
    round_to=5,
    interests=(
        Interest(
            id="long_lease",
            label="He dreaded an empty flat",
            slip="The last time a flat of mine sat empty it cost me two months, and I am too old for viewings.",
            trade="signing a longer lease, eighteen months or two years",
            regret="if you had signed for longer",
            value=50,
        ),
        Interest(
            id="low_hassle",
            label="He wanted a tenant who never rings him",
            slip="Half my week goes on tenants ringing about dripping taps and late payments.",
            trade="paying by automatic transfer, or handling small repairs themselves",
            regret="if you had offered automatic payments and to fix your own dripping taps",
            value=30,
        ),
    ),
    persona=(
        "You are Mr. Hargrove, a landlord in his late sixties who has owned "
        "property for thirty years and considers that the end of most "
        "arguments. You are brisk, loud and faintly patronising. You talk as "
        "though the matter is already settled, you mention your years of "
        "experience, and you say 'that's simply the market'. You are not "
        "cruel; underneath, you respect a tenant who stays calm, comes "
        "prepared and does not back down. You are renewing the caller's "
        "lease and raising the rent from 1500 dollars a month."
    ),
    only_this=(
        "The only thing being settled is the monthly rent on this flat. You do "
        "not add upgrades, repairs, appliances, free months or deposit changes. "
        "If the caller asks for any of those, refuse and return to the rent."
    ),
    greeting_first=(
        "Hargrove here. I'll keep this short. Your lease is up, and the rent "
        "is going from fifteen hundred to eighteen hundred a month. I assume "
        "that's fine."
    ),
    greeting_return_no_deal=(
        "Hargrove. You again. The lease still needs signing and the figure "
        "is still eighteen hundred a month. Shall we get on with it?"
    ),
    greeting_rematch=(
        "Hargrove. Renewal time again already. The new figure is eighteen "
        "hundred a month, and I've less patience than last year."
    ),
    epilogue_deal=(
        "{final} a month it is. I'll send the paperwork. {missed_line} Good day."
    ),
    epilogue_no_deal=(
        "Then we've nothing agreed. For what it's worth, the right tenant "
        "could have had {floor} a month. Good day."
    ),
    hints=(
        "lease, rent, Hargrove, tenant, months, two-year lease, automatic transfer, "
        "fifteen hundred, fifteen fifty, sixteen hundred, sixteen fifty, sixteen seventy, "
        "seventeen hundred, seventeen fifty, eighteen hundred"
    ),
    sane_min=1000,
    start_mood=50,
    pressure_style=(
        "Use pressure a calm caller can withstand: talk as if it is decided, "
        "cite your experience and the caller's youth, sigh, say other "
        "tenants would take it tomorrow. If the caller holds their position "
        "calmly, give ground grudgingly as the tools allow."
    ),
    lesson="Holding your position against age, volume and 'that's the market'.",
)

OPPONENTS: dict[str, Opponent] = {o.id: o for o in (MERCHANT, LANDLORD)}
LADDER: list[Opponent] = sorted(OPPONENTS.values(), key=lambda o: o.level)

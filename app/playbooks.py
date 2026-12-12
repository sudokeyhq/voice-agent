"""Negotiation playbooks: the tactics each side of the table really uses.

One playbook per category (purchase, rent, salary), shared by the personas in
it. The character chooses a tactic with the use_tactic tool; the engine checks
it fits the moment, and the caller is shown afterwards which tactics were used
on them and how to beat each one.

Tactics change the argument, never the price: the figure always comes from the
engine. The ideas draw on well-known negotiation books, summarised in our own
words; docs/playbooks.md lists them.
"""

from __future__ import annotations

from dataclasses import dataclass

# The moments the engine can tell apart; each tactic lists where it fits.
MOMENTS = ("opening", "holding", "conceding", "final", "insulted", "closing", "time_short")


@dataclass(frozen=True)
class Tactic:
    id: str
    name: str
    fits: tuple[str, ...]  # moments from MOMENTS
    how: str  # guidance for the character
    example: str  # a sample line, under 12 words
    technique: str  # the caller's counter, named
    counter: str  # how the caller beats it, in a sentence
    source: str  # where the counter comes from


VOSS = "Voss, Never Split the Difference"
FISHER_URY = "Fisher & Ury, Getting to Yes"
DIAMOND = "Diamond, Getting More"
CAMP = "Camp, Start with No"
SHELL = "Shell, Bargaining for Advantage"
BABCOCK = "Babcock & Laschever, Ask For It"

_SILENCE = Tactic(
    "silence", "Silence after the number", ("opening", "holding", "conceding"),
    "Say your figure, then stop and wait, inviting them to fill the gap.",
    "So, that's the number. ...Well?",
    "Mirror, don't fill", "Don't fill the silence by bidding against yourself: "
    "repeat their last words as a question, or restate your figure.", VOSS,
)


def _start_with_no(example: str) -> Tactic:
    return Tactic(
        "start_with_no", "Start with no", ("opening", "insulted"),
        "Say no first, flatly, to see whether they fold. Do not explain yet.",
        example,
        "No isn't the end", "A no is where it starts: ask \"what would make it work?\" "
        "and keep your figure on the table.", CAMP,
    )


SALARY = (
    Tactic(
        "band_ceiling", "Top of the band", ("opening", "holding", "final"),
        "Present your figure as the most the role pays: a fact, not a choice.",
        "That's already the top of the band for this level.",
        "Use their standard", "Ask what the band is and what puts someone at its top, "
        "then show you meet it.", DIAMOND,
    ),
    Tactic(
        "internal_equity", "Internal equity", ("holding", "final"),
        "Say paying more would be unfair to people already on the team.",
        "I can't pay you above people already doing this job.",
        "Objective criteria", "Equity follows role and level: argue your level with "
        "market data, not your need.", FISHER_URY,
    ),
    Tactic(
        "needs_approval", "Needs approval", ("holding", "insulted"),
        "Imply the number is not yours to change: someone above you would say no.",
        "Anything over this needs sign-off I won't get.",
        "Calibrated question", "Ask \"what would the approver need to see?\" and offer "
        "to supply it.", VOSS,
    ),
    Tactic(
        "most_accept", "Most people accept", ("opening", "holding"),
        "Make countering sound unusual, even a little rude.",
        "Honestly, most candidates take the offer as it stands.",
        "Ask, and ask high", "Countering is normal. Restate your number plainly, "
        "without apologising.", BABCOCK,
    ),
    Tactic(
        "sell_the_upside", "Sell the upside", ("holding", "conceding"),
        "Turn from money to growth, the team, the mission or equity.",
        "Think about where this role takes you in two years.",
        "Interests, not positions", "Agree it's exciting, then bring it back: "
        "\"and the base salary?\"", FISHER_URY,
    ),
    Tactic(
        "exploding_offer", "Exploding offer", ("final", "time_short"),
        "Put a deadline on the offer so they decide now.",
        "I need an answer today; the offer won't hold.",
        "Don't be needy", "Deadlines usually move: ask what happens if you need a "
        "day, or name your number now.", CAMP,
    ),
    _start_with_no("No. That's not going to work."),
    _SILENCE,
)

RENT = (
    Tactic(
        "market_comps", "That's the market", ("opening", "holding"),
        "Point to what similar places rent for nearby. Name no figures.",
        "Flats like this go for more two streets over.",
        "Objective criteria", "Bring your own comparables, and ask which places they "
        "mean.", FISHER_URY,
    ),
    Tactic(
        "other_viewings", "Others are interested", ("holding", "final"),
        "Claim other people want the place at this rent.",
        "I've got two viewings booked this week.",
        "Know their alternative", "A viewing isn't a tenant: a reliable one who stays "
        "is worth more to them.", SHELL,
    ),
    Tactic(
        "fixed_rate", "It's policy", ("opening", "holding"),
        "Present the rent as set by policy, not open to discussion.",
        "That's simply the rate for this unit.",
        "Use their standard", "Ask when the policy has flexed before: lease length "
        "and move-in date often move it.", DIAMOND,
    ),
    Tactic(
        "rise_is_normal", "Rises are normal", ("opening", "insulted"),
        "Frame the increase as ordinary, expected every year.",
        "Rents go up every year, you know that.",
        "Calibrated question", "Ask \"how did you arrive at this much, this year?\"",
        VOSS,
    ),
    Tactic(
        "under_market", "I'm being fair", ("holding", "conceding"),
        "Claim you are already charging less than you could get.",
        "Honestly, I'm already under what I could get.",
        "Label it", "Name their feeling (\"sounds like you feel you're giving a lot\"), "
        "then name your figure anyway.", VOSS,
    ),
    Tactic(
        "cost_of_moving", "Moving costs you", ("holding", "final"),
        "Remind them what moving would cost in time and money.",
        "Moving costs you more than this difference.",
        "Both sides have a BATNA", "An empty month and a new tenant hunt cost them "
        "too: say so.", FISHER_URY,
    ),
    _start_with_no("No. Can't do it at that."),
    _SILENCE,
)

PURCHASE = (
    Tactic(
        "flinch", "The flinch", ("opening", "insulted"),
        "React to their number as if it physically hurt.",
        "Ooh. You're killing me with that one.",
        "Don't bid against yourself", "It's theatre: don't move. Ask what they'd "
        "take instead.", SHELL,
    ),
    Tactic(
        "other_buyer", "Another buyer", ("holding", "final"),
        "Claim someone else wants it, maybe for more. Name no figure.",
        "A man offered more this morning; I said no.",
        "Calibrated question", "Ask \"then what's kept it from selling?\" and hold "
        "your figure.", VOSS,
    ),
    Tactic(
        "scarcity", "Won't last", ("holding", "time_short"),
        "Say it will be gone soon, so they must decide now.",
        "This won't last the weekend, I promise you.",
        "Don't be needy", "Urgency is a sales tool: be ready to walk, and say so "
        "calmly.", CAMP,
    ),
    Tactic(
        "sentimental", "What it's worth to me", ("opening", "holding"),
        "Talk about what you paid or what it means to you. Name no figure.",
        "I paid more than that for it myself.",
        "Interests, not positions", "What they paid isn't what it's worth now: ask "
        "why they're selling.", FISHER_URY,
    ),
    Tactic(
        "quality_pitch", "Sell the item", ("opening", "conceding"),
        "Talk up its condition, history or rarity.",
        "Look at the condition; they don't make them like this.",
        "Objective criteria", "Agree, then point to what similar items sell for.",
        FISHER_URY,
    ),
    Tactic(
        "take_it_or_leave_it", "Take it or leave it", ("final",),
        "Present your figure as the end of the road.",
        "That's it. Take it or leave it.",
        "Know your BATNA", "Decide whether it beats your best alternative; if not, "
        "walk away politely.", FISHER_URY,
    ),
    _start_with_no("No, no, no. Not for that."),
    _SILENCE,
)

PLAYBOOKS: dict[str, tuple[Tactic, ...]] = {"purchase": PURCHASE, "rent": RENT, "salary": SALARY}

# Which tactics suit each persona's character: (uses most, rarely).
FAVOURITES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "manager": (("sell_the_upside", "most_accept", "silence"), ("start_with_no",)),
    "startup_founder": (("sell_the_upside", "internal_equity"), ("band_ceiling",)),
    "hr_director": (("band_ceiling", "needs_approval", "most_accept"), ("sell_the_upside",)),
    "landlord": (("rise_is_normal", "market_comps", "start_with_no"), ("under_market",)),
    "property_manager": (("fixed_rate", "other_viewings", "market_comps"), ("start_with_no",)),
    "room_host": (("under_market", "other_viewings"), ("fixed_rate",)),
    "merchant": (("flinch", "quality_pitch", "start_with_no"), ("take_it_or_leave_it",)),
    "car_dealer": (("scarcity", "other_buyer", "take_it_or_leave_it"), ("sentimental",)),
    "bike_seller": (("sentimental", "other_buyer"), ("flinch",)),
}


def playbook(category: str) -> tuple[Tactic, ...]:
    return PLAYBOOKS.get(category, ())


def prompt_section(category: str, persona_id: str) -> str:
    """The playbook as the character reads it in its system prompt."""
    tactics = playbook(category)
    if not tactics:
        return ""
    most, rarely = FAVOURITES.get(persona_id, ((), ()))
    lines = []
    for t in tactics:
        mark = " (a favourite of yours)" if t.id in most else " (rarely your style)" if t.id in rarely else ""
        lines.append(f"- {t.id}: {t.name}{mark}. {t.how} Fits: {', '.join(t.fits)}. "
                     f"Like: \"{t.example}\"")
    return "\n".join(lines)

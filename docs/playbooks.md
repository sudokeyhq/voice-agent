# Negotiation playbooks

One playbook per category, shared by the three personas in it. These are the
tactics real negotiators on that side of the table use. The character chooses
which one to use each turn. The caller is shown, on the live page and the
scorecard, each tactic used on them and how to beat it.

The tactics and counters draw on ten well-known negotiation books (listed
below). Everything here is summarised in our own words; nothing is quoted.

The tactics live in `app/playbooks.py`; this page explains them. To change a
tactic, edit it there: the tests check every tactic fits known moments, has an
example under 12 words with no figures, and a counter with its source.

## Where the ideas come from

| book | the idea we use | where it shows up in the game |
|---|---|---|
| *Getting to Yes*: Fisher, Ury, Patton | Argue about interests, not positions. Use objective criteria. Know your best alternative if there's no deal (BATNA). | Hidden interests the caller uncovers; "cite a standard" counters; the walk-away move |
| *Never Split the Difference*: Voss, Raz | Tactical empathy: name the other side's feelings (labelling), repeat their last words (mirroring), ask "how" and "what" questions (calibrated questions), and never meet halfway by reflex. | Counters to most pressure tactics; the empathy and open-question moves; why meeting in the middle is left out |
| *Getting More*: Diamond | Use the other side's own standards and policies against them. Trade things you value differently. Move in small steps. | Counters to "it's policy" and "top of the band"; trades on each persona's trade list |
| *Start with No*: Camp | "No" is a safe answer, not a defeat. Neediness is weakness, so never show you must have the deal. | A character tactic (`start_with_no`); counters to deadlines and scarcity |
| *Ask for More*: Carter | Open with questions, and start with what the other side needs. | Counters built on "what" and "tell me" questions |
| *Bargaining for Advantage*: Shell | Leverage comes from who needs the deal more. Standards and norms carry weight. Anchor with high expectations. | The engine's opening figure is an anchor; counters that name the caller's leverage |
| *The Art of Negotiation*: Wheeler | Negotiation is improvised: read the moment and adapt, don't follow a script. | Why the character picks tactics by moment, not in a fixed order |
| *Ask For It*: Babcock, Laschever | Ask, and ask high. Prepare a target from market research. Don't accept the first offer. | The salary lessons; counters to "most people accept as offered" |
| *Be Who You Are to Get What You Want*: Peterman | Hold your ground when you're underestimated or brushed off. | Counters to tactics that make asking feel rude or naive |
| *Transformative Negotiation*: Federman | Who you are shapes how people respond to you, so prepare for that, not against it. | The coaching voice: plain and practical, never blaming the caller |

### What the engine already rewards

These caller moves already exist (`note_move` in the engine). The books give
each one a name the scorecard can teach:

| engine move | technique | from |
|---|---|---|
| `asked_open_question` (uncovers a hidden interest) | Interests, not positions; calibrated questions | Fisher & Ury; Voss; Carter |
| `offered_trade` (trading what they value) | Trade things valued differently | Diamond; Fisher & Ury |
| `gave_reason` | Objective criteria and standards | Fisher & Ury; Diamond; Shell |
| `showed_empathy` | Labelling and tactical empathy | Voss |
| `threatened_walk_away` | Knowing your BATNA | Fisher & Ury; Camp |
| `hedged_or_apologised` (penalised) | Ask without apologising | Babcock & Laschever; Carter |

## How a tactic is used

- In its silent tool step, the character calls `use_tactic` with the tactic's
  id, then speaks. Using a tactic is optional: plenty of turns need none.
- The engine logs it and replies with the tactic's guidance. It refuses a
  tactic that doesn't fit the moment, a second tactic in the same turn, and any
  tactic on the reply straight after one, so calls never sound like a list of
  techniques.
- **Tactics change the argument, never the price.** The figure always comes from
  the engine. No tactic may offer anything outside the persona's own trade list.
- Example lines are under 12 words, because replies already run long.

### Moments

The engine knows which of these the call is in. Each tactic lists where it fits.

| moment | when |
|---|---|
| `opening` | the caller's first figure, or the first turn after the greeting |
| `holding` | the engine held the figure (no concession this turn) |
| `conceding` | the engine gave ground |
| `final` | the engine's figure is its last one |
| `insulted` | the caller's figure was far out of reach |
| `closing` | a deal has been proposed and the yes is pending |
| `time_short` | the one-minute warning has fired |

---

## Salary negotiation (Anika, Rohan, Diane)

The employer's side: keep the number near the first offer, and make asking for
more feel risky or ungrateful.

| id | tactic | fits | how the character uses it | example line | how the caller beats it |
|---|---|---|---|---|---|
| `band_ceiling` | **Top of the band** | opening, holding, final | Present the figure as the most the role pays, a fact rather than a choice. | "That's already the top of the band for this level." | **Use their standard** (Diamond): ask what the band is and what puts someone at its top, then show you meet it. |
| `internal_equity` | **Internal equity** | holding, final | Say paying more would be unfair to people already on the team. | "I can't pay you above people already doing this job." | **Objective criteria** (Fisher & Ury): equity follows role and level, so argue your level with market data, not your need. |
| `needs_approval` | **Needs approval** | holding, insulted | Imply the number isn't theirs to change, and someone above would say no. | "Anything over this needs sign-off I won't get." | **Calibrated question** (Voss): "What would the approver need to see?" Then offer to supply it. |
| `most_accept` | **Most people accept** | opening, holding | Make countering sound unusual, even rude. | "Honestly, most candidates take the offer as it stands." | **Ask, and ask high** (Babcock & Laschever; Peterman): countering is normal. Restate your number plainly, without apologising. |
| `sell_the_upside` | **Sell the upside** | holding, conceding | Turn from money to growth, team, mission or equity. | "Think about where this role takes you in two years." | **Interests, not positions** (Fisher & Ury): agree it's exciting, then bring it back: "And what about the base salary?" |
| `exploding_offer` | **Exploding offer** | final, time_short | Put a deadline on the offer so the caller decides now. | "I need an answer today; the offer won't hold." | **Don't be needy** (Camp): deadlines usually move. Ask what happens if you need a day, or name your number now. |
| `start_with_no` | **Start with no** | opening, insulted | Say no first and plainly, to see whether the caller folds. | "No. That's not going to work." | **No isn't the end** (Camp; Voss): ask "What would make it work?" and keep your figure on the table. |
| `silence` | **Silence after the number** | opening, holding, conceding | Say the figure, then stop and wait, inviting the caller to fill the gap. | "So, that's the number. …Well?" | **Mirror, don't fill** (Voss): repeat their last words as a question, or simply restate your figure. |

Persona favourites:

| persona | uses most | rarely |
|---|---|---|
| Anika (friendly hiring manager) | `sell_the_upside`, `most_accept`, `silence` | `start_with_no` |
| Rohan (startup founder) | `sell_the_upside`, `internal_equity` ("everyone took a cut") | `band_ceiling` |
| Diane (HR director) | `band_ceiling`, `needs_approval`, `most_accept` | `sell_the_upside` |

---

## Rent agreement (Mr. Russo, Grant, Maya)

The landlord's side: make the rent feel like the market speaking, not a choice,
and make leaving feel costly.

| id | tactic | fits | how the character uses it | example line | how the caller beats it |
|---|---|---|---|---|---|
| `market_comps` | **That's the market** | opening, holding | Point to what similar places rent for. | "Flats like this go for more two streets over." | **Objective criteria** (Fisher & Ury): bring your own comparables and ask which places they mean. |
| `other_viewings` | **Others are interested** | holding, final | Claim other people want the place at this rent. | "I've got two viewings booked this week." | **Know their alternative** (Fisher & Ury; Shell): a viewing isn't a tenant. A reliable one who stays is worth more. |
| `fixed_rate` | **It's policy** | opening, holding | Present the rent as set by policy, not negotiable. | "That's simply the rate for this unit." | **Use their standard** (Diamond): "When has the policy flexed before?" Lease length and move-in date often move it. |
| `rise_is_normal` | **Rises are normal** | opening, insulted | Frame the increase as ordinary, expected every year. | "Rents go up every year, you know that." | **Calibrated question** (Voss): "How did you arrive at this much, this year?" |
| `under_market` | **I'm being fair** | holding, conceding | Claim they're already charging less than they could. | "Honestly, I'm already under what I could get." | **Label it** (Voss): "Sounds like you feel you're already giving a lot." Then name your figure anyway. |
| `cost_of_moving` | **Moving costs you** | holding, final | Remind the caller what moving would cost them in time and money. | "Moving costs you more than this difference." | **Both sides have a BATNA** (Fisher & Ury): an empty month and a new tenant hunt cost them too. |
| `start_with_no` | **Start with no** | opening, insulted | Turn the caller's figure down flatly before anything else. | "No. Can't do it at that." | **No isn't the end** (Camp; Voss): "What would you need to make it work?" |
| `silence` | **Silence after the number** | opening, holding, conceding | Say the figure, then stop and wait. | "That's the rent. …So?" | **Mirror, don't fill** (Voss): wait, or restate your figure. |

Persona favourites:

| persona | uses most | rarely |
|---|---|---|
| Mr. Russo (old-school landlord) | `rise_is_normal`, `market_comps`, `start_with_no` | `under_market` |
| Grant (property manager) | `fixed_rate`, `other_viewings`, `market_comps` | `start_with_no` |
| Maya (homeowner, spare room) | `under_market`, `other_viewings` | `fixed_rate` |

---

## Product purchase (Silas, Ray, Jess)

The seller's side: make the price feel like a bargain already, and make waiting
feel like losing it.

| id | tactic | fits | how the character uses it | example line | how the caller beats it |
|---|---|---|---|---|---|
| `flinch` | **The flinch** | opening, insulted | React to the caller's number as if physically hurt. | "Ooh. You're killing me with that one." | **Don't bid against yourself** (Shell; Voss): it's theatre. Don't move; ask what they'd take instead. |
| `other_buyer` | **Another buyer** | holding, final | Claim someone else wants it, maybe at a higher price. | "A man offered more this morning; I said no." | **Calibrated question** (Voss): "Then what's kept it from selling?" Hold your figure. |
| `scarcity` | **Won't last** | holding, time_short | Say it will be gone soon, so decide now. | "This won't last the weekend, I promise you." | **Don't be needy** (Camp): urgency is a sales tool. Be ready to walk, and say so calmly. |
| `sentimental` | **What it's worth to me** | opening, holding | Talk about what they paid or what it means to them. | "I paid more than that for it myself." | **Interests, not positions** (Fisher & Ury): ask why they're selling. Their reason is your leverage. |
| `quality_pitch` | **Sell the item** | opening, conceding | Talk up its condition, history or rarity. | "Look at the condition; they don't make them like this." | **Objective criteria** (Fisher & Ury): agree, then point to what similar items sell for. |
| `take_it_or_leave_it` | **Take it or leave it** | final | Present the figure as the end of the road. | "That's it. Take it or leave it." | **Know your BATNA** (Fisher & Ury): decide whether it beats your best alternative. If not, walk politely. |
| `start_with_no` | **Start with no** | opening, insulted | Refuse the caller's number flatly first. | "No, no, no. Not for that." | **No isn't the end** (Camp; Voss): "What would be fair to you?" |
| `silence` | **Silence after the number** | opening, holding, conceding | Say the figure, then stop and wait. | "That's my price. …Well?" | **Mirror, don't fill** (Voss): wait, or restate your figure. |

Persona favourites:

| persona | uses most | rarely |
|---|---|---|
| Silas (market trader) | `flinch`, `quality_pitch`, `start_with_no` | `take_it_or_leave_it` |
| Ray (used-car dealer) | `scarcity`, `other_buyer`, `take_it_or_leave_it` | `sentimental` |
| Jess (bike seller) | `sentimental`, `other_buyer` | `flinch` |

---

## Left out of version 1

- **Meeting in the middle.** The character offering to split the difference is
  a classic trap (Voss), and good to train against. But the engine decides
  every figure, so it would need an engine change to make "the middle" true.
- **Trading something other than the figure.** These need new engine trade types:
  - **Salary:** a signing bonus instead of base pay, an earlier salary review, extra PTO.
  - **Rent:** a smaller deposit, a free first month, the landlord fixing something first.
  - **Purchase:** throwing in extras (a case, a service), bundling two items.
- **Recognising more caller techniques.** Today a label counts as empathy and a
  calibrated question counts as an open question. Separate moves for mirroring,
  precise final figures, or naming a BATNA could reward them more finely later.

## Decisions

- `silence` and `start_with_no` are in all three playbooks; each persona's
  favourites decide how often they come up.
- Bluffs such as `other_buyer` and `other_viewings` are allowed, but the
  character may never invent a figure for them.
- A tactic at most every other reply, enforced by the engine.
- The live page and the browser scorecard name each technique and its source
  book. The text message leaves the tactics out: it has no room.

# The Haggle Line

Call a number and haggle with a sly AI merchant. Call back to face tougher
opponents: your landlord, then a hiring manager. Every call ends with a coach,
in a calmer voice, explaining your score and the tricks used on you.

Built for the Twilio Voice AI Hackathon, Track 2 (Voice-First NPC), with
**Twilio Conversation Relay**, Python and Claude (Google Gemini is also supported).

## Try it

- **Call:** the number on https://voice-agent.product.sudokey.in. Silas the
  merchant answers. Make a deal and call back from the same phone to face the
  landlord, then the hiring manager.
- **Or in the browser:** https://voice-agent.product.sudokey.in. Pick any of
  the 9 characters and watch the negotiation live. No sign-in, no code.

New to the code? [docs/onboarding.md](docs/onboarding.md) follows one call
through every file. The hackathon write-up and architecture are in
[docs/submission.md](docs/submission.md).

## How a call goes

1. You dial. **Silas the merchant** answers, already selling a brass compass
   for 120 dollars. There is no menu.
2. You bargain. He bluffs, sulks and counters. Ask him the right question and
   he lets slip what he needs besides money.
3. You agree a price or walk away. He tells you, in character, how low he
   would really have gone.
4. **Nora, your coach,** takes over in a warmer voice: your score out of 100,
   what you did well, one trick the character used on you (quoting what they
   said), how to beat it, and a tip. The full scorecard is on the page for
   browser calls, and texted with SMS on.
5. You call back. The line remembers you. Beat Silas and **Mr. Russo the
   landlord** picks up instead, raising your rent.

## The cast

On the phone, the line walks you up a ladder of three headline characters:

| Level | Opponent | The negotiation | The mistake it trains against |
|---|---|---|---|
| 1 | **Silas**, a market trader | A brass compass, opening at 120 dollars | Accepting the first price |
| 2 | **Mr. Russo**, a New York landlord | Rent going from 1,500 to 1,800 a month | Folding to age, volume and "that's the market" |
| 3 | **Anika**, a hiring manager | A job offer at 95,000 dollars a year | Apologising for your own number |

In the browser you pick who answers. There are three kinds of negotiation,
each with three people, each in their own voice:

| Product purchase | Rent agreement | Salary negotiation |
|---|---|---|
| **Silas**, market trader: a brass compass at 120 | **Mr. Russo**, old-school landlord: renewal at 1,800 | **Anika**, friendly hiring manager: 95,000 |
| **Ray**, used-car dealer: a 2016 Civic at 9,500 | **Grant**, polished British property manager: a new lease at 2,400 | **Rohan**, startup founder who pitches passion: 70,000 |
| **Jess**, moving away on Saturday: a road bike at 650 | **Maya**, homeowner with a spare room and a cat: 1,100 | **Diane**, by-the-book HR director: 78,000 |

Each has a hidden limit and two things they want besides money. Sellers and
landlords want a high number and the caller a low one; with employers it is
the other way round, and the same engine handles both.

## The idea: the model plays the character, the server owns the truth

The language model never decides a price. It reports what the caller did
through a few tools, and a deterministic engine decides what the opponent may
do next.

```mermaid
flowchart LR
    Caller((Caller)) -- "phone call, or browser call (Voice JS SDK)" --> Twilio[Twilio Voice]
    Twilio -- "POST /twiml" --> Server
    Twilio <-- "Conversation Relay WebSocket: text in, text out" --> Server[FastAPI server]
    Server <-- "streamed tokens + tool calls" --> LLM[Claude or Gemini]
    Server --> Engine[Negotiation engine: prices, limits, hidden interests, event log]
    Server --> DB[(SQLite: caller memory, numbers stored as hashes)]
    Server -- scorecard --> SMS[Twilio Messaging] --> Caller
```

| Tool the model calls | When | What the engine does |
|---|---|---|
| `caller_offer(amount)` | The caller names a number or says yes | Accepts, counters with a smaller concession each time, or refuses |
| `no_move()` | Small talk, half a sentence, an unclear number | Nothing changes |
| `note_move(move, trade_id)` | The caller asks a question, gives a reason, offers a trade, threatens to leave, apologises, is rude | Reveals a hidden interest, lowers the limit for a real trade, adjusts mood |
| `end_call(reason)` | The caller gives up | Closes the round |

What the engine guarantees, whatever the model says:

- The recorded deal price is never below the opponent's limit.
- Concessions shrink, and repeating a number earns half of what a new argument earns.
- Apologising for your offer makes the opponent concede less.
- A timid offer is accepted at once, and the parting line shows what it cost.
- A number past the opponent's own figure (asking an employer for less than it
  offered, or offering a seller more than they asked) is taken as said, never
  bargained back up for you.
- A number that does not fit the conversation (speech recognition hearing
  "sixteen seventy" as "$15.70") is confirmed with the caller before it counts.
- The scorecard is computed from logged events, not from the model's opinion.

Deal score = (opening price − final price) ÷ (opening price − best possible price).

## Run it

Requires Python 3.10 or newer.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
```

### 1. In the terminal, free (start here)

```bash
LLM_PROVIDER=mock python -m scripts.text_chat --fresh     # no API key at all
python -m scripts.text_chat --fresh                       # Claude; needs ANTHROPIC_API_KEY in .env
python -m scripts.text_chat manager --fresh               # pick the opponent: merchant, landlord, manager
```

This drives the same code as the phone line. Tune the characters here before
spending call minutes.

### 2. On the phone

You need an upgraded Twilio account (Conversation Relay is not on free
trials), a Twilio number with Voice, and [ngrok](https://ngrok.com/).

```bash
ngrok http 8080            # terminal 1: note the https forwarding address
python -m app.main         # terminal 2
```

In the Twilio Console, open your number and set **A call comes in** to
`https://YOUR-NGROK-HOST/twiml` (HTTP POST). Then call the number.

To hear one character every time while testing, set `FORCE_OPPONENT` in
`.env` to `merchant`, `landlord` or `manager`.

### 3. In the browser

The page at `/` places the same call from a browser, using Twilio's Voice
JavaScript SDK (WebRTC). It costs less than a phone call, needs no
international dialling, and shows the scorecard on the page.

While you talk, the page shows the negotiation live, streamed from the engine
over Server-Sent Events (`/live`): a gauge with the opponent's price and your
last offer, the opponent's mood, and a banner each time you uncover a hidden
interest. The opponent's limit stays hidden until the round ends; then the
gauge marks the best price anyone could have reached.

```bash
python -m scripts.twilio_setup YOUR-NGROK-HOST
```

The script points your Twilio number at this server, creates the TwiML App
and API key that browser calls need, and prints the lines to add to `.env`.
Restart the server and open `https://YOUR-NGROK-HOST/`. Run the script again
whenever the hostname changes.

If the page says browser calling is not set up, it lists the settings that
are missing. `python -m scripts.doctor` checks everything and says what to
do next; add `--online` to have it ask Twilio about your account as well.

The page is public, so it is guarded: tokens last ten minutes, each visitor
address is limited to `WEB_CALLS_PER_HOUR`, and setting `WEB_ACCESS_CODE`
makes the page ask for a code first.

### 4. On a server

Pushes to `main` are tested, built into an image on ghcr.io and rolled out by
Argo CD to k3s at https://voice-agent.product.sudokey.in, the same way as
sudokeyhq/workflow. See [deploy/README.md](deploy/README.md).

### 5. Scorecard texts

Set `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` and `SMS_ENABLED=true`. The text
is sent from the number that was called. Without it, phone callers still hear
the coach's debrief. Check Twilio's
messaging registration rules for the country you are texting before relying
on this: texts to US numbers need a registered sender (A2P 10DLC or a verified
toll-free number).

## Latency

Every turn logs where its time went:

```
turn 3 | first word 1.12s | total 1.30s | 17 words | {'model_calls': 2, 'tool_calls': 1, 'model_seconds': [0.48, 0.71], ...}
```

- **Report, then speak.** Each turn is two short model calls: the first is
  forced to report the caller's move through a tool and says nothing, the
  second speaks knowing the engine's answer. An earlier version let the
  character react before the tool ran; it was faster to the first word but
  produced lines the engine then contradicted.
- **Prompt caching.** The tools and system prompt (about 2,400 tokens) are
  cached, and so is the conversation so far. From the second model call on,
  nearly all input tokens are cache reads; the turn log shows `cache_read`,
  `cache_write` and `uncached` tokens for each model call.
- **Model choice.** `ANTHROPIC_MODEL` defaults to Claude Haiku, the fastest
  Claude model. With Gemini, `GEMINI_THINKING_LEVEL` trades reasoning time
  for a faster first word.
- **Turn-taking settings** (`EOT_THRESHOLD`, `TURN_MIN_SILENCE` and others in
  `.env.example`) control how quickly Twilio decides the caller has finished.
- **Host near Twilio.** Run the server in a US region for real calls; a
  laptop behind a tunnel adds a round trip across the world to every turn.

## Call traces and KPIs

With `PHOENIX_COLLECTOR_ENDPOINT` set, every call is sent to
[Arize Phoenix](https://github.com/Arize-ai/phoenix) as one trace: the call
(persona, channel, outcome, score), each turn (the caller's words, the reply,
time to first word, whether the caller cut in) and, inside each turn, Claude's
requests and the engine's tool calls. On the server Phoenix runs beside the
app at https://arize-phoenix.product.sudokey.in, behind Keycloak sign-in; see
[deploy/README.md](deploy/README.md#call-traces-phoenix).

`python -m scripts.kpis` reads the traces back and prints the voice-agent KPIs
with good / warning / critical bands: task success, turn latency, time to
first word, barge-in recovery and invented figures (the evals' number check,
run on every real reply), plus a per-persona table. Conversation Relay gives
the app text, not audio, so the two latencies are the server's share, and WER
and voice quality are not measured.

## Tests

```bash
pytest
```

147 tests: the engine's guarantees, the playbooks, a full call over a real WebSocket using the
mock model, caller memory, and the Claude and Gemini adapters' tool loops
against fake clients.

## Evals

The tests use a mock model; the evals measure the real one. 171 scripted calls
and 45 calls against a simulated caller check that Claude reports each caller
turn with the right tool calls and then speaks the engine's decision briefly and
in character. See [evals/README.md](evals/README.md) to run them and for what
they found.

<!-- eval-scores:start -->
_Last run 21 December 2026 on `claude-haiku-5-5` at commit `c076135`, one run of each set; 95% ranges in brackets, so moves of a few points between runs are noise. Updated automatically by the Evals workflow; see [evals/README.md](evals/README.md)._

| | Scripted calls (171) | Simulated calls (45) |
|---|---|---|
| Tool calls right | 95% (91–98) | – |
| No wrong tool call | – | 93% (82–98) |
| No caller move missed | – | 82% (69–91) |
| No leaked figure | 100% (98–100) | 100% (92–100) |
| No invented figure | 100% (98–100) | 98% (88–100) |
| Every reply short enough | 68% (61–75) | 31% (20–46) |
| In character | 99% (97–100) | 100% (92–100) |
| Call ended properly | – | 96% (85–99) |
| First spoken word, median | 1.12 s | 1.18 s |
<!-- eval-scores:end -->

## Playbooks

Each category has a playbook of tactics real negotiators on that side of the
table use: "top of the band" and "needs approval" for salaries, "that's the
market" and "other viewings" for rent, the flinch and "another buyer" for
purchases. The character picks one with the `use_tactic` tool when it fits the
moment, at most every other reply. The engine refuses one that doesn't fit, and
tactics never change a figure. The live page and the scorecard then name each
tactic used on the caller and how to beat it, with the technique's source:
*Getting to Yes*, *Never Split the Difference*, *Getting More* and others. See
[docs/playbooks.md](docs/playbooks.md).

## Layout

| File | Role |
|---|---|
| `app/opponents.py` | The cast: prices, limits, hidden interests, lines |
| `app/playbooks.py` | Negotiation tactics per category, and how a caller beats each one |
| `app/engine.py` | Negotiation rules, tools, scorecard |
| `app/llm.py` | System prompt, Claude and Gemini adapters, mock model |
| `app/session.py` | One phone call: turns, interruptions, wrap-up |
| `app/live.py` | Live view: pushes each call's state and moments to the page |
| `app/memory.py` | Who has called before and who they face next |
| `app/sms.py` | Scorecard text, or whether to read the score out instead |
| `app/tracing.py` | Call traces for Arize Phoenix |
| `app/main.py` | FastAPI: `/twiml`, `/ws`, `/call-ended`, `/token`, `/scorecard`, `/live` |
| `static/index.html` | Browser calling page |
| `scripts/text_chat.py` | Negotiate in the terminal |
| `scripts/twilio_setup.py` | Configure your Twilio number, TwiML App and API key |
| `scripts/kpis.py` | Voice-agent KPIs from the call traces in Phoenix |

## Safeguards

- Caller numbers are stored only as keyed hashes.
- The WebSocket accepts a call only with a token issued by `/twiml` for that call and that caller.
- Twilio signature validation on every webhook, on by default once `TWILIO_AUTH_TOKEN` is set.
- The server will not start with the default or a short `SECRET_KEY`.
- Calls end after `MAX_CALL_SECONDS` or `MAX_TURNS`, to protect credits. `CALL_WARNING_SECONDS`
  before the end, the character says time is nearly up and asks for a final number, and the
  browser page shows a countdown.
- Browser calls need a ten-minute token, are rate-limited per address, and can require an access code.
- Secrets live in `.env`, which is git-ignored.

## Adding an opponent

Add an `Opponent` to `app/opponents.py` with a category, prices, interests,
lines and a voice, and list it in `ALL_PERSONAS`. The engine, memory,
scorecard and browser page pick it up without other changes;
`test_every_persona_is_playable` checks its numbers hang together.

## Licence

MIT. See [LICENSE](LICENSE).

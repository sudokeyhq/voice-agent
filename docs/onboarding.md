# The Haggle Line: a guided tour of the code

For someone joining the project. Read it top to bottom once; it takes about
30 minutes with the code open beside it. By the end you should be able to
follow one phone call through every file it touches, and know where to make
the common changes.

## 1. What the product does

You phone a number (or press Call on the web page) and haggle out loud with a
character: Silas the market trader, Mr. Russo the landlord, Anika the hiring
manager, and six more on the web page. They bluff, sulk and counter. When the
round ends, by a deal or a walk-out, the character tells you how far they
would really have gone, and you get a scorecard by text and on the page.

Under the hood it is one Python web server (FastAPI). Twilio does everything
to do with sound; we only ever see text.

```
caller's phone or browser
        │  audio
        ▼
Twilio Conversation Relay ── speech-to-text, text-to-speech, turn-taking, barge-in
        │  text, over a WebSocket
        ▼
our server (app/) ── the character (Claude) + the negotiation engine (plain Python)
```

## 2. The one idea to hold on to

**The language model plays the character. The server owns the truth.**

Claude never decides a price. Each caller turn has two steps:

1. **Report (silent).** Claude reads what the caller said and calls tools that
   describe it: `caller_offer(amount=90)`, `note_move(move="threatened_walk_away")`,
   `ask_to_repeat()`, and so on.
2. **Speak.** The engine ([app/engine.py](../app/engine.py)) runs those tools
   and returns a decision: "counter at 99", "would accept 95, ask for a yes",
   "hold". Claude then says that decision out loud, in character.

Why it is built this way: a model left to negotiate on its own gives in to a
persistent caller, invents numbers, and contradicts itself. With the engine in
charge, every price is deterministic and logged, so the scorecard can be
trusted and the opponent cannot be talked past its limit. Most of the
interesting code exists to protect this split. When you are unsure where a
change belongs, ask: is this about *what happens* in the deal (engine) or *how
it is said* (prompt)?

## 3. The repository at a glance

| Path | What it is | Size |
|---|---|---|
| [app/main.py](../app/main.py) | The web server: Twilio webhooks, the WebSocket, the browser page's API | 320 lines |
| [app/session.py](../app/session.py) | One phone call from setup to hang-up (`CallSession`) | 420 |
| [app/llm.py](../app/llm.py) | The character's voice: system prompt, Claude / Gemini / mock adapters | 600 |
| [app/engine.py](../app/engine.py) | The negotiation rules, tools, scorecard (`Negotiation`) | 1,040 |
| [app/opponents.py](../app/opponents.py) | The 9 character sheets: prices, limits, hidden interests, lines, voices | 870 |
| [app/playbooks.py](../app/playbooks.py) | Real negotiation tactics the characters may use on you | 230 |
| [app/memory.py](../app/memory.py) | SQLite: who called before, how they did, which character is next | 130 |
| [app/live.py](../app/live.py) | Pushes the negotiation to the web page as it happens (SSE) | 190 |
| [app/sms.py](../app/sms.py) | Texts the scorecard | 40 |
| [app/tracing.py](../app/tracing.py) | Call traces for Arize Phoenix | 90 |
| [app/config.py](../app/config.py) | Every setting, read from the environment | 100 |
| [static/index.html](../static/index.html) | The whole web page: pick a character, call, live gauge, scorecard | 650 |
| [tests/](../tests) | 147 offline tests, no API key needed | |
| [evals/](../evals) | Paid tests of Claude's behaviour on 216 calls | |
| [scripts/](../scripts) | Terminal chat, Twilio setup, setup doctor, KPI report | |
| [deploy/](../deploy) | Kubernetes manifests, Argo CD app, deploy guide | |

Reading order for the code: `main.py` → `session.py` → `llm.py` →
`engine.py` → `opponents.py`. The rest supports them.

## 4. Follow one call

This is the whole life of a phone call. Every step names the function that
does it.

```mermaid
sequenceDiagram
    participant C as Caller
    participant T as Twilio
    participant M as main.py
    participant S as CallSession
    participant L as AnthropicLLM
    participant E as Negotiation

    C->>T: dials the number
    T->>M: POST /twiml (signed)
    M->>M: check signature, pick opponent (memory.choose_opponent)
    M-->>T: TwiML: <ConversationRelay> with greeting, voice, call token
    T->>C: speaks the greeting
    T->>M: WebSocket /ws "setup"
    M->>S: handle(setup): verify token, build Negotiation + LLM
    S->>L: warm() the prompt cache while the greeting plays
    C->>T: "I'll give you 60"
    T->>S: "prompt" message (text)
    S->>L: respond(text)
    L->>E: caller_offer(60)  [step 1: report, silent]
    E-->>L: {decision: counter, your_price: 99, ...}
    L-->>S: streamed words  [step 2: speak]
    S-->>T: "text" tokens
    T->>C: speaks the reply
    Note over S,E: ...more turns, until a deal, a walk-out or a limit...
    S->>S: _wrap_up: epilogue, scorecard, SMS, "end"
    T->>M: POST /call-ended
```

### Step by step

**1. Twilio asks what to do: `POST /twiml`** ([main.py](../app/main.py), `twiml`)

- Checks Twilio's signature (`_signed_by_twilio`), so nobody else can start calls.
- Looks up the caller's history and picks the opponent. Phone callers climb the
  ladder Silas → Russo → Anika (`memory.choose_opponent`); browser callers
  pick on the page, and the choice arrives as a signed call parameter.
- Returns TwiML: a one-second `<Pause>` (so the greeting's first words aren't
  lost while the call's audio connects; `GREETING_PAUSE_SECONDS`), then a
  `<ConversationRelay>` element with the WebSocket address,
  the greeting, the voice and the speech-recognition hints. It also passes a
  **call token**: an HMAC of the call id and caller number, so the WebSocket
  can prove it was started by this TwiML.

**2. The conversation opens: WebSocket `/ws`** ([main.py](../app/main.py), `relay`)

`relay` is deliberately tiny: it turns each JSON message into a dict and
hands it to `CallSession.handle`. `CallSession` knows nothing about
WebSockets; it just gets dicts and a `send` function. That is what lets the
same class run in tests, in the terminal chat and in the evals.

**3. Setup** ([session.py](../app/session.py), `_setup`)

- Verifies the call token. No valid token, no call.
- Builds a `Negotiation` for the opponent, and the LLM adapter with the system
  prompt (`build_system_prompt`), the tool list (`Negotiation.tool_specs`)
  and a `dispatch` function that runs tools on the engine.
- Starts the **cache warm-up** (`AnthropicLLM.warm`): a request with
  `max_tokens=0` that writes the long system prompt to Claude's prompt cache
  while Twilio is still speaking the greeting. The caller's first reply then
  reads it from the cache, which is faster.
- Starts the **watchdog** (`_time_limit`): a minute before the limit the
  character is told to wrap up, and at the limit the call ends whatever state
  it is in.

**4. A caller turn** ([session.py](../app/session.py), `_start_turn` → `_run_turn` → `_speak_turn`)

- Twilio sends `{"type": "prompt", "voicePrompt": "I'll give you 60", "last": true}`.
- Each turn runs as its own asyncio task, so a new turn or an interruption can
  cancel it.
- `_speak_turn` streams words from `llm.respond(text)` straight to Twilio as
  `{"type": "text", "token": ...}` messages. Twilio starts speaking the first
  words while the rest are still being generated. It also strips characters
  that can't be spoken and cuts a rambling reply at a sentence end after 45 words.

**5. Inside `respond`: the two steps** ([llm.py](../app/llm.py), `AnthropicLLM.respond`)

- The caller's words are sent with a private state line, e.g.
  `[state: your price 99 dollars; caller's last number 60; your mood: businesslike]`.
- Round 1 is made with `tool_choice={"type": "any"}`: Claude **must** call a
  tool and anything it says is thrown away.
- The tool calls go to the engine through `dispatch_in_order` (tactics last).
- Round 2 is made with `tool_choice={"type": "none"}`: Claude **must** speak,
  now knowing the engine's decision. Those words are streamed to the caller.

**6. The engine decides** ([engine.py](../app/engine.py), `Negotiation.dispatch`)

`caller_offer`, `note_move`, `answer_deal`, `ask_to_repeat`, `end_call`,
`use_tactic` and `no_move` each return a small dict: a `decision`, the price
to say, and an `instruction` written as a stage direction. Every decision is
appended to `negotiation.events`, which is what the scorecard, the live view,
the traces and the evals all read.

**7. The round ends** ([session.py](../app/session.py), `_after_turn` → `_wrap_up` → `_finalize`)

When the engine's status is no longer `open` (a deal, a walk-out, the turn or
time limit), the session:
- speaks the character's **epilogue**, which reveals how far they would have
  gone ("I had 45 in me, if you had worked out what else I wanted");
- computes the **scorecard** (`Negotiation.scorecard`) and saves it to SQLite
  (`_record`);
- hands over to **Nora, the coach** (`_debrief`, `Scorecard.debrief`): the
  score, one thing done well, one tactic the character used, quoted from the
  call (`Negotiation.note_spoken` keeps each tactic's line), how to beat it,
  and a tip. The TwiML declares a second `<Language>` (`COACH_LANGUAGE`, en-AU
  by default) with the coach's voice, and this message is tagged with it, so
  the same call speaks in a second voice. If Twilio refuses it, the debrief is
  said again in the character's voice;
- texts it if SMS is on (`sms.send_scorecard`);
- waits for the speech to finish, then sends `{"type": "end"}`.

If the caller simply hangs up, the WebSocket closes and `close()` does the
same bookkeeping, with the end reason `hung_up`.

## 5. The modules, one by one

### app/main.py: the web server

| Route | Who calls it | What it does |
|---|---|---|
| `POST /twiml` | Twilio, when a call starts | Picks the opponent, returns `<ConversationRelay>` TwiML |
| `WS /ws` | Twilio Conversation Relay | Text in and out for the whole call |
| `POST /call-ended` | Twilio, when the relay session ends | Logs Twilio's view of the end (errors we would not otherwise see) |
| `GET /` | Browser | The web page |
| `POST /token` | The page | A 10-minute Twilio access token for one browser call; rate-limited per address |
| `GET /scenarios` | The page | The characters by category, with this browser's record |
| `GET /live?call=CA...` | The page | Server-Sent Events: the negotiation as it happens |
| `GET /scorecard?call=CA...` | The page | The scorecard once the call is over |
| `GET /health` | Kubernetes probes | Liveness |

The `lifespan` function refuses to start with a weak `SECRET_KEY` and warns if
Twilio signature checks are off.

### app/session.py: one call

`CallSession` is a small state machine around one `Negotiation` and one LLM
adapter. The parts to understand:

- **Turns are tasks.** `_turn` holds the running turn. A new prompt or an
  interruption cancels it (`_cancel_turn`) before anything else happens.
- **Interruptions.** When the caller talks over the character, Twilio sends
  `{"type": "interrupt", "utteranceUntilInterrupt": "Fifty? Well..."}`. The
  session cancels the turn, and `llm.note_interruption` rewrites the
  character's last line in the history to only the part the caller actually
  heard. Otherwise the model would believe the caller heard everything.
- **Ending is protected.** Wrap-up runs as its own task, so a late
  interruption can't cancel the goodbye. `_closing` stops anything new from
  starting once the end has begun.
- **Live view.** After every tool call, `_publish` sends the engine's
  `snapshot()` and any new "moments" to `live.hub`.
- **Tracing.** One `call` span per call, one `turn` span per turn, one span
  per tool call (see section 7).

### app/llm.py: the character's voice

- `build_system_prompt` is the character prompt: the persona from the
  opponent sheet, how to speak on a phone (short, no lists, digits for
  figures), and the rules of the two-step turn. If you change how characters
  talk, you change it here or in the opponent sheet.
- `AnthropicLLM` is the main adapter. Worth knowing:
  - One shared `AsyncAnthropic` client per event loop (`shared_client`), so
    calls reuse open connections.
  - Two cache breakpoints: one on the system prompt (fixed for the call), one
    moving with the conversation (`cache_control` on the request).
  - Thinking is disabled by default for a faster first word
    (`ANTHROPIC_THINKING`).
  - It falls back gracefully if a model rejects `thinking=disabled` or a
    forced `tool_choice`.
  - `api_calls` and `timing` record usage and delays per turn, for the logs
    and the evals.
- `GeminiLLM` is the same interface for Google Gemini (`LLM_PROVIDER=gemini`).
- `MockLLM` is a regex-based stand-in with no API key
  (`LLM_PROVIDER=mock`). The tests use it, and it is the cheapest way to
  check the phone plumbing.

All three share one interface: `async for text in llm.respond(words)` and
`llm.note_interruption(heard)`. `make_llm` picks one from `LLM_PROVIDER`.

### app/engine.py: the rules of the deal

The heart of the project, and the file with the most tests. Key ideas:

- **Direction via `sign`.** A seller wants a high number; an employer offering
  a salary wants a low one. Rather than two code paths, every comparison is
  made on `sign * amount` (sign = +1 seller, −1 employer), so "better for the
  opponent" is always "larger". When you see `self._s * price`, that is it.
- **The opponent's state:** `standing` (their current figure), `limit`
  (their reserve price, improved by any trades the caller has made), `mood`,
  `concessions`, `pending_deal`.
- **Concessions shrink.** `_next_standing` moves 35% of the remaining gap,
  shrinking by 0.6 each time. It halves if the caller did nothing new since
  the last concession or hedged ("sorry, would you maybe…"), and grows if they
  gave a reason. Persistence alone stops paying.
- **No deal without a clear yes.** When a number works, the engine *proposes*
  (`_propose` → `pending_deal`) and the character must ask "do we have a
  deal?". Only `answer_deal(accepted=True)` closes it. Speech recognition
  turns "a hundred and ten?" into "A $110." often enough that this matters.
- **Misheard numbers.** A figure far out of range, or one that moves the wrong
  way, is checked with the caller before it counts (`decision: "confirm"`).
- **Hidden interests.** Each opponent wants two things besides money (Silas
  wants cash today, for example). A good open question makes them let it slip
  (`note_move("asked_open_question")`); offering it
  (`note_move("offered_trade", trade_id=...)`) lowers their limit.
- **One turn, one figure.** If two tool results in one turn name different
  figures, the later one says "this replaces the earlier figure", so the
  character never reads out a contradiction. The tests in
  [test_turn_consistency.py](../tests/test_turn_consistency.py) each replay a
  real case of this found by the evals.
- **Outputs:** `snapshot()` for the live view (never the limit), `state_line()`
  for the model each turn, `tool_specs()` for the model's tool list,
  `scorecard()` and `epilogue()` at the end.

**The scorecard** (`Negotiation.scorecard`) is out of 100:

| Part | Points | Earned by |
|---|---|---|
| Deal | 50 | How far from the opening price toward the best possible price |
| Opening | 15 | An ambitious first offer |
| Discovery | 15 | Hidden interests found |
| Discipline | 10 | Not raising your own offer while they stood still, never going past their own figure |
| Clarity | 10 | Not hedging or apologising |

Labels: Shark (85+), Sharp (65+), Getting there (40+), Soft touch.

### app/opponents.py: the cast

Each character is a frozen `Opponent` dataclass: the prices (`open_price`,
`reserve_price`, `round_to`), the two `Interest`s, the persona text, the
greetings (first call, return after no deal, rematch after a deal), the
epilogues, the ElevenLabs voice id, speech-recognition `hints` and the
category. `ALL_PERSONAS` lists all nine; `LADDER` is the three a phone caller
meets in order.

`best_floor` (a property) is the best price a perfect caller could reach: the
reserve price with every trade made. The scorecard measures against it.

### app/playbooks.py: tactics

Each category (purchase, rent, salary) has a playbook of real tactics drawn
from negotiation books: strategic silence, "that's the band", "other tenants
would take it". The character may pick one with the `use_tactic` tool. The
engine checks it fits the moment (no "top of the band" while agreeing to
your figure), and the page shows afterwards which tactics were used on the
caller and how to beat each one. Tactics change the *argument*, never the
price. [docs/playbooks.md](playbooks.md) lists the sources.

### app/memory.py: who called before

SQLite, two tables: `rounds` (one row per finished round) and `scorecards`
(the text shown on the page). **Phone numbers are never stored**: callers are
keyed by an HMAC of their number (`caller_key`), enough to recognise a
returning caller and nothing more. `choose_opponent` walks the ladder;
`greeting_for` picks the right greeting.

### app/live.py: the live view

`LiveHub` keeps one channel per call in memory. The session publishes state
and "moments" (a new offer, a price drop, an interest found, a tactic
used); the page subscribes to `GET /live` over Server-Sent Events. Everything
runs on one event loop, so there are no locks. Old channels are pruned.

### app/sms.py, app/config.py, app/tracing.py

- `sms.py` texts the scorecard only to real phone numbers and only with
  `SMS_ENABLED=true`. A failed text never breaks a call.
- `config.py` holds every setting, each with a comment. `RELAY_TUNING` passes
  turn-taking settings (end-of-turn threshold, interrupt sensitivity, speech
  model) to Twilio only when set.
- `tracing.py` is covered in section 7.

### static/index.html: the web page

One file, plain JavaScript, no build step. It loads the scenarios, gets a
token from `/token`, places the call with the Twilio Voice JavaScript SDK
(vendored in `static/vendor/`), opens `/live` for the gauge, and fetches
`/scorecard` when the call ends. The browser identifies itself with a
random visitor id kept in local storage.

## 6. Security, in one place

| Risk | Guard | Where |
|---|---|---|
| Someone forges Twilio webhooks | Twilio signature check on `/twiml` and `/call-ended` | `main._signed_by_twilio` |
| Someone opens `/ws` directly, posing as a caller | HMAC call token from our own TwiML, tied to the call and number | `session.call_token` |
| Server runs with a guessable key | Refuses to start with a weak `SECRET_KEY` | `main.lifespan` |
| Phone numbers leak | Stored only as an HMAC | `memory.caller_key` |
| The page reveals the opponent's limit | `snapshot()` never includes it; tested | `engine.snapshot`, `test_live.py` |
| A public page drains credit | Per-address hourly limit, optional access code | `main._allow_another_call` |
| A call runs forever | Time and turn limits, watchdog task | `session._time_limit`, `config.MAX_*` |
| The caller talks the character out of its rules | The engine owns prices; evals test jailbreak attempts | `engine.py`, `evals/` |

## 7. Testing, evals and observability

**Tests** (`pytest -q`, about 147, all offline). They run on the mock model,
or on scripted fake Claude responses, with your own `.env` kept out
([tests/conftest.py](../tests/conftest.py)).

| File | Covers |
|---|---|
| `test_engine.py` | The engine's promises: no price the server wouldn't give |
| `test_turn_consistency.py` | Real bad turns found by the evals, replayed |
| `test_call_flow.py` | A whole call over a real WebSocket, with the mock model |
| `test_anthropic_adapter.py` | The two-step turn, caching, warm-up, interruptions, with a fake Claude |
| `test_gemini_adapter.py` | The same for Gemini |
| `test_live.py` | The live view never shows the limit |
| `test_playbooks.py` | Tactics fit their moments |
| `test_tracing.py`, `test_kpis.py` | Traces and the KPI report |

**Evals** ([evals/README.md](../evals/README.md)) test Claude itself, and cost
money (about $1.50 for both sets). There are 171 scripted calls (19 situations
× 9 characters) and 45 simulated calls (Claude Sonnet playing a caller). Code
checks what the engine logged and whether the character invented any figures.
A Sonnet judge grades staying in character. Run them after any prompt change.
They refuse to run if an eval file changed without being approved
(`--approve-harness`), so the yardstick can't move quietly.

**Observability.** Every call is a trace in Arize Phoenix
(https://arize-phoenix.product.sudokey.in, Keycloak sign-in):

```
call (session.id = CallSid)        persona, channel, outcome, score
├── turn 1                         caller's words, reply, first-word latency, interrupted?
│   ├── Claude requests            tokens, cache reads (OpenInference instrumentor)
│   └── caller_offer (tool)        arguments, engine decision
└── turn 2 ...
```

`python -m scripts.kpis --url https://arize-phoenix.product.sudokey.in` turns
these traces into voice-agent KPIs: task success, P95 turn latency,
barge-in recovery, invented-figure rate, and a per-character table.

## 8. Running it yourself

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
```

```bash
pytest -q
```

```bash
LLM_PROVIDER=mock python -m scripts.text_chat --fresh
```

```bash
python -m scripts.text_chat landlord --fresh
```

The text chat drives the real `CallSession`, so it's the fastest way to try
prompt or engine changes. The last command needs `ANTHROPIC_API_KEY` in `.env`.
For a real call, see the README's "Run it" section (ngrok plus
`scripts/twilio_setup.py`). `python -m scripts.doctor` says which settings
are missing.

## 9. How it ships

```
push to main ─► GitHub Actions: pytest, build image, push to ghcr.io,
                commit the new image tag into deploy/k8s/
            ─► Argo CD sees the commit ─► rolls out to k3s on the GCP VM
```

Settings live in a Kubernetes Secret on the VM, never in git or in the image.
[deploy/README.md](../deploy/README.md) has the commands, including how to
change a setting and read the logs.

## 10. Common changes, and where they go

| I want to... | Change | Then |
|---|---|---|
| Add a character | A new `Opponent` in `opponents.py`, listed in `ALL_PERSONAS` | `pytest` (`test_every_persona_is_playable` checks the numbers); try it in `text_chat`; run the evals with `--only <id>` |
| Change how characters talk | `build_system_prompt` in `llm.py`, or the persona text | Run the evals: prompt changes are where regressions hide |
| Change how hard a character bargains | `reserve_price`, `interests` in the sheet, or `_next_standing` in the engine | `pytest`; engine tests pin the behaviour |
| Add a tool | A method on `Negotiation`, a case in `dispatch`, a spec in `tool_specs`, a line in the prompt rules | An engine test, plus an eval case |
| Tune turn-taking or speech recognition | `TURN_*`, `EOT_THRESHOLD`, `TRANSCRIPTION_*` env vars (`RELAY_TUNING`) | A real call; no code change |
| Change a voice | `voice=` in the sheet, or `VOICE_<ID>` in the environment | A real call |
| Change the scorecard | `Negotiation.scorecard` and `Scorecard.to_sms` | `pytest` |

Before you push: `pytest -q`, and the evals if you touched a prompt, a tool
or anything the model reads.

## 11. Glossary

| Term | Meaning |
|---|---|
| **Conversation Relay** | Twilio's service that turns a call into text over a WebSocket and speaks our text back |
| **TwiML** | Twilio's XML for telling a call what to do |
| **CallSid** | Twilio's id for one call (`CA...`). Our key for traces, the live view and the scorecard |
| **standing** | The opponent's current figure |
| **reserve price / limit** | How far the opponent will go before trades / after them |
| **best floor** | The best figure a perfect caller could reach |
| **interest / trade** | Something the opponent wants besides money / the caller offering it |
| **pending deal** | A figure both sides seem to agree on, waiting for the caller's clear yes |
| **sign** | +1 for a seller, −1 for an employer. Flips every comparison |
| **state line** | The private `[state: ...]` line sent to the model with each turn |
| **barge-in** | The caller talking over the character |
| **ladder** | The order phone callers meet the three headline characters |
| **moment** | A notable event for the live view (offer, concession, interest found) |

## 12. A first-day exercise

1. Run `pytest -q` and see it pass.
2. Run `LLM_PROVIDER=mock python -m scripts.text_chat --fresh` and type, one
   line at a time: `60`, `I can pay cash today`, `yes`, `yes`. Silas goes
   120 → 99 (a counter) → 91 (the cash trade lowers his limit). The first
   "yes" only proposes a deal at 91; the second closes it. The `[engine: ...]`
   lines show each tool call, and the scorecard prints at the end.
3. Open [engine.py](../app/engine.py) at `caller_offer` and find the line that
   decided each reply.
4. Read `test_a_trade_alone_still_stops_at_the_callers_own_number` in
   [test_turn_consistency.py](../tests/test_turn_consistency.py), and work out
   from the engine why the answer is 1700.
5. With an API key, run the same chat on Claude (`python -m scripts.text_chat --fresh`),
   then find your turns in the logs: `first word` is what a caller would feel.

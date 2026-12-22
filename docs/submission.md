# The Haggle Line: hackathon submission

Twilio Voice AI Hackathon, Track 2 (Voice-First NPC). Paste the sections below
into the submission form. Fill in the video link first.

| | |
|---|---|
| Phone number | **+1 (806) 621-8588** |
| Web page (call from the browser) | https://voice-agent.product.sudokey.in |
| Code (MIT licence) | https://github.com/sudokeyhq/voice-agent |
| Demo video | **TODO: the public YouTube link** |
| Login | None. No access code is needed. |

---

## Text description

**The Haggle Line is a phone number you call to practise negotiating against
characters who push back.**

Silas, a market trader, answers already selling a brass compass for 120
dollars. You bargain out loud. He bluffs, sulks and counters. Ask the right
question and he lets slip what he needs besides money, which you can trade for
a better price. Agree a price or walk away, and he tells you, in character,
how low he would really have gone. Then Nora, a coach with a warm, calm
voice, takes over: your score out of 100, what you did well, one trick Silas
used on you, quoted from your own call, how to beat it, and a tip. Call back and the line remembers you. Beat Silas and Mr. Russo the
landlord picks up, raising your rent. Beat him and you face Anika, a hiring
manager making you a job offer. The web page adds six more characters across
three kinds of negotiation (buying, renting and salary), each with their own
voice.

**Who it's for:** anyone who freezes when it's time to negotiate. That means
graduates facing their first salary offer, renters facing a rent rise, and
anyone who has paid the sticker price because asking felt awkward. Reading
about negotiation doesn't help in the moment. Practising out loud against
someone who pushes back does. Each scorecard names the tactics the character
used on you ("top of the band", "other tenants would take it") and how to beat
each one, drawn from well-known negotiation books.

**What makes it different:** the AI plays the character but never decides a
price. Each turn, Claude first reports what the caller did by calling tools.
A deterministic negotiation engine on the server then decides the
counter-offer, and only then does Claude say it, in character. The characters
can't be sweet-talked past their limit, never invent a figure, and are scored
on what really happened, not on the model's opinion.

**How it uses Twilio:**
- **Conversation Relay** runs the call: speech recognition, ElevenLabs voices
  for each character, turn-taking, and barge-in. When the caller cuts in,
  the character's memory is rewritten to only what the caller actually heard.
  A second `<Language>` voice lets the coach speak in a different voice from
  the character, in the same call.
- **Programmable Voice** gives each character a phone number and a TwiML
  webhook. Signature checks keep anyone else from starting calls.
- The **Voice JavaScript SDK** lets people call from the web page, with a live
  gauge of both sides' numbers during the call.
- **Programmable Messaging** can text the scorecard after the call.

---

## How to test it (for judges)

1. **Call the number.** Silas answers. A call lasts up to 6 minutes.
2. Things to try:
   - Ask "Why is it so expensive?". He lets slip a hidden need.
   - Offer what he needs ("I can pay cash today").
   - Make a low offer and hold it.
   - Talk over him mid-sentence.
   - Say "deal" to close. He asks you to confirm the figure first.
3. **When the round ends,** he reveals his real limit. Then Nora, the coach,
   explains your score in a different voice, and quotes a trick he used on you.
4. **Call back from the same phone.** If you made a deal, the landlord picks
   up; otherwise Silas remembers you.
5. **Or use the web page,** to pick any of the 9 characters and watch the
   negotiation live: both numbers on a gauge, the character's mood, and each
   hidden interest as you find it. Browser calls need a microphone and
   are limited to 12 per hour per address.

---

## Architecture

```
 caller's phone ─┐                        ┌─ ElevenLabs voices
 web page (SDK) ─┴─► Twilio Voice ─► Conversation Relay  (speech-to-text, text-to-speech, barge-in)
                                          │  text over a WebSocket
                                          ▼
               FastAPI server on Kubernetes (k3s, Google Cloud)
               ├─ CallSession: one per call; turns, interruptions, time limits
               ├─ Claude Haiku 5.5: plays the character, reports moves through tools
               ├─ Negotiation engine: deterministic prices, concessions, scoring
               ├─ SQLite: who called before (numbers stored only as a keyed hash)
               └─ Live view: Server-Sent Events to the web page
                                          │  traces
                                          ▼
                       Arize Phoenix: every call, turn, model request and tool call
```

**One turn:**
1. Conversation Relay sends the caller's words as text.
2. Claude is called with the tools forced on and must report what the caller
   did: `caller_offer(60)`, `note_move("offered_trade", "cash_today")`,
   `ask_to_repeat()`, and so on. It says nothing yet.
3. The engine applies its rules and returns a decision, e.g. "counter at 99"
   or "would accept 91, ask for a clear yes". Concessions shrink each round,
   and grow only when the caller does something new: a reason, a trade, a
   question. Nothing closes until the caller says a clear yes, because speech
   recognition turns "a hundred and ten?" into "A $110." surprisingly often.
4. Claude is called again with tools off and speaks the decision in
   character. The words stream to Twilio as they're generated, so the voice
   starts before the sentence is finished.

**Speed:**
- Claude Haiku with thinking off.
- The roughly 2,400-token character prompt is written to Claude's prompt cache
  while the greeting is still playing, so even the first reply reads from it.
- One shared connection to the API.
- Replies are capped at about two short sentences.

In the evals, the median time from the caller's words to the first spoken
word is about one second on the server.

**Safety and cost:**
- Twilio signature checks on every webhook.
- A signed token ties each WebSocket to the call our server set up.
- Phone numbers are stored only as a keyed hash.
- The opponent's limit is never sent to the page while the round is open.
- Time and turn limits on every call, and an hourly limit on browser calls.

**How quality is measured:**
- **Offline tests:** 147, covering the engine's guarantees and a whole call
  over a real WebSocket.
- **Paid evals** of the real model on 216 calls: 171 scripted and 45 against a
  simulated caller played by Claude Sonnet, which also judges whether the
  character stayed in character. In the latest run:
  - right tool calls on 95% of scripted calls;
  - in character on 98–100%;
  - no leaked figures, and at most one invented figure in 216 calls, across
    the last three runs.
- **Phoenix traces** of every live call. A KPI script reads them back: task
  success, P95 turn latency, barge-in recovery, invented figures.

**Built with:** Twilio Conversation Relay, Programmable Voice, Voice
JavaScript SDK, Programmable Messaging, Claude Haiku 5.5 (Anthropic), Python
and FastAPI, ElevenLabs voices, SQLite, Arize Phoenix, k3s and Argo CD on
Google Cloud.

# The Haggle Line: demo video script (3:00)

Twilio Voice AI Hackathon, Track 2 (Voice-First NPC). Submissions close
Mon Jan 25, 5 PM PT. The rules for the video:

- **Under 3 minutes.** Judges don't have to watch past 3:00.
- **A live call working in the first 10 to 15 seconds.** The cold open below
  does this.
- **Explain the agent, its audience and Twilio's role.** These are the
  "Who it's for" and "How it works" sections.
- **Public on YouTube.** Unlisted, private and Vimeo videos are not accepted.

**How to read this script**
- **YOU** lines are what you say on the call. Say them exactly: the engine's
  prices below depend on them.
- **CHARACTER** lines are approximate. The model words them differently each
  time, but the **prices are fixed by the engine** and should match.
- **VO** is narration recorded separately and laid over the footage.
  At about 150 words a minute, each VO block is timed to fit its slot.

---

## 0:00–0:12 · Cold open (show the app within 10 seconds)

**SCREEN** The browser page mid-call, the live card filling the frame. The
gauge needle drops from 99 to 91 while the "Trade accepted" moment appears.

**AUDIO** Silas, mid-sentence, from the call in the next section (use the
"cash today" reply).

**VO**
> This is The Haggle Line. You call, and haggle out loud with a stubborn
> character. Every price he gives you is decided by the server, not the model.

## 0:12–0:25 · Who it's for

**SCREEN** The page's landing view: "Someone stubborn is waiting on the
other end." Slow zoom on the Call button.

**VO**
> Most of us never practise negotiating, then face a landlord or a salary
> talk cold. This is a safe place to practise: just a phone call, with a
> scorecard at the end.

## 0:25–1:45 · One full call with Silas

**SCREEN** Click **Call the line**. Keep the live card visible the whole
time. No VO in this section: let the call play.

| # | YOU say | CHARACTER (approx.) | Page shows |
|---|---|---|---|
| 0 | *(he answers)* | "Ah, a customer with a good eye! This brass compass guided a captain around the Cape. For you, a hundred and twenty dollars, and I am robbing myself." *(fixed greeting)* | Silas at **120** |
| 1 | "What makes it worth a hundred and twenty?" | Lets slip the stall rent is due tonight. | **Hidden interest found!** banner: *He needed cash today* |
| 2 | "Forty dollars." | Offended, counters. | You **40**, Silas drops to **99** |
| 3 | "I'll pay cash. Right now, today." | Brightens, accepts the condition. | *Trade accepted*, Silas **91** |
| 4 | "What else is bothering you?" | Complains about a refund last week. | Banner: *He dreaded another refund* |
| 5 | "Then it's a final sale. No returns, ever." | Agrees, gives ground. | *Trade accepted*, Silas **84** |
| 6 | "Sixty." | Grumbles: "60, then. Do we have a deal?" | Pill: *Deal at 60? Say yes or no* |
| 7 | "Yes. Deal." | Agrees. | **Deal at 60** |
| 8 | *(listen)* | "Sold at 60 dollars. Between us? I would have gone to 45 if you had pushed once more. Go on, before I change my mind." *(fixed parting line)* | Dashed line at **45**, *Score 90/100, Shark* |

**Editing:** keep turns 1, 3 and 6 complete, and trim the silences between
turns. If the take runs long, cut turn 4's answer down to its first sentence.

## 1:45–1:58 · The scorecard

**SCREEN** Scroll to the scorecard on the page. If SMS is on, cut to your
phone receiving the same text. On a phone call without SMS, the line reads the
score out after the parting line: a few seconds of that audio works here too.

**VO**
> The scorecard comes from the engine's log, not the model's opinion: how
> far you got below the opening price, whether you found what he wanted,
> and whether you hedged.

## 1:58–2:18 · Call back: the line remembers you

**SCREEN** Click **Call the line** again. The live card now reads
*Mr. Russo the landlord*, with a gauge from 1400 to 1800.

| YOU say | CHARACTER (approx.) | Page shows |
|---|---|---|
| *(he answers)* | "Russo. I'll make it quick. Your lease is up, and the rent goes from fifteen hundred to eighteen hundred a month. That's the market. We good?" | Russo at **1800** |
| "Fifteen fifty." | Scoffs, calls you kid, counters. | You **1550**, Russo **1740** |

Cut after his counter.

**VO** (over the end of the clip)
> Beat Silas and your landlord picks up instead, with a different voice, a
> different temper and different things he cares about.

## 2:18–2:45 · How it works

**SCREEN** The diagram from the README, then a split screen: the call on
the left, the server log on the right showing tool calls such as
`caller_offer(40) -> counter` and `cache_read` numbers.

**VO**
> Twilio Conversation Relay turns speech into text. Claude plays the
> character, but it can't name a price. It reports what you did through
> tools, and a deterministic engine decides what he may offer next. So he
> can't be talked below his limit, and the score can't be argued with.
> Prompt caching keeps each reply fast.

## 2:45–3:00 · What's next

**SCREEN** The landing page, with the phone number and the page address on
screen.

**VO**
> Next: a salary talk with a boss, and coaching that replays the moment
> that cost you most. Call the number, or open the page and start
> haggling.

---

## Before recording

- [ ] Merge the `review-fixes-live-view` PR and restart the server.
- [ ] In `.env`: set a new `SECRET_KEY` and remove `VALIDATE_TWILIO_SIGNATURE=false`.
- [ ] `LLM_PROVIDER=anthropic`, not `mock`.
- [ ] Make one real browser call to confirm the live card updates through Twilio.
- [ ] Start from a fresh caller, so Silas answers and greets you as a new
      customer: use a new browser profile, or clear the page's saved visitor
      id in the browser's local storage.
- [ ] Silas's call is about 7 turns and Russo's about 2. With
      `MAX_CALL_SECONDS=360` and `MAX_TURNS=40` there is plenty of room.

## Recording

- **Screen and audio:** OBS Studio, capturing the browser window at a large
  zoom (125–150%) plus both your microphone and desktop audio.
- **Headset:** wear one, so his voice doesn't leak into your mic and
  interrupt his turn.
- **Clean screen:** close notifications and other tabs.
- **Takes:** do 3–5 and keep the one where both banners appear and the deal
  lands at 60.
- **If a price comes out different,** the model reported a turn differently
  (for example, it didn't log the cash offer as a trade). Keep going if the
  call still flows; otherwise retake.
- **VO:** record it separately in a quiet room, then lay it over the footage.

## Submitting

- Upload to **YouTube as Public**, then open the link in a logged-out
  private window to check it plays.
- Record a rough one-take version as soon as possible and upload it early.
  YouTube can't replace a video's file, so the final cut gets a new link:
  put that link in the submission and delete the draft.
- Keep the server and the phone number running until judging ends
  (Feb 16, 5 PM PT). Leave `WEB_ACCESS_CODE` unset, so judges can call from
  the page without a code; the hourly limit per address still applies.
- The text for the submission form is in [submission.md](submission.md).

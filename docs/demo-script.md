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
- **Cards** are ready-made 1920×1080 images in [video/](video/): the title,
  the "How it works" diagram and the end card. `video/*.html` are their
  sources; `video/render.sh` remakes the PNGs after an edit.

---

## 0:00–0:12 · Cold open (show the app within 10 seconds)

**SCREEN** The browser page mid-call, the live card filling the frame. The
gauge needle drops from 99 to 91 while the "Trade accepted" moment appears.

**AUDIO** Silas, mid-sentence, from the call in the next section (use the
"cash today" reply).

**TITLE** Fade [video/title.png](video/title.png) in over the call for about
2 seconds, after the first line, never before it: the call has to be on
screen first. It also makes a good YouTube thumbnail.

**VO**
> This is The Haggle Line. You call, and haggle out loud with a stubborn
> character. Every price he gives you is decided by the server, not the model.

## 0:12–0:25 · Who it's for

**SCREEN** The page's landing view: "Someone stubborn is waiting on the
other end." Slow zoom on the Call button.

**VO**
> Most of us never practise negotiating, then face a landlord or a salary
> talk cold. This is a safe place to practise: just a phone call, with a
> coach at the end.

## 0:25–1:35 · One full call with Silas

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

## 1:35–2:00 · Nora, the coach

**SCREEN** Stay on the call: the scorecard appears on the right. Add a
lower-third caption: *Nora, your coach (a second voice in the same call)*.
No VO: let her speak. This is where the audience hears that the game is over.

**AUDIO** Nora, in her own calmer voice, straight after Silas's parting line.
For the call above she says:

> "Hi, I'm Nora, your negotiation coach. You scored 90 out of 100: Shark.
> You settled at 60, and Silas could have gone to 45. Your first offer of 40
> was bold, and that set the range. Honestly, there's nothing to fix this
> time. Call back to face Mr. Russo the landlord."

If Silas used a tactic during the call, she also quotes it: *"One trick to
notice. When Silas said, '…', that was a tactic called …. To beat it: …"*.
Keep that sentence: it's the best teaching moment in the video. Cut to the
scorecard text on the page while she says it, where the same quote appears
under "Tactics Silas used on you".

## 2:00–2:15 · Call back: the line remembers you

**SCREEN** Click **Call the line** again. The live card now reads
*Mr. Russo the landlord*, with a gauge from 1400 to 1800.

| YOU say | CHARACTER (approx.) | Page shows |
|---|---|---|
| *(he answers)* | "Russo. I'll make it quick. Your lease is up, and the rent goes from fifteen hundred to eighteen hundred a month. That's the market. We good?" | Russo at **1800** |
| "Fifteen fifty." | Scoffs, calls you kid, counters. | You **1550**, Russo **1740** |

Cut after his counter.

**VO** (over the end of the clip)
> Beat Silas and your landlord picks up, with a different voice and a
> different temper.

## 2:15–2:45 · How it works

**SCREEN** [video/architecture.png](video/architecture.png). Optionally cut
for a few seconds to the call trace in Phoenix, showing a turn's tool calls,
such as `caller_offer(40)` → `counter 99`.

**VO**
> Twilio does the voice. Conversation Relay turns the caller's speech into
> text, speaks each character in its own ElevenLabs voice, and handles
> turn-taking and interruptions. It even gives the coach a second voice in
> the same call. Claude plays the character, but can't name a price: it
> reports what you did through tools, and the engine decides the next
> offer.

## 2:45–2:58 · Try it

**SCREEN** [video/end.png](video/end.png): the phone number and the page
address.

**VO**
> Nine characters, three kinds of negotiation. Call the number, or open the
> page, and practise before the conversation that counts.

---

## Before recording

- [ ] Record on the live site, https://voice-agent.product.sudokey.in, with
      the latest `main` deployed.
- [ ] Make one warm-up call: the first call after a deploy is the slowest.
      Check Nora speaks in her own voice at the end. If she uses Silas's
      voice, Twilio refused hers: see the server log before recording.
- [ ] Start from a fresh caller, so Silas answers and greets you as a new
      customer: open the page in a new private window for each take. (The
      phone line remembers your number for good, so record in the browser.)
- [ ] Silas's call is about 7 turns and Russo's about 2. With
      `MAX_CALL_SECONDS=360` and `MAX_TURNS=40` there is plenty of room.

## Recording

- **Screen and audio:** OBS Studio (`sudo apt install obs-studio`): a
  *Screen Capture (PipeWire)* source on the browser window at a large zoom
  (125–150%), *Audio Output Capture* for the characters' voices and *Audio
  Input Capture* for your microphone. Output 1920×1080, 30 fps, MP4.
- **Headset:** wear one, so his voice doesn't leak into your mic and
  interrupt his turn.
- **Clean screen:** close notifications and other tabs.
- **Takes:** do 3–5 and keep the one where both banners appear and the deal
  lands at 60.
- **If a price comes out different,** the model reported a turn differently
  (for example, it didn't log the cash offer as a trade). Keep going if the
  call still flows; otherwise retake.
- **VO:** record it separately in a quiet room, then lay it over the footage.
- **Edit** in Kdenlive or DaVinci Resolve: title card, call, cards, end card.
  Cut silences between turns but never speed up a reply: latency is judged.
  Add captions so the characters' lines can be read.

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

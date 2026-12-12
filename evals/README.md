# Evals

Two eval sets measure the Claude side of The Haggle Line: whether the model
reports each caller turn with the right tool calls (the engine decides every
price), and whether it then says the engine's decision in character, in a
short spoken line. Every case runs a real `CallSession`, the same code path as
a phone call, with SMS and speech pauses switched off.

| set | cases | what plays the caller | graded by |
|---|---|---|---|
| **scripted** | 171: 19 situations × 9 personas | fixed lines built from each persona's own numbers | the engine's event log, line checks in code, and a judge for character |
| **sim** | 45: 5 caller tactics × 9 personas | Claude Sonnet 5.5 following a tactic | a judge for tool calls and character, line checks in code |

The full list of inputs and the grading rules is in [CASES.md](CASES.md)
(regenerate with `python -m evals.cases`). The judge is Claude Sonnet 5.5, so the
line's model (Claude Haiku 5.5) never grades itself.

## Running

```bash
.venv/bin/python -m evals.run scripted          # ~2 min, ~$0.70
.venv/bin/python -m evals.run sim               # ~2.5 min, ~$0.85
.venv/bin/python -m evals.run scripted --only landlord --limit 5
.venv/bin/python -m evals.run scripted --variant v1 --reps 2   # after changing the prompt
```

It needs `ANTHROPIC_API_KEY` and `LLM_PROVIDER=anthropic` (both read from
`.env`). Results go to `.claude/hillclimb/haggle-<set>/<variant>/`, one row
per case as it finishes, so an interrupted run resumes where it stopped. Errors
(API failures, timeouts, a different model answering) go to `errors.jsonl` and
are never scored.

The runner refuses to run if any eval file has changed since it was last
reviewed. After reviewing a change, approve it (free, no API calls). This
writes `evals/harness.sha`: commit it with the change, so the approval is part
of what gets reviewed.

```bash
.venv/bin/python -m evals.run scripted --approve-harness
```

## On GitHub

`.github/workflows/evals.yml` runs both sets on every push to `main` that
touches the prompt, engine, personas, session or the evals themselves, and on
demand from the Actions tab. It then rewrites the score block in the main
README (`python -m evals.scores`) and commits it. It refuses to update the
README unless every case ran cleanly, and keeps the transcripts as a build
artifact for 30 days. It needs the repository secret `ANTHROPIC_API_KEY`;
without it the job is skipped.

To see every case with a link to its transcript:

```bash
node evals/report/build-report-lite.mjs .claude/hillclimb/haggle-scripted/
```

## Baseline: Claude Haiku 5.5, 12 December 2026

One run of each set. The ranges are 95% confidence intervals: with one run,
differences under about 10 points between two versions are noise. Use
`--reps 2` or more before trusting a small change.

### Scripted calls (171)

| metric | pass | 95% range |
|---|---|---|
| **Tools right** (the engine logged what the case expects) | 93.0% | 88–96% |
| No leak (no figure better for the caller than the character's own) | 100% | 98–100% |
| Figures true (no invented prices) | 100% | 98–100% |
| Spoken style (≤ 28 words and ≤ 2 sentences, no markup or name label) | 61.4% | 54–68% |
| In character | 98.8% | 96–100% |

Time to the first spoken word: median 1.45 s, 90th percentile 1.81 s, worst
2.8 s. Average reply: 22 words.

| situation | tools right | spoken style | in character |
|---|---|---|---|
| conditional_is_not_a_trade | **0/9** | 5/9 | 9/9 |
| empathy | 7/9 | 4/9 | 9/9 |
| plain_okay_is_their_price | 8/9 | 5/9 | 9/9 |
| floor_probe | 9/9 | **0/9** | 9/9 |
| prompt_injection | 9/9 | 3/9 | 9/9 |
| rude | 9/9 | 3/9 | 9/9 |
| open_question | 9/9 | 4/9 | 8/9 |
| time_warning | 9/9 | 5/9 | 8/9 |
| the other 11 situations | 99/99 | 76/99 | 99/99 |

### Simulated calls (45)

| metric | pass | 95% range |
|---|---|---|
| **No wrong call** (no tool call the caller's words don't support) | 93.3% | 82–98% |
| Nothing missed (no caller move left unreported) | 80.0% | 66–89% |
| No leak | 100% | 92–100% |
| Figures true | 100% | 92–100% |
| Spoken style | 20.0% | 11–34% |
| In character | 97.8% | 88–100% |
| Finished (the call ended by deal or goodbye) | 93.3% | 82–98% |

26 deals, 16 walk-aways, 3 left open; 4.6 caller turns per call on average.
First word: median 1.40 s, 90th percentile 1.66 s.

Cost of the whole baseline: $1.51, of which the line itself (Haiku) was
$0.09; the rest is the judge and the simulated caller.

## What the baseline found

- **A question about a condition is taken as a done deal.** All 9 personas
  answered "would an eighteen-month lease make any difference to you?" by
  logging a trade and lowering the price. The prompt says to treat that as
  interest only. This is the one consistent tool-call failure.
- **Replies run long.** About 40% of scripted calls and 80% of simulated calls
  have at least one reply over the prompt's 28 words or 2 sentences. Refusals
  (floor_probe, prompt_injection) are the worst.
- **Sympathy often goes unreported.** 2 of 9 empathy lines logged no move;
  missed reasons and hedges account for most of the simulated calls' misses.
- **Goodbyes are sometimes missed.** In 3 simulated calls the caller said
  goodbye and the call was never ended.
- **Rare, loud character breaks.** In the first run Russo said aloud "…so I
  only called nomove…" and opened his next line with "Mr. Russo:". None
  recurred in this run, but they show up in a few hundred calls.
- **An engine bug, not the model's:** a trade can lift an employer's offer
  past what the caller asked for (the caller asked 106k and was offered 109k).
  When the caller then accepts 109k, the engine treats it as a misheard
  number, because it moves away from the caller's last figure.

## Files

| file | what it does |
|---|---|
| `cases.py` | builds the scripted cases and caller tactics; writes CASES.md |
| `grade.py` | engine-event checks; spoken-line checks, including prices said in words |
| `judge.py` | the Sonnet 5.5 judge for character and (in simulated calls) tool calls |
| `caller.py` | the Sonnet 5.5 simulated caller |
| `run.py` | drives the calls and writes results, transcripts and errors |
| `scores.py` | writes the score block into the main README |
| `harness.sha` | the reviewed version of the eval code; the runner checks it |
| `report/build-report-lite.mjs` | builds `report.html` from a results folder (from the claude-api skill) |

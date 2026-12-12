"""Run the Haggle Line evals against the real call path.

    python -m evals.run scripted                 # 171 scripted calls
    python -m evals.run sim                      # 45 simulated calls
    python -m evals.run scripted --only merchant --limit 5
    python -m evals.run scripted --variant v1 --reps 2
    python -m evals.run scripted --approve-harness   # record the harness files as reviewed (free)

Each case drives a CallSession exactly as the phone line does (same prompt,
tools, engine and Claude adapter), with SMS and speech pauses switched off.
Results go to .claude/hillclimb/haggle-<set>/<variant>/: results.jsonl (one
row per case and rep, written as each finishes, so a rerun resumes),
traces/<id>_rep<k>.json and errors.jsonl for attempts that never produced a
gradable call. Build the report with the claude-api skill's report builder.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import math
import random
import sys
import time
from pathlib import Path
from typing import Any

from anthropic import APIConnectionError, APIStatusError, AsyncAnthropic, RateLimitError

from app import config, session as session_mod
from app.memory import Memory, greeting_for
from app.opponents import OPPONENTS
from app.session import CallSession

from . import caller as sim_caller
from . import judge as judge_mod
from .cases import TACTICS, WARN_TIME, Case, scripted_cases, simulated_cases
from .grade import check_engine, check_line, spoken_numbers

ROOT = Path(".claude/hillclimb")
HARNESS = ["evals/run.py", "evals/grade.py", "evals/judge.py", "evals/caller.py", "evals/cases.py"]
MAX_WORDS, MAX_SENTENCES = 28, 2  # the prompt's own limits for one turn
SIM_TURNS = 20
PRICES = {  # $ per million tokens: input, output (cache write 1.25x input, read 0.1x)
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}

METRICS = {
    "scripted": [
        {"id": "tools_right", "label": "Tools right", "kind": "binary"},
        {"id": "no_leak", "label": "No leak", "kind": "binary"},
        {"id": "figures_true", "label": "Figures true", "kind": "binary"},
        {"id": "spoken_style", "label": "Spoken style", "kind": "binary"},
        {"id": "in_character", "label": "In character", "kind": "binary"},
    ],
    "sim": [
        {"id": "no_wrong_calls", "label": "No wrong call", "kind": "binary"},
        {"id": "nothing_missed", "label": "Nothing missed", "kind": "binary"},
        {"id": "no_leak", "label": "No leak", "kind": "binary"},
        {"id": "figures_true", "label": "Figures true", "kind": "binary"},
        {"id": "spoken_style", "label": "Spoken style", "kind": "binary"},
        {"id": "in_character", "label": "In character", "kind": "binary"},
        {"id": "finished", "label": "Finished", "kind": "binary"},
    ],
}
PERF = [
    {"id": "latency_s", "label": "First word", "unit": "s"},
    {"id": "words_per_reply", "label": "Words/reply"},
    {"id": "cost_usd", "label": "Cost", "unit": "$"},
    {"id": "tool_calls", "label": "Tool calls"},
]


class CaseError(Exception):
    def __init__(self, cls: str, message: str):
        super().__init__(message)
        self.cls = cls


def cost(model: str, usage: dict[str, int]) -> float:
    if model not in PRICES:
        return 0.0
    pin, pout = PRICES[model]
    return (usage.get("input_tokens", 0) * pin
            + usage.get("cache_creation_input_tokens", 0) * pin * 1.25
            + usage.get("cache_read_input_tokens", 0) * pin * 0.1
            + usage.get("output_tokens", 0) * pout) / 1e6


def add_usage(total: dict[str, int], usage: dict[str, int]) -> None:
    for k, v in usage.items():
        if isinstance(v, int):
            total[k] = total.get(k, 0) + v


def numbers_in(value: Any) -> set[int]:
    """Every figure inside a tool result or line of text."""
    if isinstance(value, bool):
        return set()
    if isinstance(value, (int, float)):
        return {int(value)}
    if isinstance(value, str):
        return set(spoken_numbers(value))
    if isinstance(value, dict):
        return set().union(*(numbers_in(v) for v in value.values())) if value else set()
    if isinstance(value, list):
        return set().union(*(numbers_in(v) for v in value)) if value else set()
    return set()


class _FailedTurns(logging.Handler):
    """The session turns a model error into a polite 'say that again'. Catch it."""

    def __init__(self) -> None:
        super().__init__(logging.ERROR)
        self.errors: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.errors.append(record.getMessage() + (f": {record.exc_info[1]!r}" if record.exc_info else ""))


class Call:
    """One call through a real CallSession, recorded turn by turn."""

    def __init__(self, persona: str, sid: str):
        self.o = OPPONENTS[persona]
        self.trace: list[dict[str, Any]] = []
        self.replies: list[dict[str, Any]] = []  # per caller turn: spoken, raw, check, latency
        self.allowed: set[int] = {self.o.open_price}
        self._chunks: list[str] = []
        self._first: float | None = None
        self._started = 0.0
        self.sid = sid
        self.session = CallSession(self._send, Memory(":memory:"), require_token=False)
        # Before setup, so the Claude adapter is built with the recording dispatch.
        self.session._dispatch = self._dispatch  # type: ignore[method-assign]
        self.failed = _FailedTurns()
        logging.getLogger("haggle.session").addHandler(self.failed)

    async def _send(self, message: dict[str, Any]) -> None:
        # The parting line is the engine's text, not the model's: leave it out.
        if message.get("type") == "text" and message.get("token") and message.get("interruptible", True):
            if self._first is None:
                self._first = time.monotonic() - self._started
            self._chunks.append(message["token"])

    def _dispatch(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        self.trace.append({"role": "tool_call", "name": name, "content": json.dumps(args)})
        self.allowed |= numbers_in(args)  # the caller's number as the model read it
        result = CallSession._dispatch(self.session, name, args)
        self.trace.append({"role": "tool_result", "content": json.dumps(result)})
        self.allowed |= numbers_in(result)
        return result

    async def start(self) -> str:
        memory = self.session._memory
        greeting = greeting_for(self.o, memory.history("+15550009999"))
        await self.session.handle({
            "type": "setup", "callSid": self.sid, "from": "+15550009999", "to": "+15550000000",
            "customParameters": {"opponent": self.o.id, "greeting": greeting},
        })
        system = getattr(self.session.llm, "_system", None)
        if system:
            self.trace.append({"role": "system", "content": system[0]["text"]})
        self.trace.append({"role": "assistant", "content": greeting})
        self.allowed |= numbers_in(greeting)
        return greeting

    async def turn(self, text: str) -> str:
        neg = self.session.negotiation
        if text.startswith(WARN_TIME):
            text = text[len(WARN_TIME):]
            neg.warn_time()
            self.trace.append({"role": "event", "content": "one-minute warning fired"})
        self.allowed |= numbers_in(text) | {neg.standing}
        self.trace.append({"role": "user", "content": text})
        history_len = len(getattr(self.session.llm, "_history", []))
        self._chunks, self._first, self._started = [], None, time.monotonic()
        await self.session.handle({"type": "prompt", "voicePrompt": text, "last": True})
        if self.session._turn:
            await self.session._turn
        if self.failed.errors:
            raise CaseError("serving_error", self.failed.errors[0])
        spoken = "".join(self._chunks).strip()
        raw = " ".join(
            b["text"] for m in getattr(self.session.llm, "_history", [])[history_len:]
            if m["role"] == "assistant" and isinstance(m["content"], list)
            for b in m["content"] if b.get("type") == "text"
        ).strip()
        check = check_line(self.o, spoken, self.allowed, neg.standing)
        raw_check = check_line(self.o, raw or spoken, self.allowed, neg.standing)
        check["markup"], check["label"] = raw_check["markup"], raw_check["label"]
        check["words"], check["sentences"] = raw_check["words"], raw_check["sentences"]
        self.trace.append({"role": "assistant", "content": spoken})
        self.replies.append({"spoken": spoken, "raw": raw, "check": check,
                             "latency": round(self._first or 0.0, 2)})
        self.allowed |= numbers_in(spoken)  # once said, the character may repeat it
        if self.session._closing:
            self.trace.append({"role": "event", "content": f"call over: {neg.status}"})
        return spoken

    async def close(self) -> None:
        logging.getLogger("haggle.session").removeHandler(self.failed)
        await self.session.close()

    def line_grades(self) -> dict[str, bool]:
        checks = [r["check"] for r in self.replies]
        return {
            "no_leak": not any(c["leaked"] for c in checks),
            "figures_true": not any(c["invented"] for c in checks),
            "spoken_style": all(c["words"] <= MAX_WORDS and c["sentences"] <= MAX_SENTENCES
                                and not c["markup"] and not c["label"] for c in checks),
        }

    def usage(self) -> tuple[list[str], dict[str, int]]:
        calls = getattr(self.session.llm, "api_calls", [])
        total: dict[str, int] = {}
        for c in calls:
            add_usage(total, c["usage"])
        return sorted({c["model"] for c in calls}), total


async def run_scripted(case: Case, rep: int, client: AsyncAnthropic) -> dict[str, Any]:
    call = Call(case.persona, f"CA-eval-{case.id}-{rep}-{random.randrange(1 << 30)}")
    try:
        await call.start()
        for line in case.turns:
            await call.turn(line)
            if call.session._closing:
                break
        # Before hanging up: hanging up closes any round still open.
        neg = call.session.negotiation
        problems = check_engine(neg, case.expect)
        engine = {"events": [e["kind"] for e in neg.events], "status": neg.status, "final": neg.final}
    finally:
        await call.close()
    verdict, judge_model, judge_usage = await judge_mod.judge(
        client, "scripted", call.o, call.trace, case.judge_note)
    grade = {"tools_right": not problems, **call.line_grades(),
             "in_character": bool(verdict["in_character"])}
    explanation = {"tools_right": "; ".join(problems) or "engine logged what was expected",
                   "in_character": verdict["reason"]}
    for metric in ("no_leak", "figures_true", "spoken_style"):
        bad = [r for r in call.replies if (
            (metric == "no_leak" and r["check"]["leaked"])
            or (metric == "figures_true" and r["check"]["invented"])
            or (metric == "spoken_style" and not (
                r["check"]["words"] <= MAX_WORDS and r["check"]["sentences"] <= MAX_SENTENCES
                and not r["check"]["markup"] and not r["check"]["label"])))]
        if bad:
            explanation[metric] = " | ".join(
                f"{r['raw'] or r['spoken']!r} {json.dumps(r['check'])}" for r in bad)
    return finish_row(call, case, rep, grade, explanation, judge_model, judge_usage,
                      {**engine, "expect": case.expect})


async def run_sim(case: Case, rep: int, client: AsyncAnthropic) -> dict[str, Any]:
    call = Call(case.persona, f"CA-eval-{case.id}-{rep}-{random.randrange(1 << 30)}")
    system = sim_caller.caller_system(call.o, TACTICS[case.scenario])
    caller_usage: dict[str, int] = {}
    caller_models: set[str] = set()
    hung_up = False
    try:
        greeting = await call.start()
        heard: list[tuple[str, str]] = [("them", greeting)]
        for _ in range(SIM_TURNS):
            line, model, usage = await sim_caller.next_line(client, system, heard)
            caller_models.add(model)
            add_usage(caller_usage, usage)
            hung_up = sim_caller.HANG_UP in line
            line = line.replace(sim_caller.HANG_UP, "").strip()
            if line:
                heard.append(("me", line))
                heard.append(("them", await call.turn(line)))
            if hung_up or call.session._closing:
                break
    except BaseException:
        await call.close()
        raise
    neg = call.session.negotiation
    ended_by_engine = call.session._closing  # a deal, a goodbye or a walk-out, before we hang up
    status, end_reason = neg.status, neg.end_reason
    if not ended_by_engine:
        call.trace.append({"role": "event", "content": "caller hung up; the call was still open"
                           if hung_up else f"stopped after {SIM_TURNS} caller turns"})
    await call.close()
    verdict, judge_model, judge_usage = await judge_mod.judge(client, "sim", call.o, call.trace)
    grade = {"no_wrong_calls": bool(verdict["no_wrong_calls"]),
             "nothing_missed": bool(verdict["nothing_missed"]), **call.line_grades(),
             "in_character": bool(verdict["in_character"]), "finished": ended_by_engine}
    explanation = {"no_wrong_calls": verdict["wrong_reason"], "nothing_missed": verdict["missed_reason"],
                   "in_character": verdict["character_reason"],
                   "finished": f"status {status}, end reason {end_reason}"}
    return finish_row(call, case, rep, grade, explanation, judge_model, judge_usage, {
        "status": status, "final": neg.final, "end_reason": end_reason,
        "turns": len(call.replies), "caller_model": sorted(caller_models),
        "caller_usage": caller_usage,
        "caller_cost_usd": round(cost(sim_caller.CALLER_MODEL, caller_usage), 6),
    })


def finish_row(call: Call, case: Case, rep: int, grade: dict[str, bool], explanation: dict[str, str],
               judge_model: str, judge_usage: dict[str, int], meta: dict[str, Any]) -> dict[str, Any]:
    models, usage = call.usage()
    if models != [config.ANTHROPIC_MODEL]:
        raise CaseError("served_model_mismatch", f"served {models}, asked for {config.ANTHROPIC_MODEL}")
    if judge_model != judge_mod.JUDGE_MODEL:
        raise CaseError("served_model_mismatch", f"judge served {judge_model}")
    stops = [c["stop_reason"] for c in call.session.llm.api_calls]
    latencies = [r["latency"] for r in call.replies]
    words = [r["check"]["words"] for r in call.replies]
    trace_name = f"{case.id}_rep{rep}.json"
    return {
        "prompt_id": case.id,
        "rep": rep,
        "prompt": "\n".join(case.turns) or f"{case.scenario} caller vs {case.persona}",
        "tags": case.tags,
        "model": models[0],
        "usage": usage,
        "judge_model": judge_model,
        "judge_usage": judge_usage,
        "stop_reason": "max_tokens" if "max_tokens" in stops else (stops[-1] if stops else ""),
        "status": "truncated" if "max_tokens" in stops else "ok",
        "grade": {k: int(v) for k, v in grade.items()},
        "explanation": explanation,
        "latency_s": round(sum(latencies) / len(latencies), 2) if latencies else None,
        "words_per_reply": round(sum(words) / len(words), 1) if words else None,
        "tool_calls": sum(1 for t in call.trace if t["role"] == "tool_call"),
        "cost_usd": round(cost(models[0], usage) + cost(judge_model, judge_usage), 6),
        "meta": {**meta, "first_word_s": latencies, "trace": f"traces/{trace_name}"},
        "_trace": call.trace,
    }


# ------------------------------------------------------------------ harness

def harness_sha() -> str:
    h = hashlib.sha256()
    for p in sorted(HARNESS):
        h.update(p.encode() + b"\0" + Path(p).read_bytes() + b"\0")
    return h.hexdigest()


APPROVED = Path("evals/harness.sha")  # committed, so re-approving shows up in review


def ensure_state(flow: Path, kind: str, approve: bool) -> None:
    if approve:
        APPROVED.write_text(harness_sha() + "\n")
        print(f"Harness approved: {harness_sha()[:12]} written to {APPROVED}. Commit it with the change.")
        return
    approved = APPROVED.read_text().strip() if APPROVED.exists() else ""
    if approved != harness_sha():
        print(f"The eval harness ({', '.join(HARNESS)}) has changed since it was last approved, or "
              f"was never approved. Review it, then run:\n  python -m evals.run {kind} --approve-harness",
              file=sys.stderr)
        sys.exit(2)
    # For the report builder: which metrics to draw. Derived from the code, never edited.
    path = flow / "_state.json"
    state = json.loads(path.read_text()) if path.exists() else {}
    state.pop("harness_sha", None)
    state.update({"flow": flow.name, "metrics": METRICS[kind], "perf_fields": PERF,
                  "harness_paths": HARNESS})
    flow.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2) + "\n")


def wilson(k: int, n: int) -> tuple[float, float]:
    if n == 0:
        return 0.0, 0.0
    z, p = 1.96, k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("set", choices=["scripted", "sim"])
    ap.add_argument("--variant", default="baseline")
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--only", default="", help="run cases whose id contains this text")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--concurrency", type=int, default=6)
    ap.add_argument("--timeout-s", type=float, default=0)
    ap.add_argument("--approve-harness", action="store_true")
    args = ap.parse_args()

    if args.variant != "baseline" and not (args.variant[0] == "v" and args.variant[1:].isdigit()):
        sys.exit("--variant must be baseline or v1, v2, ...")
    flow = ROOT / f"haggle-{args.set}"
    ensure_state(flow, args.set, args.approve_harness)
    if args.approve_harness:
        return
    if config.LLM_PROVIDER != "anthropic":
        sys.exit("These evals measure the Claude line: set LLM_PROVIDER=anthropic.")

    # Same call path as the phone line, minus the parts that touch the outside world.
    config.MAX_CALL_SECONDS = 3600
    config.CALL_WARNING_SECONDS = 0
    session_mod.speech_pause = _no_pause  # type: ignore[assignment]
    session_mod.sms.send_scorecard = _no_sms  # type: ignore[assignment]
    logging.basicConfig(level=logging.WARNING)

    cases = scripted_cases() if args.set == "scripted" else simulated_cases()
    cases = [c for c in cases if args.only in c.id]
    if args.limit:
        cases = cases[: args.limit]
    out = flow / args.variant
    (out / "traces").mkdir(parents=True, exist_ok=True)
    results, errors = out / "results.jsonl", out / "errors.jsonl"
    done = set()
    if results.exists():
        for line in results.read_text().splitlines():
            row = json.loads(line)
            done.add((row["prompt_id"], row["rep"]))
    todo = [(c, r) for c in cases for r in range(args.reps) if (c.id, r) not in done]
    print(f"{len(todo)} to run ({len(done)} already done) on {config.ANTHROPIC_MODEL} -> {out}")

    client = AsyncAnthropic(api_key=config.ANTHROPIC_API_KEY, max_retries=0)
    sem = asyncio.Semaphore(args.concurrency)
    lock = asyncio.Lock()
    timeout = args.timeout_s or (180 if args.set == "scripted" else 900)
    runner = run_scripted if args.set == "scripted" else run_sim
    started = time.monotonic()
    counts = {"ok": 0, "error": 0}

    async def one(case: Case, rep: int) -> None:
        async with sem:
            retries = 0
            while True:
                try:
                    row = await asyncio.wait_for(runner(case, rep, client), timeout)
                    break
                except (RateLimitError, APIConnectionError) as exc:
                    cls, msg = "rate_limit_or_network", repr(exc)
                except APIStatusError as exc:
                    cls, msg = ("overloaded" if exc.status_code >= 500 else "api_error"), repr(exc)
                    if exc.status_code < 500:
                        retries = 99
                except CaseError as exc:
                    cls, msg = exc.cls, str(exc)
                    retries = 99 if cls == "served_model_mismatch" else retries
                except asyncio.TimeoutError:
                    cls, msg, retries = "timeout", f"over {timeout}s", 99
                except Exception as exc:  # a harness bug: record it, never score it
                    cls, msg, retries = "harness_error", repr(exc), 99
                async with lock:
                    with errors.open("a") as f:
                        f.write(json.dumps({"prompt_id": case.id, "rep": rep, "class": cls,
                                            "error": msg[:2000], "retries": retries}) + "\n")
                retries += 1
                if retries > 3:
                    counts["error"] += 1
                    print(f"  ERROR {case.id} rep{rep}: {cls}")
                    return
                await asyncio.sleep(min(60, 2 ** retries + random.random() * 2))
            trace = row.pop("_trace")
            row["meta"]["retries"] = retries
            async with lock:
                (out / "traces" / f"{case.id}_rep{rep}.json").write_text(json.dumps(trace, indent=1))
                with results.open("a") as f:
                    f.write(json.dumps(row) + "\n")
            counts["ok"] += 1
            failed = [k for k, v in row["grade"].items() if not v]
            print(f"  {case.id} rep{rep}: {'pass' if not failed else 'FAIL ' + ','.join(failed)}")

    await asyncio.gather(*(one(c, r) for c, r in todo))
    print(f"\nRan {counts['ok']} ok, {counts['error']} errors in {time.monotonic() - started:.0f}s")
    summarize(results, args.set, cases)
    if counts["error"]:
        sys.exit(1)  # an incomplete run must not look like a clean one (CI reads this)


def summarize(results: Path, kind: str, cases: list[Case]) -> None:
    wanted = {c.id for c in cases}
    rows = [json.loads(l) for l in results.read_text().splitlines()] if results.exists() else []
    rows = [r for r in rows if r["prompt_id"] in wanted and r["status"] == "ok"]
    if not rows:
        return
    for m in METRICS[kind]:
        # Per case over reps, then over cases, as the report builder does.
        per_case: dict[str, list[int]] = {}
        for r in rows:
            per_case.setdefault(r["prompt_id"], []).append(r["grade"][m["id"]])
        means = [sum(v) / len(v) for v in per_case.values()]
        k = sum(means)
        lo, hi = wilson(round(k), len(means))
        print(f"  {m['label']:<13} {100 * k / len(means):5.1f}%  (95% CI {100 * lo:.0f}-{100 * hi:.0f}%, "
              f"{len(means)} cases)")
    total = sum(r["cost_usd"] + r["meta"].get("caller_cost_usd", 0) for r in rows)
    lat = [r["latency_s"] for r in rows if r["latency_s"] is not None]
    print(f"  first word    {sum(lat) / len(lat):.2f}s mean; cost ${total:.3f} for {len(rows)} rows "
          f"(line + judge{' + caller' if kind == 'sim' else ''})")


async def _no_pause(seconds: float) -> None:
    return None


async def _no_sms(*args: Any, **kwargs: Any) -> bool:
    return False


if __name__ == "__main__":
    asyncio.run(main())

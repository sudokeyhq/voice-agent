"""Voice-agent KPIs from the call traces stored in Arize Phoenix.

    python -m scripts.kpis                       # last 7 days, Phoenix on localhost:6006
    python -m scripts.kpis --url https://arize-phoenix.product.sudokey.in --days 1

Set PHOENIX_API_KEY when Phoenix has sign-in on, as the deployed one does
(deploy/README.md, "Call traces").

Bands follow the common voice-agent KPI table (good / warning / critical).
Conversation Relay hands the app text, never audio, so two latencies are the
parts the server can see, and are labelled as such: speech-to-text waiting
and text-to-speech time come on top.
"""

from __future__ import annotations

import argparse
import os
import statistics
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from app.opponents import OPPONENTS
from evals.grade import check_line, spoken_numbers

DECIDED = {"caller_left", "caller_said_goodbye", "opponent_walked_out"}  # a clear walk-away


def numbers_in(value: Any) -> set[int]:
    if isinstance(value, bool) or value is None:
        return set()
    if isinstance(value, (int, float)):
        return {int(value)}
    if isinstance(value, str):
        return set(spoken_numbers(value))
    if isinstance(value, dict):
        return set().union(set(), *(numbers_in(v) for v in value.values()))
    if isinstance(value, list):
        return set().union(set(), *(numbers_in(v) for v in value))
    return set()


def pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(q / 100 * len(ordered) + 0.5) - 1))]


def band(value: float | None, good, warn, higher_is_better: bool) -> str:
    """good/warn are the edges of the good and warning bands."""
    if value is None:
        return "no data"
    if higher_is_better:
        return "good" if value > good else "warning" if value >= warn else "CRITICAL"
    return "good" if value < good else "warning" if value <= warn else "CRITICAL"


# ----------------------------------------------------------------- loading
def load(url: str, project: str, days: float, limit: int) -> list[dict[str, Any]]:
    from phoenix.client import Client

    since = datetime.now(timezone.utc) - timedelta(days=days)
    return Client(base_url=url).spans.get_spans(
        project_identifier=project, start_time=since, limit=limit, timeout=60,
    )


def calls_from(spans: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One record per finished call: its attributes, turns in order, tool calls per turn."""
    by_trace: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for s in spans:
        by_trace[s["context"]["trace_id"]].append(s)
    calls = []
    for trace_spans in by_trace.values():
        root = next((s for s in trace_spans if s["name"] == "call" and not s["parent_id"]), None)
        if root is None:
            continue  # a call still in progress, or cut by the time window
        turn_ids = {}
        turns = []
        for s in sorted(trace_spans, key=lambda s: s["start_time"]):
            if s["name"] == "turn":
                t = {"attrs": s["attributes"], "tools": []}
                turn_ids[s["context"]["span_id"]] = t
                turns.append(t)
        for s in trace_spans:
            if s.get("span_kind") == "TOOL" and s["parent_id"] in turn_ids:
                turn_ids[s["parent_id"]]["tools"].append(s)
        for t in turns:
            t["tools"].sort(key=lambda s: s["start_time"])
        calls.append({"attrs": root["attributes"], "turns": turns, "start": root["start_time"]})
    return sorted(calls, key=lambda c: c["start"])


# ----------------------------------------------------------------- measuring
def check_turns(call: dict[str, Any]) -> list[dict[str, Any]]:
    """The number checks the evals run, on every completed reply of a real call."""
    a = call["attrs"]
    opp = OPPONENTS.get(a.get("haggle.persona", ""))
    if opp is None:
        return []
    allowed = {opp.open_price} | numbers_in(a.get("input.value"))
    out = []
    for t in call["turns"]:
        ta = t["attrs"]
        allowed |= numbers_in(ta.get("input.value"))
        for tool in t["tools"]:
            allowed |= numbers_in(tool["attributes"].get("input.value"))
            allowed |= numbers_in(tool["attributes"].get("output.value"))
        spoken = ta.get("output.value") or ""
        standing = ta.get("haggle.standing", opp.open_price)
        allowed.add(standing)
        if spoken and not ta.get("haggle.interrupted"):
            out.append(check_line(opp, spoken, allowed, standing))
        allowed |= numbers_in(spoken)
    return out


def recovered(call: dict[str, Any]) -> tuple[int, int]:
    """Interruptions, and how many the call came back from.

    Recovered: the next turn completed cleanly, or the interruption was the
    caller's last word and the call still reached a decided outcome.
    """
    turns, total, ok = call["turns"], 0, 0
    for i, t in enumerate(turns):
        if not t["attrs"].get("haggle.interrupted"):
            continue
        total += 1
        nxt = turns[i + 1]["attrs"] if i + 1 < len(turns) else None
        if nxt is not None:
            ok += int(not nxt.get("haggle.interrupted") and not nxt.get("haggle.model_error")
                      and bool(nxt.get("output.value")))
        else:
            ok += int(succeeded(call))
    return total, ok


def succeeded(call: dict[str, Any]) -> bool:
    a = call["attrs"]
    return a.get("haggle.status") == "deal" or a.get("haggle.end_reason") in DECIDED


def measure(calls: list[dict[str, Any]]) -> dict[str, Any]:
    talked = [c for c in calls if c["attrs"].get("haggle.turns", 0) > 0]
    turns = [t["attrs"] for c in talked for t in c["turns"]]
    first_words = [t["haggle.first_word_s"] for t in turns if t.get("haggle.first_word_s") is not None]
    connects = [c["attrs"]["haggle.connect_s"] for c in calls if c["attrs"].get("haggle.connect_s") is not None]
    checks = [x for c in talked for x in check_turns(c)]
    cut = [recovered(c) for c in talked]
    interruptions, recoveries = sum(x for x, _ in cut), sum(y for _, y in cut)
    tools = [s for c in talked for t in c["turns"] for s in t["tools"]]
    scores = [c["attrs"]["haggle.score"] for c in talked if c["attrs"].get("haggle.score") is not None]
    return {
        "calls": len(calls),
        "talked": len(talked),
        "turns": len(turns),
        "tsr": 100 * sum(succeeded(c) for c in talked) / len(talked) if talked else None,
        "deal_rate": 100 * sum(c["attrs"].get("haggle.status") == "deal" for c in talked) / len(talked) if talked else None,
        "abandoned": sum(not succeeded(c) for c in talked),
        "connect_p50": pct(connects, 50), "connect_p95": pct(connects, 95),
        "first_word_p50": pct(first_words, 50), "first_word_p95": pct(first_words, 95),
        "replies_checked": len(checks),
        "invented_rate": 100 * sum(bool(x["invented"]) for x in checks) / len(checks) if checks else None,
        "leak_rate": 100 * sum(bool(x["leaked"]) for x in checks) / len(checks) if checks else None,
        "interruptions": interruptions,
        "barge_in": 100 * recoveries / interruptions if interruptions else None,
        "repeat_rate": 100 * sum(s["name"] == "ask_to_repeat" for s in tools) / len(turns) if turns else None,
        "error_rate": 100 * sum(bool(t.get("haggle.model_error")) for t in turns) / len(turns) if turns else None,
        "avg_score": statistics.mean(scores) if scores else None,
    }


# ----------------------------------------------------------------- printing
def fmt(value: float | None, unit: str = "") -> str:
    if value is None:
        return "-"
    if unit == "s":
        return f"{value * 1000:.0f} ms"
    if unit == "%":
        return f"{value:.1f}%"
    return f"{value:.0f}"


def kpi_rows(m: dict[str, Any]) -> list[tuple[str, str, str, str]]:
    return [
        ("Task success (deal or clear walk-away)", fmt(m["tsr"], "%"), "good >85%, critical <75%",
         band(m["tsr"], 85, 75, True)),
        ("Turn latency P95 (server: text in -> first word out)", fmt(m["first_word_p95"], "s"),
         "good <800 ms, critical >1500 ms", band(m["first_word_p95"], 0.8, 1.5, False)),
        ("Time to first word P95 (server: TwiML -> relay connected)", fmt(m["connect_p95"], "s"),
         "good <400 ms, critical >800 ms", band(m["connect_p95"], 0.4, 0.8, False)),
        ("Barge-in recovery", fmt(m["barge_in"], "%") + f" of {m['interruptions']}",
         "good >90%, critical <80%", band(m["barge_in"], 90, 80, True)),
        ("Hallucination: invented figures", fmt(m["invented_rate"], "%") + f" of {m['replies_checked']}",
         "good <1%, critical >3%", band(m["invented_rate"], 1, 3, False)),
        ("  of which: leaked a better price", fmt(m["leak_rate"], "%"), "", ""),
        ("Asked caller to repeat (speech-to-text trouble)", fmt(m["repeat_rate"], "%") + " of turns", "", ""),
        ("Model errors mid-turn", fmt(m["error_rate"], "%") + " of turns", "", ""),
        ("WER, MOS", "not measured", "relay gives text, not audio", ""),
        ("Intent accuracy", "not measured", "run the evals' judge (evals/)", ""),
        ("Containment, first-call resolution", "not applicable", "no human hand-off; call-backs are the game", ""),
    ]


def table(rows: list[tuple[str, ...]], header: tuple[str, ...]) -> str:
    widths = [max(len(str(r[i])) for r in [header, *rows]) for i in range(len(header))]
    line = lambda r: "  ".join(str(c).ljust(w) for c, w in zip(r, widths)).rstrip()  # noqa: E731
    return "\n".join([line(header), line(tuple("-" * w for w in widths)), *map(line, rows)])


def report(calls: list[dict[str, Any]], days: float) -> str:
    m = measure(calls)
    out = [f"The Haggle Line: {m['calls']} calls ({m['talked']} with speech, {m['turns']} turns), last {days:g} days",
           "", table(kpi_rows(m), ("KPI", "Value", "Target", "Status")), ""]
    per = defaultdict(list)
    for c in calls:
        per[c["attrs"].get("haggle.persona", "?")].append(c)
    rows = []
    for persona, group in sorted(per.items()):
        p = measure(group)
        rows.append((persona, str(p["talked"]), fmt(p["tsr"], "%"), fmt(p["deal_rate"], "%"),
                     fmt(p["avg_score"]), fmt(p["first_word_p95"], "s"), str(p["interruptions"])))
    out.append(table(rows, ("Persona", "Calls", "Success", "Deals", "Avg score", "P95 first word", "Interruptions")))
    out.append("")
    out.append(f"Latency P50: first word {fmt(m['first_word_p50'], 's')}, connect {fmt(m['connect_p50'], 's')}. "
               f"Calls abandoned (hung up or ran out of time): {m['abandoned']}.")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--url", default=os.getenv("PHOENIX_URL", "http://localhost:6006"),
                    help="Phoenix's address; reads PHOENIX_API_KEY if sign-in is on")
    ap.add_argument("--project", default=os.getenv("PHOENIX_PROJECT", "haggle-line"))
    ap.add_argument("--days", type=float, default=7)
    ap.add_argument("--limit", type=int, default=50000, help="most spans to fetch")
    args = ap.parse_args()
    try:
        spans = load(args.url, args.project, args.days, args.limit)
    except Exception as exc:  # unreachable, or no such project yet
        print(f"Could not read traces from {args.url} (project {args.project}): {exc}", file=sys.stderr)
        return 1
    if len(spans) >= args.limit:
        print(f"Warning: hit the {args.limit}-span limit; older calls are left out.", file=sys.stderr)
    print(report(calls_from(spans), args.days))
    return 0


if __name__ == "__main__":
    sys.exit(main())

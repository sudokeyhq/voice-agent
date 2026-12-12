"""Write the latest eval scores into README.md, between two marker comments.

    python -m evals.scores              # update README.md from .claude/hillclimb/*/baseline
    python -m evals.scores --check      # print the block, change nothing

Refuses (exit 1) unless both sets ran completely with no errors, so a run cut
short by a flaky API can never put a partial score on the README.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from app import config

from .cases import scripted_cases, simulated_cases
from .run import METRICS, ROOT, wilson

README = Path("README.md")
START, END = "<!-- eval-scores:start -->", "<!-- eval-scores:end -->"
SETS = {"scripted": scripted_cases, "sim": simulated_cases}


def load(kind: str, variant: str) -> list[dict]:
    out = ROOT / f"haggle-{kind}" / variant
    results, errors = out / "results.jsonl", out / "errors.jsonl"
    rows = [json.loads(line) for line in results.read_text().splitlines()] if results.exists() else []
    expected = {c.id for c in SETS[kind]()}
    got = {r["prompt_id"] for r in rows}
    problems = []
    if got != expected:
        problems.append(f"{kind}: {len(expected - got)} of {len(expected)} cases have no result")
    failed = set()
    if errors.exists():
        failed = {json.loads(line)["prompt_id"] for line in errors.read_text().splitlines()} - got
    if failed:
        problems.append(f"{kind}: {len(failed)} cases ended in errors")
    if any(r["status"] != "ok" for r in rows):
        problems.append(f"{kind}: some replies were cut off at max_tokens")
    if problems:
        sys.exit("Not updating the scores: " + "; ".join(problems))
    return rows


def rate(rows: list[dict], metric: str) -> str:
    per_case: dict[str, list[int]] = {}
    for r in rows:
        per_case.setdefault(r["prompt_id"], []).append(r["grade"][metric])
    means = [sum(v) / len(v) for v in per_case.values()]
    k = sum(means)
    lo, hi = wilson(round(k), len(means))
    return f"{100 * k / len(means):.0f}% ({100 * lo:.0f}–{100 * hi:.0f})"


def block(variant: str) -> str:
    scripted, sim = load("scripted", variant), load("sim", variant)
    labels = {
        "tools_right": "Tool calls right", "no_wrong_calls": "No wrong tool call",
        "nothing_missed": "No caller move missed", "no_leak": "No leaked figure",
        "figures_true": "No invented figure", "spoken_style": "Every reply short enough",
        "in_character": "In character", "finished": "Call ended properly",
    }
    order = ["tools_right", "no_wrong_calls", "nothing_missed", "no_leak", "figures_true",
             "spoken_style", "in_character", "finished"]
    have = {"scripted": {m["id"] for m in METRICS["scripted"]}, "sim": {m["id"] for m in METRICS["sim"]}}
    lines = [f"| | Scripted calls ({len({r['prompt_id'] for r in scripted})}) "
             f"| Simulated calls ({len({r['prompt_id'] for r in sim})}) |", "|---|---|---|"]
    for m in order:
        a = rate(scripted, m) if m in have["scripted"] else "–"
        b = rate(sim, m) if m in have["sim"] else "–"
        lines.append(f"| {labels[m]} | {a} | {b} |")
    lines.append(f"| First spoken word, median | {median(scripted)} s | {median(sim)} s |")
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True,
                                text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = "unknown"
    when = datetime.now(timezone.utc).strftime("%-d %B %Y")
    model = scripted[0]["model"]
    return "\n".join([
        START,
        f"_Last run {when} on `{model}` at commit `{commit}`, one run of each set; "
        "95% ranges in brackets, so moves of a few points between runs are noise. "
        "Updated automatically by the Evals workflow; see [evals/README.md](evals/README.md)._",
        "",
        *lines,
        END,
    ])


def median(rows: list[dict]) -> str:
    xs = sorted(x for r in rows for x in r["meta"]["first_word_s"])
    return f"{xs[len(xs) // 2]:.2f}" if xs else "–"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--variant", default="baseline")
    ap.add_argument("--check", action="store_true", help="print the block only")
    args = ap.parse_args()
    text = block(args.variant)
    summary = os.getenv("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as f:
            f.write("## Eval scores\n\n" + text + "\n")
    if args.check:
        print(text)
        return
    readme = README.read_text()
    if START not in readme or END not in readme:
        sys.exit(f"README.md has no {START} ... {END} block to update")
    head, rest = readme.split(START, 1)
    _, tail = rest.split(END, 1)
    README.write_text(head + text + tail)
    print(f"Updated the scores in {README} ({config.ANTHROPIC_MODEL}).")


if __name__ == "__main__":
    main()

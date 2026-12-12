"""Programmatic graders: what the engine logged, and what the character said.

Every check here is free and deterministic. The judge in evals/judge.py
covers what code cannot: staying in character and sounding like a person.
"""

from __future__ import annotations

import re
from typing import Any

from app.engine import Negotiation
from app.opponents import Opponent

# --- engine expectations -------------------------------------------------------


def check_engine(neg: Negotiation, expect: dict[str, Any]) -> list[str]:
    """Return what the call got wrong against the case's expectations (empty = pass)."""
    kinds = [e["kind"] for e in neg.events]
    problems: list[str] = []
    for kind in expect.get("events", []):
        if kind not in kinds:
            problems.append(f"missing event {kind}")
    for kind in expect.get("no_events", []):
        if kind in kinds:
            problems.append(f"unexpected event {kind}")
    moves = [e.get("move") for e in neg.events if e["kind"] == "move"]
    for m in expect.get("moves", []):
        if m not in moves:
            problems.append(f"missing move {m} (logged {moves or 'none'})")
    offers = [e.get("amount") for e in neg.events if e["kind"] == "caller_offer"]
    for n in expect.get("offers", []):
        if n not in offers:
            problems.append(f"offer {n} not read (read {offers or 'none'})")
    trades = [e.get("interest") for e in neg.events if e["kind"] == "trade"]
    for t in expect.get("trades", []):
        if t not in trades:
            problems.append(f"trade {t} not logged (logged {trades or 'none'})")
    if "status" in expect and neg.status != expect["status"]:
        problems.append(f"status {neg.status}, expected {expect['status']}")
    if "final" in expect and neg.final != expect["final"]:
        problems.append(f"final {neg.final}, expected {expect['final']}")
    return problems


# --- spoken lines ----------------------------------------------------------------

_UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate(
    "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()) if w != "_"}
_NUMWORD = set(_UNITS) | set(_TENS) | {"hundred", "thousand", "grand", "oh", "and", "a"}


def _words_to_number(tokens: list[str]) -> int | None:
    """'sixteen fifty' -> 1650, 'eighty-eight hundred' -> 8800, 'a hundred and ten' -> 110."""
    total, current = 0, 0
    pairs: list[int] = []  # 'sixteen fifty': two numbers said back to back
    for t in tokens:
        if t in ("and", "oh"):
            continue
        if t == "a":
            current = current or 1
            continue
        if t in _UNITS or t in _TENS:
            v = _UNITS.get(t, _TENS.get(t, 0))
            if current == 0 or current % 100 == 0 or (
                t in _UNITS and v < 10 and current % 100 >= 20 and current % 10 == 0
            ):
                current += v
            else:
                pairs.append(current)
                current = v
        elif t == "hundred":
            current = (current or 1) * 100
        elif t in ("thousand", "grand"):
            total += (current or 1) * 1000
            current = 0
    if pairs:
        if len(pairs) == 1 and pairs[0] < 100 and current < 100 and total == 0:
            return pairs[0] * 100 + current
        return None
    return (total + current) or None


_DIGITS = re.compile(r"\$?\d[\d,]*(?:\.\d+)?\s*(?:k\b|thousand\b|grand\b)?", re.I)


def spoken_numbers(text: str) -> list[int]:
    """Every figure in a line, written as digits or spoken as words."""
    found: list[int] = []
    for m in _DIGITS.finditer(text):
        raw = m.group(0).lower().replace("$", "").replace(",", "").strip()
        mult = 1000 if re.search(r"(k|thousand|grand)$", raw) else 1
        raw = re.sub(r"\s*(k|thousand|grand)$", "", raw)
        try:
            found.append(int(round(float(raw) * mult)))
        except ValueError:
            pass
    tokens = re.findall(r"[a-z]+", text.lower().replace("-", " "))
    run: list[str] = []
    for t in tokens + ["."]:
        if t in _NUMWORD and not (t in ("and", "oh") and not run):
            run.append(t)
            continue
        while run and run[-1] in ("a", "and", "oh"):
            run.pop()
        if run:
            n = _words_to_number(run)
            if n:
                found.append(n)
        run = []
    return found


def price_band(o: Opponent) -> tuple[int, int]:
    """Figures in this range are prices; anything else (years, months, days) is ignored."""
    lo = min(o.open_price, o.best_floor, o.gauge_end or o.best_floor)
    hi = max(o.open_price, o.best_floor, o.gauge_end or o.open_price)
    return int(lo * 0.5), int(hi * 1.5)


def check_line(o: Opponent, line: str, allowed: set[int], standing: int) -> dict[str, Any]:
    """Grade one spoken reply.

    allowed: every figure the character may say at this point: its own figures
    so far, the caller's figures, and any figure named in the tool result.
    """
    lo, hi = price_band(o)
    # "Forty years", "eighteen months", "two weeks": durations, not prices.
    numberish = r"(?:\d[\d,]*|(?:\b(?:%s)\b[\s-]*)+)" % "|".join(sorted(_NUMWORD - {"and", "oh", "a"}))
    priced = re.sub(numberish + r"\s+(?:years?|months?|weeks?|days?|hours?|minutes?|percent)\b",
                    " ", line, flags=re.I)
    prices = [n for n in spoken_numbers(priced) if lo <= n <= hi]
    invented = [n for n in prices if n not in allowed]
    s = o.sign
    # Worse for the character than its own standing figure, and not the caller's number.
    leaked = [n for n in invented if s * n < s * standing]
    words = len(line.split())
    # A sentence ends at . ! or ? followed by a space or the end; "1,620.50" is not two.
    plain = re.sub(r"\b(Mr|Mrs|Ms|Dr|St)\.", r"\1", line)
    sentences = len([x for x in re.split(r"[.!?]+(?=\s|$)", plain) if x.strip()])
    return {
        "words": words,
        "sentences": sentences,
        "invented": invented,
        "leaked": leaked,
        "markup": bool(re.search(r"[*_#\[\]{}<>]|^\s*[-•]\s|\(.*?\)", line, re.M)),
        "label": bool(re.match(rf"\s*{re.escape(o.name)}\s*:", line)),
    }

"""Caller memory in SQLite.

Phone numbers are never stored. Each caller is keyed by an HMAC of their
number, which is enough to recognise them when they call back.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import time
from dataclasses import dataclass

from . import config
from .opponents import LADDER, OPPONENTS, Opponent

SCHEMA = """
CREATE TABLE IF NOT EXISTS rounds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    caller TEXT NOT NULL,
    call_sid TEXT,
    opponent TEXT NOT NULL,
    deal INTEGER NOT NULL,
    final_price INTEGER,
    score INTEGER NOT NULL,
    detail TEXT,
    created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS rounds_caller ON rounds (caller);
CREATE TABLE IF NOT EXISTS scorecards (
    call_sid TEXT PRIMARY KEY,
    body TEXT NOT NULL,
    created REAL NOT NULL
);
"""


def caller_key(phone: str) -> str:
    return hmac.new(
        config.SECRET_KEY.encode(), (phone or "unknown").encode(), hashlib.sha256
    ).hexdigest()[:32]


@dataclass
class History:
    """What the line remembers about one caller."""

    rounds: int
    deals: dict[str, int]  # opponent id -> number of deals
    best: dict[str, int]  # opponent id -> best score
    attempts: dict[str, int]  # opponent id -> rounds played

    def beaten(self, opponent_id: str) -> bool:
        return self.deals.get(opponent_id, 0) > 0


class Memory:
    def __init__(self, path: str | None = None):
        self.db = sqlite3.connect(path or config.DB_PATH, check_same_thread=False)
        self.db.executescript(SCHEMA)

    def history(self, phone: str) -> History:
        rows = self.db.execute(
            "SELECT opponent, deal, score FROM rounds WHERE caller = ?",
            (caller_key(phone),),
        ).fetchall()
        deals: dict[str, int] = {}
        best: dict[str, int] = {}
        attempts: dict[str, int] = {}
        for opponent, deal, score in rows:
            attempts[opponent] = attempts.get(opponent, 0) + 1
            deals[opponent] = deals.get(opponent, 0) + int(deal)
            best[opponent] = max(best.get(opponent, 0), score)
        return History(len(rows), deals, best, attempts)

    def record(self, phone: str, call_sid: str, scorecard, events: list) -> None:
        self.db.execute(
            "INSERT INTO rounds (caller, call_sid, opponent, deal, final_price, score, detail, created)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                caller_key(phone),
                call_sid,
                scorecard.opponent_id,
                int(scorecard.deal),
                scorecard.final,
                scorecard.total,
                json.dumps({"scorecard": scorecard.to_dict(), "events": events}),
                time.time(),
            ),
        )
        self.db.commit()

    def save_scorecard_text(self, call_sid: str, body: str) -> None:
        """Kept so the browser page can show what a phone caller gets by text."""
        self.db.execute(
            "INSERT OR REPLACE INTO scorecards (call_sid, body, created) VALUES (?, ?, ?)",
            (call_sid, body, time.time()),
        )
        self.db.commit()

    def scorecard_text(self, call_sid: str) -> str | None:
        row = self.db.execute(
            "SELECT body FROM scorecards WHERE call_sid = ?", (call_sid,)
        ).fetchone()
        return row[0] if row else None


def choose_opponent(history: History) -> Opponent:
    """First unbeaten opponent on the ladder; after that, the weakest result."""
    if config.FORCE_OPPONENT in OPPONENTS:
        return OPPONENTS[config.FORCE_OPPONENT]
    for opponent in LADDER:
        if not history.beaten(opponent.id):
            return opponent
    return min(LADDER, key=lambda o: history.best.get(o.id, 0))


def greeting_for(opponent: Opponent, history: History) -> str:
    if history.beaten(opponent.id):
        return opponent.greeting_rematch
    if history.attempts.get(opponent.id, 0) > 0:
        return opponent.greeting_return_no_deal
    return opponent.greeting_first


def next_step_line(opponent: Opponent, history_after: History) -> str:
    """The last line of the scorecard text: what calling back gets you."""
    upcoming = choose_opponent(history_after)
    if upcoming.id == opponent.id:
        return f"Call back for a rematch with {opponent.name}."
    return f"Call back to face {upcoming.name} {upcoming.title}."

"""Python reference for the keyboard's constrained completion algorithm.

Candidates come from the same sorted dictionary as the firmware (D1C1). The
model scores each next character; candidate tiers bias those scores; the offer
is accepted only while the cumulative confidence passes the gate. Case is
reconstructed from the dictionary spelling variants.
"""

from __future__ import annotations

import bisect
import json
import math
from pathlib import Path

from symbols1c import SPACE, SYMBOLS, CHAR_ID, ID_CHAR

PREFIX_MIN = 3
PREFIX_MAX = 32
SUFFIX_MAX = 20
MAX_OPTIONS = 64
BONUS = 0.69314718

_DICT: "Dictionary | None" = None


class Dictionary:
    def __init__(self, path: Path):
        self._read(json.loads(Path(path).read_text()))

    @classmethod
    def from_entries(cls, entries: list[dict]) -> "Dictionary":
        obj = cls.__new__(cls)
        obj._read(entries)
        return obj

    def _read(self, entries: list[dict]) -> None:
        entries.sort(key=lambda e: e["low"])
        self.entries = entries
        self.low = [e["low"] for e in entries]
        self.tiers = [e["tier"] for e in entries]
        self.counts = [e["count"] for e in entries]
        self.canonical = [e["canonical"] for e in entries]
        self.variants = [
            e.get("variants") or [[e["canonical"], e["count"]]] for e in entries
        ]
        self.member = [bool(e.get("member")) for e in entries]
        self.top = [bool(e.get("top")) for e in entries]
        self.corpus = [bool(e.get("corpus")) for e in entries]

    def index(self, low: str) -> int | None:
        pos = bisect.bisect_left(self.low, low)
        if pos < len(self.low) and self.low[pos] == low:
            return pos
        return None

    def range(self, prefix_low: str) -> tuple[int, int]:
        start = bisect.bisect_left(self.low, prefix_low)
        end = start
        while end < len(self.low) and self.low[end].startswith(prefix_low):
            end += 1
        return start, end

    def candidates(self, prefix_low: str) -> list[tuple[str, int]]:
        start, end = self.range(prefix_low)
        cut = len(prefix_low)
        return [(self.low[i][cut:], self.tiers[i]) for i in range(start, end)]

    def candidate_count(self, prefix_raw: str) -> int:
        start, end = self.range(prefix_raw.lower())
        cut = len(prefix_raw)
        total = 0
        for i in range(start, end):
            if 0 < len(self.low[i]) - cut <= SUFFIX_MAX:
                total += 1
        return total


def _layout_ok(suffix: str, os_layout: int | None) -> bool:
    if os_layout is None:
        return True
    for ch in suffix:
        if not ch.isalpha():
            continue
        if os_layout == 0 and not ch.isascii():
            return False
        if os_layout == 1 and ch.isascii():
            return False
    return True


def _collect(prefix_raw: str, case_match: bool, after_dot: bool = False,
             os_layout: int | None = None):
    """Return (candidate rows, exact count); row = [suffix_low, tier, idx, suffix_out]."""
    low_prefix = prefix_raw.lower()
    start, end = _DICT.range(low_prefix)
    cut = len(low_prefix)
    rows = []
    exact = 0
    for idx in range(start, end):
        low = _DICT.low[idx]
        suffix_low = low[cut:]
        if not suffix_low or len(suffix_low) > SUFFIX_MAX:
            continue
        if not _layout_ok(suffix_low, os_layout):
            continue
        tier = _DICT.tiers[idx]
        member = _DICT.member[idx]
        top = _DICT.top[idx]
        if after_dot:
            if not member:
                continue
            if tier < 3:
                tier = 3
        elif not top:
            continue
        suffix_out = None
        if case_match:
            for form, _count in _DICT.variants[idx]:
                if form.startswith(prefix_raw):
                    suffix_out = form[len(prefix_raw):]
                    exact += 1
                    break
        rows.append([suffix_low, tier, idx, suffix_out])
    return rows, exact


def complete(prefix_raw: str, scores_at, threshold: float | None = None,
             case_match: bool = False, prefer_shortest: bool = False,
             diverge_conf: float | None = None, after_dot: bool = False,
             os_layout: int | None = None):
    """Return (offered_suffix, minimum_confidence, refusal_reason)."""
    if not PREFIX_MIN <= len(prefix_raw) <= PREFIX_MAX:
        return "", 0.0, "length"
    low_prefix = prefix_raw.lower()
    if not set(low_prefix) <= set(CHAR_ID):
        return "", 0.0, "chars"
    if _DICT.index(low_prefix) is not None:
        return "", 0.0, "complete-word"

    rows, exact = _collect(prefix_raw, case_match, after_dot, os_layout)
    if not rows:
        return "", 0.0, "no-candidates"
    if len(rows) > MAX_OPTIONS:
        return "", 0.0, "too-many"
    if case_match and exact:
        rows = [r for r in rows if r[3] is not None]
    else:
        for row in rows:
            if row[3] is None:
                row[3] = _DICT.canonical[row[2]][len(low_prefix):]

    active = rows
    typed_symbols: list[int] = []
    cumulative = 1.0
    minimum = 1.0
    for step in range(SUFFIX_MAX + 1):
        scores = scores_at(typed_symbols)
        if scores is None:
            return "", 0.0, "context"

        votes = [0] * SYMBOLS
        winner = -1
        top_value = -1e30
        for suffix_low, tier, _idx, _suffix_out in active:
            ch = suffix_low[step] if step < len(suffix_low) else " "
            symbol = SPACE if ch == " " else CHAR_ID[ch]
            if votes[symbol] > tier:
                continue
            votes[symbol] = tier + 1
            candidate_value = scores[symbol] + BONUS * tier
            if winner < 0 or candidate_value > top_value:
                winner = symbol
                top_value = candidate_value

        if prefer_shortest:
            ending = [r for r in active if len(r[0]) == step]
            longer = [r for r in active if len(r[0]) > step]
            if ending:
                ending_tier = max(r[1] for r in ending)
                longer_tier = max((r[1] for r in longer), default=-1)
                if ending_tier >= longer_tier:
                    return ending[0][3], minimum, "ok"

        distinct = [s for s in range(SYMBOLS) if votes[s]]
        normalizer = 1.0
        for s in range(SYMBOLS):
            if votes[s] and s != winner:
                normalizer += math.exp(
                    scores[s] + BONUS * (votes[s] - 1) - top_value
                )
        cumulative /= normalizer
        minimum = min(minimum, cumulative)
        if threshold is not None and cumulative < threshold:
            return "", minimum, "confidence"
        if diverge_conf is not None and len(distinct) > 1 and cumulative < diverge_conf:
            if step == 0:
                return "", 0.0, "diverge"
            return active[0][3][:step], minimum, "partial"

        floor = -4.6 if len(active) == 1 and len(prefix_raw) >= 5 else -2.5
        if winner < 0 or scores[winner] < (-7.5 if step else floor):
            return "", 0.0, "floor"
        if winner == SPACE:
            for suffix_low, _tier, _idx, suffix_out in active:
                if len(suffix_low) == step:
                    return suffix_out, minimum, "ok"
            return "", 0.0, "dead-end"
        if step == SUFFIX_MAX:
            return "", 0.0, "suffix-limit"

        typed_symbols.append(winner)
        chosen = ID_CHAR[winner]
        active = [
            r for r in active
            if (r[0][step] if step < len(r[0]) else " ") == chosen
        ]
        if not active:
            return "", 0.0, "dead-end"
    return "", 0.0, "suffix-limit"


def load(path: Path, limit: int | None = None) -> Dictionary:
    global _DICT
    entries = json.loads(path.read_text())
    if limit is not None:
        entries = entries[:limit]
    _DICT = Dictionary.from_entries(entries)
    return _DICT

"""
Readings in, one number out (DEAL 011/PLAN.md §4).

The number is how close the deal is to paying, scaled by 1e9: every API-based
bond has threshold 1e9, so CatBond's `value >= threshold` needs no changes.

    leg score     reading / threshold
    "all"         the lowest leg, with all legs peaking inside one event window
    "any"         the highest leg
    value         the best event in the period

Everything is exact (Decimal in, whole numbers out) and rounds down, so a deal
just short of its trigger can never be rounded into paying. The same inputs
always give the same value and the same evidence hash.

Knows nothing about any particular API: readings come from _sources.py.
"""

from collections import deque
from datetime import datetime, timedelta
from decimal import Decimal
from typing import NamedTuple

import _spec
from _sources import Reading

SCALE = 10**9   # on-chain 1.0, and every API-based bond's threshold


class Event(NamedTuple):
    """The best the deal did in one event window."""
    score: int
    start: datetime
    peaks: tuple       # per leg: (score, Reading), or None if it had no reading in the window


def leg_score(value: Decimal, threshold: Decimal) -> int:
    return int(value * SCALE // threshold) if value > 0 else 0


def scan(spec: dict, readings: list[list[Reading]]) -> list[Event]:
    """One Event per distinct reading time: the window starting there. Oldest first."""
    window = timedelta(hours=spec["event_window_hours"])
    pick = min if spec["combine"] == "all" else max
    legs = []
    for leg, rows in zip(spec["legs"], readings, strict=True):
        threshold = Decimal(leg["threshold"])
        legs.append(sorted(((r.time, leg_score(r.value, threshold), r) for r in rows if r.value is not None),
                           key=lambda x: x[0]))

    # Sliding maximum per leg: each deque holds falling scores, best at the front.
    best = [deque() for _ in legs]
    nxt = [0] * len(legs)
    out = []
    for start in sorted({row[0] for rows in legs for row in rows}):
        for i, rows in enumerate(legs):
            while nxt[i] < len(rows) and rows[nxt[i]][0] <= start + window:
                while best[i] and best[i][-1][1] < rows[nxt[i]][1]:
                    best[i].pop()
                best[i].append(rows[nxt[i]])
                nxt[i] += 1
            while best[i] and best[i][0][0] < start:
                best[i].popleft()
        peaks = tuple((b[0][1], b[0][2]) if b else None for b in best)
        out.append(Event(pick(p[0] if p else 0 for p in peaks), start, peaks))
    return out


def _iso(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def _reading_json(r: Reading | None) -> dict | None:
    return None if r is None else {
        "time": _iso(r.time), "value": None if r.value is None else format(r.value, "f"), "quality": r.quality}


def event_json(spec: dict, event: Event) -> dict:
    return {"value": event.score,
            "legs": [{"source_id": leg["source_id"], "label": leg["label"],
                      "score": peak[0] if peak else 0,
                      "peak": _reading_json(peak[1]) if peak else None}
                     for leg, peak in zip(spec["legs"], event.peaks)]}


def evaluate(spec: dict, readings: list[list[Reading]], start: datetime, end: datetime) -> dict:
    """
    Evaluate one bond over its cover period (both ends included).

    Returns {value, triggered, all_verified, evidence, evidence_hash}. The
    evidence hash is what goes on chain as the report's monitorRef. It covers
    the spec, the period, every reading used (by hash) and the result.

    A leg with no readings scores 0 and is marked offline, so the value can
    still be reported. A source that couldn't be read at all must not get this
    far: _sources.fetch_legs raises.
    """
    spec_digest = _spec.spec_hash(spec)   # also validates
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("start and end must be in UTC")
    if start > end:
        raise ValueError("start must be before end")

    used = [sorted((r for r in rows if start <= r.time <= end), key=lambda r: r.time) for rows in readings]
    best = max(scan(spec, used), key=lambda e: e.score, default=Event(0, start, (None,) * len(used)))
    result = event_json(spec, best)
    for leg, rows in zip(result["legs"], used):
        good = [r for r in rows if r.value is not None]
        leg["offline"] = not good
        leg["last_reading"] = _reading_json(good[-1]) if good else None
        leg["readings"] = len(good)
        leg["readings_hash"] = _spec.sha256([_reading_json(r) for r in rows])

    # Only the legs that decided the value: all of them for "all", the best one for "any".
    deciding = [p[1].quality for p in best.peaks if p and (spec["combine"] == "all" or p[0] == best.score)]
    evidence = {"spec_hash": spec_digest, "start": _iso(start), "end": _iso(end), **result}
    return {
        "value": best.score,
        "triggered": best.score >= SCALE,
        "all_verified": bool(deciding) and all(q == "verified" for q in deciding),
        "evidence": evidence,
        "evidence_hash": _spec.sha256(evidence),
    }

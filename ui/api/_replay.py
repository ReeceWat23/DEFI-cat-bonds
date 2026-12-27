"""
Replay a draft trigger against history: when would it have paid, how rare is
that, and what does each leg add? Uses the same evaluator as settlement.

    python3 ui/api/_replay.py "DEAL 011/specs/mta-demo.v1.json"
    python3 ui/api/_replay.py <spec.json> --from 1950-01-01 --to 2026-10-01
    python3 ui/api/_replay.py <spec.json> --settle --from 2012-10-28 --to 2012-11-01

The default reads the product's history resolution (daily highs for NOAA).
--settle evaluates the period exactly as a live bond would be.

NOAA specs read NOAA directly (NOAA_COOPS_URL overrides the address).

Counts of past events are a sanity check, not a modelled expected loss.
"""

from bisect import bisect_left, insort
from datetime import datetime, timedelta, timezone

import _evaluator as ev
import _sources
import _spec

CLOSEST_MISSES = 5


def distinct_events(spec: dict, readings: list, misses: int = 0) -> tuple[list, list]:
    """(payouts, closest misses), each best first. Windows that overlap a better
    one are the same event and are dropped."""
    window = timedelta(hours=spec["event_window_hours"])
    taken: list[datetime] = []
    paid, missed = [], []
    for e in sorted(ev.scan(spec, readings), key=lambda e: (-e.score, e.start)):
        if e.score == 0 or (e.score < ev.SCALE and len(missed) >= misses):
            break
        i = bisect_left(taken, e.start)
        if (i < len(taken) and taken[i] - e.start <= window) or (i > 0 and e.start - taken[i - 1] <= window):
            continue
        insort(taken, e.start)
        (paid if e.score >= ev.SCALE else missed).append(e)
    return paid, missed


def _when(e) -> datetime:
    return max((p for p in e.peaks if p), key=lambda p: p[0])[1].time


def _years(events: list) -> list[int]:
    return sorted({_when(e).year for e in events})


def replay(spec: dict, readings: list, start: datetime, end: datetime) -> dict:
    _spec.require_valid(spec)
    readings = [[r for r in rows if start <= r.time <= end] for rows in readings]
    # Only count years every gauge could have paid in: a gauge installed in 2000
    # must not make a deal look rarer by counting from 1950.
    known = [[r.time for r in rows if r.value is not None] for rows in readings]
    if any(known):
        day = timedelta(days=1)
        start = max(start, max(min(k) for k in known if k) - day)
        end = min(end, max(max(k) for k in known if k) + day)
        readings = [[r for r in rows if start <= r.time <= end] for rows in readings]
    paid, missed = distinct_events(spec, readings, CLOSEST_MISSES)
    span = (end - start).days / 365.25
    years = _years(paid)

    legs, warnings = [], []
    for i, (leg, rows) in enumerate(zip(spec["legs"], readings)):
        days = len({r.time.date() for r in rows if r.value is not None})
        info = {"source_id": leg["source_id"], "label": leg["label"], "threshold": leg["threshold"],
                "days_with_data": days, "coverage": round(days / ((end - start).days + 1), 3),
                "years_paid_without_this_leg": None}
        if len(spec["legs"]) > 1:
            rest = {**spec, "legs": spec["legs"][:i] + spec["legs"][i + 1:]}
            info["years_paid_without_this_leg"] = _years(distinct_events(rest, readings[:i] + readings[i + 1:])[0])
        if not days:
            warnings.append(f"{leg['label']} ({leg['source_id']}) has no readings in this period; "
                            "a bond on it might never be able to pay")
        elif info["coverage"] < 0.9:
            warnings.append(f"{leg['label']} has readings on only {info['coverage']:.0%} of days")
        legs.append(info)

    def out(e):
        return {"date": _when(e).strftime("%Y-%m-%d"), **ev.event_json(spec, e)}
    return {
        "spec_hash": _spec.spec_hash(spec),
        "from": start.strftime("%Y-%m-%d"), "to": end.strftime("%Y-%m-%d"), "years_replayed": round(span, 1),
        "years_paid": years,
        "one_year_in": round(span / len(years), 1) if years else None,
        "payouts": [out(e) for e in paid],
        "closest_misses": [out(e) for e in missed],
        "legs": legs,
        "warnings": warnings,
    }


def _print_replay(r: dict) -> None:
    print(f"spec {r['spec_hash']}")
    print(f"{r['from']} to {r['to']} ({r['years_replayed']} years)\n")
    rate = f", about 1 year in {r['one_year_in']:g}" if r["years_paid"] else ""
    print(f"Would have paid in {len(r['years_paid'])} year(s){rate}: {', '.join(map(str, r['years_paid'])) or 'none'}")
    for title, events in (("Payouts", r["payouts"][:10]), ("Closest misses", r["closest_misses"])):
        print(f"\n{title}")
        for e in events:
            peaks = ", ".join(f"{l['label']} {l['peak']['value'] if l['peak'] else 'no data'}" for l in e["legs"])
            print(f"  {e['date']}  {e['value'] / ev.SCALE:6.1%} of trigger   {peaks}")
    print("\nLegs")
    for leg in r["legs"]:
        without = leg["years_paid_without_this_leg"]
        extra = "" if without is None else f"   without it: {len(without)} year(s) paid"
        print(f"  {leg['label']} >= {leg['threshold']}   data on {leg['coverage']:.0%} of days{extra}")
    for w in r["warnings"]:
        print(f"\nWarning: {w}")


if __name__ == "__main__":
    import argparse
    import json
    import sys

    parser = argparse.ArgumentParser(description="Replay a trigger spec against history.")
    parser.add_argument("spec")
    parser.add_argument("--from", dest="start", default="1950-01-01", help="UTC date or date-time")
    parser.add_argument("--to", dest="end", default=None, help="UTC date or date-time (default: today)")
    parser.add_argument("--settle", action="store_true", help="evaluate the period as a live bond would be")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON")
    args = parser.parse_args()
    try:
        with open(args.spec, encoding="utf-8") as f:
            spec = _spec.parse(f.read())
        product = _spec.get_product(spec["product"]["id"], spec["product"]["version"])
        start = _sources.parse_time(args.start)
        end = _sources.parse_time(args.end or datetime.now(timezone.utc).strftime("%Y-%m-%d"))
        readings = _sources.fetch_legs(spec, product, start, end, replay=not args.settle)
    except _spec.SpecError as e:
        sys.exit("Invalid spec:\n" + "\n".join(f"  - {m}" for m in e.errors))
    except _sources.SourceError as e:
        sys.exit(f"Couldn't read the data source: {e}")
    if args.settle:
        print(json.dumps(ev.evaluate(spec, readings, start, end), indent=2))
    elif args.json:
        print(json.dumps(replay(spec, readings, start, end), indent=2))
    else:
        _print_replay(replay(spec, readings, start, end))

"""API-based deals: spec, evaluator, adapter, replay. Offline; Sandy is real NOAA data.
Run: pytest ui/api/test_structuring.py"""
import copy, json, os, random, sys
sys.path.insert(0, os.path.dirname(__file__))
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction
import pytest
import requests
import _evaluator as ev
import _replay
import _sources as src
import _spec
from _sources import Reading

DEAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "DEAL 011")
T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def mta():
    with open(os.path.join(DEAL, "specs", "mta-demo.v1.json")) as f:
        return _spec.parse(f.read())


def sandy():
    with open(os.path.join(DEAL, "fixtures", "sandy_2012.json")) as f:
        stations = json.load(f)["stations"]
    return [[Reading(src.parse_time(t), None if v is None else Decimal(v), "verified" if q == "v" else "preliminary")
             for t, v, q in stations[leg["source_id"]]] for leg in mta()["legs"]]


SANDY = (src.parse_time("2012-10-29T12:00"), src.parse_time("2012-10-31"))


def rd(hours, value, quality="verified"):
    return Reading(T0 + timedelta(hours=hours), None if value is None else Decimal(value), quality)


def run(spec, readings, days=3650):
    return ev.evaluate(spec, readings, T0, T0 + timedelta(days=days))


# ── evaluator ────────────────────────────────────────────────────────────────

def test_sandy_pays():
    r = ev.evaluate(mta(), sandy(), *SANDY)
    assert r["value"] == 1_102_583_333 and r["triggered"] and r["all_verified"]
    assert [l["peak"]["value"] for l in r["evidence"]["legs"]] == ["14.055", "13.231"]
    assert r["evidence"]["legs"][1]["last_reading"]["time"] == "2012-10-29T23:36:00Z"   # then it went offline


def test_sandy_misses_just_above_the_peak():
    spec = mta()
    spec["legs"][1]["threshold"] = "13.3"
    assert not ev.evaluate(spec, sandy(), *SANDY)["triggered"]


def test_any_takes_the_best_leg():
    spec = mta()
    spec["combine"] = "any"
    assert run(spec, [[rd(0, "8.0")], [rd(0, "1.0", "preliminary")]])["value"] == ev.SCALE
    assert run(spec, [[rd(0, "8.0")], [rd(0, "1.0", "preliminary")]])["all_verified"]   # the losing leg doesn't count


def test_never_rounds_up_into_paying():
    spec = mta()
    spec["legs"] = [{**spec["legs"][0], "threshold": "3.000001"}]
    assert run(spec, [[rd(0, "3.0000009999999999")]])["value"] == ev.SCALE - 1
    assert run(spec, [[rd(0, "3.000001")]])["triggered"]


def test_all_needs_the_same_event_window():
    spec = mta()   # 72 hours
    assert run(spec, [[rd(0, "9")], [rd(72, "13")]])["triggered"]
    assert not run(spec, [[rd(0, "9")], [rd(73, "13")]])["triggered"]
    assert run(spec, [[rd(72, "9")], [rd(0, "13")]])["triggered"]   # either gauge may peak first


def test_only_readings_inside_the_cover_period_count():
    storm = [[rd(-1, "20"), rd(5, "1")], [rd(-1, "20"), rd(5, "1")]]
    assert not run(mta(), storm)["triggered"]
    assert not ev.evaluate(mta(), [[rd(49, "20")]] * 2, T0, T0 + timedelta(hours=48))["triggered"]


def test_offline_gauge_still_gives_a_reportable_value():
    r = run(mta(), [[rd(0, "9")], []])
    assert r["value"] == 0 and [l["offline"] for l in r["evidence"]["legs"]] == [False, True]
    r = run(mta(), [[], [rd(0, None)]])
    assert r["value"] == 0 and not r["all_verified"]
    assert all(l["offline"] for l in r["evidence"]["legs"])


def test_negative_levels_and_gaps_are_ignored():
    assert run(mta(), [[rd(0, "-2"), rd(1, None)], [rd(0, "-1")]])["value"] == 0


def test_preliminary_readings_are_flagged():
    r = run(mta(), [[rd(0, "9", "preliminary")], [rd(0, "13")]])
    assert r["triggered"] and not r["all_verified"]


def test_evidence_hash_is_repeatable_and_covers_every_reading():
    data = [[rd(0, "9"), rd(1, "2")], [rd(0, "13")]]
    h = run(mta(), data)["evidence_hash"]
    assert run(mta(), [list(reversed(data[0])), data[1]])["evidence_hash"] == h
    assert run(mta(), [[rd(0, "9"), rd(1, "3")], data[1]])["evidence_hash"] != h   # same value, other readings


@pytest.mark.parametrize("combine", ["all", "any"])
def test_matches_a_brute_force_check(combine):
    rng = random.Random(11)
    spec = {**mta(), "combine": combine, "event_window_hours": 5}
    for _ in range(150):
        data = [[rd(h, str(rng.randint(0, 150) / 10)) for h in sorted(rng.sample(range(40), rng.randint(0, 12)))]
                for _ in range(2)]
        best = 0
        for w in range(40):
            peaks = [max([int(Fraction(r.value) * ev.SCALE / Fraction(l["threshold"])) for r in rows
                          if w <= (r.time - T0).total_seconds() / 3600 <= w + 5], default=0)
                     for l, rows in zip(spec["legs"], data)]
            best = max(best, (min if combine == "all" else max)(peaks))
        assert run(spec, data)["value"] == best


# ── spec ─────────────────────────────────────────────────────────────────────

def test_hash_ignores_formatting_but_not_terms():
    spec = mta()
    h = _spec.spec_hash(spec)
    assert len(h) == 64   # Solana's value_path limit
    assert _spec.spec_hash(dict(reversed(list(spec.items())))) == h
    spec["rules"]["review_window_days"] = 30
    assert _spec.spec_hash(spec) != h


def test_demo_hash_is_pinned():
    """If this fails, specs already committed on chain no longer match their hash."""
    assert _spec.spec_hash(mta()) == "3497d22db290fd528f3b61442c20f1752013551852c55c1d47c729c5eccf8cfa"


def broken(path, value):
    spec = copy.deepcopy(mta())
    obj = spec
    for key in path[:-1]:
        obj = obj[key]
    obj[path[-1]] = value
    return _spec.validate(spec)


@pytest.mark.parametrize("path,value", [
    (["spec_version"], 2), (["spec_version"], True), (["combine"], "either"), (["combine"], []),
    (["event_window_hours"], 0), (["event_window_hours"], 72.0),
    (["product"], "noaa"), (["product", "version"], 9), (["product", "version"], True), (["product", "id"], []),
    (["legs"], []), (["legs"], [1]), (["extra"], 1),
    (["legs", 0, "threshold"], 8.0), (["legs", 0, "threshold"], "0.0"), (["legs", 0, "threshold"], "-1"),
    (["legs", 0, "threshold"], "1e3"), (["legs", 0, "threshold"], "8.0\n"),
    (["legs", 0, "aggregate"], "sum"), (["legs", 0, "op"], "<="),
    (["legs", 0, "units"], "ft_navd88"), (["legs", 0, "metric"], "wind"), (["legs", 0, "metric"], []),
    (["legs", 0, "resolution"], "daily"), (["legs", 0, "source_id"], 8518750), (["legs", 0, "label"], " "),
    (["legs", 1, "source_id"], "8518750"),
    (["rules", "source_offline"], "leg_fails"),
    (["rules", "review_window_days"], 0), (["rules", "review_window_days"], "45"),
])
def test_bad_specs_are_refused(path, value):
    assert broken(path, value)


def test_review_window_is_editable():
    for days in (1, 10, 365):
        assert broken(["rules", "review_window_days"], days) == []


def test_limits_and_missing_fields():
    spec = mta()
    spec["legs"] = [{**spec["legs"][0], "source_id": str(i)} for i in range(4)]
    assert any("1 to 3" in e for e in _spec.validate(spec))
    assert len(_spec.validate({})) == 6
    with pytest.raises(_spec.SpecError):
        _spec.parse('{"spec_version": 1, "spec_version": 1}')
    with pytest.raises(_spec.SpecError):
        ev.evaluate({}, [], T0, T0)


def test_deprecated_product_blocks_new_deals_only(monkeypatch):
    old = {**_spec.get_product("noaa_water_level", 1), "status": "deprecated"}
    monkeypatch.setattr(_spec, "list_products", lambda: [old])
    assert _spec.validate(mta(), new_deal=True) and not _spec.validate(mta())


def test_every_product_is_usable():
    for p in _spec.list_products():
        assert p["adapter"] in src.ADAPTERS and p["source_url"].startswith("https://") and p["metrics"]


# ── adapter ──────────────────────────────────────────────────────────────────

class Resp:
    def __init__(self, status, body):
        self.status_code, self.text = status, body if isinstance(body, str) else json.dumps(body)


def ok(rows):
    return Resp(200, {"datum": "MLLW", "units": "english", "readings": rows})


def fetch(monkeypatch, answer, days=1):
    calls = []
    def get(url, params, timeout):
        calls.append(params)
        if isinstance(answer, Exception):
            raise answer
        return answer(params) if callable(answer) else answer
    monkeypatch.setattr(src.requests, "get", get)
    return src.water_level_api("8518750", "water_level", T0, T0 + timedelta(days=days), "6min"), calls


def test_adapter_reads_exact_decimals(monkeypatch):
    rows, _ = fetch(monkeypatch, ok([{"t": "2026-01-01T00:00:00.000Z", "v": 14.055, "q": "v"},
                                     {"t": "2026-01-01T00:06:00.000Z", "v": None, "q": "p"}]))
    assert rows == [Reading(T0, Decimal("14.055"), "verified"),
                    Reading(T0 + timedelta(minutes=6), None, "preliminary")]


def test_outage_is_empty_but_failures_raise(monkeypatch):
    assert fetch(monkeypatch, Resp(502, {"error": "NOAA API error: No data was found for station 1"}))[0] == []
    for bad in (Resp(502, {"error": "NOAA API error: Bad Gateway"}), Resp(404, {"error": "unknown station"}),
                Resp(200, "<html>"), Resp(200, {}), Resp(200, []), requests.ConnectionError(),
                Resp(200, {"datum": "NAVD", "units": "english", "readings": []}),
                ok([{"t": "2026-01-01T00:00:00Z"}])):
        with pytest.raises(src.SourceError):
            fetch(monkeypatch, bad)


def test_long_periods_are_split_without_gaps_or_repeats(monkeypatch):
    rows, calls = fetch(monkeypatch, lambda p: ok([{"t": p["start"] + ":00Z", "v": 1, "q": "v"},
                                                   {"t": p["end"] + ":00Z", "v": 1, "q": "v"}]), days=800)
    assert len(calls) == 3 and all(a["end"] == b["start"] for a, b in zip(calls, calls[1:]))
    assert len(rows) == 4 and rows[-1].time == T0 + timedelta(days=800)


# ── replay ───────────────────────────────────────────────────────────────────

def test_replay_counts_storms_once_and_measures_each_leg():
    spec = mta()
    battery = [rd(24 * d, "3") for d in range(800)] + [rd(1, "9"), rd(25, "9.5"), rd(24 * 400 + 1, "9")]
    hook = [rd(24 * d, "3") for d in range(800)] + [rd(2, "13"), rd(26, "12.5"), rd(24 * 600 + 1, "11.4")]
    r = _replay.replay(spec, [battery, hook], T0, T0 + timedelta(days=799))
    assert r["years_paid"] == [2026] and len(r["payouts"]) == 1   # two days over the line, one storm
    assert r["legs"][0]["years_paid_without_this_leg"] == [2026]
    assert r["legs"][1]["years_paid_without_this_leg"] == [2026, 2027]
    assert len(r["closest_misses"]) == 5 and r["warnings"] == []


def test_replay_warns_about_a_gauge_with_no_history():
    r = _replay.replay(mta(), [[rd(0, "9")], []], T0, T0 + timedelta(days=10))
    assert r["years_paid"] == [] and r["one_year_in"] is None and any("no readings" in w for w in r["warnings"])

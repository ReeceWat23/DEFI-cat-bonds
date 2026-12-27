"""The NCEI weather-station adapter (phase 4), with NCEI faked."""
import json
from datetime import timedelta

import pytest

import _evaluator as ev
import _sources as src
import _spec

STATION = "USW00093738"


class Resp:
    def __init__(self, body, status=200):
        self.status_code = status
        self.text = body if isinstance(body, str) else json.dumps(body)


def row(day, tmax, qflag=""):
    r = {"DATE": day, "STATION": STATION, "TMAX_ATTRIBUTES": f",{qflag},W,"}
    if tmax is not None:
        r["TMAX"] = str(tmax)
    return r


@pytest.fixture
def calls(monkeypatch):
    seen = []

    def fake_get(url, params, timeout):
        seen.append(params)
        start, end = params["startDate"], params["endDate"]
        return Resp([row(d, 90) for d in (start, end)])
    monkeypatch.setattr(src.requests, "get", fake_get)
    return seen


def T(s):
    return src.parse_time(s)


def test_reads_days_as_decimal_degrees(monkeypatch):
    monkeypatch.setattr(src.requests, "get", lambda *a, **k: Resp([row("2024-07-16", 101), row("2024-07-17", 98)]))
    rows = src.ncei_daily(STATION, "daily_max_temp", T("2024-07-16"), T("2024-07-17"), "daily")
    assert [(r.time, r.value, r.quality) for r in rows] == [
        (T("2024-07-16"), __import__("decimal").Decimal("101"), "verified"),
        (T("2024-07-17"), __import__("decimal").Decimal("98"), "verified")]


def test_failed_quality_check_and_missing_value_are_not_numbers(monkeypatch):
    monkeypatch.setattr(src.requests, "get", lambda *a, **k: Resp([row("2024-07-16", 140, qflag="X"), row("2024-07-17", None)]))
    rows = src.ncei_daily(STATION, "daily_max_temp", T("2024-07-16"), T("2024-07-17"), "daily")
    assert [r.value for r in rows] == [None, None]


def test_long_ranges_are_split_and_leap_days_are_fine(calls):
    rows = src.ncei_daily(STATION, "daily_max_temp", T("1960-02-29"), T("1985-06-01"), "daily")
    assert [(c["startDate"], c["endDate"]) for c in calls] == [
        ("1960-02-29", "1969-12-31"), ("1970-01-01", "1979-12-31"), ("1980-01-01", "1985-06-01")]
    assert all(T("1960-02-29") <= r.time <= T("1985-06-01") for r in rows)
    assert calls[0]["units"] == "standard" and calls[0]["dataTypes"] == "TMAX"


def test_readings_outside_the_period_are_dropped(monkeypatch):
    monkeypatch.setattr(src.requests, "get", lambda *a, **k: Resp([row("2024-07-15", 99), row("2024-07-16", 101)]))
    rows = src.ncei_daily(STATION, "daily_max_temp", T("2024-07-15T12:00"), T("2024-07-16T12:00"), "daily")
    assert [r.time for r in rows] == [T("2024-07-16")]     # a day that began before cover doesn't count


@pytest.mark.parametrize("resp, fragment", [
    (Resp("Service unavailable", 503), "returned 503"),
    (Resp({"error": "x"}), "not a list"),
    (Resp([{"DATE": "2024-07-16", "STATION": "OTHER", "TMAX": "90"}]), "not 'USW00093738'"),
    (Resp([{"STATION": STATION, "TMAX": "90"}]), "unexpected response"),
])
def test_bad_answers_raise(monkeypatch, resp, fragment):
    monkeypatch.setattr(src.requests, "get", lambda *a, **k: resp)
    with pytest.raises(src.SourceError, match=fragment):
        src.ncei_daily(STATION, "daily_max_temp", T("2024-07-16"), T("2024-07-16"), "daily")


def test_unreachable_raises(monkeypatch):
    def boom(*a, **k):
        raise src.requests.ConnectionError()
    monkeypatch.setattr(src.requests, "get", boom)
    with pytest.raises(src.SourceError, match="didn't answer"):
        src.ncei_daily(STATION, "daily_max_temp", T("2024-07-16"), T("2024-07-16"), "daily")


def test_unknown_metric_or_resolution_raise():
    with pytest.raises(src.SourceError):
        src.ncei_daily(STATION, "rain", T("2024-07-16"), T("2024-07-16"), "daily")
    with pytest.raises(src.SourceError):
        src.ncei_daily(STATION, "daily_max_temp", T("2024-07-16"), T("2024-07-16"), "hourly")


def test_catalog_lists_the_checked_stations():
    cat = src.ncei_catalog()
    ids = {s["id"] for s in cat["sources"]}
    assert STATION in ids and len(ids) == 18
    ashburn = next(l for l in cat["locations"] if l["source_ids"] == [STATION])
    assert ashburn["name"].startswith("Ashburn")


def heat_spec(threshold="104", resolution="daily", units="deg_f"):
    return {"spec_version": 1, "product": {"id": "weather_station_temp", "version": 1}, "combine": "any",
            "event_window_hours": 24,
            "legs": [{"source_id": STATION, "label": "Dulles", "metric": "daily_max_temp", "aggregate": "max",
                      "op": ">=", "threshold": threshold, "units": units, "resolution": resolution}],
            "rules": {"source_offline": "keep_peak_so_far", "review_window_days": 45}}


def test_spec_validation_uses_the_product_file():
    assert _spec.validate(heat_spec(), new_deal=True) == []
    assert any("resolution" in e for e in _spec.validate(heat_spec(resolution="6min")))
    assert any("units" in e for e in _spec.validate(heat_spec(units="ft_mllw")))


def test_the_core_evaluates_a_heat_wave_unchanged():
    from decimal import Decimal
    day0 = T("2011-07-20")
    rows = [src.Reading(day0 + timedelta(days=i), Decimal(v), "verified") for i, v in enumerate([100, 103, 105, 103])]
    r = ev.evaluate(heat_spec(), [rows], day0, day0 + timedelta(days=10))
    assert r["value"] == 1_009_615_384 and r["triggered"]
    assert r["evidence"]["legs"][0]["peak"]["value"] == "105"

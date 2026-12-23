"""Structuring dashboard routes. Data source and Supabase are stubbed.
Run: pytest ui/api/test_structuring_api.py"""
import json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import pytest
import requests
import index
import _drafts as drafts
import _history as history
import _sources as src
import _spec
from _sources import Reading
from test_structuring import mta

KEY = {"X-Admin-Key": "k"}


@pytest.fixture
def api(monkeypatch, tmp_path):
    calls = []
    def fetch(source_id, metric, start, end, resolution):
        calls.append((source_id, resolution))
        peak = {"8518750": "14.055", "8531680": "13.231"}[source_id]
        return [Reading(datetime(y, 10, 30, tzinfo=timezone.utc), Decimal(peak if y == 2012 else "6.5"), "verified")
                for y in range(2000, 2026)]
    monkeypatch.setitem(src.ADAPTERS, "water_level_api", fetch)
    monkeypatch.setitem(src.CATALOGS, "water_level_api", lambda: {
        "locations": [], "sources": [{"id": i, "name": i, "region": "NY"} for i in ("8518750", "8531680")]})
    monkeypatch.setenv("HISTORY_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("ADMIN_API_KEY", "k")
    history._memory.clear(); history._catalogs.clear()
    client = index.app.test_client()
    client.calls = calls
    yield client
    history._memory.clear(); history._catalogs.clear()


def test_replay_and_history_share_one_fetch(api):
    r = api.post("/api/structuring/replay", json={"spec": mta()})
    assert r.status_code == 200 and r.json["years_paid"] == [2012]
    assert r.json["from"].startswith(("1999", "2000")) and r.json["years_replayed"] < 26   # since the gauges began
    h = api.get("/api/structuring/history?product=noaa_water_level&version=1&source=8518750&metric=water_level")
    assert h.json["years"][12] == {"year": 2012, "value": 14.055, "date": "2012-10-30"}
    assert sorted(api.calls) == [("8518750", "daily"), ("8531680", "daily")]


def test_history_survives_a_restart_and_expires(api, monkeypatch):
    p = _spec.get_product("noaa_water_level", 1)
    rows = history.get(p, "8518750", "water_level")
    history._memory.clear()
    assert history.get(p, "8518750", "water_level") == rows and len(api.calls) == 1
    later = history._now() + timedelta(hours=25)
    monkeypatch.setattr(history, "_now", lambda: later)
    history.get(p, "8518750", "water_level")
    assert len(api.calls) == 2


def test_bad_input_is_refused(api):
    assert api.post("/api/structuring/replay", json={"spec": {"legs": []}}).status_code == 400
    assert api.post("/api/structuring/replay", json=[1]).status_code == 400
    r = api.post("/api/structuring/validate", json={"text": "{nope"})
    assert r.status_code == 400 and r.json["errors"]
    r = api.post("/api/structuring/validate", json={"text": json.dumps(mta())})
    assert r.json["hash"] == _spec.spec_hash(mta())
    q = "/api/structuring/history?product=noaa_water_level&metric=water_level&source={}&version={}"
    assert api.get(q.format("../../x", 1)).status_code == 502 and api.calls == []
    assert api.get(q.format("8518750", "x")).status_code == 404


def test_a_source_that_is_down_is_reported(api, monkeypatch):
    def down(): raise src.SourceError("down")
    monkeypatch.setitem(src.CATALOGS, "water_level_api", down)
    r = api.get("/api/structuring/products")
    assert r.status_code == 200 and r.json[0]["error"] == "down"
    assert api.post("/api/structuring/replay", json={"spec": mta()}).status_code == 502


def test_drafts_need_the_key(api):
    for call in (api.get("/api/structuring/specs"), api.post("/api/structuring/specs", json={}),
                 api.post("/api/structuring/specs/abc/decision", json={})):
        assert call.status_code == 401


def test_save_and_decide(api, monkeypatch):
    sent = []
    def db(method, **kw):
        sent.append((method, kw))
        return [kw["body"]] if method == "POST" else []
    monkeypatch.setattr(drafts.bonds, "_request", db)
    r = api.post("/api/structuring/specs", headers=KEY, json={"spec": mta(), "name": " MTA "})
    assert r.status_code == 200 and r.json["hash"] == _spec.spec_hash(mta()) and r.json["name"] == "MTA"
    assert api.post("/api/structuring/specs", headers=KEY, json={"spec": mta(), "name": ""}).status_code == 400
    assert api.post("/api/structuring/specs", headers=KEY, json={"spec": None, "name": "x"}).status_code == 400
    url = "/api/structuring/specs/abc/decision"
    assert api.post(url, headers=KEY, json={"status": "draft"}).status_code == 400
    assert api.post(url, headers=KEY, json={"status": "approved"}).status_code == 409   # nothing open matched
    assert sent[-1][1]["params"]["status"] == "eq.draft"

    def taken(method, **kw):
        resp = requests.Response(); resp.status_code = 409
        raise requests.HTTPError("dup", response=resp)
    monkeypatch.setattr(drafts.bonds, "_request", taken)
    assert api.post("/api/structuring/specs", headers=KEY, json={"spec": mta(), "name": "x"}).status_code == 409

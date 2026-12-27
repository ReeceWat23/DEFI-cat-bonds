"""Hosted storage for DEAL 011 (Supabase stubbed). Run: pytest ui/api/test_store.py"""
import json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import pytest
import requests
import _bonds as bonds
import _spec
import _store
from test_structuring import mta


class FakeSupabase:
    def __init__(self):
        self.tables = {"deal_evidence": {}, "trigger_specs": {}}
        self.calls = []

    def __call__(self, method, *, table, params=None, body=None, prefer=None, return_rows=False):
        self.calls.append((method, table, prefer))
        rows = self.tables[table]
        if method == "POST":
            rows.setdefault(body["monitor_ref"], body)        # ignore-duplicates
            return []
        key = "monitor_ref" if table == "deal_evidence" else "hash"
        want = params[key].removeprefix("eq.")
        row = rows.get(want)
        return [{k: row[k] for k in params["select"].split(",")}] if row else []


@pytest.fixture
def db(monkeypatch):
    fake = FakeSupabase()
    monkeypatch.setattr(bonds, "_request", fake)
    return fake


def evidence():
    spec = mta()
    return {"spec": spec, "value": 1102583333, "result": {"spec_hash": _spec.spec_hash(spec), "x": 1.5}}


def test_evidence_round_trip_keeps_the_hash(db):
    e = evidence()
    ref = _store.save_evidence(e, "eip155:84532", "0xABC", "7")
    row = db.tables["deal_evidence"][ref]
    assert ref == _spec.sha256(e) and row["body"] == _spec.canonical(e).decode()
    assert row["trigger_address"] == "0xabc" and row["spec_hash"] == e["result"]["spec_hash"]
    assert _store.get_evidence(ref) == e
    assert _store.save_evidence(e, "eip155:84532", "0xABC", "7") == ref     # twice is fine
    assert db.calls[0][2] == "resolution=ignore-duplicates"


def test_an_edited_row_is_not_served(db):
    ref = _store.save_evidence(evidence(), "eip155:84532", "0xabc", "7")
    db.tables["deal_evidence"][ref]["body"] = json.dumps({**evidence(), "value": 1})
    assert _store.get_evidence(ref) is None


def test_save_fails_if_it_cannot_read_back(db, monkeypatch):
    monkeypatch.setattr(_store, "get_evidence", lambda ref: None)
    with pytest.raises(EnvironmentError, match="read back"):
        _store.save_evidence(evidence(), "eip155:84532", "0xabc", "7")


def test_only_approved_specs_are_served(db):
    spec = mta()
    h = _spec.spec_hash(spec)
    assert _store.approved_spec(h) is None and _store.spec_status(h) is None
    db.tables["trigger_specs"][h] = {"spec": spec, "status": "draft"}
    assert _store.approved_spec(h) is None and _store.spec_status(h) == "draft"
    db.tables["trigger_specs"][h]["status"] = "approved"
    assert _store.approved_spec(h) == spec
    db.tables["trigger_specs"][h]["spec"] = {**spec, "combine": "any"}       # not what the hash says
    assert _store.approved_spec(h) is None


def test_a_missing_table_names_the_migration(monkeypatch):
    def missing(*a, **k):
        r = requests.Response(); r.status_code = 404
        raise requests.HTTPError("404", response=r)
    monkeypatch.setattr(bonds, "_request", missing)
    with pytest.raises(EnvironmentError, match="20261227000000_deal011_testnet.sql"):
        _store.get_evidence("a" * 64)

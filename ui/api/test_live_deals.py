"""Live API deals (_live.py) with a fake chain and no Supabase.
Run: pytest ui/api/test_live_deals.py"""
import json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import pytest
import _evidence
import _live
import _onchain as onchain
import _spec
import _store
from index import app
from test_structuring import mta

BOND, TRIG = "0x" + "b" * 40, "0x" + "c" * 40
NOW = 1_800_000_000
DAY = 86400


def word(n: int) -> str:
    return f"{n:064x}"


def abi_string(text: str) -> str:
    raw = text.encode()
    return word(32) + word(len(raw)) + raw.hex().ljust(((len(raw) + 31) // 32) * 64, "0")


def product_config(spec_hash: str, max_age: int) -> str:
    # (string productId, uint256 version, string valuePath, string units, uint256 maxReportAge, bytes32)
    parts = ["noaa_water_level", spec_hash, "ratio_1e9"]
    enc = [p.encode() for p in parts]
    blobs = [word(len(e)) + e.hex().ljust(((len(e) + 31) // 32) * 64, "0") for e in enc]
    head = 6 * 32
    offsets, pos = [], head
    for b in blobs:
        offsets.append(pos)
        pos += len(b) // 2
    return "0x" + word(offsets[0]) + word(1) + word(offsets[1]) + word(offsets[2]) + word(max_age) + "ab" * 32 + "".join(blobs)


class Chain:
    def __init__(self, status=2, value=532250000, reported_at=NOW - DAY, ref="d" * 64, review=None, count=3):
        self.status, self.value, self.reported_at, self.ref, self.review, self.count = status, value, reported_at, ref, review, count
        self.spec_hash = _spec.spec_hash(mta())

    def __call__(self, url, method, params):
        if method == "eth_getCode":
            return "0x60"
        if method == "eth_getBlockByNumber":
            return {"timestamp": hex(NOW)}
        to, sel = params[0]["to"], params[0]["data"]
        answers = {
            (BOND, onchain.SEL_STATUS): "0x" + word(self.status),
            (BOND, _live.SEL_ACTIVE_START): "0x" + word(NOW - 10 * DAY),
            (BOND, _live.SEL_TERM_DURATION): "0x" + word(365 * DAY),
            (BOND, _live.SEL_SELLER_NAME): "0x" + abi_string("NYC surge demo"),
            (BOND, _live.SEL_REVIEW_WINDOW): "0x" + word(45 * DAY),
            (BOND, _live.SEL_REVIEW): "0x" + "".join(word(x) for x in (self.review or (0, 0, 0, 0, 0))),
            (TRIG, onchain.SEL_PRODUCT_CONFIG): product_config(self.spec_hash, 2 * DAY),
            (TRIG, onchain.SEL_REPORT_COUNT): "0x" + word(self.count),
            (TRIG, onchain.SEL_LATEST_REPORT): "0x" + word(self.value) + word(self.reported_at) + word(0) + self.ref,
        }
        return answers[(to, sel)]


ENTRY = {"network": _live.LOCAL_NETWORK, "bond": BOND, "trigger": TRIG, "site_bond_id": None, "cedant": ""}


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    (tmp_path / "specs").mkdir()
    (tmp_path / "specs" / "mta.json").write_text(json.dumps(mta()))
    monkeypatch.setenv("DEAL011_DIR", str(tmp_path))
    monkeypatch.setattr(_store, "approved_spec", lambda h: None)
    monkeypatch.setattr(_store, "get_evidence", lambda h: None)
    _live._cache.clear()
    return tmp_path


def evidence_file(root, value=532250000, peaks=("5.938", "6.387")):
    spec = mta()
    ev = {"value": value, "result": {"spec_hash": _spec.spec_hash(spec), "start": "2026-01-01T00:00:00Z",
                                     "end": "2026-01-10T00:00:00Z", "legs": [
        {"source_id": l["source_id"], "label": l["label"], "offline": False, "score": 1,
         "peak": {"time": "2026-01-05T00:00:00Z", "value": p, "quality": "preliminary"},
         "last_reading": {"time": "2026-01-10T00:00:00Z", "value": "3", "quality": "preliminary"}}
        for l, p in zip(spec["legs"], peaks)]}}
    ref = _spec.sha256(ev)
    d = root / "evidence" / "31337" / "x"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{ref}.json").write_bytes(_spec.canonical(ev))
    return ref


def test_a_calm_active_deal(monkeypatch, isolated):
    ref = evidence_file(isolated)
    monkeypatch.setattr(onchain, "_rpc", Chain(ref=ref))
    d = _live.read_deal(ENTRY)
    assert d["name"] == "NYC surge demo" and d["status"] == "active" and d["environment"] == "local"
    assert d["latest"] == {"value": 532250000, "reported_at": NOW - DAY, "monitor_ref": ref, "report_count": 3}
    assert not d["stale"] and d["stale_at"] == NOW + DAY and d["maturity"] == NOW - 10 * DAY + 365 * DAY
    assert [(l["label"], l["threshold"], l["units_label"], l["peak"]["value"]) for l in d["legs"]] == [
        ("The Battery", "8.0", "ft", "5.938"), ("Sandy Hook", "12.0", "ft", "6.387")]
    assert d["evidence_url"] == f"/api/structuring/evidence/{ref}" and d["problems"] == []
    assert _live.attention(d) == []


def test_in_review_shows_the_deadline(monkeypatch, isolated):
    ref = evidence_file(isolated, 1102583333, ("14.055", "13.231"))
    monkeypatch.setattr(onchain, "_rpc", Chain(status=5, value=1102583333, ref=ref,
                                               review=(1102583333, NOW - DAY, NOW - DAY, NOW + 44 * DAY, 3)))
    d = _live.read_deal(ENTRY)
    assert d["status"] == "in_review" and d["review"] == {"value": 1102583333, "started_at": NOW - DAY,
                                                           "deadline": NOW + 44 * DAY}
    [a] = _live.attention(d)
    assert a["level"] == "action" and "44 days" in a["text"]


def test_crossed_but_not_in_review_and_stale_are_flagged(monkeypatch, isolated):
    ref = evidence_file(isolated, 1009615384)
    monkeypatch.setattr(onchain, "_rpc", Chain(value=1009615384, ref=ref, reported_at=NOW - 3 * DAY))
    d = _live.read_deal(ENTRY)
    texts = [a["text"] for a in _live.attention(d)]
    assert d["stale"] and any("no review has started" in t for t in texts) and any("stale" in t for t in texts)


def test_missing_terms_and_evidence_are_said_not_hidden(monkeypatch, isolated):
    monkeypatch.setattr(onchain, "_rpc", Chain(ref="e" * 64))
    d = _live.read_deal(ENTRY)
    assert d["problems"] == ["the latest report's evidence file isn't stored here"]
    assert d["legs"][0]["peak"] is None and d["evidence_url"] is None
    (isolated / "specs" / "mta.json").unlink()
    d = _live.read_deal(ENTRY)
    assert "terms (spec)" in d["problems"][0] and d["legs"] == []


def test_no_report_yet(monkeypatch, isolated):
    monkeypatch.setattr(onchain, "_rpc", Chain(count=0))
    d = _live.read_deal(ENTRY)
    assert d["latest"] is None and not d["stale"] and _live.attention(d) == [{"level": "warn", "text": "No report yet"}]


def test_route_lists_deals_and_reports_broken_ones(monkeypatch, isolated):
    ref = evidence_file(isolated)
    good = Chain(ref=ref)
    gone = "0x" + "9" * 40
    def rpc(url, method, params):
        if method == "eth_getCode" and params[0] == gone:
            return "0x"
        return good(url, method, params)
    monkeypatch.setattr(onchain, "_rpc", rpc)
    monkeypatch.setattr(_live, "hosted_bonds", lambda: [])
    monkeypatch.setattr(_live, "local_bonds", lambda: [ENTRY, {**ENTRY, "bond": gone}, dict(ENTRY)])   # one twice
    r = app.test_client().get("/api/structuring/live")
    assert r.status_code == 200
    assert len(r.json["deals"]) == 1 and r.json["deals"][0]["attention"] == []
    assert r.json["errors"] == [{"network": _live.LOCAL_NETWORK, "bond": gone,
                                 "error": "no contract at this address on its chain (a record from an old local chain?)"}]


def test_hosted_bonds_are_the_listed_ones_on_api_triggers(monkeypatch):
    import _bonds as bonds
    def fake(method, *, table="rpos", params=None, **k):
        if table == "triggers":
            assert params["units"] == "eq.ratio_1e9"
            return [{"network": "eip155:84532", "address": TRIG.upper().replace("0X", "0x")}]
        return [{"id": 7, "network": "eip155:84532", "contract_address": BOND, "trigger_address": TRIG, "cedant": "MTA"},
                {"id": 8, "network": "eip155:84532", "contract_address": "0x" + "1" * 40, "trigger_address": "0x" + "2" * 40}]
    monkeypatch.setattr(bonds, "_request", fake)
    assert _live.hosted_bonds() == [{"network": "eip155:84532", "bond": BOND, "trigger": TRIG,
                                     "site_bond_id": 7, "cedant": "MTA"}]


def test_local_records_never_show_on_the_deployed_site(monkeypatch, isolated):
    d = isolated / "deployments" / "31337"
    d.mkdir(parents=True)
    (d / "a.json").write_text(json.dumps({"bond": BOND, "trigger": TRIG}))
    assert len(_live.local_bonds()) == 1
    monkeypatch.setenv("VERCEL", "1")
    assert _live.local_bonds() == []

import json
import os

import pytest

import _evidence
import _spec
from index import app

DEAL = os.path.join(os.path.dirname(__file__), "..", "..", "DEAL 011")
MTA_HASH = "3497d22db290fd528f3b61442c20f1752013551852c55c1d47c729c5eccf8cfa"


@pytest.fixture
def root(tmp_path, monkeypatch):
    (tmp_path / "specs").mkdir()
    with open(os.path.join(DEAL, "specs", "mta-demo.v1.json")) as f:
        (tmp_path / "specs" / "mta.json").write_text(f.read())
    monkeypatch.setenv("DEAL011_DIR", str(tmp_path))
    return tmp_path


def _write_evidence(root, evidence, name=None):
    ref = _spec.sha256(evidence)
    d = root / "evidence" / "31337" / "deal"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name or ref}.json").write_bytes(_spec.canonical(evidence))
    return ref


def test_spec_found_by_hash(root):
    assert _spec.spec_hash(_evidence.find_spec(MTA_HASH)) == MTA_HASH
    assert _evidence.find_spec("0x" + MTA_HASH.upper()) is not None
    assert _evidence.find_spec("0" * 64) is None


def test_spec_from_a_deployment_record(root):
    spec = json.loads((root / "specs" / "mta.json").read_text())
    spec["rules"]["review_window_days"] = 30
    (root / "deployments" / "31337").mkdir(parents=True)
    (root / "deployments" / "31337" / "d.json").write_text(json.dumps({"spec": spec}))
    assert _evidence.find_spec(_spec.spec_hash(spec))["rules"]["review_window_days"] == 30


def test_bad_hash_is_refused(root):
    with pytest.raises(ValueError):
        _evidence.find_spec("../../etc/passwd")


def test_evidence_found_and_checked(root):
    ref = _write_evidence(root, {"value": 1, "legs": []})
    assert _evidence.find_evidence(ref) == {"value": 1, "legs": []}
    other = _spec.sha256({"value": 2})
    _write_evidence(root, {"value": 3}, name=other)          # file named for a hash it doesn't have
    assert _evidence.find_evidence(other) is None


def test_deal_view_adds_product_wording(root):
    view = _evidence.deal_view(_evidence.find_spec(MTA_HASH))
    assert view["product"]["id"] == "noaa_water_level"
    assert view["legs"][0]["label"] == "The Battery" and view["legs"][0]["units_label"] == "ft"
    assert "MLLW" in view["legs"][0]["metric_description"] or "lower low water" in view["legs"][0]["metric_description"]


def test_routes(root):
    c = app.test_client()
    r = c.get(f"/api/structuring/deal/{MTA_HASH}")
    assert r.status_code == 200 and r.get_json()["spec_hash"] == MTA_HASH
    assert c.get(f"/api/structuring/deal/{'0' * 64}").status_code == 404
    assert c.get("/api/structuring/deal/nothex").status_code == 400
    ref = _write_evidence(root, {"value": 7})
    assert c.get(f"/api/structuring/evidence/0x{ref}").get_json() == {"value": 7}
    assert c.get(f"/api/structuring/evidence/{'1' * 64}").status_code == 404

"""Tests for deploy.py. The last two start their own anvil and skip without one.

    python3 -m pytest "DEAL 011/test_deploy.py"
"""
import copy
import json
import os
import shutil
import socket
import subprocess
import time

import pytest

import deploy

HERE = os.path.dirname(os.path.abspath(__file__))
DEAL = os.path.join(HERE, "deals", "mta-demo.local.json")
MTA_HASH = "3497d22db290fd528f3b61442c20f1752013551852c55c1d47c729c5eccf8cfa"


@pytest.fixture
def deal_spec():
    return deploy.load(DEAL)


def test_demo_deal_is_ready(deal_spec):
    deal, spec = deal_spec
    assert deploy.check(deal, spec) == []


def test_plan_sets_the_dealt_values(deal_spec):
    env = deploy.plan(*deal_spec)
    assert env["SPEC_HASH"] == MTA_HASH
    assert env["REVIEW_WINDOW"] == str(45 * 86400)      # from the spec, not the deal file
    assert env["MAX_REPORT_AGE"] == str(2 * 86400)      # product files count days
    assert env["ENDPOINT"] == "https://api.tidesandcurrents.noaa.gov/api/prod/datagetter"
    assert env["COVERAGE"] == str(1_000_000 * 10**6)
    assert env["MIN_INVEST"] == str(50_000 * 10**6)
    assert env["TERM_DURATION"] == str(365 * 86400)
    assert env["REPORTER"] == env["COMPANY"]            # defaults to the company
    assert "TOKEN" not in env and env["LOCAL_FUND"].count(",") == 1


def test_edited_spec_is_refused_until_the_pin_is_updated(deal_spec):
    deal, spec = deal_spec
    spec = copy.deepcopy(spec)
    spec["legs"][0]["threshold"] = "7.5"
    errors = deploy.check(deal, spec)
    assert any("spec_hash" in e and "changed since it was pinned" in e for e in errors)


def test_review_window_edit_changes_the_hash(deal_spec):
    deal, spec = deal_spec
    spec = copy.deepcopy(spec)
    spec["rules"]["review_window_days"] = 30
    deal = dict(deal, spec_hash=deploy._spec.spec_hash(spec))
    assert deploy.check(deal, spec) == []
    assert deploy.plan(deal, spec)["REVIEW_WINDOW"] == str(30 * 86400)


def test_invalid_spec_is_refused(deal_spec):
    deal, spec = deal_spec
    spec = copy.deepcopy(spec)
    spec["rules"]["review_window_days"] = 400
    assert any(e.startswith("spec:") and "review_window_days" in e for e in deploy.check(deal, spec))


@pytest.mark.parametrize("change, fragment", [
    ({"deal_id": "Bad ID"}, "deal_id"),
    ({"sponsor": "0x123"}, "sponsor: not an address"),
    ({"sponsor": "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266"}, "different wallets"),
    ({"coupon_bps": 0}, "coupon_bps"),
    ({"coupon_bps": 1.5}, "coupon_bps"),
    ({"coverage": -1}, "coverage"),
    ({"min_investment": 2_000_000}, "more than coverage"),
    ({"term_days": 0}, "term_days"),
    ({"term_days": 1e-9}, "term_days"),
    ({"exposure": [{"region": "US", "pct": 70}, {"region": "JP", "pct": 40}]}, "more than 100"),
    ({"exposure": [{"region": "US,JP", "pct": 10}]}, "no commas"),
    ({"token": "0x5fc8d32690cc91d4c39d9d3abcbd16989f875707"}, "local_fund only applies"),
    ({"surprise": 1}, "unknown fields"),
])
def test_bad_terms_are_refused(deal_spec, change, fragment):
    deal, spec = deal_spec
    errors = deploy.check(dict(deal, **change), spec)
    assert any(fragment in e for e in errors), errors


def test_missing_field_is_refused(deal_spec):
    deal, spec = deal_spec
    deal = {k: v for k, v in deal.items() if k != "company"}
    assert any("missing fields: company" in e for e in deploy.check(deal, spec))


def test_fractional_days_land_on_seconds(deal_spec):
    deal, spec = deal_spec
    env = deploy.plan(dict(deal, subscription_days=0.5, term_days="0.25"), spec)
    assert env["SUB_DURATION"] == "43200" and env["TERM_DURATION"] == "21600"


# ── against a real local chain ───────────────────────────────────────────────

@pytest.fixture(scope="module")
def anvil():
    if not shutil.which("anvil"):
        pytest.skip("anvil not installed")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen(["anvil", "--port", str(port), "--silent"])
    rpc = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            deploy.chain_id(rpc)
            break
        except RuntimeError:
            time.sleep(0.1)
    yield rpc
    proc.terminate()
    proc.wait()


def test_deploy_end_to_end(anvil, tmp_path):
    record = deploy.deploy(DEAL, rpc=anvil, out_dir=str(tmp_path))
    saved = json.loads((tmp_path / "mta-demo-local.json").read_text())
    assert saved["spec_hash"] == MTA_HASH
    assert saved["spec"]["legs"][1]["source_id"] == "8531680"
    assert saved["review_window_seconds"] == 45 * 86400
    assert deploy.call(record["bond"], "threshold()(uint256)", anvil) == [10**9]
    assert deploy.call(record["trigger"], "productConfig()(string,uint256,string,string,uint256,bytes32)",
                       anvil)[2] == MTA_HASH
    investor = "0x3C44CdDdB6a900fa2b585dd299e03d12FA4293BC"
    bal = json.loads(deploy._cast("call", record["token"], "balanceOf(address)(uint256)", investor,
                                  "--json", rpc=anvil))
    assert bal == [10_000_000 * 10**6]   # local_fund_amount, in 6-decimal units


def test_verify_catches_a_mismatch(anvil, tmp_path):
    record = deploy.deploy(DEAL, rpc=anvil, out_dir=str(tmp_path))
    deal, spec = deploy.load(DEAL)
    env = deploy.plan(deal, spec)
    assert deploy.verify(record["bond"], record["trigger"], env, anvil) == []
    env["REVIEW_WINDOW"] = str(30 * 86400)
    env["SPEC_HASH"] = "0" * 64
    problems = deploy.verify(record["bond"], record["trigger"], env, anvil)
    assert any("reviewWindow" in p for p in problems)
    assert any("valuePath" in p for p in problems)

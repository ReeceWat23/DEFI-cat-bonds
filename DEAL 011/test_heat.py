"""Phase 4: a heat bond on weather-station data runs through the same deploy,
report, review and monitor code as the NOAA surge bond, with no core changes.
Starts its own anvil and skips without one.

    python3 -m pytest "DEAL 011/test_heat.py"
"""
import os
import shutil
import tempfile

import pytest

import monitor
import report
import sandy_e2e as e2e

HERE = os.path.dirname(os.path.abspath(__file__))
DEAL = os.path.join(HERE, "deals", "ashburn-heat.local.json")
HEAT = os.path.join(HERE, "fixtures", "dulles_heat_2011.json")
SUMMER = os.path.join(HERE, "fixtures", "dulles_summer_2014.json")
HEAT_PERIOD = (report.src.parse_time("2011-07-01"), report.src.parse_time("2011-07-31"))
SUMMER_PERIOD = (report.src.parse_time("2014-06-01"), report.src.parse_time("2014-08-31"))
HEAT_VALUE = 1_009_615_384     # 105 °F / 104 °F, rounded down
SUMMER_VALUE = 913_461_538     # 95 °F / 104 °F


@pytest.fixture(scope="module")
def chain():
    if not shutil.which("anvil"):
        pytest.skip("anvil not installed")
    proc, rpc = e2e.start_anvil()
    c = e2e.Chain(rpc, tempfile.mkdtemp(prefix="deal011-heat-"))
    yield c
    proc.terminate()
    proc.wait()
    shutil.rmtree(c.workdir, ignore_errors=True)


def post(c, path, fixture, period, **kw):
    s = report.report(path, rpc=c.rpc, start=period[0], end=period[1], fixture=fixture,
                      evidence_dir=os.path.join(c.workdir, "ev"), **kw)
    return s


def test_heat_wave_pays_after_review(chain):
    path, rec = chain.active_bond("heat", DEAL)
    bond, token = rec["bond"], rec["token"]
    assert deploy_units(chain, rec) == "ratio_1e9"
    s = post(chain, path, HEAT, HEAT_PERIOD)
    assert s["value"] == HEAT_VALUE and s["triggered"]

    chain.send("stranger", bond, "startReview()")
    assert chain.status(bond) == e2e.IN_REVIEW
    before = chain.balance(token, "sponsor")
    chain.send("company", bond, "settle()")
    assert chain.status(bond) == e2e.TRIGGERED
    assert chain.balance(token, "sponsor") - before == chain.uint(bond, "coverageAmount()(uint256)")


def test_hot_summer_below_the_trigger_does_not(chain):
    path, rec = chain.active_bond("summer", DEAL)
    s = post(chain, path, SUMMER, SUMMER_PERIOD)
    assert s["value"] == SUMMER_VALUE and not s["triggered"]
    chain.reverts("stranger", rec["bond"], "startReview()")


def test_monitor_handles_a_heat_bond(chain, monkeypatch):
    from test_monitor import shifted
    monkeypatch.setattr(report.src, "fetch_legs", shifted(HEAT))
    path, rec = chain.active_bond("heat-monitor", DEAL)
    chain.warp(40 * 86400)              # room for the whole month inside the cover period
    log = monitor.run_once(chain.rpc, [path], log_dir=chain.workdir, evidence_dir=os.path.join(chain.workdir, "ev"))
    assert chain.status(rec["bond"]) == e2e.IN_REVIEW
    assert any("review started" in r["message"] for r in log)


def deploy_units(c, rec):
    return report.deploy.call(rec["trigger"], "productConfig()(string,uint256,string,string,uint256,bytes32)", c.rpc)[3]

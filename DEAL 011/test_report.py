"""Tests for report.py and the Sandy end-to-end run.

    python3 -m pytest "DEAL 011/test_report.py"

The end-to-end test starts its own anvil and skips without one.
"""
import copy
import shutil

import pytest

import report
import sandy_e2e

SPEC_PATH = sandy_e2e.DEAL


@pytest.fixture
def record():
    deal, spec = report.deploy.load(SPEC_PATH)
    return {"deal_id": deal["deal_id"], "chain_id": 31337, "bond": "0x" + "1" * 40,
            "trigger": "0x" + "2" * 40, "spec": spec, "spec_hash": deal["spec_hash"]}


def _evidence(record, fixture=sandy_e2e.SANDY, period=sandy_e2e.SANDY_PERIOD, correction=None):
    readings = report.load_fixture(fixture, record["spec"])
    return report.build_evidence(record, readings, *period, source="fixture:test", replay=True,
                                 correction=correction)


def test_sandy_evidence_pays_and_holds_up(record):
    e = _evidence(record)
    assert e["value"] == sandy_e2e.SANDY_VALUE and e["triggered"]
    assert e["result"]["spec_hash"] == record["spec_hash"]
    assert report.verify_evidence(e) == []


def test_calm_week_does_not_pay(record):
    e = _evidence(record, sandy_e2e.CALM, sandy_e2e.CALM_PERIOD)
    assert e["value"] == sandy_e2e.CALM_VALUE and not e["triggered"]
    assert report.verify_evidence(e) == []


def test_evidence_keeps_only_readings_in_the_period(record):
    e = _evidence(record)
    start, end = (p.strftime("%Y-%m-%dT%H:%M:%SZ") for p in sandy_e2e.SANDY_PERIOD)
    for rows in e["readings"].values():
        assert rows and all(start <= r["time"] <= end for r in rows)


def test_tampered_reading_is_caught(record):
    e = _evidence(record)
    bad = copy.deepcopy(e)
    bad["readings"]["8518750"][50]["value"] = "15.0"
    assert any("result_hash" in p for p in report.verify_evidence(bad))
    assert report.evidence_hash(bad) != report.evidence_hash(e)


def test_tampered_value_is_caught(record):
    bad = _evidence(record)
    bad["value"] += 1
    assert any("give value" in p for p in report.verify_evidence(bad))


def test_correction_reason_changes_the_ref(record):
    assert report.evidence_hash(_evidence(record)) != report.evidence_hash(_evidence(record, correction="x"))


def test_fixture_missing_a_station_is_refused(record, tmp_path):
    f = tmp_path / "f.json"
    f.write_text('{"stations": {"8518750": []}}')
    with pytest.raises(report.ReportError, match="8531680"):
        report.load_fixture(str(f), record["spec"])


@pytest.mark.skipif(not shutil.which("anvil"), reason="anvil not installed")
def test_sandy_end_to_end():
    sandy_e2e.run()

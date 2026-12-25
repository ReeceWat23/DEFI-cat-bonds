"""Tests for monitor.py. The chain tests start their own anvil and skip without one.

    python3 -m pytest "DEAL 011/test_monitor.py"
"""
import os
import shutil
import tempfile
from datetime import timedelta

import pytest

import monitor
import report
import sandy_e2e as e2e

DAY = 86_400
T = 1_000_000_000
TH = 10**9


def state(**kw):
    base = dict(status="Active", now=T, active_start=T - 10 * DAY, maturity=T + 300 * DAY,
                max_report_age=2 * DAY, latest_value=500_000_000, latest_at=T - 3600)
    base.update(kw)
    return monitor.BondState(**base)


# ── decide ───────────────────────────────────────────────────────────────────

def test_first_report_is_due():
    assert monitor.decide(state(latest_value=None, latest_at=None), TH).report


def test_fresh_report_means_nothing_to_do():
    p = monitor.decide(state(), TH)
    assert not (p.report or p.check_only or p.finalize or p.alerts)


def test_report_due_at_half_the_max_age():
    assert not monitor.decide(state(latest_at=T - DAY + 1), TH).report
    assert monitor.decide(state(latest_at=T - DAY), TH).report
    assert monitor.decide(state(latest_at=T - 3600), TH, report_every=3600).report


def test_past_maturity_tells_the_company():
    p = monitor.decide(state(maturity=T - 1), TH)
    assert any(level == "action" and "markMatured" in m for level, m in p.alerts)


def test_in_review_checks_but_does_not_post():
    p = monitor.decide(state(status="InReview", review_deadline=T + 30 * DAY), TH)
    assert p.check_only and not p.report and not p.finalize and not p.alerts


def test_review_deadline_warning():
    p = monitor.decide(state(status="InReview", review_deadline=T + 3 * DAY), TH)
    assert any(level == "warn" and "closes by itself" in m for level, m in p.alerts)


def test_review_past_deadline_finalizes():
    assert monitor.decide(state(status="InReview", review_deadline=T), TH).finalize


@pytest.mark.parametrize("status", ["Funding", "Subscription", "Matured", "Triggered"])
def test_other_statuses_do_nothing(status):
    p = monitor.decide(state(status=status), TH)
    assert not (p.report or p.check_only or p.finalize or p.alerts)


# ── on a chain ───────────────────────────────────────────────────────────────

def shifted(fixture):
    """A fake source: the fixture's real readings, moved so they end at the period's end."""
    def fetch(spec, product, start, end, replay=False):
        legs = report.load_fixture(fixture, spec)
        last = max(r.time for rows in legs for r in rows)
        d = end - last - timedelta(minutes=1)
        return [[r._replace(time=r.time + d) for r in rows] for rows in legs]
    return fetch


@pytest.fixture(scope="module")
def chain():
    if not shutil.which("anvil"):
        pytest.skip("anvil not installed")
    proc, rpc = e2e.start_anvil()
    c = e2e.Chain(rpc, tempfile.mkdtemp(prefix="deal011-monitor-"))
    yield c
    proc.terminate()
    proc.wait()
    shutil.rmtree(c.workdir, ignore_errors=True)


def bond(c, name):
    path, rec = c.active_bond(name)
    c.warp(2 * DAY)       # room for a whole storm inside the cover period
    return path, rec


def once(c, path):
    return monitor.run_once(c.rpc, [path], log_dir=c.workdir, evidence_dir=os.path.join(c.workdir, "ev"))


def count(c, rec):
    return c.uint(rec["trigger"], "reportCount()(uint256)")


def levels(log, level):
    return [r["message"] for r in log if r["level"] == level]


def test_calm_bond_is_kept_fresh(chain, monkeypatch):
    monkeypatch.setattr(report.src, "fetch_legs", shifted(e2e.CALM))
    path, rec = bond(chain, "m-calm")
    log = once(chain, path)
    assert count(chain, rec) == 1 and levels(log, "info") and not levels(log, "error")
    assert once(chain, path) == [] and count(chain, rec) == 1          # nothing due yet
    chain.warp(DAY)
    once(chain, path)
    assert count(chain, rec) == 2 and chain.status(rec["bond"]) == e2e.ACTIVE


def test_storm_starts_review_then_finalizes(chain, monkeypatch):
    monkeypatch.setattr(report.src, "fetch_legs", shifted(e2e.SANDY))
    path, rec = bond(chain, "m-storm")
    log = once(chain, path)
    assert chain.status(rec["bond"]) == e2e.IN_REVIEW
    assert any("review started" in m for m in levels(log, "action"))

    chain.warp(DAY)
    assert once(chain, path) == [] and count(chain, rec) == 1          # in review: posts nothing

    chain.warp(rec["review_window_seconds"] - 4 * DAY)
    assert any("closes by itself" in m for m in levels(once(chain, path), "warn"))

    before = chain.balance(rec["token"], "sponsor")
    chain.warp(4 * DAY)
    log = once(chain, path)
    assert chain.status(rec["bond"]) == e2e.TRIGGERED
    assert chain.balance(rec["token"], "sponsor") > before
    assert any("sponsor paid" in m for m in levels(log, "action"))


def test_revised_readings_in_review_go_to_the_company(chain, monkeypatch):
    monkeypatch.setattr(report.src, "fetch_legs", shifted(e2e.SANDY))
    path, rec = bond(chain, "m-revised")
    once(chain, path)
    monkeypatch.setattr(report.src, "fetch_legs", shifted(e2e.CALM))
    log = once(chain, path)
    assert any("below the threshold" in m for m in levels(log, "action"))
    assert count(chain, rec) == 1 and chain.status(rec["bond"]) == e2e.IN_REVIEW


def test_revised_lower_while_active_is_not_posted(chain, monkeypatch):
    monkeypatch.setattr(report.src, "fetch_legs", shifted(e2e.SANDY))
    path, rec = bond(chain, "m-lower")
    # Post a high value by hand without starting a review, as if a pass was cut short.
    report.report(path, rpc=chain.rpc, evidence_dir=os.path.join(chain.workdir, "ev"))
    monkeypatch.setattr(report.src, "fetch_legs", shifted(e2e.CALM))
    chain.warp(DAY)
    log = once(chain, path)
    assert any("correction" in m for m in levels(log, "action"))
    assert count(chain, rec) == 1


def test_source_down_is_an_error_and_posts_nothing(chain, monkeypatch):
    def down(*a, **k):
        raise report.src.SourceError("connection refused")
    monkeypatch.setattr(report.src, "fetch_legs", down)
    path, rec = bond(chain, "m-down")
    log = once(chain, path)
    assert any("nothing posted" in m and "no report yet" in m for m in levels(log, "error"))
    assert count(chain, rec) == 0


def test_matured_bond_tells_the_company(chain, monkeypatch):
    monkeypatch.setattr(report.src, "fetch_legs", shifted(e2e.CALM))
    path, rec = bond(chain, "m-mature")
    once(chain, path)
    chain.warp(chain.uint(rec["bond"], "termDuration()(uint256)"))
    log = once(chain, path)
    assert count(chain, rec) == 2
    assert any("markMatured" in m for m in levels(log, "action"))
    assert chain.status(rec["bond"]) == e2e.ACTIVE        # the company decides, not the monitor


def test_dry_run_sends_nothing(chain, monkeypatch):
    monkeypatch.setattr(report.src, "fetch_legs", shifted(e2e.SANDY))
    path, rec = bond(chain, "m-dry")
    log = monitor.run_once(chain.rpc, [path], dry_run=True, log_dir=chain.workdir)
    assert any("would start the review" in m for m in levels(log, "info"))
    assert count(chain, rec) == 0 and chain.status(rec["bond"]) == e2e.ACTIVE

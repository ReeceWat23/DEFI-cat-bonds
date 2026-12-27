"""Run the MTA demo deal end to end on a throwaway local chain, with real
Hurricane Sandy readings. Each scenario deploys its own bond.

    python3 "DEAL 011/sandy_e2e.py"

  1. Sandy pays after review: report, anyone starts the review, the company confirms.
  2. A corrected report returns the bond to Active.
  3. An ignored review still pays once the window ends.
  4. A calm term matures and investors get principal plus coupon.
  5. A data source that can't be read posts nothing.

Readings come from fixtures/ (real NOAA 6-minute data) so the run doesn't
depend on water-level-api being up. Exits non-zero on the first failure.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import deploy  # noqa: E402
import report  # noqa: E402

DEAL = os.path.join(HERE, "deals", "mta-demo.local.json")
SANDY = os.path.join(HERE, "fixtures", "sandy_2012.json")
CALM = os.path.join(HERE, "fixtures", "calm_2013.json")
SANDY_PERIOD = (report.src.parse_time("2012-10-29T12:00"), report.src.parse_time("2012-10-31"))
CALM_PERIOD = (report.src.parse_time("2013-06-03"), report.src.parse_time("2013-06-09T23:59"))
SANDY_VALUE = 1_102_583_333
CALM_VALUE = 532_250_000
MNEMONIC = "test test test test test test test test test test test junk"
UNIT = 10**6

IN_REVIEW, ACTIVE, TRIGGERED, MATURED = 5, 2, 4, 3


class Chain:
    def __init__(self, rpc: str, workdir: str):
        self.rpc, self.workdir = rpc, workdir
        self.keys = {name: deploy._cast("wallet", "private-key", "--mnemonic", MNEMONIC, "--mnemonic-index", str(i))
                     for i, name in enumerate(["company", "sponsor", "investor", "stranger"])}
        self.addr = {n: deploy._cast("wallet", "address", "--private-key", k) for n, k in self.keys.items()}

    def send(self, who: str, to: str, sig: str, *args) -> None:
        deploy._cast("send", to, sig, *map(str, args), "--private-key", self.keys[who], rpc=self.rpc)

    def reverts(self, who: str, to: str, sig: str, *args) -> str:
        try:
            self.send(who, to, sig, *args)
        except RuntimeError as e:
            return str(e)
        raise AssertionError(f"{sig} by {who} should have reverted")

    def uint(self, to: str, sig: str, *args) -> int:
        return report._uint(json.loads(deploy._cast("call", to, sig, *map(str, args), "--json", rpc=self.rpc))[0])

    def balance(self, token: str, who: str) -> int:
        return self.uint(token, "balanceOf(address)(uint256)", self.addr[who])

    def warp(self, seconds: int) -> None:
        deploy._cast("rpc", "evm_increaseTime", str(seconds), rpc=self.rpc)
        deploy._cast("rpc", "evm_mine", rpc=self.rpc)

    # ── a funded, Active bond ────────────────────────────────────────────────

    def active_bond(self, name: str, deal: str = DEAL) -> tuple[str, dict]:
        out = os.path.join(self.workdir, name)
        rec = deploy.deploy(deal, rpc=self.rpc, out_dir=out)
        path = os.path.join(out, f"{rec['deal_id']}.json")
        bond, token = rec["bond"], rec["token"]

        budget = self.uint(bond, "requiredCouponBudget()(uint256)")
        self.send("sponsor", token, "approve(address,uint256)", bond, budget + budget * 50 // 10_000)
        self.send("sponsor", bond, "fundCouponBudget()")
        coverage = self.uint(bond, "coverageAmount()(uint256)")
        self.send("investor", token, "approve(address,uint256)", bond, coverage + coverage * 50 // 10_000)
        self.send("investor", bond, "deposit(uint256,uint256)", coverage, coverage)
        self.send("stranger", bond, "closeSubscription()")   # fully subscribed, so it closes at once
        assert self.status(bond) == ACTIVE
        return path, rec

    def status(self, bond: str) -> int:
        return self.uint(bond, "status()(uint8)")

    def post(self, path: str, fixture: str, period, correction=None) -> dict:
        s = report.report(path, rpc=self.rpc, start=period[0], end=period[1], fixture=fixture,
                          correction=correction, evidence_dir=os.path.join(self.workdir, "evidence"))
        with open(s["evidence_path"]) as f:
            evidence = json.load(f)
        assert report.verify_evidence(evidence) == [], "evidence must hold up"
        assert "0x" + report.evidence_hash(evidence) == s["monitor_ref"]
        return s


def say(text: str) -> None:
    print(f"  · {text}")


# ── the scenarios ────────────────────────────────────────────────────────────

def sandy_pays_after_review(c: Chain) -> None:
    path, rec = c.active_bond("pays")
    bond, token = rec["bond"], rec["token"]
    coverage = c.uint(bond, "coverageAmount()(uint256)")

    s = c.post(path, SANDY, SANDY_PERIOD)
    assert s["value"] == SANDY_VALUE and s["triggered"], s
    say(f"Sandy reported: {s['value']} ({s['value'] / 1e9:.4f}), crosses 1.0")

    sponsor_before = c.balance(token, "sponsor")
    c.send("stranger", bond, "startReview()")
    assert c.status(bond) == IN_REVIEW
    assert c.balance(token, "sponsor") == sponsor_before, "no money moves when a review starts"
    say("a stranger started the review; no money moved")

    c.reverts("stranger", bond, "settle()")
    c.send("company", bond, "settle()")
    assert c.status(bond) == TRIGGERED
    assert c.balance(token, "sponsor") - sponsor_before == coverage
    say(f"the company confirmed: sponsor paid {coverage // UNIT:,} RDX")

    before = c.balance(token, "investor")
    c.send("investor", bond, "claimCoupon()")
    coupon = c.balance(token, "investor") - before
    assert coupon == coverage * 500 // 10_000
    say(f"the investor claimed the full coupon: {coupon // UNIT:,} RDX")


def correction_returns_to_active(c: Chain) -> None:
    path, rec = c.active_bond("corrected")
    bond = rec["bond"]
    c.post(path, SANDY, SANDY_PERIOD)
    c.send("stranger", bond, "startReview()")
    say("Sandy reported and in review")

    try:
        c.post(path, CALM, CALM_PERIOD)
        raise AssertionError("a lower report without --correct must be refused")
    except report.ReportError as e:
        assert "correction" in str(e)
    say("a lower report without a reason is refused before it reaches the chain")

    s = c.post(path, CALM, CALM_PERIOD, correction="demo: readings judged wrong on manual review")
    assert s["value"] == CALM_VALUE and not s["triggered"]
    c.reverts("company", bond, "settle()")      # can't pay on a corrected report
    c.send("company", bond, "clearReview()")
    assert c.status(bond) == ACTIVE
    say(f"corrected report {s['value']} posted with its reason; the company cleared the review; back to Active")


def ignored_review_still_pays(c: Chain) -> None:
    path, rec = c.active_bond("ignored")
    bond, token = rec["bond"], rec["token"]
    c.post(path, SANDY, SANDY_PERIOD)
    c.send("stranger", bond, "startReview()")
    window = c.uint(bond, "reviewWindow()(uint256)")

    c.warp(window - 60)
    c.reverts("stranger", bond, "finalizeReview()")
    say(f"day {(window - 60) // 86400}: the window is still open, so nobody can finalize yet")

    c.warp(61)
    before = c.balance(token, "sponsor")
    c.send("stranger", bond, "finalizeReview()")
    assert c.status(bond) == TRIGGERED
    assert c.balance(token, "sponsor") - before == c.uint(bond, "coverageAmount()(uint256)")
    say(f"after {window // 86400} days of company silence a stranger finalized; sponsor paid")


def calm_term_matures(c: Chain) -> None:
    path, rec = c.active_bond("calm")
    bond, token = rec["bond"], rec["token"]
    coverage = c.uint(bond, "coverageAmount()(uint256)")
    s = c.post(path, CALM, CALM_PERIOD)
    assert s["value"] == CALM_VALUE
    c.reverts("stranger", bond, "startReview()")
    say(f"calm week reported: {s['value']} ({s['value'] / 1e9:.4f}); a review can't start")

    c.warp(c.uint(bond, "termDuration()(uint256)") + 1)
    c.post(path, CALM, CALM_PERIOD)              # markMatured needs a fresh report
    c.send("company", bond, "markMatured()")
    assert c.status(bond) == MATURED
    before = c.balance(token, "investor")
    c.send("investor", bond, "withdrawPrincipal()")
    got = c.balance(token, "investor") - before
    assert got == coverage + coverage * 500 // 10_000
    say(f"term over, matured; the investor withdrew {got // UNIT:,} RDX (principal + coupon)")


def unreadable_source_posts_nothing(c: Chain) -> None:
    path, rec = c.active_bond("offline")
    before = c.uint(rec["trigger"], "reportCount()(uint256)")
    old = os.environ.get("WATER_LEVEL_API_URL")
    os.environ["WATER_LEVEL_API_URL"] = "http://127.0.0.1:9"     # nothing listens here
    try:
        report.report(path, rpc=c.rpc, start=SANDY_PERIOD[0], end=SANDY_PERIOD[1],
                      evidence_dir=os.path.join(c.workdir, "evidence"))
        raise AssertionError("an unreadable source must stop the report")
    except report.src.SourceError:
        pass
    finally:
        if old is None:
            os.environ.pop("WATER_LEVEL_API_URL")
        else:
            os.environ["WATER_LEVEL_API_URL"] = old
    assert c.uint(rec["trigger"], "reportCount()(uint256)") == before
    say("water-level-api unreachable: the reporter stopped and posted nothing")


SCENARIOS = [
    ("Sandy pays after review", sandy_pays_after_review),
    ("A corrected report returns the bond to Active", correction_returns_to_active),
    ("An ignored review still pays", ignored_review_still_pays),
    ("A calm term matures", calm_term_matures),
    ("An unreadable source posts nothing", unreadable_source_posts_nothing),
]


def start_anvil() -> tuple[subprocess.Popen, str]:
    if not shutil.which("anvil"):
        raise SystemExit("anvil isn't installed")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen(["anvil", "--port", str(port), "--silent"])
    rpc = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            deploy.chain_id(rpc)
            return proc, rpc
        except RuntimeError:
            time.sleep(0.1)
    proc.terminate()
    raise SystemExit("anvil didn't start")


def run(scenarios=SCENARIOS, quiet_forge=True) -> None:
    proc, rpc = start_anvil()
    workdir = tempfile.mkdtemp(prefix="deal011-e2e-")
    devnull = open(os.devnull, "w")
    real_run = subprocess.run
    if quiet_forge:   # forge's broadcast log drowns the story
        def run_quiet(cmd, *a, **kw):
            if cmd and cmd[0] == "forge":
                kw.setdefault("stdout", devnull)
            return real_run(cmd, *a, **kw)
        subprocess.run = run_quiet
    try:
        c = Chain(rpc, workdir)
        for i, (title, fn) in enumerate(scenarios, 1):
            print(f"\n{i}. {title}")
            fn(c)
            print("   PASS")
    finally:
        subprocess.run = real_run
        devnull.close()
        proc.terminate()
        proc.wait()
        shutil.rmtree(workdir, ignore_errors=True)
    print(f"\nAll {len(scenarios)} scenarios passed.")


if __name__ == "__main__":
    run()

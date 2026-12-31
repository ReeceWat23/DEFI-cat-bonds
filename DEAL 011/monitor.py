"""Keep every deployed DEAL 011 bond reported and moving.

One pass reads each deployment record in deployments/<chain id>/, looks at the
bond on chain, and does what is due:

  Active     post a report when the last one is older than --report-every
             (default: half the product's max_report_age, so a report never
             goes stale between passes). If the value crosses the threshold,
             start the review: anyone may, and it starts the clock at once.
             Past maturity, tell the company the bond is ready to mark matured.
  InReview   post nothing. Re-evaluate, and warn if the readings no longer
             support the payout (NOAA revised them), or the deadline is near.
             Once the deadline passes, call finalizeReview(): anyone may, and
             company silence must not hold up a payout.
  others     nothing to do.

The monitor never makes the company's decisions: it never calls settle(),
clearReview() or markMatured(), and never posts a lower value (a correction).
It raises an alert for each of those instead.

    python3 "DEAL 011/monitor.py"                    # one pass: for cron, e.g. every 15 minutes
    python3 "DEAL 011/monitor.py" --loop --every 900 # or keep running
    python3 "DEAL 011/monitor.py" --dry-run          # say what it would do, send nothing

Alerts are printed and appended to monitor/<chain id>/alerts.jsonl. The exit
code is 1 if any alert is an error, so cron mail or a wrapper can page someone.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import deploy  # noqa: E402
import report  # noqa: E402

STATUS = report.STATUS
DAY = 86_400
DEADLINE_WARNING = 7 * DAY     # warn the company this long before a review closes by itself


# ── what the chain says about one bond ───────────────────────────────────────

@dataclass
class BondState:
    status: str
    now: int
    active_start: int
    maturity: int
    max_report_age: int
    latest_value: int | None        # latest report since activeStart, if any
    latest_at: int | None
    review_value: int = 0
    review_deadline: int = 0


def read_state(record: dict, rpc: str) -> BondState:
    bond, trig = record["bond"], record["trigger"]

    def uint(addr, sig):
        return report._uint(deploy.call(addr, sig, rpc)[0])

    s = BondState(
        status=STATUS[uint(bond, "status()(uint8)")],
        now=int(report.chain_time(rpc).timestamp()),
        active_start=uint(bond, "activeStart()(uint256)"),
        maturity=uint(bond, "maturity()(uint256)"),
        max_report_age=uint(trig, "maxReportAge()(uint256)"),
        latest_value=None, latest_at=None,
    )
    if uint(trig, "reportCount()(uint256)"):
        value, at, _, _ = report._latest(trig, rpc)
        if at >= s.active_start:
            s.latest_value, s.latest_at = value, at
    if s.status == "InReview":
        value, _, _, deadline, _ = deploy.call(bond, "review()(uint256,uint256,uint256,uint256,uint256)", rpc)
        s.review_value, s.review_deadline = report._uint(value), report._uint(deadline)
    return s


# ── deciding (pure, so it can be tested without a chain) ─────────────────────

@dataclass
class Plan:
    report: bool = False            # evaluate and post
    check_only: bool = False        # evaluate, don't post (in review)
    finalize: bool = False
    alerts: list = field(default_factory=list)   # (level, message)


def decide(s: BondState, threshold: int, report_every: int | None = None) -> Plan:
    p = Plan()
    every = report_every or s.max_report_age // 2
    if s.status == "Active":
        age = None if s.latest_at is None else s.now - s.latest_at
        if age is None or age >= every:
            p.report = True
        if s.now >= s.maturity and s.latest_value is not None and s.latest_value < threshold:
            p.alerts.append(("action", "the term is over: the company can call markMatured()"))
    elif s.status == "InReview":
        if s.now >= s.review_deadline:
            p.finalize = True
        else:
            p.check_only = True
            left = s.review_deadline - s.now
            if left <= DEADLINE_WARNING:
                p.alerts.append(("warn", f"the review closes by itself in {left / DAY:.1f} days: "
                                         "confirm with settle(), or post a correction and clearReview()"))
    return p


# ── one pass ─────────────────────────────────────────────────────────────────

def _alert(log: list, record: dict, level: str, message: str) -> None:
    log.append({"time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "deal_id": record["deal_id"], "bond": record["bond"], "level": level, "message": message})


def check_bond(record_path: str, rpc: str, key: str | None = None, report_every: int | None = None,
               dry_run: bool = False, evidence_dir: str | None = None) -> list[dict]:
    """Do what's due for one bond. Returns its alerts and actions as log rows."""
    with open(record_path) as f:
        record = json.load(f)
    log: list[dict] = []
    state = read_state(record, rpc)
    plan = decide(state, record["threshold"], report_every)
    for level, message in plan.alerts:
        _alert(log, record, level, message)

    if plan.report or plan.check_only:
        try:
            s = report.report(record_path, rpc=rpc, private_key=key, dry_run=dry_run or plan.check_only,
                              evidence_dir=evidence_dir, save_evidence=not (dry_run or plan.check_only))
        except report.src.SourceError as e:
            _alert(log, record, "error", f"couldn't read the data source, nothing posted: {e}. " + _staleness(state))
            return log
        except report.ReportError as e:
            if "correction" in str(e):
                _alert(log, record, "action", f"the readings now give a lower value than the latest report "
                                              f"(NOAA may have revised them). The company decides whether to "
                                              f"post a correction: {e}")
            else:
                _alert(log, record, "error", f"report refused: {e}")
            return log

        for leg in s["offline_legs"]:
            _alert(log, record, "warn", f"{leg} has no readings in the cover period so far")
        if plan.check_only:
            if s["value"] < record["threshold"]:
                _alert(log, record, "action", f"in review, but the readings now give {s['value']}, below the "
                                              "threshold. The company should check and, if right, post a "
                                              "correction and clearReview()")
        else:
            _alert(log, record, "info", f"{'would post' if dry_run else 'posted'} {s['value']} "
                                        f"(score {s['value'] / 1e9:.4f}), monitorRef {s['monitor_ref'][:14]}…")
            if s["triggered"]:
                if dry_run:
                    _alert(log, record, "info", "would start the review")
                else:
                    _send(record["bond"], "startReview()", key, rpc)
                    _alert(log, record, "action", f"threshold crossed, review started: the company has "
                                                  f"{record['review_window_seconds'] // DAY} days to confirm "
                                                  "with settle() or correct it")

    if plan.finalize:
        if dry_run:
            _alert(log, record, "info", "would finalize the review")
        else:
            _send(record["bond"], "finalizeReview()", key, rpc)
            status = STATUS[report._uint(deploy.call(record["bond"], "status()(uint8)", rpc)[0])]
            _alert(log, record, "action", "the review window ended without a company decision; finalized: "
                                          + ("sponsor paid" if status == "Triggered" else "back to Active on the corrected report"))
    if not dry_run:
        _sync_site(record, log)
    return log


def _sync_site(record: dict, log: list) -> None:
    """On a live chain, copy what the chain now says onto the site's rows (the
    bond's status, the trigger's latest report). Best effort: a failure is a warning."""
    network = deploy.NETWORKS.get(record["chain_id"])
    if not network:
        return
    try:
        import _bonds as bonds
        import _triggers as triggers
        triggers.refresh_trigger(network, record["trigger"])
        row = bonds.find_by_address(network, record["bond"])
        if row:
            bonds.refresh_status(row)
        else:
            _alert(log, record, "warn", f"not listed on the site; run deploy.py --list {record['deal_id']}'s record")
    except Exception as e:
        _alert(log, record, "warn", f"couldn't update the site: {e.__class__.__name__}: {e}")


def _staleness(s: BondState) -> str:
    if s.latest_at is None:
        return "There is no report yet."
    stale_at = s.latest_at + s.max_report_age
    if s.now > stale_at:
        return "The latest report is already stale: nothing can settle or mature until a fresh one posts."
    return f"The latest report goes stale in {(stale_at - s.now) / 3600:.0f} h."


def _send(to: str, sig: str, key: str | None, rpc: str) -> None:
    if not key:
        raise report.ReportError("set REPORTER_PK")
    deploy._cast("send", to, sig, "--private-key", key, rpc=rpc)


def run_once(rpc: str = deploy.DEFAULT_RPC, records: list[str] | None = None, key: str | None = None,
             report_every: int | None = None, dry_run: bool = False, log_dir: str | None = None,
             evidence_dir: str | None = None) -> list[dict]:
    chain = deploy.chain_id(rpc)
    key = key or (report.ANVIL_PK if chain == report.LOCAL_CHAIN else os.environ.get("REPORTER_PK"))   # live chains only
    if records is None:
        records = sorted(glob.glob(os.path.join(HERE, "deployments", str(chain), "*.json")))
    log: list[dict] = []
    for path in records:
        try:
            log += check_bond(path, rpc, key, report_every, dry_run, evidence_dir)
        except Exception as e:     # one broken bond must not stop the others
            log.append({"time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                        "deal_id": os.path.basename(path), "bond": None, "level": "error",
                        "message": f"monitor failed on this bond: {e}"})
    if log and not dry_run:
        out = log_dir or os.path.join(HERE, "monitor", str(chain))
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, "alerts.jsonl"), "a") as f:
            for row in log:
                f.write(json.dumps(row) + "\n")
    return log


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--rpc", default=deploy.DEFAULT_RPC)
    ap.add_argument("--record", action="append", help="only this deployment record (repeatable)")
    ap.add_argument("--report-every", type=int, metavar="SECONDS",
                    help="post when the last report is this old (default: half of max_report_age)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--loop", action="store_true", help="keep running")
    ap.add_argument("--every", type=int, default=900, metavar="SECONDS", help="time between passes with --loop")
    ap.add_argument("--fail-on-action", action="store_true",
                    help="exit 2 when the company has a decision to make, so a scheduler notifies someone")
    args = ap.parse_args(argv)

    while True:
        log = run_once(args.rpc, args.record, report_every=args.report_every, dry_run=args.dry_run)
        for row in log:
            print(f"[{row['level']:>6}] {row['deal_id']}: {row['message']}")
        if not log:
            print("nothing due")
        failed = any(r["level"] == "error" for r in log)
        if not args.loop:
            if failed:
                return 1
            return 2 if args.fail_on_action and any(r["level"] == "action" for r in log) else 0
        time.sleep(args.every)


if __name__ == "__main__":
    sys.exit(main())

"""Post one report for a deployed DEAL 011 bond.

Reads the deployment record that deploy.py wrote, evaluates the deal's spec
over the cover period, saves the evidence file, then posts the value to the
trigger with the evidence file's hash as monitorRef.

    python3 "DEAL 011/report.py" "DEAL 011/deployments/31337/mta-demo-local.json"
    python3 "DEAL 011/report.py" <record> --dry-run           # evaluate and save, post nothing
    python3 "DEAL 011/report.py" --verify <evidence file>     # anyone can re-check a report

Safety rules:
  - The spec in the record must hash to the trigger's on-chain valuePath, and
    the signer must be the trigger's reporter. Otherwise nothing is posted.
  - A data source that can't be read in full stops the run. It is never
    reported as "no event".
  - A value lower than the bond's latest report needs --correct "reason".
    Lowering a report is how the company corrects a review, so it always
    leaves a reason in the evidence.
  - The cover period is the bond's activeStart to now. Only a local chain may
    replay another period (--from/--to) or read readings from a fixture file,
    which is how the Sandy demo runs; the evidence file records both.

monitorRef is the SHA-256 of the evidence file in canonical JSON (sorted keys,
no whitespace, UTF-8). The file holds every reading used, so anyone can
recompute both that hash and the value: see --verify.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from decimal import Decimal

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "ui", "api"))
import _evaluator as ev  # noqa: E402
import _sources as src  # noqa: E402
import _spec  # noqa: E402

import deploy  # noqa: E402   (cast helpers)

LOCAL_CHAIN = 31337
# Anvil's first default account; the demo deal's company and reporter.
ANVIL_PK = deploy.ANVIL_PK
EVIDENCE_VERSION = 1


class ReportError(RuntimeError):
    pass


# ── readings ─────────────────────────────────────────────────────────────────

def load_fixture(path: str, spec: dict) -> list[list[src.Reading]]:
    """Readings per leg from a fixture file: {"stations": {id: [[time, value, "v"|"p"], ...]}}."""
    with open(path) as f:
        stations = json.load(f)["stations"]
    out = []
    for leg in spec["legs"]:
        if leg["source_id"] not in stations:
            raise ReportError(f"fixture {path} has no readings for {leg['source_id']}")
        out.append([src.Reading(src.parse_time(t), None if v is None else Decimal(v),
                                "verified" if q == "v" else "preliminary")
                    for t, v, q in stations[leg["source_id"]]])
    return out


def _reading_from_json(r: dict) -> src.Reading:
    return src.Reading(src.parse_time(r["time"]), None if r["value"] is None else Decimal(r["value"]), r["quality"])


# ── the evidence file ────────────────────────────────────────────────────────

def build_evidence(record: dict, readings: list[list[src.Reading]], start: datetime, end: datetime,
                   source: str, replay: bool, correction: str | None) -> dict:
    spec = record["spec"]
    result = ev.evaluate(spec, readings, start, end)
    used = [[ev._reading_json(r) for r in sorted(rows, key=lambda r: r.time) if start <= r.time <= end]
            for rows in readings]
    return {
        "evidence_version": EVIDENCE_VERSION,
        "deal_id": record["deal_id"],
        "chain_id": record["chain_id"],
        "bond": record["bond"],
        "trigger": record["trigger"],
        "spec": spec,
        "result": result["evidence"],          # spec hash, period, per-leg peaks and scores
        "result_hash": result["evidence_hash"],
        "value": result["value"],
        "triggered": result["triggered"],
        "all_verified": result["all_verified"],
        "readings": {leg["source_id"]: rows for leg, rows in zip(spec["legs"], used)},
        "source": source,
        "replay": replay,
        "correction": correction,
    }


def evidence_hash(evidence: dict) -> str:
    return _spec.sha256(evidence)


def verify_evidence(evidence: dict) -> list[str]:
    """Recompute everything in an evidence file from its own readings and spec.
    Empty means it holds up."""
    problems = []
    spec = evidence["spec"]
    if _spec.validate(spec):
        return ["spec is not valid"]
    if evidence["result"]["spec_hash"] != _spec.spec_hash(spec):
        problems.append("result.spec_hash doesn't match the spec")
    readings = [[_reading_from_json(r) for r in evidence["readings"][leg["source_id"]]] for leg in spec["legs"]]
    again = ev.evaluate(spec, readings, src.parse_time(evidence["result"]["start"]),
                        src.parse_time(evidence["result"]["end"]))
    if again["evidence_hash"] != evidence["result_hash"]:
        problems.append("the readings don't reproduce result_hash")
    if again["value"] != evidence["value"]:
        problems.append(f"the readings give value {again['value']}, the file says {evidence['value']}")
    return problems


# ── chain reads ──────────────────────────────────────────────────────────────

def _uint(v) -> int:
    return int(str(v).split()[0])


def bond_state(record: dict, rpc: str) -> dict:
    bond, trig = record["bond"], record["trigger"]
    state = {
        "status": _uint(deploy.call(bond, "status()(uint8)", rpc)[0]),
        "active_start": _uint(deploy.call(bond, "activeStart()(uint256)", rpc)[0]),
        "value_path": deploy.call(trig, "productConfig()(string,uint256,string,string,uint256,bytes32)", rpc)[2],
        "reporter": deploy.call(trig, "reporter()(address)", rpc)[0],
        "report_count": _uint(deploy.call(trig, "reportCount()(uint256)", rpc)[0]),
        "latest": None,
    }
    if state["report_count"]:
        value, reported_at, _, _ = _latest(trig, rpc)
        state["latest"] = {"value": value, "reported_at": reported_at}
    return state


def _latest(trigger: str, rpc: str) -> tuple[int, int, str, str]:
    raw = deploy._cast("call", trigger, "latestReport()((uint256,uint256,address,bytes32))", rpc=rpc)
    # cast prints the tuple as "(value [sci], reportedAt [sci], reporter, monitorRef)"
    parts = [p.strip() for p in raw.strip("()").split(",")]
    return _uint(parts[0]), _uint(parts[1]), parts[2], parts[3]


def chain_time(rpc: str) -> datetime:
    ts = int(json.loads(deploy._cast("block", "latest", "--json", rpc=rpc))["timestamp"], 0)
    return datetime.fromtimestamp(ts, tz=timezone.utc)


STATUS = ["Funding", "Subscription", "Active", "Matured", "Triggered", "InReview"]


# ── one report ───────────────────────────────────────────────────────────────

def report(record_path: str, rpc: str = deploy.DEFAULT_RPC, private_key: str | None = None,
           start: datetime | None = None, end: datetime | None = None, fixture: str | None = None,
           correction: str | None = None, dry_run: bool = False, evidence_dir: str | None = None,
           save_evidence: bool = True) -> dict:
    """Evaluate, save evidence and (unless dry_run) post. Returns a summary.
    save_evidence=False only applies to a dry run: a posted report always has its file."""
    with open(record_path) as f:
        record = json.load(f)
    spec = record["spec"]
    digest = _spec.spec_hash(spec)
    if digest != record["spec_hash"]:
        raise ReportError("the record's spec doesn't hash to its spec_hash; the record was edited")

    chain = deploy.chain_id(rpc)
    if chain != record["chain_id"]:
        raise ReportError(f"connected to chain {chain}, but the bond is on {record['chain_id']}")
    local = chain == LOCAL_CHAIN
    replay = start is not None or end is not None
    if (replay or fixture) and not local:
        raise ReportError("--from/--to and --fixture are only allowed on a local chain")

    state = bond_state(record, rpc)
    if state["value_path"] != digest:
        raise ReportError(f"the trigger's valuePath is {state['value_path']}, not this spec's hash {digest}")
    if STATUS[state["status"]] not in ("Active", "InReview"):
        raise ReportError(f"the bond is {STATUS[state['status']]}; reports only matter while it is Active or InReview")

    key = private_key or (ANVIL_PK if local else os.environ.get("REPORTER_PK"))   # REPORTER_PK: live chains only
    if not key and not dry_run:            # a dry run only reads and evaluates, so it needs no key
        raise ReportError("set REPORTER_PK")
    if key:
        signer = deploy._cast("wallet", "address", "--private-key", key)
        if signer.lower() != state["reporter"].lower():
            raise ReportError(f"signer {signer} is not the trigger's reporter {state['reporter']}")

    if not replay:
        start = datetime.fromtimestamp(state["active_start"], tz=timezone.utc)
        end = chain_time(rpc)
    if start is None or end is None:
        raise ReportError("give both --from and --to")

    if fixture:
        readings, source = load_fixture(fixture, spec), f"fixture:{os.path.basename(fixture)}"
    else:
        product = _spec.get_product(spec["product"]["id"], spec["product"]["version"])
        readings, source = src.fetch_legs(spec, product, start, end), product["adapter"]   # raises SourceError

    evidence = build_evidence(record, readings, start, end, source, replay, correction)
    latest = state["latest"]
    # Guards what reaches the chain; a dry run only evaluates.
    if not dry_run and latest and latest["reported_at"] >= state["active_start"] \
            and evidence["value"] < latest["value"] and not correction:
        raise ReportError(f"value {evidence['value']} is below the latest report {latest['value']}. "
                          "Lowering a report is a correction: pass --correct \"reason\"")
    if correction and not (latest and evidence["value"] < latest["value"]):
        raise ReportError("--correct is only for a value below the latest report")

    ref = evidence_hash(evidence)
    path = None
    if save_evidence or not dry_run:
        out_dir = evidence_dir or os.path.join(HERE, "evidence", str(chain), record["deal_id"])
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, f"{ref}.json")
        with open(path, "wb") as f:          # saved before posting: every posted ref has its file
            f.write(_spec.canonical(evidence))

    summary = {"value": evidence["value"], "triggered": evidence["triggered"],
               "all_verified": evidence["all_verified"], "monitor_ref": "0x" + ref,
               "evidence_path": path, "posted": False, "status": STATUS[state["status"]],
               "offline_legs": [leg["label"] for leg in evidence["result"]["legs"] if leg["offline"]]}
    if not dry_run and not local:
        # The bond page fetches the file by its hash, so it must be stored (and read
        # back) before the hash goes on chain. Failing here posts nothing.
        import _store
        network = deploy.NETWORKS[chain]
        if _store.save_evidence(evidence, network, record["trigger"], record["deal_id"]) != ref:
            raise ReportError("the stored evidence file doesn't hash to the monitorRef")
        summary["stored"] = True
    if not dry_run:
        deploy._cast("send", record["trigger"], "postReport(uint256,bytes32)", str(evidence["value"]),
                     "0x" + ref, "--private-key", key, rpc=rpc)
        summary["posted"] = True
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("record", nargs="?", help="deployments/<chain>/<deal>.json from deploy.py")
    ap.add_argument("--rpc", default=deploy.DEFAULT_RPC)
    ap.add_argument("--from", dest="start", help="replay start, ISO (local chain only)")
    ap.add_argument("--to", dest="end", help="replay end, ISO (local chain only)")
    ap.add_argument("--fixture", help="read readings from this file (local chain only)")
    ap.add_argument("--correct", metavar="REASON", help="post a value below the latest report, with this reason")
    ap.add_argument("--dry-run", action="store_true", help="evaluate and save evidence, post nothing")
    ap.add_argument("--verify", metavar="EVIDENCE", help="re-check an evidence file and exit")
    args = ap.parse_args(argv)

    if args.verify:
        with open(args.verify, "rb") as f:
            raw = f.read()
        evidence = json.loads(raw)
        problems = verify_evidence(evidence)
        print(f"monitorRef 0x{_spec.sha256(evidence)}")
        if problems:
            raise SystemExit("DOES NOT HOLD UP:\n  " + "\n  ".join(problems))
        print(f"OK: the readings reproduce value {evidence['value']} "
              f"({'pays' if evidence['triggered'] else 'does not pay'})")
        return
    if not args.record:
        ap.error("give a deployment record, or --verify an evidence file")

    try:
        s = report(args.record, rpc=args.rpc,
                   start=src.parse_time(args.start) if args.start else None,
                   end=src.parse_time(args.end) if args.end else None,
                   fixture=args.fixture, correction=args.correct, dry_run=args.dry_run)
    except (ReportError, src.SourceError) as e:
        raise SystemExit(f"nothing posted: {e}")

    verb = "Posted" if s["posted"] else "Dry run, not posted:"
    print(f"{verb} value {s['value']}: score {s['value'] / 1e9:.4f}, pays at 1.0, so it "
          f"{'PAYS' if s['triggered'] else 'does not pay'} ({'verified' if s['all_verified'] else 'preliminary'} data)")
    print(f"  monitorRef {s['monitor_ref']}")
    print(f"  evidence   {os.path.relpath(s['evidence_path'])}")
    if s["posted"] and s["triggered"] and s["status"] == "Active":
        print("  The threshold is crossed: anyone can now call startReview() on the bond.")


if __name__ == "__main__":
    main()

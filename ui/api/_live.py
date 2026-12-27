"""
Live API deals (DEAL 011/PLAN.md §7.10, item 1): every deployed API-based bond,
read from its chain, with its terms and latest evidence.

Which bonds: the site's bond rows whose trigger reports a ratio_1e9 score
(hosted), plus local deployment records in DEAL 011/deployments/31337/ (local
dev only, like _evidence.py). Everything shown is read live from the chain;
terms and evidence are looked up by the hashes on chain and checked against them.

Library module. GET /api/structuring/live serves `live_deals()`.
"""

from __future__ import annotations

import glob
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor

import _bonds as bonds
import _evidence
import _onchain as onchain
import _spec

UNITS = "ratio_1e9"
SCALE = 10**9
LOCAL_NETWORK = "eip155:31337:anvil"
CACHE_SECONDS = 30

# CatBond (DEAL 011) getters not in _onchain.py
SEL_REVIEW        = "0x9d3f08f7"   # review() -> (value, reportedAt, startedAt, deadline, reportCount)
SEL_ACTIVE_START  = "0x8395c948"
SEL_TERM_DURATION = "0xd83d3241"
SEL_SELLER_NAME   = "0x6688c7c6"
SEL_REVIEW_WINDOW = "0x9ca4218f"

_cache: dict = {}


# ── which bonds ──────────────────────────────────────────────────────────────

def hosted_bonds() -> list[dict]:
    """Listed bonds whose trigger is an API trigger. [] if Supabase isn't configured."""
    try:
        trigs = bonds._request("GET", table="triggers", params={"select": "network,address", "units": f"eq.{UNITS}"})
        if not trigs:
            return []
        rows = bonds._request("GET", params={"select": "id,network,contract_address,trigger_address,cedant",
                                             "contract_address": "not.is.null"})
    except EnvironmentError as e:
        if "must be set" in str(e):
            return []
        raise
    api = {(t["network"], t["address"].lower()) for t in trigs}
    return [{"network": r["network"], "bond": r["contract_address"], "trigger": r["trigger_address"],
             "site_bond_id": r["id"], "cedant": r.get("cedant") or ""}
            for r in rows if r.get("trigger_address") and (r["network"], r["trigger_address"].lower()) in api]


def local_bonds() -> list[dict]:
    """Deployment records for the local chain. Never on the deployed site."""
    if os.environ.get("VERCEL"):
        return []
    out = []
    for path in sorted(glob.glob(os.path.join(_evidence._root(), "deployments", "31337", "*.json"))):
        try:
            with open(path) as f:
                rec = json.load(f)
            out.append({"network": LOCAL_NETWORK, "bond": rec["bond"], "trigger": rec["trigger"],
                        "site_bond_id": None, "cedant": (rec.get("listing") or {}).get("cedant", "")})
        except (OSError, ValueError, KeyError):
            continue
    return out


# ── reading one bond ─────────────────────────────────────────────────────────

def _call(rpc: str, to: str, selector: str) -> bytes:
    out = onchain._rpc(rpc, "eth_call", [{"to": to, "data": selector}, "latest"])
    if not out or out == "0x":
        raise onchain.NotVerified(f"{to} didn't answer {selector}")
    return onchain._hex_bytes(out)


def _string(raw: bytes) -> str:
    return onchain._abi_string("0x" + raw.hex())


def chain_now(rpc: str) -> int:
    block = onchain._rpc(rpc, "eth_getBlockByNumber", ["latest", False])
    return int(block["timestamp"], 16)


def read_deal(entry: dict, now: int | None = None) -> dict:
    """One bond as the dashboard shows it. Raises on a chain or lookup failure."""
    cfg = onchain._network(entry["network"])
    rpc, bond, trig = cfg["rpc"], entry["bond"], entry["trigger"]
    if onchain._rpc(rpc, "eth_getCode", [bond, "latest"]) in ("0x", "", None):
        raise onchain.NotVerified("no contract at this address on its chain (a record from an old local chain?)")
    now = now if now is not None else chain_now(rpc)

    status_code = onchain._word(_call(rpc, bond, onchain.SEL_STATUS), 0)
    status = onchain.BOND_STATUSES[status_code] if status_code < len(onchain.BOND_STATUSES) else f"unknown ({status_code})"
    active_start = onchain._word(_call(rpc, bond, SEL_ACTIVE_START), 0)
    term = onchain._word(_call(rpc, bond, SEL_TERM_DURATION), 0)
    config = onchain.parse_product_config("0x" + _call(rpc, trig, onchain.SEL_PRODUCT_CONFIG).hex())
    count = onchain._word(_call(rpc, trig, onchain.SEL_REPORT_COUNT), 0)

    latest = None
    if count:
        rep = _call(rpc, trig, onchain.SEL_LATEST_REPORT)   # (value, reportedAt, reporter, monitorRef)
        latest = {"value": onchain._word(rep, 0), "reported_at": onchain._word(rep, 1),
                  "monitor_ref": rep[96:128].hex(), "report_count": count}

    review = None
    if status == "in_review":
        r = _call(rpc, bond, SEL_REVIEW)
        review = {"value": onchain._word(r, 0), "started_at": onchain._word(r, 2), "deadline": onchain._word(r, 3)}

    max_age = int(config["max_report_age"])
    out = {
        "network": entry["network"], "environment": cfg["environment"], "bond": bond, "trigger": trig,
        "site_bond_id": entry.get("site_bond_id"), "cedant": entry.get("cedant", ""),
        "name": _string(_call(rpc, bond, SEL_SELLER_NAME)),
        "status": status, "chain_time": now,
        "active_start": active_start or None, "maturity": active_start + term if active_start else None,
        "review_window": onchain._word(_call(rpc, bond, SEL_REVIEW_WINDOW), 0),
        "review": review, "latest": latest, "max_report_age": max_age,
        "stale": bool(latest) and now > latest["reported_at"] + max_age,
        "stale_at": latest["reported_at"] + max_age if latest else None,
        "spec_hash": config["value_path"], "product": None, "legs": [], "evidence_url": None, "problems": [],
    }

    spec = _evidence.find_spec(config["value_path"]) if _is_hash(config["value_path"]) else None
    if spec is None:
        out["problems"].append("its terms (spec) aren't stored here, so the gauges can't be shown")
        return out
    view = _evidence.deal_view(spec)
    out["product"] = view["product"]
    legs = {l["source_id"]: {k: l[k] for k in ("source_id", "label", "threshold", "units", "units_label")}
            | {"peak": None, "last_reading": None, "offline": None, "score": None}
            for l in view["legs"]}

    if latest:
        evidence = _evidence.find_evidence(latest["monitor_ref"])
        if evidence is None:
            out["problems"].append("the latest report's evidence file isn't stored here")
        else:
            out["evidence_url"] = f"/api/structuring/evidence/{latest['monitor_ref']}"
            out["period"] = {"start": evidence["result"]["start"], "end": evidence["result"]["end"]}
            for l in evidence["result"]["legs"]:
                if l["source_id"] in legs:
                    legs[l["source_id"]].update(peak=l.get("peak"), last_reading=l.get("last_reading"),
                                                offline=l.get("offline"), score=l.get("score"))
    out["legs"] = list(legs.values())
    return out


def attention(d: dict) -> list[dict]:
    """What staff should know about a deal now, most urgent first: {level, text}.
    level is 'action' (someone must act) or 'warn'."""
    out = []
    latest, now = d["latest"], d["chain_time"]
    if d["status"] == "in_review" and d["review"]:
        days = max(0, d["review"]["deadline"] - now) / 86400
        out.append({"level": "action", "text": f"In review: the company confirms or corrects within {days:.0f} days, "
                                               "or it pays when the window ends"})
    if d["status"] == "active" and latest and latest["value"] >= SCALE:
        out.append({"level": "action", "text": "The latest report crossed the trigger but no review has started. "
                                               "Anyone can start it; the monitor does on its next pass"})
    if d["status"] in ("active", "in_review"):
        if not latest:
            out.append({"level": "warn", "text": "No report yet"})
        elif d["stale"]:
            out.append({"level": "warn", "text": "The latest report is stale: nothing can settle or mature until a fresh one posts"})
    for leg in d["legs"]:
        if leg.get("offline"):
            out.append({"level": "warn", "text": f"{leg['label']} has no readings in the cover period so far"})
    out += [{"level": "warn", "text": p} for p in d["problems"]]
    return out


def _is_hash(v: str) -> bool:
    try:
        _evidence._clean(v)
        return True
    except ValueError:
        return False


# ── all of them ──────────────────────────────────────────────────────────────

def live_deals(fresh: bool = False) -> dict:
    """{"deals": [...], "errors": [...]}, cached for CACHE_SECONDS."""
    hit = _cache.get("live")
    if hit and not fresh and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    seen, entries = set(), []
    for e in hosted_bonds() + local_bonds():
        key = (e["network"], e["bond"].lower())
        if key not in seen:
            seen.add(key)
            entries.append(e)

    def one(e):
        try:
            d = read_deal(e)
            return {**d, "attention": attention(d)}, None
        except (onchain.NotVerified, onchain.VerifyUnavailable, _spec.SpecError, KeyError, ValueError) as err:
            return None, {"network": e["network"], "bond": e["bond"], "error": str(err)}

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(one, entries))
    order = {"in_review": 0, "active": 1, "subscription": 2, "funding": 3, "triggered": 4, "matured": 5}
    deals = sorted((d for d, _ in results if d), key=lambda d: (order.get(d["status"], 9), d["name"]))
    result = {"deals": deals, "errors": [err for _, err in results if err]}
    _cache["live"] = (time.time(), result)
    return result

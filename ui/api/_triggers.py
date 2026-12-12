"""
RHODEX triggers store: public.triggers in Supabase
(migration: supabase/migrations/20261210000000_triggers.sql).

One row per deployed trigger contract, unique on (network, address). Rows
are built from what the chain says (_onchain.verify_trigger), plus two things
only we know: which deal type it serves and whether it's the canonical
'master' trigger for that deal type or a one-off 'deal' trigger.

Freshness: `status` is recomputed from the chain on every register/refresh
(pending / live / stale; 'retired' is set by hand and never overwritten).
`readiness()` is the one "can a new bond settle on this?" rule; the API adds
it to every row it returns, computed against the current time, so a row is
never shown as ready just because the last sweep ran before it went stale.

Library module (leading underscore, so Vercel doesn't serve it). Same
service-role access as _bonds.py, reusing its Supabase client.

Sweep (run on the worker after the monitor polls, e.g. from cron):
    python3 ui/api/_triggers.py refresh [--network eip155:8453]
"""

from datetime import datetime, timezone

import requests

import _bonds as bonds
import _onchain as onchain

TABLE = "triggers"
SCOPES = ("master", "deal")
STATUSES = ("pending", "live", "stale", "retired")
DEAL_TYPES = ("economic", "industry")


class TriggerNotFound(LookupError):
    pass


class TriggerNotReady(ValueError):
    """A new bond can't be posted against this trigger."""


# Networks where a new bond's trigger is checked. Local chains come and go with
# every run, and Solana triggers aren't saved in the table yet.
GUARDED_NETWORKS = ("eip155:8453", "eip155:84532")


def _now() -> int:
    return int(datetime.now(timezone.utc).timestamp())


def _iso(ts: int | None) -> str | None:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat() if ts else None


def _ts(iso: str | None) -> int | None:
    return int(datetime.fromisoformat(iso).timestamp()) if iso else None


def normalize_address(address: str) -> str:
    """EVM addresses are stored lowercase so checksum casing can't make two rows
    for one contract. Base58 (Solana) is case-sensitive and kept as is."""
    return address.lower() if address.startswith("0x") else address


# ── freshness ────────────────────────────────────────────────────────────────

def chain_status(report_count: int, last_report_at: int | None, max_report_age: int,
                 now: int | None = None) -> str:
    """pending / live / stale, from the trigger's own report log."""
    if not report_count or not last_report_at:
        return "pending"
    age = (now if now is not None else _now()) - last_report_at
    return "live" if age <= max_report_age else "stale"


def readiness(row: dict, now: int | None = None) -> tuple[bool, str | None]:
    """Can a new bond be posted against this trigger right now? (ready, reason)."""
    if row.get("status") == "retired":
        return False, "this trigger is retired"
    status = chain_status(row.get("report_count") or 0, _ts(row.get("last_report_at")),
                          int(row["max_report_age"]), now)
    if status == "pending":
        return False, "no report has been posted to this trigger yet"
    if status == "stale":
        return False, "its latest report is older than the product's max report age"
    return True, None


def with_readiness(row: dict, now: int | None = None) -> dict:
    ready, reason = readiness(row, now)
    status = row.get("status")
    if status != "retired":   # as of now, not as of the last sweep
        status = chain_status(row.get("report_count") or 0, _ts(row.get("last_report_at")),
                              int(row["max_report_age"]), now)
    return {**row, "status": status, "ready": ready, "not_ready_reason": reason}


# ── rows ─────────────────────────────────────────────────────────────────────

def _chain_columns(facts, now: int) -> dict:
    """What the chain says, plus when we asked. Shared by register and refresh."""
    return {
        "report_count": int(facts.report_count),
        "last_report_at": _iso(facts.last_report_at),
        # numeric column; send as a string so 1e18-scale values keep every digit
        "last_value": str(facts.last_value) if facts.last_value is not None else None,
        "status": chain_status(facts.report_count, facts.last_report_at, int(facts.max_report_age), now),
        "checked_at": _iso(now),
    }


def row_from_facts(facts, deal_type: str | None = None, scope: str | None = None,
                   now: int | None = None) -> dict:
    """The columns a register writes. deal_type/scope are left out when None,
    so re-registering never wipes what the first registration set."""
    if scope is not None and scope not in SCOPES:
        raise ValueError(f"scope must be one of {SCOPES}, got {scope!r}")
    row = {
        "network": facts.network,
        "environment": facts.environment,
        "address": normalize_address(facts.address),
        "product_id": facts.product_id,
        "product_version": int(facts.product_version),
        "value_path": facts.value_path,
        "units": facts.units or None,
        "max_report_age": int(facts.max_report_age),
        "endpoint_hash": facts.endpoint_hash,
        "owner": facts.owner,
        "reporter": facts.reporter,
        **_chain_columns(facts, now if now is not None else _now()),
    }
    if deal_type:
        row["deal_type"] = deal_type
    if scope:
        row["scope"] = scope
    return row


def upsert_trigger(row: dict) -> dict:
    """Insert, or update the existing (network, address) row."""
    rows = bonds._request(
        "POST", table=TABLE, body=row, return_rows=True,
        params={"on_conflict": "network,address"},
        prefer="resolution=merge-duplicates",
    )
    return rows[0]


def find_trigger(network: str, address: str) -> dict | None:
    if not network or not address:
        return None
    rows = bonds._request("GET", table=TABLE, params={
        "network": f"eq.{network}", "address": f"eq.{normalize_address(address)}", "select": "*",
    })
    return rows[0] if rows else None


def list_triggers(network: str | None = None, environment: str | None = None,
                  deal_type: str | None = None, scope: str | None = None,
                  status: str | None = None) -> list[dict]:
    bonds._check_environment(environment)
    if status is not None and status not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}, got {status!r}")
    if scope is not None and scope not in SCOPES:
        raise ValueError(f"scope must be one of {SCOPES}, got {scope!r}")
    # bonds(count) comes through the rpos.trigger_id foreign key; drafts that
    # never got a contract address aren't bonds, so they're not counted.
    params = {"select": "*,bonds:rpos(count)", "bonds.contract_address": "not.is.null",
              "order": "created_at.desc"}
    for col, val in (("network", network), ("environment", environment),
                     ("deal_type", deal_type), ("scope", scope), ("status", status)):
        if val:
            params[col] = f"eq.{val}"
    rows = bonds._request("GET", table=TABLE, params=params)
    for row in rows:
        counted = row.pop("bonds", None)
        row["bond_count"] = counted[0]["count"] if counted else 0
    return rows


def canonical_triggers(network: str, now: int | None = None) -> dict:
    """{deal_type: row-with-readiness | None} for every public deal type: the
    network's non-retired master trigger per type (at most one, by index)."""
    if not network:
        raise ValueError("network is required")
    rows = bonds._request("GET", table=TABLE, params={
        "network": f"eq.{network}", "scope": "eq.master", "status": "neq.retired", "select": "*",
    })
    by_type = {r.get("deal_type"): r for r in rows}
    return {t: (with_readiness(by_type[t], now) if t in by_type else None) for t in DEAL_TYPES}


# ── refresh ──────────────────────────────────────────────────────────────────

def refresh_trigger(network: str, address: str, now: int | None = None) -> dict:
    """Re-read a saved trigger from the chain and update its report figures and
    status. Only touches rows that already exist (registering is a separate,
    deliberate step) and never un-retires one. Raises TriggerNotFound."""
    row = find_trigger(network, address)
    if not row:
        raise TriggerNotFound(f"trigger {address} on {network} isn't saved; register it first")
    facts = onchain.verify_trigger(network, address)
    body = _chain_columns(facts, now if now is not None else _now())
    if row["status"] == "retired":
        body.pop("status")
    rows = bonds._request("PATCH", table=TABLE, params={"id": f"eq.{row['id']}"},
                          body=body, return_rows=True)
    return rows[0] if rows else {**row, **body}


def refresh_all(network: str | None = None, now: int | None = None) -> list[dict]:
    """The sweep: refresh every non-retired trigger (optionally on one network).
    One bad trigger or RPC doesn't stop the rest; each result says what happened.
    Local networks are skipped: their chains come and go with every run."""
    params = {"select": "network,address,status", "status": "neq.retired", "environment": "neq.local"}
    if network:
        params["network"] = f"eq.{network}"
    results = []
    for row in bonds._request("GET", table=TABLE, params=params):
        try:
            new = refresh_trigger(row["network"], row["address"], now)
            results.append({"network": row["network"], "address": row["address"],
                            "was": row["status"], "status": new["status"]})
        except (onchain.NotVerified, onchain.VerifyUnavailable, TriggerNotFound, requests.HTTPError) as e:
            results.append({"network": row["network"], "address": row["address"],
                            "was": row["status"], "error": str(e)})
    return results


# ── guard for new bonds ──────────────────────────────────────────────────────

def check_for_new_bond(network: str, address: str | None) -> None:
    """Run before a draft bond is created, so a stale page can't post a deal
    with nothing behind it. The trigger must be saved and not retired. A
    canonical ('master') trigger must also have a fresh report; a one-off
    'deal' trigger may still be waiting for its first one. Raises TriggerNotReady."""
    if network not in GUARDED_NETWORKS:
        return
    if not address:
        raise TriggerNotReady("a trigger address is required")
    row = find_trigger(network, address)
    if not row:
        raise TriggerNotReady("that trigger isn't saved yet; save it from Admin first")
    if row["status"] == "retired":
        raise TriggerNotReady("that trigger is retired")
    if row["scope"] != "master" or readiness(row)[0]:
        return
    # The saved figures may just be behind the chain, so re-read before refusing.
    ready, reason = readiness(refresh_trigger(network, address))
    if not ready:
        raise TriggerNotReady(f"that trigger isn't ready: {reason}")


def require_saved(network: str, address: str | None) -> None:
    """A bond can only be listed if the trigger it settles on is one we saved
    (and haven't retired). Triggers are admin-key protected, so this stops a
    bond that settles on a stranger's trigger from being listed as ours.
    Raises TriggerNotReady."""
    if network not in GUARDED_NETWORKS:
        return
    row = find_trigger(network, address) if address else None
    if not row:
        raise TriggerNotReady("that bond's trigger isn't one RHODEX has saved, so it can't be listed")
    if row["status"] == "retired":
        raise TriggerNotReady("that bond's trigger is retired")


if __name__ == "__main__":
    import argparse
    import json

    parser = argparse.ArgumentParser(description="Refresh saved triggers from the chain.")
    parser.add_argument("command", choices=["refresh"])
    parser.add_argument("--network", default=None, help="only this CAIP-2 network")
    args = parser.parse_args()
    out = refresh_all(args.network)
    print(json.dumps(out, indent=2))
    changed = [r for r in out if r.get("status") and r["status"] != r["was"]]
    failed = [r for r in out if "error" in r]
    print(f"\n{len(out)} triggers checked, {len(changed)} changed status, {len(failed)} failed.")
    raise SystemExit(1 if failed else 0)

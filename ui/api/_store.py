"""
Hosted storage for DEAL 011 deals, in Supabase (service role, like _bonds.py):

  deal_evidence   evidence files, by monitorRef (migration 20261227000000_deal011_testnet.sql)
  trigger_specs   approved specs, by hash (migration 20261215000000_trigger_specs.sql)

Everything read here is checked against the hash it was looked up by, so a
wrong or edited row is never treated as the real one.

Library module.
"""

from __future__ import annotations

import json

import requests

import _bonds as bonds
import _spec

EVIDENCE = "deal_evidence"
SPECS = "trigger_specs"


def _missing_table(e: requests.HTTPError, migration: str) -> EnvironmentError | None:
    if e.response is not None and e.response.status_code == 404:
        return EnvironmentError(f"a table isn't in Supabase yet; run supabase/migrations/{migration}")
    return None


def save_evidence(evidence: dict, network: str, trigger: str, deal_id: str) -> str:
    """Stores an evidence file. Returns its monitorRef (64 hex, no 0x). Saving
    the same file twice is fine: the hash is the key."""
    body = _spec.canonical(evidence).decode("utf-8")
    ref = _spec.sha256(evidence)
    row = {"monitor_ref": ref, "body": body, "network": network, "trigger_address": trigger.lower(),
           "deal_id": str(deal_id), "spec_hash": evidence["result"]["spec_hash"], "value": evidence["value"]}
    try:
        bonds._request("POST", table=EVIDENCE, body=row, prefer="resolution=ignore-duplicates")
    except requests.HTTPError as e:
        raise _missing_table(e, "20261227000000_deal011_testnet.sql") or e
    if get_evidence(ref) is None:      # read it back: a report must never point at a file we can't serve
        raise EnvironmentError(f"evidence {ref} didn't read back from Supabase")
    return ref


def get_evidence(monitor_ref: str) -> dict | None:
    try:
        rows = bonds._request("GET", table=EVIDENCE, params={"select": "body", "monitor_ref": f"eq.{monitor_ref}"})
    except requests.HTTPError as e:
        raise _missing_table(e, "20261227000000_deal011_testnet.sql") or e
    for row in rows:
        try:
            evidence = json.loads(row["body"])
        except ValueError:
            continue
        if _spec.sha256(evidence) == monitor_ref:
            return evidence
    return None


def approved_spec(spec_hash: str) -> dict | None:
    """The spec with this hash if a person approved it, else None."""
    try:
        rows = bonds._request("GET", table=SPECS, params={"select": "spec,status", "hash": f"eq.{spec_hash}"})
    except requests.HTTPError as e:
        raise _missing_table(e, "20261215000000_trigger_specs.sql") or e
    for row in rows:
        if row.get("status") == "approved" and not _spec.validate(row["spec"]) and _spec.sha256(row["spec"]) == spec_hash:
            return row["spec"]
    return None


def spec_status(spec_hash: str) -> str | None:
    """draft / approved / rejected, or None if it was never saved."""
    try:
        rows = bonds._request("GET", table=SPECS, params={"select": "status", "hash": f"eq.{spec_hash}"})
    except requests.HTTPError as e:
        raise _missing_table(e, "20261215000000_trigger_specs.sql") or e
    return rows[0]["status"] if rows else None

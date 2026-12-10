"""
Vercel serverless entry for the bond store API (same-origin: the browser calls /api/bonds...).

Vercel only runs files in ui/api/ whose names don't start with "_", so the
Supabase client lives in _bonds.py (a library, not an endpoint) and every
request is rewritten to this one Flask app (ui/vercel.json).

Env (Vercel project settings, never in the repo):
    SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY (or SUPABASE_SECRET_KEY)

Routes mirror the local dev server (api/server.py), under /api:
  GET  /api/bonds            GET /api/bonds/<id>       POST /api/bonds
  POST /api/bonds/link       GET /api/bonds/status     POST /api/bonds/reconcile
  GET  /api/triggers         POST /api/triggers   (register, read from the chain)
  GET  /api/triggers/canonical?network=           POST /api/triggers/refresh

No CORS headers: the page and the API share an origin on Vercel. Local dev
goes through the Vite proxy (vite.config.js), also same-origin.

Write routes that attach a contract address (link, reconcile) read the bond
from the chain first (_onchain.py): it must exist, be a RHODEX bond (our
company wallet), and the row's dealId / trigger / environment come from the
chain, not the request. POST /api/bonds (a draft, no address) is still open,
but drafts never show in GET /api/bonds, which lists deployed bonds only.

Run locally (the Vite dev proxy points here):  python3 ui/api/index.py
"""

import os
import sys

import requests
from flask import Flask, jsonify, request

sys.path.insert(0, os.path.dirname(__file__))
import _bonds as bonds  # noqa: E402
import _onchain as onchain  # noqa: E402
import _triggers as triggers  # noqa: E402

app = Flask(__name__)
P = "/api"


@app.errorhandler(EnvironmentError)
def _missing_config(e):
    return jsonify({"error": str(e)}), 500


@app.errorhandler(onchain.NotVerified)
def _not_verified(e):
    return jsonify({"error": f"on-chain check failed: {e}"}), 422


@app.errorhandler(onchain.VerifyUnavailable)
def _verify_unavailable(e):
    return jsonify({"error": f"couldn't verify on-chain, nothing was saved: {e}"}), 502


@app.errorhandler(requests.HTTPError)
def _store_error(e):
    return jsonify({"error": str(e)}), 502


@app.get(f"{P}/bonds")
def get_bonds():
    try:
        return jsonify(bonds.list_bonds(
            request.args.get("type", bonds.DEFAULT_TRIGGER_TYPE),
            environment=request.args.get("environment") or None,
            network=request.args.get("network") or None,
            deployed_only=True,   # drafts are unverified, so never public
        ))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@app.get(f"{P}/bonds/status")
def bond_status():
    network, address = request.args.get("network", ""), request.args.get("address", "")
    if not network or not address:
        return jsonify({"error": "network and address are required"}), 400
    row = bonds.find_by_address(network, address)
    return jsonify({"exists": row is not None, "bond": row})


@app.get(f"{P}/bonds/<deal_id>")
def get_bond_by_id(deal_id):
    if not deal_id.isdigit():
        return jsonify({"error": "bond not found"}), 404
    try:
        return jsonify(bonds.get_bond(deal_id))
    except bonds.BondNotFound:
        return jsonify({"error": "bond not found"}), 404


@app.post(f"{P}/bonds")
def create_bond():
    body = request.get_json(force=True, silent=True) or {}
    try:
        payload = bonds.build_bond_payload(
            cedant=body.get("cedant", ""),
            description=body.get("description", ""),
            maturity=body.get("maturity", ""),
            value=body.get("value", 0),
            trigger_address=body.get("triggerAddress", ""),
            product_id=body.get("productId", ""),
            product_version=body.get("productVersion"),
            network=body.get("network", ""),
            environment=body.get("environment", ""),
        )
        triggers.check_for_new_bond(payload["network"], payload["trigger_address"])
        row = bonds.create_bond(payload)
    except triggers.TriggerNotReady as e:
        return jsonify({"error": str(e)}), 422
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"dealId": str(row["id"])})


@app.post(f"{P}/bonds/link")
def link_bond():
    body = request.get_json(force=True, silent=True) or {}
    deal_id = str(body.get("dealId") or "")
    contract_address = body.get("contractAddress")
    if not deal_id.isdigit() or not contract_address:
        return jsonify({"error": "numeric dealId and contractAddress are required"}), 400
    network = body.get("network") or ""
    facts = onchain.verify_bond(network, contract_address)
    if facts.deal_id != deal_id:
        return jsonify({"error": f"on-chain check failed: that bond belongs to deal {facts.deal_id!r}, not {deal_id!r}"}), 422
    try:
        row = bonds.link_contract_address(
            deal_id, contract_address,
            trigger_address=facts.trigger,
            product_id=body.get("productId"),
            product_version=body.get("productVersion"),
            network=network,
        )
    except bonds.BondNotFound:
        return jsonify({"error": "bond not found"}), 404
    return jsonify({"ok": True, "bond": row})


@app.post(f"{P}/bonds/reconcile")
def reconcile_bond():
    body = request.get_json(force=True, silent=True) or {}
    network, contract_address = body.get("network", ""), body.get("contractAddress", "")
    facts = onchain.verify_bond(network, contract_address)
    claimed = str(body.get("dealId") or "")
    if claimed and claimed != facts.deal_id:
        return jsonify({"error": f"on-chain check failed: that bond belongs to deal {facts.deal_id!r}, not {claimed!r}"}), 422
    try:
        result = bonds.reconcile_bond(
            network=network,
            environment=facts.environment,
            contract_address=contract_address,
            deal_id=facts.deal_id,
            trigger_address=facts.trigger,
            product_id=body.get("productId"),
            product_version=body.get("productVersion"),
            cedant=body.get("cedant", ""),
            description=body.get("description", ""),
            maturity=body.get("maturity", ""),
            value=body.get("value", 0),
        )
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"ok": True, **result})


@app.get(f"{P}/triggers")
def get_triggers():
    a = request.args
    try:
        rows = triggers.list_triggers(
            network=a.get("network") or None, environment=a.get("environment") or None,
            deal_type=a.get("dealType") or None, scope=a.get("scope") or None,
            status=a.get("status") or None,
        )
        return jsonify([triggers.with_readiness(r) for r in rows])
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@app.post(f"{P}/triggers")
def register_trigger():
    """Save a deployed trigger. Everything but dealType / scope is read from the
    chain, and only triggers our company wallet reports to are accepted.
    Calling it again for the same trigger refreshes its report figures."""
    body = request.get_json(force=True, silent=True) or {}
    network, address = body.get("network", ""), body.get("address", "")
    facts = onchain.verify_trigger(network, address)
    try:
        row = triggers.upsert_trigger(triggers.row_from_facts(
            facts, deal_type=body.get("dealType") or None, scope=body.get("scope") or None))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except requests.HTTPError as e:
        # the one-live-master-per-deal-type index
        if e.response is not None and e.response.status_code == 409:
            return jsonify({"error": "this network already has a canonical trigger for that deal type; retire it first"}), 409
        raise
    return jsonify({"ok": True, "trigger": triggers.with_readiness(row)})


@app.get(f"{P}/triggers/canonical")
def get_canonical_triggers():
    """What Build a Bond posts against: {economic: row|null, industry: row|null},
    each row carrying `ready` / `not_ready_reason` computed right now."""
    try:
        return jsonify(triggers.canonical_triggers(request.args.get("network", "")))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@app.post(f"{P}/triggers/refresh")
def refresh_trigger():
    """Re-read one saved trigger from the chain (e.g. right after a report is
    posted). Open like the other routes: it can only write what the chain says."""
    body = request.get_json(force=True, silent=True) or {}
    network, address = body.get("network", ""), body.get("address", "")
    if not network or not address:
        return jsonify({"error": "network and address are required"}), 400
    try:
        row = triggers.refresh_trigger(network, address)
    except triggers.TriggerNotFound as e:
        return jsonify({"error": str(e)}), 404
    return jsonify({"ok": True, "trigger": triggers.with_readiness(row)})


if __name__ == "__main__":
    app.run(port=5001, debug=True)

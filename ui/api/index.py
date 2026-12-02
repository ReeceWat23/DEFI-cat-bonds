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

No CORS headers: the page and the API share an origin on Vercel. Local dev
goes through the Vite proxy (vite.config.js), also same-origin.

NOTE: the write routes are unauthenticated, as they were locally. Before real
traffic, add on-chain verification / rate limiting (see plans/launch-readiness).
"""

import os
import sys

import requests
from flask import Flask, jsonify, request

sys.path.insert(0, os.path.dirname(__file__))
import _bonds as bonds  # noqa: E402

app = Flask(__name__)
P = "/api"


@app.errorhandler(EnvironmentError)
def _missing_config(e):
    return jsonify({"error": str(e)}), 500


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
        row = bonds.create_bond(payload)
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
    try:
        row = bonds.link_contract_address(
            deal_id, contract_address,
            trigger_address=body.get("triggerAddress"),
            product_id=body.get("productId"),
            product_version=body.get("productVersion"),
            network=body.get("network"),
        )
    except bonds.BondNotFound:
        return jsonify({"error": "bond not found"}), 404
    return jsonify({"ok": True, "bond": row})


@app.post(f"{P}/bonds/reconcile")
def reconcile_bond():
    body = request.get_json(force=True, silent=True) or {}
    try:
        result = bonds.reconcile_bond(
            network=body.get("network", ""),
            environment=body.get("environment", ""),
            contract_address=body.get("contractAddress", ""),
            deal_id=body.get("dealId"),
            trigger_address=body.get("triggerAddress"),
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

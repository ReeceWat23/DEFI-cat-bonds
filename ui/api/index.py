"""
Vercel serverless entry for the bond store API (same-origin: the browser calls /api/bonds...).

Vercel only runs files in ui/api/ whose names don't start with "_", so the
Supabase client lives in _bonds.py (a library, not an endpoint) and every
request is rewritten to this one Flask app (ui/vercel.json).

Env (Vercel project settings, never in the repo):
    SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY (or SUPABASE_SECRET_KEY)
    ADMIN_API_KEY   required to save a trigger (sent as the X-Admin-Key header).
                    Unset means saving is switched off, not open.
    BOND_CREATE_KEY_REQUIRED   set to 1 to also require that key to create a bond
                    record (POST /api/bonds, and reconcile making a new row).
                    Off by default, so sponsors can post from /build.

Routes mirror the local dev server (api/server.py), under /api:
  GET  /api/bonds            GET /api/bonds/<id>       POST /api/bonds
  POST /api/bonds/link       GET /api/bonds/status     POST /api/bonds/reconcile
  POST /api/bonds/refresh    (re-read a bond's lifecycle status from the chain)
  GET  /api/triggers         POST /api/triggers   (register, read from the chain)
  GET  /api/triggers/canonical?network=           POST /api/triggers/refresh
  POST /api/refresh-all      (admin key: refresh every trigger and bond from the chain)

Structuring dashboard (API-based deals, DEAL 011/PLAN.md):
  GET  /api/structuring/products                  products and what can be picked in each
  GET  /api/structuring/history?product=&version=&source=&metric=    yearly peaks
  POST /api/structuring/validate {text}           POST /api/structuring/replay {spec}
  GET  /api/structuring/specs                     POST /api/structuring/specs        (admin key)
  GET  /api/structuring/live                      every deployed API deal, read from its chain
  POST /api/structuring/specs/<hash>/decision     (admin key)

No CORS headers: the page and the API share an origin on Vercel. Local dev
goes through the Vite proxy (vite.config.js), also same-origin.

Write routes that attach a contract address (link, reconcile) read the bond
from the chain first (_onchain.py): it must exist, be a RHODEX bond (our
company wallet), and the row's dealId / trigger / environment come from the
chain, not the request. POST /api/bonds (a draft, no address) is still open,
but drafts never show in GET /api/bonds, which lists deployed bonds only.

Run locally (the Vite dev proxy points here):  python3 ui/api/index.py
"""

import hmac
import os
import sys

import requests
from flask import Flask, jsonify, request

sys.path.insert(0, os.path.dirname(__file__))
import _agent  # noqa: E402
import _bonds as bonds  # noqa: E402
import _drafts as drafts  # noqa: E402
import _evidence  # noqa: E402
import _history as history  # noqa: E402
import _live  # noqa: E402
import _onchain as onchain  # noqa: E402
import _replay  # noqa: E402
import _sources  # noqa: E402
import _spec  # noqa: E402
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


@app.errorhandler(_sources.SourceError)
def _source_error(e):
    return jsonify({"error": f"couldn't read the data source: {e}"}), 502


@app.errorhandler(_spec.SpecError)
def _spec_error(e):
    return jsonify({"error": str(e), "errors": e.errors}), 400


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
    if _bond_creation_locked() and not _key_ok():
        return jsonify({"error": "creating bonds needs the admin key right now"}), 401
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
        triggers.require_saved(network, facts.trigger)
        row = bonds.link_contract_address(
            deal_id, contract_address,
            trigger_address=facts.trigger,
            product_id=body.get("productId"),
            product_version=body.get("productVersion"),
            network=network,
        )
    except bonds.BondNotFound:
        return jsonify({"error": "bond not found"}), 404
    except triggers.TriggerNotReady as e:
        return jsonify({"error": str(e)}), 422
    except bonds.BondConflict as e:
        return jsonify({"error": str(e)}), 409
    return jsonify({"ok": True, "bond": row})


@app.post(f"{P}/bonds/refresh")
def refresh_bond():
    """Re-read a listed bond's status from the chain (matured / triggered / ...),
    e.g. after settlement. Open like the trigger refresh: it only copies what
    the chain says, onto a row that already exists."""
    body = request.get_json(force=True, silent=True) or {}
    network, address = body.get("network", ""), body.get("address", "")
    if not network or not address:
        return jsonify({"error": "network and address are required"}), 400
    row = bonds.find_by_address(network, address)
    if not row:
        return jsonify({"error": "that bond isn't listed"}), 404
    return jsonify({"ok": True, "bond": bonds.refresh_status(row)})


@app.post(f"{P}/bonds/reconcile")
def reconcile_bond():
    body = request.get_json(force=True, silent=True) or {}
    network, contract_address = body.get("network", ""), body.get("contractAddress", "")
    facts = onchain.verify_bond(network, contract_address)
    claimed = str(body.get("dealId") or "")
    if claimed and claimed != facts.deal_id:
        return jsonify({"error": f"on-chain check failed: that bond belongs to deal {facts.deal_id!r}, not {claimed!r}"}), 422
    try:
        triggers.require_saved(network, facts.trigger)
        result = bonds.reconcile_bond(
            allow_create=not _bond_creation_locked() or _key_ok(),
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
    except triggers.TriggerNotReady as e:
        return jsonify({"error": str(e)}), 422
    except bonds.BondConflict as e:
        return jsonify({"error": str(e)}), 409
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


def _key_ok() -> bool:
    expected = os.environ.get("ADMIN_API_KEY", "").strip()
    given = request.headers.get("X-Admin-Key", "").strip()
    return bool(expected) and hmac.compare_digest(given.encode(), expected.encode())


def _bond_creation_locked() -> bool:
    return os.environ.get("BOND_CREATE_KEY_REQUIRED", "").strip().lower() in ("1", "true", "yes")


def _admin_key_error():
    """None if the request carries the admin key, else the response to return."""
    expected = os.environ.get("ADMIN_API_KEY", "").strip()
    if not expected:
        return jsonify({"error": "this is switched off: ADMIN_API_KEY isn't set on the server"}), 503
    given = request.headers.get("X-Admin-Key", "").strip()
    if not hmac.compare_digest(given.encode(), expected.encode()):
        return jsonify({"error": "wrong or missing admin key"}), 401
    return None


@app.post(f"{P}/triggers")
def register_trigger():
    """Save a deployed trigger. Everything but dealType / scope is read from the
    chain, and only triggers our company wallet owns and reports to are
    accepted. Needs the admin key. Calling it again for the same trigger
    refreshes its report figures."""
    denied = _admin_key_error()
    if denied:
        return denied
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


@app.post(f"{P}/refresh-all")
def refresh_everything():
    """Admin's "Refresh from chain": re-read every saved trigger and every listed
    bond that isn't matured or triggered, so the database catches up with the
    chain on demand (there's no scheduler yet). Needs the admin key, since it
    makes one or more RPC calls per row."""
    denied = _admin_key_error()
    if denied:
        return denied
    trig, bond = triggers.refresh_all(), bonds.refresh_all()
    failed = [r for r in trig + bond if "error" in r]
    return jsonify({
        "ok": True,
        "triggers": {"checked": len(trig), "changed": sum(1 for r in trig if r.get("status") and r["status"] != r["was"])},
        "bonds": {"checked": len(bond), "changed": sum(1 for r in bond if r.get("status") and r["status"] != r["was"])},
        "failed": failed,
    })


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


# ── Structuring dashboard ────────────────────────────────────────────────────

def _json_body() -> dict:
    body = request.get_json(force=True, silent=True)
    return body if isinstance(body, dict) else {}


@app.get(f"{P}/structuring/products")
def structuring_products():
    """Every product, with its pickable sources. A source that's down shows up
    as `error` on its own product, so the others still work."""
    out = []
    for p in _spec.list_products():
        row = {k: p[k] for k in ("product_id", "version", "status", "name", "metrics", "source_url",
                                 "data_source_description")}
        try:
            row.update(history.catalog(p), error=None)
        except _sources.SourceError as e:
            row.update(locations=[], sources=[], error=str(e))
        out.append(row)
    return jsonify(out)


@app.get(f"{P}/structuring/history")
def structuring_history():
    a = request.args
    try:
        product = _spec.get_product(a.get("product", ""), int(a.get("version", "0")))
    except (_spec.ProductNotFound, ValueError):
        return jsonify({"error": "unknown product"}), 404
    if a.get("metric") not in product["metrics"]:
        return jsonify({"error": "unknown metric"}), 404
    return jsonify({"years": history.annual_peaks(history.get(product, a.get("source", ""), a["metric"]))})


@app.post(f"{P}/structuring/validate")
def structuring_validate():
    """Pasted JSON text -> {spec, hash}, or 400 with every problem in `errors`."""
    spec = _spec.parse(str(_json_body().get("text", "")))
    return jsonify({"spec": spec, "hash": _spec.spec_hash(spec)})


@app.post(f"{P}/structuring/replay")
def structuring_replay():
    spec = _json_body().get("spec")
    _spec.require_valid(spec)
    product = _spec.get_product(spec["product"]["id"], spec["product"]["version"])
    readings = [history.get(product, leg["source_id"], leg["metric"]) for leg in spec["legs"]]
    return jsonify(_replay.replay(spec, readings, history.START, history._now()))


@app.post(f"{P}/structuring/agent")
def structuring_agent():
    """Admin: a plain-English brief -> the structuring agent's draft spec, its
    reasons and our own replay of it. Saves nothing; a person reviews and saves."""
    denied = _admin_key_error()
    if denied:
        return denied
    try:
        return jsonify(_agent.draft(str(_json_body().get("brief", ""))))
    except _agent.AgentError as e:
        return jsonify({"error": str(e)}), 422
    except _agent.anthropic.AuthenticationError:
        return jsonify({"error": "Claude rejected the server's credentials; check ANTHROPIC_API_KEY"}), 503
    except _agent.anthropic.APIConnectionError:
        return jsonify({"error": "couldn't reach Claude; try again"}), 502
    except _agent.anthropic.APIStatusError as e:
        return jsonify({"error": f"Claude returned {e.status_code}: {e.message}"}), 502
    except _agent.anthropic.AnthropicError as e:   # e.g. no credentials on the server
        return jsonify({"error": f"the agent can't run here: {e}"}), 503


@app.get(f"{P}/structuring/specs")
def structuring_specs():
    return _admin_key_error() or jsonify(drafts.list_drafts())


@app.post(f"{P}/structuring/specs")
def structuring_save():
    denied = _admin_key_error()
    if denied:
        return denied
    b = _json_body()
    try:
        row = drafts.save(b.get("spec"), b.get("name", ""), b.get("notes", ""), b.get("author", ""),
                          b.get("authorKind", "person"))
    except drafts.DraftExists as e:
        return jsonify({"error": str(e)}), 409
    return jsonify(row)


@app.get(f"{P}/structuring/deal/<spec_hash>")
def structuring_deal(spec_hash):
    """Public: the terms of a deployed API deal, by the spec hash on its trigger."""
    try:
        spec = _evidence.find_spec(spec_hash)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    if spec is None:
        return jsonify({"error": "no spec with that hash here"}), 404
    return jsonify(_evidence.deal_view(spec))


@app.get(f"{P}/structuring/live")
def structuring_live():
    """Public: every deployed API deal, read live from its chain, with its terms
    and latest evidence. ?fresh=1 skips the 30-second cache."""
    return jsonify(_live.live_deals(fresh=request.args.get("fresh") == "1"))


@app.get(f"{P}/structuring/evidence/<monitor_ref>")
def structuring_evidence(monitor_ref):
    """Public: the evidence file behind a report, by its on-chain monitorRef."""
    try:
        evidence = _evidence.find_evidence(monitor_ref)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    if evidence is None:
        return jsonify({"error": "no evidence file with that hash here"}), 404
    return jsonify(evidence)


@app.post(f"{P}/structuring/specs/<spec_hash>/decision")
def structuring_decide(spec_hash):
    denied = _admin_key_error()
    if denied:
        return denied
    b = _json_body()
    try:
        return jsonify(drafts.decide(spec_hash, b.get("status", ""), b.get("reviewer", ""), b.get("note", "")))
    except drafts.DraftNotOpen as e:
        return jsonify({"error": str(e)}), 409
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


if __name__ == "__main__":
    app.run(port=5001, debug=True)

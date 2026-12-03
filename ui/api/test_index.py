"""Route tests for the Vercel entry (index.py). Supabase is stubbed; run: pytest ui/api/test_index.py"""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))
import pytest
import index
import _bonds as bonds

@pytest.fixture
def client(monkeypatch):
    return index.app.test_client()

def test_status_requires_params(client):
    assert client.get("/api/bonds/status").status_code == 400

def test_status_reports_existence(client, monkeypatch):
    monkeypatch.setattr(bonds, "find_by_address", lambda n, a: {"id": 5} if a == "yes" else None)
    assert client.get("/api/bonds/status?network=n&address=yes").get_json() == {"exists": True, "bond": {"id": 5}}
    assert client.get("/api/bonds/status?network=n&address=no").get_json()["exists"] is False

def test_status_is_not_swallowed_by_id_route(client, monkeypatch):
    monkeypatch.setattr(bonds, "find_by_address", lambda n, a: None)
    assert client.get("/api/bonds/status?network=n&address=a").status_code == 200

def test_non_numeric_id_is_404(client):
    assert client.get("/api/bonds/ADMIN-1").status_code == 404

def test_create_returns_deal_id(client, monkeypatch):
    monkeypatch.setattr(bonds, "create_bond", lambda p: {"id": 12})
    r = client.post("/api/bonds", json={"cedant": "A", "network": "n", "environment": "mainnet"})
    assert r.get_json() == {"dealId": "12"}

def test_create_bad_environment_is_400(client):
    assert client.post("/api/bonds", json={"environment": "moon"}).status_code == 400

import _onchain as onchain


def facts(deal_id="1", environment="testnet"):
    return onchain.BondFacts(network="n", environment=environment, deal_id=deal_id,
                             trigger="CHAIN_TRIGGER", company_wallet="C")


def test_reconcile_uses_chain_facts_not_request(client, monkeypatch):
    seen = {}
    monkeypatch.setattr(onchain, "verify_bond", lambda n, a: facts(environment="mainnet"))
    monkeypatch.setattr(bonds, "reconcile_bond", lambda **k: seen.update(k) or {"state": "linked", "bond": {"id": 1}})
    r = client.post("/api/bonds/reconcile", json={"network": "n", "environment": "local", "contractAddress": "B",
                                                  "triggerAddress": "SPOOFED"})
    assert r.get_json()["state"] == "linked"
    assert seen["deal_id"] == "1" and seen["trigger_address"] == "CHAIN_TRIGGER" and seen["environment"] == "mainnet"


def test_reconcile_rejects_mismatched_deal_id(client, monkeypatch):
    monkeypatch.setattr(onchain, "verify_bond", lambda n, a: facts(deal_id="7"))
    r = client.post("/api/bonds/reconcile", json={"network": "n", "contractAddress": "B", "dealId": "1"})
    assert r.status_code == 422


def test_reconcile_unverified_bond_is_422_and_writes_nothing(client, monkeypatch):
    def nope(n, a):
        raise onchain.NotVerified("no contract at that address")
    monkeypatch.setattr(onchain, "verify_bond", nope)
    monkeypatch.setattr(bonds, "reconcile_bond", lambda **k: pytest.fail("must not write"))
    r = client.post("/api/bonds/reconcile", json={"network": "n", "contractAddress": "B"})
    assert r.status_code == 422 and "no contract" in r.get_json()["error"]


def test_reconcile_rpc_down_is_502(client, monkeypatch):
    def down(n, a):
        raise onchain.VerifyUnavailable("rpc down")
    monkeypatch.setattr(onchain, "verify_bond", down)
    assert client.post("/api/bonds/reconcile", json={"network": "n", "contractAddress": "B"}).status_code == 502


def test_link_requires_matching_chain_deal_id(client, monkeypatch):
    monkeypatch.setattr(onchain, "verify_bond", lambda n, a: facts(deal_id="9"))
    monkeypatch.setattr(bonds, "link_contract_address", lambda *a, **k: pytest.fail("must not write"))
    r = client.post("/api/bonds/link", json={"dealId": "1", "contractAddress": "B", "network": "n"})
    assert r.status_code == 422


def test_link_writes_chain_trigger(client, monkeypatch):
    seen = {}
    monkeypatch.setattr(onchain, "verify_bond", lambda n, a: facts(deal_id="1"))
    monkeypatch.setattr(bonds, "link_contract_address", lambda *a, **k: seen.update(k) or {"id": 1})
    r = client.post("/api/bonds/link", json={"dealId": "1", "contractAddress": "B", "network": "n", "triggerAddress": "SPOOFED"})
    assert r.status_code == 200 and seen["trigger_address"] == "CHAIN_TRIGGER"


def test_public_list_is_deployed_only(client, monkeypatch):
    seen = {}
    monkeypatch.setattr(bonds, "list_bonds", lambda *a, **k: seen.update(k) or [])
    client.get("/api/bonds")
    assert seen["deployed_only"] is True

def test_missing_supabase_config_is_500(client, monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    monkeypatch.delenv("SUPABASE_SECRET_KEY", raising=False)
    monkeypatch.setattr(bonds, "load_dotenv", lambda *a, **k: None, raising=False)
    r = client.get("/api/bonds")
    assert r.status_code == 500 and "SUPABASE_URL" in r.get_json()["error"]

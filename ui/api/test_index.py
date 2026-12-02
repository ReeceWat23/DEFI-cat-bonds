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

def test_reconcile_roundtrip(client, monkeypatch):
    monkeypatch.setattr(bonds, "reconcile_bond", lambda **k: {"state": "linked", "bond": {"id": 1, **{"addr": k["contract_address"]}}})
    r = client.post("/api/bonds/reconcile", json={"network": "n", "environment": "testnet", "contractAddress": "B", "dealId": "1"})
    assert r.get_json()["state"] == "linked"

def test_missing_supabase_config_is_500(client, monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    monkeypatch.delenv("SUPABASE_SECRET_KEY", raising=False)
    monkeypatch.setattr(bonds, "load_dotenv", lambda *a, **k: None, raising=False)
    r = client.get("/api/bonds")
    assert r.status_code == 500 and "SUPABASE_URL" in r.get_json()["error"]

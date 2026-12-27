"""Bond lifecycle status read from the chain into rpos. Chain and Supabase are stubbed.
Run: pytest ui/api/test_bond_status.py"""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))
import pytest
import index
import _bonds as bonds
import _onchain as onchain

ADDR = "0x" + "11" * 20
NET = "eip155:84532"


def chain_says(code):
    def rpc(url, method, params):
        assert params[0]["data"] == onchain.SEL_STATUS
        return "0x" + f"{code:064x}"
    return rpc


@pytest.mark.parametrize("code, name", list(enumerate(["funding", "subscription", "active", "matured", "triggered", "in_review"])))
def test_read_bond_status_names(monkeypatch, code, name):
    monkeypatch.setattr(onchain, "_rpc", chain_says(code))
    assert onchain.read_bond_status(NET, ADDR) == name


def test_unknown_status_and_non_bond_are_refused(monkeypatch):
    monkeypatch.setattr(onchain, "_rpc", chain_says(9))
    with pytest.raises(onchain.NotVerified):
        onchain.read_bond_status(NET, ADDR)
    monkeypatch.setattr(onchain, "_rpc", lambda *a: "0x")
    with pytest.raises(onchain.NotVerified):
        onchain.read_bond_status(NET, ADDR)


def test_solana_bonds_are_skipped_for_now():
    with pytest.raises(onchain.NotVerified):
        onchain.read_bond_status(onchain.SOLANA_DEVNET, "F6F5PTTi3pg4pNpfF4cFnDbSckgbxsvFQzJ6WSGJn6Lh")


def row(**k):
    return {"id": 3, "network": NET, "contract_address": ADDR, "chain_status": None, **k}


def patches(monkeypatch):
    seen = []
    def fake(method, **k):
        seen.append(k["body"])
        return [{**row(), **k["body"]}]
    monkeypatch.setattr(bonds, "_request", fake)
    return seen


@pytest.mark.parametrize("code, legacy", [(1, 0), (2, 0), (3, 2), (4, 1), (5, 0)])
def test_refresh_keeps_legacy_status_in_step(monkeypatch, code, legacy):
    seen = patches(monkeypatch)
    monkeypatch.setattr(onchain, "_rpc", chain_says(code))
    out = bonds.refresh_status(row(), now="T1")
    assert out["status_triggered"] == legacy and seen[0]["status_checked_at"] == "T1"


def test_changed_at_only_moves_when_the_status_changes(monkeypatch):
    seen = patches(monkeypatch)
    monkeypatch.setattr(onchain, "_rpc", chain_says(3))   # matured
    bonds.refresh_status(row(chain_status="active"), now="T1")
    bonds.refresh_status(row(chain_status="matured"), now="T2")
    assert seen[0]["status_changed_at"] == "T1" and "status_changed_at" not in seen[1]


def test_unlinked_draft_is_left_alone(monkeypatch):
    monkeypatch.setattr(bonds, "_request", lambda *a, **k: pytest.fail("must not write"))
    d = row(contract_address=None)
    assert bonds.refresh_status(d) is d


def test_sweep_skips_final_bonds_and_survives_failures(monkeypatch):
    asked = {}
    rows = [row(id=1), row(id=2, chain_status="active")]
    def fake(method, **k):
        if method == "GET":
            asked.update(k["params"])
            return rows
        return [{**row(), **k["body"]}]
    monkeypatch.setattr(bonds, "_request", fake)
    def rpc(url, method, params):
        if params[0]["to"] == ADDR and asked.get("calls", 0) == 0:
            asked["calls"] = 1
            raise onchain.VerifyUnavailable("rpc down")
        return "0x" + f"{3:064x}"
    monkeypatch.setattr(onchain, "_rpc", rpc)
    out = bonds.refresh_all()
    assert "error" in out[0] and out[1]["status"] == "matured" and out[1]["was"] == "active"
    assert "matured,triggered" in asked["or"] and asked["environment"] == "neq.local"


@pytest.fixture
def client():
    return index.app.test_client()


def test_refresh_route(client, monkeypatch):
    assert client.post("/api/bonds/refresh", json={}).status_code == 400
    monkeypatch.setattr(bonds, "find_by_address", lambda n, a: None)
    assert client.post("/api/bonds/refresh", json={"network": NET, "address": ADDR}).status_code == 404
    monkeypatch.setattr(bonds, "find_by_address", lambda n, a: row())
    monkeypatch.setattr(bonds, "refresh_status", lambda r: {**r, "chain_status": "matured"})
    body = client.post("/api/bonds/refresh", json={"network": NET, "address": ADDR}).get_json()
    assert body["bond"]["chain_status"] == "matured"


# ── Admin's "Refresh from chain" ─────────────────────────────────────────────

def test_refresh_all_needs_the_admin_key(client, monkeypatch):
    monkeypatch.setenv("ADMIN_API_KEY", "k")
    import _triggers as triggers
    monkeypatch.setattr(triggers, "refresh_all", lambda: pytest.fail("must not run"))
    assert client.post("/api/refresh-all", json={}).status_code == 401
    assert client.post("/api/refresh-all", json={}, headers={"X-Admin-Key": "wrong"}).status_code == 401
    monkeypatch.delenv("ADMIN_API_KEY")
    assert client.post("/api/refresh-all", json={}, headers={"X-Admin-Key": ""}).status_code == 503


def test_refresh_all_reports_what_changed(client, monkeypatch):
    import _triggers as triggers
    monkeypatch.setenv("ADMIN_API_KEY", "k")
    monkeypatch.setattr(triggers, "refresh_all", lambda: [{"was": "pending", "status": "live"}, {"was": "live", "status": "live"}])
    monkeypatch.setattr(bonds, "refresh_all", lambda: [{"was": "active", "status": "matured"}, {"error": "rpc down"}])
    body = client.post("/api/refresh-all", json={}, headers={"X-Admin-Key": "k"}).get_json()
    assert body["triggers"] == {"checked": 2, "changed": 1}
    assert body["bonds"] == {"checked": 2, "changed": 1} and body["failed"] == [{"error": "rpc down"}]

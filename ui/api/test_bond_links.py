"""Bond links can't be hijacked: a linked row is never repointed, a draft only takes
its own network and trigger, and a bond must settle on a trigger we saved.
Supabase and the chain are stubbed. Run: pytest ui/api/test_bond_links.py"""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))
import pytest
import index
import _bonds as bonds
import _onchain as onchain
import _triggers as triggers

REAL = "0x" + "11" * 20
ATTACKER = "0x" + "22" * 20
TRIG = "0x" + "ab" * 20
NET = "eip155:8453"


def draft(**k):
    return {"id": 7, "network": NET, "trigger_address": TRIG, "contract_address": None, **k}


class FakeStore:
    """Stands in for the rpos table behind bonds._request."""
    def __init__(self, row):
        self.row, self.patches = row, []

    def request(self, method, params=None, body=None, **k):
        if method == "GET":
            return [self.row] if self.row else []
        self.patches.append((params, body))
        if params.get("contract_address") == "is.null" and self.row["contract_address"]:
            return []
        self.row = {**self.row, **body}
        return [self.row]


def store(monkeypatch, row):
    s = FakeStore(row)
    monkeypatch.setattr(bonds, "_request", s.request)
    return s


def test_linked_bond_is_never_repointed(monkeypatch):
    s = store(monkeypatch, draft(contract_address=REAL))
    with pytest.raises(bonds.BondConflict, match="already linked"):
        bonds.link_contract_address(7, ATTACKER, trigger_address=TRIG, network=NET)
    assert s.patches == []


def test_linking_the_same_contract_again_is_a_no_op(monkeypatch):
    s = store(monkeypatch, draft(contract_address=REAL))
    assert bonds.link_contract_address(7, REAL.upper().replace("0X", "0x"), network=NET)["contract_address"] == REAL
    assert s.patches == []


def test_draft_only_takes_its_own_network_and_trigger(monkeypatch):
    store(monkeypatch, draft())
    with pytest.raises(bonds.BondConflict, match="created for eip155:8453"):
        bonds.link_contract_address(7, REAL, trigger_address=TRIG, network="eip155:84532")
    with pytest.raises(bonds.BondConflict, match="trigger"):
        bonds.link_contract_address(7, REAL, trigger_address="0x" + "cd" * 20, network=NET)


def test_matching_draft_links(monkeypatch):
    store(monkeypatch, draft())
    row = bonds.link_contract_address(7, REAL, trigger_address=TRIG.upper().replace("0X", "0x"), network=NET)
    assert row["contract_address"] == REAL


def test_write_itself_refuses_a_row_linked_in_the_meantime(monkeypatch):
    s = store(monkeypatch, draft())
    real_get = bonds.get_bond
    monkeypatch.setattr(bonds, "get_bond", lambda i: draft())     # we read it as unlinked...
    s.row = draft(contract_address=REAL)                          # ...then someone linked it
    with pytest.raises(bonds.BondConflict, match="just now"):
        bonds.link_contract_address(7, ATTACKER, network=NET)
    assert s.row["contract_address"] == REAL


# ── routes ───────────────────────────────────────────────────────────────────

@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("ADMIN_API_KEY", "test-key")
    monkeypatch.delenv("BOND_CREATE_KEY_REQUIRED", raising=False)
    return index.app.test_client()


def facts(trigger=TRIG):
    return onchain.BondFacts(network=NET, environment="mainnet", deal_id="7", trigger=trigger, company_wallet="C")


def saved(status="live"):
    return {"id": 1, "status": status, "scope": "master"}


def test_link_route_conflict_is_409(client, monkeypatch):
    monkeypatch.setattr(onchain, "verify_bond", lambda n, a: facts())
    monkeypatch.setattr(triggers, "find_trigger", lambda n, a: saved())
    def conflict(*a, **k):
        raise bonds.BondConflict("bond 7 is already linked to 0x11")
    monkeypatch.setattr(bonds, "link_contract_address", conflict)
    r = client.post("/api/bonds/link", json={"dealId": "7", "contractAddress": ATTACKER, "network": NET})
    assert r.status_code == 409


def test_link_route_refuses_an_unsaved_trigger(client, monkeypatch):
    monkeypatch.setattr(onchain, "verify_bond", lambda n, a: facts(trigger="0x" + "ee" * 20))
    monkeypatch.setattr(triggers, "find_trigger", lambda n, a: None)
    monkeypatch.setattr(bonds, "link_contract_address", lambda *a, **k: pytest.fail("must not write"))
    r = client.post("/api/bonds/link", json={"dealId": "7", "contractAddress": ATTACKER, "network": NET})
    assert r.status_code == 422 and "saved" in r.get_json()["error"]


def test_reconcile_route_refuses_an_unsaved_or_retired_trigger(client, monkeypatch):
    monkeypatch.setattr(onchain, "verify_bond", lambda n, a: facts())
    monkeypatch.setattr(bonds, "reconcile_bond", lambda **k: pytest.fail("must not write"))
    for found in (None, saved("retired")):
        monkeypatch.setattr(triggers, "find_trigger", lambda n, a, f=found: f)
        assert client.post("/api/bonds/reconcile", json={"network": NET, "contractAddress": REAL}).status_code == 422


def test_reconcile_route_conflict_is_409(client, monkeypatch):
    monkeypatch.setattr(onchain, "verify_bond", lambda n, a: facts())
    monkeypatch.setattr(triggers, "find_trigger", lambda n, a: saved())
    def conflict(**k):
        raise bonds.BondConflict("already linked")
    monkeypatch.setattr(bonds, "reconcile_bond", conflict)
    assert client.post("/api/bonds/reconcile", json={"network": NET, "contractAddress": REAL}).status_code == 409


def test_reconcile_cant_create_a_row_without_a_draft_when_locked(monkeypatch):
    store(monkeypatch, None)
    monkeypatch.setattr(bonds, "find_by_address", lambda n, a: None)
    with pytest.raises(ValueError, match="admin key"):
        bonds.reconcile_bond(network=NET, environment="mainnet", contract_address=REAL, deal_id="99",
                             allow_create=False)


# ── the bond-creation key switch ─────────────────────────────────────────────

def test_bond_creation_is_open_by_default(client, monkeypatch):
    monkeypatch.setattr(bonds, "create_bond", lambda p: {"id": 5})
    assert client.post("/api/bonds", json={"network": "n", "environment": "mainnet"}).status_code == 200


def test_bond_creation_needs_the_key_when_locked(client, monkeypatch):
    monkeypatch.setenv("BOND_CREATE_KEY_REQUIRED", "1")
    monkeypatch.setattr(bonds, "create_bond", lambda p: {"id": 5})
    body = {"network": "n", "environment": "mainnet"}
    assert client.post("/api/bonds", json=body).status_code == 401
    assert client.post("/api/bonds", json=body, headers={"X-Admin-Key": "nope"}).status_code == 401
    assert client.post("/api/bonds", json=body, headers={"X-Admin-Key": "test-key"}).status_code == 200


def test_locked_switch_with_no_server_key_stays_locked(client, monkeypatch):
    monkeypatch.setenv("BOND_CREATE_KEY_REQUIRED", "1")
    monkeypatch.delenv("ADMIN_API_KEY")
    assert client.post("/api/bonds", json={"network": "n", "environment": "mainnet"}, headers={"X-Admin-Key": ""}).status_code == 401

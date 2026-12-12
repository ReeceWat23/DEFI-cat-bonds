"""Trigger registration: on-chain read, row building, routes. Chain and Supabase are stubbed.
Run: pytest ui/api/test_triggers.py"""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))
import pytest
import requests
import index
import _onchain as onchain
import _triggers as triggers

# cast abi-encode "f(string,uint256,string,string,uint256,bytes32)" natcat_loss 3 economic_loss usd 7776000 0xabab..
PRODUCT_CONFIG = "0x00000000000000000000000000000000000000000000000000000000000000c0000000000000000000000000000000000000000000000000000000000000000300000000000000000000000000000000000000000000000000000000000001000000000000000000000000000000000000000000000000000000000000000140000000000000000000000000000000000000000000000000000000000076a700abababababababababababababababababababababababababababababababab000000000000000000000000000000000000000000000000000000000000000b6e61746361745f6c6f7373000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000d65636f6e6f6d69635f6c6f73730000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000037573640000000000000000000000000000000000000000000000000000000000"
COMPANY = onchain.EVM_COMPANY_DEFAULT
ADDR = "0x" + "Aa" * 20
OTHER = "0x" + "11" * 20


def word(n):
    return f"{n:064x}"


def addr_word(a):
    return "0x" + "0" * 24 + a[2:].lower()


def fake_chain(owner=COMPANY, reporter=COMPANY, count=2, value=5_000_000_000, at=1_765_000_000):
    def rpc(url, method, params):
        if method == "eth_getCode":
            return "0x6080"
        sel = params[0]["data"]
        return {
            onchain.SEL_PRODUCT_CONFIG: PRODUCT_CONFIG,
            onchain.SEL_OWNER: addr_word(owner),
            onchain.SEL_REPORTER: addr_word(reporter),
            onchain.SEL_REPORT_COUNT: "0x" + word(count),
            onchain.SEL_LATEST_REPORT: "0x" + word(value) + word(at) + word(0) + word(0),
        }[sel]
    return rpc


def test_parse_product_config():
    p = onchain.parse_product_config(PRODUCT_CONFIG)
    assert p == {"product_id": "natcat_loss", "product_version": 3, "value_path": "economic_loss",
                 "units": "usd", "max_report_age": 7776000, "endpoint_hash": "0x" + "ab" * 32}


def test_verify_trigger_reads_chain(monkeypatch):
    monkeypatch.setattr(onchain, "_rpc", fake_chain())
    f = onchain.verify_trigger("eip155:84532", ADDR)
    assert f.environment == "testnet" and f.reporter == COMPANY.lower() and f.owner == COMPANY.lower()
    assert (f.report_count, f.last_value, f.last_report_at) == (2, 5_000_000_000, 1_765_000_000)


def test_verify_trigger_without_reports(monkeypatch):
    monkeypatch.setattr(onchain, "_rpc", fake_chain(count=0))
    f = onchain.verify_trigger("eip155:84532", ADDR)
    assert f.report_count == 0 and f.last_value is None and f.last_report_at is None


def test_verify_trigger_rejects_foreign_reporter(monkeypatch):
    monkeypatch.setattr(onchain, "_rpc", fake_chain(reporter=OTHER))
    with pytest.raises(onchain.NotVerified, match="reporter"):
        onchain.verify_trigger("eip155:84532", ADDR)


def test_verify_trigger_rejects_solana():
    with pytest.raises(onchain.NotVerified):
        onchain.verify_trigger(onchain.SOLANA_DEVNET, "F6F5PTTi3pg4pNpfF4cFnDbSckgbxsvFQzJ6WSGJn6Lh")


def test_row_from_facts_lowercases_and_keeps_digits(monkeypatch):
    monkeypatch.setattr(onchain, "_rpc", fake_chain(value=10**30))
    row = triggers.row_from_facts(onchain.verify_trigger("eip155:84532", ADDR), deal_type="economic", scope="master")
    assert row["address"] == ADDR.lower() and row["last_value"] == str(10**30)
    assert row["last_report_at"].startswith("2025-12-06") and row["scope"] == "master"


def test_refresh_row_leaves_deal_type_and_scope_alone(monkeypatch):
    monkeypatch.setattr(onchain, "_rpc", fake_chain())
    row = triggers.row_from_facts(onchain.verify_trigger("eip155:84532", ADDR))
    assert "deal_type" not in row and "scope" not in row


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("ADMIN_API_KEY", "test-key")
    c = index.app.test_client()
    c.environ_base["HTTP_X_ADMIN_KEY"] = "test-key"
    return c


def test_register_route_writes_chain_facts(client, monkeypatch):
    seen = {}
    monkeypatch.setattr(onchain, "_rpc", fake_chain())
    monkeypatch.setattr(triggers, "upsert_trigger", lambda row: seen.update(row) or {"id": 1, **row})  # row carries max_report_age etc.
    r = client.post("/api/triggers", json={"network": "eip155:84532", "address": ADDR,
                                           "dealType": "economic", "scope": "master", "productId": "SPOOFED"})
    assert r.status_code == 200 and seen["product_id"] == "natcat_loss" and seen["deal_type"] == "economic"


def test_register_route_bad_scope_is_400(client, monkeypatch):
    monkeypatch.setattr(onchain, "_rpc", fake_chain())
    r = client.post("/api/triggers", json={"network": "eip155:84532", "address": ADDR, "scope": "global"})
    assert r.status_code == 400


def test_register_route_unverified_is_422(client, monkeypatch):
    monkeypatch.setattr(onchain, "_rpc", fake_chain(reporter=OTHER))
    monkeypatch.setattr(triggers, "upsert_trigger", lambda row: pytest.fail("must not write"))
    assert client.post("/api/triggers", json={"network": "eip155:84532", "address": ADDR}).status_code == 422


def test_register_second_live_master_is_409(client, monkeypatch):
    monkeypatch.setattr(onchain, "_rpc", fake_chain())
    resp = requests.Response(); resp.status_code = 409
    def conflict(row):
        raise requests.HTTPError("409", response=resp)
    monkeypatch.setattr(triggers, "upsert_trigger", conflict)
    r = client.post("/api/triggers", json={"network": "eip155:84532", "address": ADDR, "scope": "master"})
    assert r.status_code == 409


def test_list_route_passes_filters(client, monkeypatch):
    seen = {}
    monkeypatch.setattr(triggers, "list_triggers", lambda **k: seen.update(k) or [])
    client.get("/api/triggers?network=eip155:8453&dealType=industry&status=live")
    assert seen["network"] == "eip155:8453" and seen["deal_type"] == "industry" and seen["status"] == "live"


# ── freshness ────────────────────────────────────────────────────────────────

AT = 1_765_000_000
AGE = 7776000   # PRODUCT_CONFIG's max_report_age


def test_chain_status():
    assert triggers.chain_status(0, None, AGE, now=AT) == "pending"
    assert triggers.chain_status(1, AT, AGE, now=AT + AGE) == "live"
    assert triggers.chain_status(1, AT, AGE, now=AT + AGE + 1) == "stale"


def test_register_computes_status(monkeypatch):
    monkeypatch.setattr(onchain, "_rpc", fake_chain(at=AT))
    facts = onchain.verify_trigger("eip155:84532", ADDR)
    assert triggers.row_from_facts(facts, now=AT + 60)["status"] == "live"
    assert triggers.row_from_facts(facts, now=AT + AGE + 1)["status"] == "stale"
    monkeypatch.setattr(onchain, "_rpc", fake_chain(count=0))
    assert triggers.row_from_facts(onchain.verify_trigger("eip155:84532", ADDR))["status"] == "pending"


def saved_row(**k):
    row = {"id": 4, "network": "eip155:84532", "address": ADDR.lower(), "status": "live",
           "report_count": 1, "last_report_at": "2025-12-06T05:46:40+00:00", "max_report_age": AGE}
    return {**row, **k}


def test_readiness_is_computed_now_not_from_stored_status():
    # stored 'live' but the report has since aged out: not ready
    assert triggers.readiness(saved_row(), now=AT + AGE + 1)[0] is False
    assert triggers.readiness(saved_row(), now=AT + 10) == (True, None)
    assert triggers.readiness(saved_row(report_count=0, last_report_at=None), now=AT)[0] is False
    assert triggers.readiness(saved_row(status="retired"), now=AT + 10)[0] is False


def test_refresh_updates_existing_row(monkeypatch):
    calls = []
    def fake_request(method, **k):
        calls.append((method, k))
        if method == "GET":
            return [saved_row(status="stale")]
        return [{**saved_row(), **k["body"]}]
    monkeypatch.setattr(triggers.bonds, "_request", fake_request)
    monkeypatch.setattr(onchain, "_rpc", fake_chain(count=3, at=AT))
    row = triggers.refresh_trigger("eip155:84532", ADDR, now=AT + 60)
    patch = calls[-1][1]["body"]
    assert row["status"] == "live" and patch["report_count"] == 3 and patch["checked_at"]
    assert "product_id" not in patch and "scope" not in patch   # refresh only touches chain figures


def test_refresh_never_unretires(monkeypatch):
    seen = {}
    def fake_request(method, **k):
        if method == "GET":
            return [saved_row(status="retired")]
        seen.update(k["body"])
        return [{**saved_row(status="retired"), **k["body"]}]
    monkeypatch.setattr(triggers.bonds, "_request", fake_request)
    monkeypatch.setattr(onchain, "_rpc", fake_chain(at=AT))
    assert triggers.refresh_trigger("eip155:84532", ADDR, now=AT + 60)["status"] == "retired"
    assert "status" not in seen


def test_refresh_unsaved_trigger_is_not_found(monkeypatch):
    monkeypatch.setattr(triggers.bonds, "_request", lambda method, **k: [])
    with pytest.raises(triggers.TriggerNotFound):
        triggers.refresh_trigger("eip155:84532", ADDR)


def test_refresh_all_keeps_going_past_failures(monkeypatch):
    rows = [{"network": "eip155:84532", "address": "0xa", "status": "live"},
            {"network": "eip155:8453", "address": "0xb", "status": "live"}]
    seen_params = {}
    def fake_request(method, **k):
        seen_params.update(k["params"])
        return rows
    def fake_refresh(network, address, now=None):
        if address == "0xa":
            raise onchain.VerifyUnavailable("rpc down")
        return {"status": "stale"}
    monkeypatch.setattr(triggers.bonds, "_request", fake_request)
    monkeypatch.setattr(triggers, "refresh_trigger", fake_refresh)
    out = triggers.refresh_all()
    assert "error" in out[0] and out[1] == {"network": "eip155:8453", "address": "0xb", "was": "live", "status": "stale"}
    assert seen_params["status"] == "neq.retired" and seen_params["environment"] == "neq.local"


def test_canonical_triggers_fills_every_deal_type(monkeypatch):
    monkeypatch.setattr(triggers.bonds, "_request", lambda method, **k: [saved_row(deal_type="economic", scope="master")])
    out = triggers.canonical_triggers("eip155:84532", now=AT + 10)
    assert out["industry"] is None and out["economic"]["ready"] is True


def test_canonical_route(client, monkeypatch):
    assert client.get("/api/triggers/canonical").status_code == 400   # real check, before any DB call
    monkeypatch.setattr(triggers, "canonical_triggers", lambda n: {"economic": None, "industry": None})
    assert client.get("/api/triggers/canonical?network=eip155:8453").get_json() == {"economic": None, "industry": None}


def test_refresh_route(client, monkeypatch):
    def not_saved(n, a):
        raise triggers.TriggerNotFound("nope")
    monkeypatch.setattr(triggers, "refresh_trigger", not_saved)
    assert client.post("/api/triggers/refresh", json={"network": "n", "address": ADDR}).status_code == 404
    assert client.post("/api/triggers/refresh", json={}).status_code == 400
    monkeypatch.setattr(triggers, "refresh_trigger", lambda n, a: saved_row())
    body = client.post("/api/triggers/refresh", json={"network": "n", "address": ADDR}).get_json()
    assert body["ok"] and "ready" in body["trigger"]


def test_list_route_adds_readiness(client, monkeypatch):
    monkeypatch.setattr(triggers, "list_triggers", lambda **k: [saved_row()])
    assert "ready" in client.get("/api/triggers").get_json()[0]


# ── guard for new bonds ──────────────────────────────────────────────────────

def guard(monkeypatch, row, refreshed=None):
    monkeypatch.setattr(triggers, "find_trigger", lambda n, a: row)
    monkeypatch.setattr(triggers, "refresh_trigger", lambda n, a: refreshed or row)


def fresh_row(**k):
    return saved_row(**{"scope": "master", "last_report_at": triggers._iso(triggers._now() - 60), **k})


def test_guard_skips_local_and_solana(monkeypatch):
    monkeypatch.setattr(triggers, "find_trigger", lambda n, a: pytest.fail("must not query"))
    triggers.check_for_new_bond("eip155:31337:abc", ADDR)
    triggers.check_for_new_bond(onchain.SOLANA_DEVNET, "x")


@pytest.mark.parametrize("row, match", [(None, "isn't saved"), (saved_row(status="retired", scope="deal"), "retired")])
def test_guard_refuses_unsaved_and_retired(monkeypatch, row, match):
    guard(monkeypatch, row)
    with pytest.raises(triggers.TriggerNotReady, match=match):
        triggers.check_for_new_bond("eip155:8453", ADDR)


def test_guard_allows_ready_master_and_unreported_deal_trigger(monkeypatch):
    guard(monkeypatch, fresh_row())
    triggers.check_for_new_bond("eip155:8453", ADDR)
    guard(monkeypatch, saved_row(scope="deal", status="pending", report_count=0, last_report_at=None))
    triggers.check_for_new_bond("eip155:8453", ADDR)


def test_guard_rereads_chain_before_refusing_a_master(monkeypatch):
    old = saved_row(scope="master")   # report from 2025: aged out
    guard(monkeypatch, old, refreshed=fresh_row())
    triggers.check_for_new_bond("eip155:8453", ADDR)
    guard(monkeypatch, old)
    with pytest.raises(triggers.TriggerNotReady, match="older than"):
        triggers.check_for_new_bond("eip155:8453", ADDR)


def test_create_bond_refused_writes_nothing(client, monkeypatch):
    guard(monkeypatch, None)
    monkeypatch.setattr(index.bonds, "create_bond", lambda p: pytest.fail("must not write"))
    r = client.post("/api/bonds", json={"network": "eip155:8453", "environment": "mainnet", "triggerAddress": ADDR})
    assert r.status_code == 422 and "isn't saved" in r.get_json()["error"]


# ── who may save a trigger ───────────────────────────────────────────────────

def test_verify_trigger_rejects_foreign_owner(monkeypatch):
    monkeypatch.setattr(onchain, "_rpc", fake_chain(owner=OTHER))
    with pytest.raises(onchain.NotVerified, match="owned"):
        onchain.verify_trigger("eip155:84532", ADDR)


@pytest.mark.parametrize("header", [None, "", "wrong"])
def test_register_without_the_admin_key_is_401(client, monkeypatch, header):
    monkeypatch.setattr(triggers, "upsert_trigger", lambda row: pytest.fail("must not write"))
    client.environ_base.pop("HTTP_X_ADMIN_KEY")
    headers = {} if header is None else {"X-Admin-Key": header}
    r = client.post("/api/triggers", json={"network": "eip155:84532", "address": ADDR}, headers=headers)
    assert r.status_code == 401


def test_register_is_off_when_no_key_is_configured(client, monkeypatch):
    monkeypatch.delenv("ADMIN_API_KEY")
    monkeypatch.setattr(triggers, "upsert_trigger", lambda row: pytest.fail("must not write"))
    r = client.post("/api/triggers", json={"network": "eip155:84532", "address": ADDR})
    assert r.status_code == 503

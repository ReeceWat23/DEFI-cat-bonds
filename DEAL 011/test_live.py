"""The rules for a live chain (Base Sepolia): what deploy.py demands before it
sends anything, how it lists a bond on the site, and that the reporter stores
evidence before posting. No chain and no Supabase: both are stubbed.

    python3 -m pytest "DEAL 011/test_live.py"
"""
import json
import os
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import pytest

import deploy
import monitor
import report
import sandy_e2e

HERE = os.path.dirname(os.path.abspath(__file__))
SEPOLIA_DEAL = os.path.join(HERE, "deals", "mta-surge.base-sepolia.json")
COMPANY = "0xE1ea925Bc3Ef4706ca6a22E72FC83828098377B9"
SPONSOR = "0x" + "a" * 40
approved = lambda h: "approved"   # noqa: E731


def sepolia_deal():
    deal, spec = deploy.load(SEPOLIA_DEAL)
    return {**deal, "sponsor": SPONSOR}, spec


# ── what a live chain needs ──────────────────────────────────────────────────

def test_the_sepolia_deal_is_ready():
    deal, spec = deploy.load(SEPOLIA_DEAL)
    assert deploy.check(deal, spec) == [] and deploy.check_live(deal, spec, approved) == []
    assert deal["token"] == "0xFF1B1F6CAF27C50e51f88D59477B6ac985aba643"     # RDX on Base Sepolia


@pytest.mark.parametrize("change, problem", [
    ({"token": None}, "token"),
    ({"company": "0x" + "b" * 40}, "company: must be the RHODEX company wallet"),
    ({"reporter": "0x" + "b" * 40}, "reporter: must be the RHODEX company wallet"),
    ({"deal_id": "12"}, "deal_id: not just digits"),
    ({"listing": {"cedant": "x"}}, "listing"),
    ({"listing": {"cedant": "x", "description": "y", "extra": 1}}, "listing"),
])
def test_live_problems(change, problem):
    deal, spec = sepolia_deal()
    assert any(problem in e for e in deploy.check_live({**deal, **change}, spec, approved))


@pytest.mark.parametrize("status", [None, "draft", "rejected"])
def test_only_approved_terms_go_live(status):
    deal, spec = sepolia_deal()
    errors = deploy.check_live(deal, spec, lambda h: status)
    assert len(errors) == 1 and "approve these exact terms" in errors[0]


@pytest.fixture
def no_chain(monkeypatch, tmp_path):
    """A Base Sepolia that only answers chain_id; anything else that reaches the chain fails the test."""
    deal, _ = sepolia_deal()
    path = tmp_path / "deal.json"
    path.write_text(json.dumps({**deal, "spec": os.path.join(HERE, "specs", "mta-demo.v1.json")}))
    monkeypatch.setattr(deploy, "chain_id", lambda rpc: 84532)
    monkeypatch.setattr(deploy, "run_forge", lambda *a: pytest.fail("forge ran"))
    monkeypatch.setattr(deploy, "check_live", lambda d, s, status=None: [])
    monkeypatch.delenv("DEPLOYER_PK", raising=False)
    return str(path)


def test_a_live_deploy_needs_yes_then_a_key(no_chain):
    with pytest.raises(SystemExit, match="--yes"):
        deploy.deploy(no_chain, rpc="x")
    with pytest.raises(SystemExit, match="DEPLOYER_PK"):          # never the anvil key
        deploy.deploy(no_chain, rpc="x", confirmed=True)


def test_a_live_deploy_stops_on_problems(no_chain, monkeypatch):
    monkeypatch.setattr(deploy, "check_live", lambda d, s, status=None: ["spec: it is draft"])
    with pytest.raises(SystemExit, match="spec: it is draft"):
        deploy.deploy(no_chain, rpc="x", confirmed=True)


def test_mainnet_is_not_allowed(no_chain, monkeypatch):
    monkeypatch.setattr(deploy, "chain_id", lambda rpc: 8453)
    with pytest.raises(SystemExit, match="isn't allowed"):
        deploy.deploy(no_chain, rpc="x", confirmed=True)



def test_a_sepolia_deal_never_lands_on_another_chain(no_chain, monkeypatch):
    # What happened once: no --rpc, so it went to the local anvil, where nothing is checked.
    monkeypatch.setattr(deploy, "chain_id", lambda rpc: 31337)
    with pytest.raises(SystemExit, match="this deal is for Base Sepolia.*Nothing was sent"):
        deploy.deploy(no_chain, rpc=deploy.DEFAULT_RPC, private_key=deploy.ANVIL_PK)


def test_the_deal_picks_its_own_rpc(monkeypatch):
    deal, spec = sepolia_deal()
    monkeypatch.delenv("RPC_URL_BASE_SEPOLIA", raising=False)
    assert deploy.rpc_for(deal) == "https://sepolia.base.org"
    monkeypatch.setenv("RPC_URL_BASE_SEPOLIA", "https://rpc.example")
    assert deploy.rpc_for(deal) == "https://rpc.example"
    assert deploy.rpc_for({k: v for k, v in deal.items() if k != "chain_id"}) == deploy.DEFAULT_RPC
    assert "chain_id: one of [31337, 84532]" in deploy.check({**deal, "chain_id": 8453}, spec)


def test_a_local_run_never_uses_a_real_key_from_the_environment(monkeypatch):
    # A real DEPLOYER_PK in .env (loaded by the API modules) once reached local test chains.
    used = {}
    class Done(Exception): pass
    def forge(env, rpc, key):
        used["key"] = key
        raise Done
    monkeypatch.setattr(deploy, "chain_id", lambda rpc: 31337)
    monkeypatch.setattr(deploy, "run_forge", forge)
    monkeypatch.setenv("DEPLOYER_PK", "0x" + "1" * 64)
    with pytest.raises(Done):
        deploy.deploy(os.path.join(HERE, "deals", "mta-demo.local.json"), rpc="x")
    assert used["key"] == deploy.ANVIL_PK


def test_errors_never_show_a_private_key(monkeypatch):
    key = "0x" + "ab12" * 16
    # cast failing (bad RPC): neither the command line nor its output may carry the key
    with pytest.raises(RuntimeError) as e:
        deploy._cast("wallet", "address", "--private-key", key, rpc="http://127.0.0.1:1")
    assert "ab12ab12" not in str(e.value).lower()
    shown, text = deploy._redact(["send", "--private-key", key], f"bad key {key[2:].upper()} here")
    assert "<private key>" in shown and "AB12" not in text and "<private key>" in text
    # forge failing: the raised error names the command without the key
    class R: returncode = 1
    monkeypatch.setattr(deploy.subprocess, "run", lambda *a, **k: R())
    with pytest.raises(RuntimeError) as e:
        deploy.run_forge({}, "http://x", key)
    assert "ab12ab12" not in str(e.value).lower() and "<private key>" in str(e.value)

# ── listing on the site ──────────────────────────────────────────────────────

@pytest.fixture
def site(monkeypatch):
    import _bonds as bonds
    import _onchain as onchain
    import _triggers as triggers
    calls = []
    monkeypatch.setattr(onchain, "verify_trigger", lambda n, a: calls.append(("verify_trigger", n, a)) or "facts")
    monkeypatch.setattr(triggers, "row_from_facts", lambda f, scope=None: {"facts": f, "scope": scope})
    monkeypatch.setattr(triggers, "upsert_trigger", lambda row: calls.append(("upsert", row)) or {"status": "awaiting"})
    monkeypatch.setattr(triggers, "require_saved", lambda n, a: calls.append(("require_saved", a)))
    monkeypatch.setattr(onchain, "verify_bond", lambda n, a: NS(trigger="0x" + "2" * 40, deal_id="mta-surge-sepolia-1",
                                                              environment="testnet"))
    monkeypatch.setattr(bonds, "reconcile_bond", lambda **k: calls.append(("reconcile", k)) or {"state": "created", "bond": {"id": 41}})
    return calls


def _record(tmp_path, **over):
    deal, spec = sepolia_deal()
    rec = {"deal_id": deal["deal_id"], "chain_id": 84532, "bond": "0x" + "1" * 40, "trigger": "0x" + "2" * 40,
           "spec": spec, "coverage": 100, "subscription_days": 1, "term_days": 30, "listing": deal["listing"], **over}
    p = tmp_path / "rec.json"
    p.write_text(json.dumps(rec))
    return str(p)


def test_listing_registers_the_trigger_then_the_bond(site, tmp_path):
    out = deploy.list_on_site(_record(tmp_path), now=datetime(2027, 1, 1, tzinfo=timezone.utc))
    assert out == {"network": "eip155:84532", "trigger_status": "awaiting", "bond_row": 41, "state": "created"}
    assert [c[0] for c in site] == ["verify_trigger", "upsert", "require_saved", "reconcile"]
    assert site[1][1]["scope"] == "deal"
    k = site[3][1]
    assert k["network"] == "eip155:84532" and k["deal_id"] == "mta-surge-sepolia-1" and k["value"] == 100
    assert k["maturity"] == "2027-02-01" and k["product_id"] == "noaa_water_level"
    assert k["description"].startswith("Testnet demo")


def test_listing_refuses_a_bond_on_another_trigger(site, tmp_path):
    with pytest.raises(SystemExit, match="settles on"):
        deploy.list_on_site(_record(tmp_path, trigger="0x" + "3" * 40))
    assert "reconcile" not in [c[0] for c in site]


# ── reporting on a live chain ────────────────────────────────────────────────

@pytest.fixture
def live_report(monkeypatch, tmp_path):
    """report.report() against a stubbed Base Sepolia, with Sandy's readings."""
    import _store
    deal, spec = sepolia_deal()
    rec = {"deal_id": deal["deal_id"], "chain_id": 84532, "bond": "0x" + "1" * 40, "trigger": "0x" + "2" * 40,
           "spec": spec, "spec_hash": deal["spec_hash"]}
    path = tmp_path / "rec.json"
    path.write_text(json.dumps(rec))
    start, end = sandy_e2e.SANDY_PERIOD
    events = []
    monkeypatch.setattr(report.deploy, "chain_id", lambda rpc: 84532)
    monkeypatch.setattr(report, "bond_state", lambda r, rpc: {
        "status": 2, "active_start": int(start.timestamp()), "value_path": deal["spec_hash"],
        "reporter": COMPANY, "report_count": 0, "latest": None})
    monkeypatch.setattr(report, "chain_time", lambda rpc: end)
    monkeypatch.setattr(report.src, "fetch_legs", lambda *a: report.load_fixture(sandy_e2e.SANDY, spec))

    def cast(*args, rpc=None):
        if args[:2] == ("wallet", "address"):
            return COMPANY
        events.append(("send", args[1], args[3]))
        return ""
    monkeypatch.setattr(report.deploy, "_cast", cast)
    monkeypatch.setattr(_store, "save_evidence", lambda e, n, t, d: events.append(("store", n, t, d)) or report.evidence_hash(e))
    return str(path), events, tmp_path


def test_evidence_is_stored_before_the_report_is_posted(live_report):
    path, events, tmp = live_report
    s = report.report(path, rpc="x", private_key="0xkey", evidence_dir=str(tmp / "ev"))
    assert s["posted"] and s["stored"] and s["value"] == sandy_e2e.SANDY_VALUE
    assert [e[0] for e in events] == ["store", "send"]
    assert events[0][1:] == ("eip155:84532", "0x" + "2" * 40, "mta-surge-sepolia-1")
    assert events[1][2] == str(sandy_e2e.SANDY_VALUE)


def test_nothing_is_posted_if_the_evidence_cant_be_stored(live_report, monkeypatch):
    import _store
    path, events, tmp = live_report
    def down(*a):
        raise EnvironmentError("Supabase is down")
    monkeypatch.setattr(_store, "save_evidence", down)
    with pytest.raises(EnvironmentError):
        report.report(path, rpc="x", private_key="0xkey", evidence_dir=str(tmp / "ev"))
    assert events == []


def test_a_live_chain_never_uses_the_anvil_key(live_report, monkeypatch):
    path, events, tmp = live_report
    monkeypatch.delenv("REPORTER_PK", raising=False)
    with pytest.raises(report.ReportError, match="REPORTER_PK"):
        report.report(path, rpc="x", evidence_dir=str(tmp / "ev"))
    with pytest.raises(report.ReportError, match="REPORTER_PK"):
        monitor._send("0x" + "1" * 40, "startReview()", None, "x")


def test_live_passes_update_the_site_and_warn_if_they_cant(monkeypatch):
    import _bonds as bonds
    import _triggers as triggers
    rec = {"deal_id": "d", "chain_id": 84532, "bond": "0x" + "1" * 40, "trigger": "0x" + "2" * 40}
    seen = []
    monkeypatch.setattr(triggers, "refresh_trigger", lambda n, a: seen.append(("trigger", n)))
    monkeypatch.setattr(bonds, "find_by_address", lambda n, a: {"id": 1})
    monkeypatch.setattr(bonds, "refresh_status", lambda row: seen.append(("bond", row["id"])))
    log = []
    monitor._sync_site(rec, log)
    assert seen == [("trigger", "eip155:84532"), ("bond", 1)] and log == []

    def down(*a):
        raise EnvironmentError("no Supabase")
    monkeypatch.setattr(triggers, "refresh_trigger", down)
    monitor._sync_site(rec, log)
    assert log[0]["level"] == "warn" and "couldn't update the site" in log[0]["message"]

    monitor._sync_site({**rec, "chain_id": 31337}, log := [])     # local chains have no site rows
    assert log == []

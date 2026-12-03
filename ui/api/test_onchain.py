"""Tests for _onchain.py (RPC stubbed). Run: pytest ui/api/test_onchain.py"""
import base64, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import pytest
import _onchain as oc

BASE = "eip155:8453"
BOND = "0x" + "ab" * 20
OURS = oc.EVM_COMPANY_DEFAULT


def word(n: int) -> str:
    return n.to_bytes(32, "big").hex()


def abi_string(s: str) -> str:
    b = s.encode()
    return "0x" + word(32) + word(len(b)) + b.ljust((len(b) + 31) // 32 * 32, b"\0").hex()


def abi_addr(a: str) -> str:
    return "0x" + "00" * 12 + a[2:].lower()


@pytest.fixture
def rpc(monkeypatch):
    """answers[(method, selector-or-None)] = result"""
    answers = {}
    calls = []

    def fake(url, method, params):
        calls.append((url, method, params))
        key = (method, params[0]["data"] if method == "eth_call" else None)
        if key not in answers:
            raise AssertionError(f"unexpected RPC {key}")
        val = answers[key]
        if isinstance(val, Exception):
            raise val
        return val

    monkeypatch.setattr(oc, "_rpc", fake)
    monkeypatch.delenv("VERCEL", raising=False)
    return answers, calls


def evm_bond(answers, deal="42", company=OURS, trigger="0x" + "cd" * 20):
    answers[("eth_getCode", None)] = "0x6080"
    answers[("eth_call", oc.SEL_DEAL_ID)] = abi_string(deal)
    answers[("eth_call", oc.SEL_COMPANY_WALLET)] = abi_addr(company)
    answers[("eth_call", oc.SEL_TRIGGER)] = abi_addr(trigger)


def test_evm_bond_facts_come_from_chain(rpc):
    answers, calls = rpc
    evm_bond(answers)
    f = oc.verify_bond(BASE, BOND)
    assert (f.deal_id, f.trigger, f.environment) == ("42", "0x" + "cd" * 20, "mainnet")
    assert calls[0][0] == "https://mainnet.base.org"


def test_evm_company_wallet_case_insensitive(rpc):
    answers, _ = rpc
    evm_bond(answers, company=OURS.lower())
    assert oc.verify_bond(BASE, BOND).deal_id == "42"


def test_evm_foreign_company_wallet_rejected(rpc):
    answers, _ = rpc
    evm_bond(answers, company="0x" + "11" * 20)
    with pytest.raises(oc.NotVerified, match="company wallet"):
        oc.verify_bond(BASE, BOND)


def test_evm_no_code_rejected(rpc):
    answers, _ = rpc
    answers[("eth_getCode", None)] = "0x"
    with pytest.raises(oc.NotVerified, match="no contract"):
        oc.verify_bond(BASE, BOND)


def test_evm_non_catbond_rejected(rpc):
    answers, _ = rpc
    answers[("eth_getCode", None)] = "0x6080"
    answers[("eth_call", oc.SEL_DEAL_ID)] = "0x"
    with pytest.raises(oc.NotVerified, match="CatBond"):
        oc.verify_bond(BASE, BOND)


def test_rpc_override_env(rpc, monkeypatch):
    answers, calls = rpc
    monkeypatch.setenv("RPC_URL_BASE", "https://private.example/rpc")
    evm_bond(answers)
    oc.verify_bond(BASE, BOND)
    assert calls[0][0] == "https://private.example/rpc"


def test_unknown_network_rejected(rpc):
    with pytest.raises(oc.NotVerified, match="isn't a network"):
        oc.verify_bond("eip155:1", BOND)


def test_local_networks_refused_on_vercel(rpc, monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    with pytest.raises(oc.NotVerified, match="local"):
        oc.verify_bond("eip155:31337:abcdef0123456789", BOND)


def test_solana_mainnet_unconfigured_is_unavailable(rpc, monkeypatch):
    monkeypatch.delenv("RPC_URL_SOLANA_MAINNET", raising=False)
    with pytest.raises(oc.VerifyUnavailable):
        oc.verify_bond(oc.SOLANA_MAINNET, "3NZfT7djNzHNGtT6AVU8uxpGp2bcncpeQupyFbJtCo1X")


# ── Solana ────────────────────────────────────────────────────────────────────

B58 = oc._B58


def b58decode(s: str) -> bytes:
    n = 0
    for ch in s:
        n = n * 58 + B58.index(ch)
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return b"\0" * (len(s) - len(s.lstrip("1"))) + raw


def solana_bond_data(company: str, trigger: str, deal: str, seller="Acme") -> bytes:
    pk = lambda s: b58decode(s).rjust(32, b"\0")
    d = oc.BOND_DISCRIMINATOR
    d += b"\1" * 32 + b"\2" * 32 + b"\3" * 32   # bond_id, payer, sponsor
    d += pk(company) + pk(trigger)
    d += b"\0" * 16 + b"\4" * 32 + b"\5" * 32 + b"\0" * 2 + b"\0" * 40
    for s in (seller, deal):
        d += len(s.encode()).to_bytes(4, "little") + s.encode()
    return d + b"\0" * 300   # rest of the account (exposure, lifecycle, ...)


DEVNET_COMPANY = "F6F5PTTi3pg4pNpfF4cFnDbSckgbxsvFQzJ6WSGJn6Lh"
DEVNET_TRIGGER = "7hsCgMrHkfY1Mw6pu2zPPK4L9RQMbm8vFG9hLZUXJz44"
SOL_BOND = "3NZfT7djNzHNGtT6AVU8uxpGp2bcncpeQupyFbJtCo1X"


def test_b58_roundtrip():
    for s in (DEVNET_COMPANY, DEVNET_TRIGGER, oc.CAT_BOND_PROGRAM_ID):
        assert oc.b58encode(b58decode(s)) == s


def solana_answer(answers, data: bytes, owner=oc.CAT_BOND_PROGRAM_ID):
    answers[("getAccountInfo", None)] = {"value": {"owner": owner, "data": [base64.b64encode(data).decode(), "base64"]}}


def test_solana_bond_facts_come_from_chain(rpc):
    answers, _ = rpc
    solana_answer(answers, solana_bond_data(DEVNET_COMPANY, DEVNET_TRIGGER, "17"))
    f = oc.verify_bond(oc.SOLANA_DEVNET, SOL_BOND)
    assert (f.deal_id, f.trigger, f.company_wallet, f.environment) == ("17", DEVNET_TRIGGER, DEVNET_COMPANY, "testnet")


def test_solana_wrong_owner_rejected(rpc):
    answers, _ = rpc
    solana_answer(answers, solana_bond_data(DEVNET_COMPANY, DEVNET_TRIGGER, "17"), owner="11111111111111111111111111111111")
    with pytest.raises(oc.NotVerified, match="cat_bond program"):
        oc.verify_bond(oc.SOLANA_DEVNET, SOL_BOND)


def test_solana_wrong_discriminator_rejected(rpc):
    answers, _ = rpc
    data = b"\0" * 8 + solana_bond_data(DEVNET_COMPANY, DEVNET_TRIGGER, "17")[8:]
    solana_answer(answers, data)
    with pytest.raises(oc.NotVerified, match="isn't a cat_bond Bond"):
        oc.verify_bond(oc.SOLANA_DEVNET, SOL_BOND)


def test_solana_foreign_company_rejected(rpc):
    answers, _ = rpc
    solana_answer(answers, solana_bond_data(DEVNET_TRIGGER, DEVNET_TRIGGER, "17"))
    with pytest.raises(oc.NotVerified, match="company wallet"):
        oc.verify_bond(oc.SOLANA_DEVNET, SOL_BOND)


def test_solana_missing_account_rejected(rpc):
    answers, _ = rpc
    answers[("getAccountInfo", None)] = {"value": None}
    with pytest.raises(oc.NotVerified, match="no account"):
        oc.verify_bond(oc.SOLANA_DEVNET, SOL_BOND)


def test_rpc_failure_is_unavailable_not_a_rejection(rpc):
    answers, _ = rpc
    answers[("eth_getCode", None)] = oc.VerifyUnavailable("down")
    with pytest.raises(oc.VerifyUnavailable):
        oc.verify_bond(BASE, BOND)


def test_evm_revert_means_not_a_catbond(rpc):
    answers, _ = rpc
    answers[("eth_getCode", None)] = "0x6080"
    answers[("eth_call", oc.SEL_DEAL_ID)] = oc.VerifyUnavailable("RPC error: execution reverted")
    with pytest.raises(oc.NotVerified, match="CatBond"):
        oc.verify_bond(BASE, BOND)

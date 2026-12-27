"""
On-chain verification for the bond API's write routes.

The browser can't be trusted to say "a bond lives at this address", so before
/api/bonds/link or /api/bonds/reconcile writes a contract address onto a row,
the server reads the bond from the chain itself and checks:

  1. something we recognise lives there
       EVM:    contract code exists and answers CatBond's getters
       Solana: the account is owned by the cat_bond program and carries the
               Bond discriminator
  2. its company wallet is RHODEX's for that network, so a bond someone else
     deployed with their own company wallet can't be listed as ours
  3. the facts the row stores come from the chain, not the request:
     dealId (which draft row it belongs to), trigger address, environment

Pure stdlib + requests (already a dependency). Library module: the leading
underscore keeps Vercel from serving it as an endpoint.

Env (all optional; defaults are public endpoints / public addresses):
    RPC_URL_BASE, RPC_URL_BASE_SEPOLIA, RPC_URL_SOLANA_DEVNET, RPC_URL_SOLANA_MAINNET,
    RPC_URL_ANVIL, RPC_URL_SOLANA_LOCAL
    COMPANY_WALLET_EVM, COMPANY_WALLET_SOLANA_DEVNET, COMPANY_WALLET_SOLANA_MAINNET
Server-side RPC URLs are separate from the browser's VITE_BASE_RPC_URL, so a
private, unrestricted key can live here.
"""

import base64
import hashlib
import os
from dataclasses import dataclass

import requests

CAT_BOND_PROGRAM_ID = "3UQzswu1vGu8DoGAttWtWRm3zFvCSvreoG7HDohTqxAj"
BOND_DISCRIMINATOR = hashlib.sha256(b"account:Bond").digest()[:8]

# CatBond getters (cast sig "<name>()")
SEL_DEAL_ID        = "0xba464048"
SEL_COMPANY_WALLET = "0x1ec32d15"
SEL_TRIGGER        = "0x7fec8d38"
SEL_STATUS         = "0x200d2ed2"

# CatBond.Status, in declaration order
BOND_STATUSES = ("funding", "subscription", "active", "matured", "triggered", "in_review")   # CatBond.Status order; in_review is DEAL 011 only

EVM_COMPANY_DEFAULT = "0xE1ea925Bc3Ef4706ca6a22E72FC83828098377B9"
SOLANA_DEVNET = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"
SOLANA_MAINNET = "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp"


class NotVerified(ValueError):
    """The chain says no: nothing there, not a RHODEX bond, or facts don't match."""


class VerifyUnavailable(RuntimeError):
    """Couldn't ask the chain (RPC down / unsupported network). Nothing was written."""


@dataclass
class BondFacts:
    network: str
    environment: str
    deal_id: str
    trigger: str
    company_wallet: str


# ── networks ─────────────────────────────────────────────────────────────────

def _network(network: str) -> dict:
    env = os.environ.get
    known = {
        "eip155:8453": dict(family="evm", environment="mainnet",
                            rpc=env("RPC_URL_BASE") or "https://mainnet.base.org",
                            company=env("COMPANY_WALLET_EVM") or EVM_COMPANY_DEFAULT),
        "eip155:84532": dict(family="evm", environment="testnet",
                             rpc=env("RPC_URL_BASE_SEPOLIA") or "https://sepolia.base.org",
                             company=env("COMPANY_WALLET_EVM") or EVM_COMPANY_DEFAULT),
        SOLANA_DEVNET: dict(family="solana", environment="testnet",
                            rpc=env("RPC_URL_SOLANA_DEVNET") or "https://api.devnet.solana.com",
                            company=env("COMPANY_WALLET_SOLANA_DEVNET") or "F6F5PTTi3pg4pNpfF4cFnDbSckgbxsvFQzJ6WSGJn6Lh"),
        SOLANA_MAINNET: dict(family="solana", environment="mainnet",
                             rpc=env("RPC_URL_SOLANA_MAINNET"),
                             company=env("COMPANY_WALLET_SOLANA_MAINNET")),
    }
    if network in known:
        cfg = known[network]
        if not cfg["rpc"] or not cfg["company"]:
            raise VerifyUnavailable(f"{network} isn't configured on the server yet")
        return cfg

    # Local chains carry a per-run suffix. Never accepted on Vercel: there is
    # no anvil/validator there, and a public site shouldn't list local deals.
    is_local = network.startswith("eip155:31337:") or (
        network.startswith("solana:") and network not in known)
    if is_local:
        if os.environ.get("VERCEL"):
            raise NotVerified("local networks aren't accepted on the deployed API")
        if network.startswith("eip155:"):
            return dict(family="evm", environment="local",
                        rpc=env("RPC_URL_ANVIL") or "http://127.0.0.1:8545",
                        company=env("COMPANY_WALLET_EVM") or EVM_COMPANY_DEFAULT)
        # Localnet's company wallet is regenerated every run, so don't pin it.
        return dict(family="solana", environment="local",
                    rpc=env("RPC_URL_SOLANA_LOCAL") or "http://127.0.0.1:8899", company=None)

    raise NotVerified(f"{network} isn't a network RHODEX bonds are posted on")


def _rpc(url: str, method: str, params: list):
    try:
        resp = requests.post(url, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                             timeout=10)
        resp.raise_for_status()
        body = resp.json()
    except (requests.RequestException, ValueError) as e:
        raise VerifyUnavailable(f"couldn't reach the chain to verify the bond ({e.__class__.__name__})") from e
    if body.get("error"):
        raise VerifyUnavailable(f"RPC error: {body['error'].get('message', body['error'])}")
    return body.get("result")


# ── EVM ───────────────────────────────────────────────────────────────────────

def _hex_bytes(h: str) -> bytes:
    return bytes.fromhex(h[2:] if h.startswith("0x") else h)


def _abi_address(h: str) -> str:
    raw = _hex_bytes(h)
    if len(raw) < 32:
        raise NotVerified("contract didn't answer like a CatBond")
    return "0x" + raw[12:32].hex()


def _abi_string(h: str) -> str:
    raw = _hex_bytes(h)
    if len(raw) < 64:
        raise NotVerified("contract didn't answer like a CatBond")
    offset = int.from_bytes(raw[0:32], "big")
    length = int.from_bytes(raw[offset:offset + 32], "big")
    return raw[offset + 32: offset + 32 + length].decode("utf-8", errors="replace")


def _verify_evm(cfg: dict, address: str) -> tuple[str, str, str]:
    if not (address.startswith("0x") and len(address) == 42):
        raise NotVerified("not an EVM address")
    code = _rpc(cfg["rpc"], "eth_getCode", [address, "latest"])
    if not code or code in ("0x", "0x0"):
        raise NotVerified("no contract at that address on this network")

    def call(sel):
        try:
            out = _rpc(cfg["rpc"], "eth_call", [{"to": address, "data": sel}, "latest"])
        except VerifyUnavailable as e:
            # A revert is the chain answering "no such getter": not a CatBond.
            if "revert" in str(e).lower():
                raise NotVerified("contract didn't answer like a CatBond") from e
            raise
        if not out or out == "0x":
            raise NotVerified("contract didn't answer like a CatBond")
        return out

    return _abi_string(call(SEL_DEAL_ID)), _abi_address(call(SEL_TRIGGER)), _abi_address(call(SEL_COMPANY_WALLET))


# ── Solana ────────────────────────────────────────────────────────────────────

_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def b58encode(raw: bytes) -> str:
    n = int.from_bytes(raw, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = _B58[r] + out
    return "1" * (len(raw) - len(raw.lstrip(b"\0"))) + out


# Bond account layout (DEAL001/programs/cat_bond/src/state.rs), after the
# 8-byte discriminator: bond_id, payer, sponsor, company_wallet, trigger (32 each),
# threshold u128, mint, vault (32 each), coupon u16, five u64/i64, then
# seller_name and deal_id as borsh strings (u32 LE length + bytes).
_OFF_COMPANY = 8 + 32 * 3
_OFF_TRIGGER = _OFF_COMPANY + 32
_OFF_STRINGS = 8 + 32 * 5 + 16 + 32 * 2 + 2 + 8 * 5


def _borsh_string(data: bytes, off: int) -> tuple[str, int]:
    n = int.from_bytes(data[off:off + 4], "little")
    if off + 4 + n > len(data):
        raise NotVerified("bond account data is malformed")
    return data[off + 4: off + 4 + n].decode("utf-8", errors="replace"), off + 4 + n


def parse_solana_bond(data: bytes) -> tuple[str, str, str]:
    """(deal_id, trigger, company_wallet) from raw Bond account data."""
    if len(data) < _OFF_STRINGS + 8 or data[:8] != BOND_DISCRIMINATOR:
        raise NotVerified("that account isn't a cat_bond Bond")
    company = b58encode(data[_OFF_COMPANY:_OFF_COMPANY + 32])
    trigger = b58encode(data[_OFF_TRIGGER:_OFF_TRIGGER + 32])
    _seller, off = _borsh_string(data, _OFF_STRINGS)
    deal_id, _ = _borsh_string(data, off)
    return deal_id, trigger, company


def _verify_solana(cfg: dict, address: str) -> tuple[str, str, str]:
    if address.startswith("0x") or not 32 <= len(address) <= 44:
        raise NotVerified("not a Solana address")
    result = _rpc(cfg["rpc"], "getAccountInfo", [address, {"encoding": "base64", "commitment": "confirmed"}])
    acct = (result or {}).get("value")
    if not acct:
        raise NotVerified("no account at that address on this network")
    if acct.get("owner") != CAT_BOND_PROGRAM_ID:
        raise NotVerified("that account isn't owned by the cat_bond program")
    return parse_solana_bond(base64.b64decode(acct["data"][0]))


# ── entry point ──────────────────────────────────────────────────────────────

def verify_bond(network: str, contract_address: str) -> BondFacts:
    """Read the bond from the chain. Raises NotVerified or VerifyUnavailable."""
    if not network or not contract_address:
        raise NotVerified("network and contractAddress are required")
    cfg = _network(network)
    verify = _verify_evm if cfg["family"] == "evm" else _verify_solana
    deal_id, trigger, company = verify(cfg, contract_address)
    expected = cfg["company"]
    # EVM addresses compare case-insensitively (checksum casing); base58 doesn't.
    same = (company.lower() == expected.lower()) if cfg["family"] == "evm" else (company == expected)
    if expected and not same:
        raise NotVerified("that bond's company wallet isn't RHODEX's, so it can't be listed")
    return BondFacts(network=network, environment=cfg["environment"], deal_id=deal_id,
                     trigger=trigger, company_wallet=company)


# ── triggers ─────────────────────────────────────────────────────────────────
# TriggerBase getters (DEAL 000/src/catbond/TriggerBase.sol), cast sig "<name>()"
SEL_PRODUCT_CONFIG = "0x5c02a057"
SEL_OWNER          = "0x8da5cb5b"
SEL_REPORTER       = "0x010ec441"
SEL_REPORT_COUNT   = "0x185c6f84"
SEL_LATEST_REPORT  = "0x6af6eeed"


@dataclass
class TriggerFacts:
    network: str
    address: str
    environment: str
    owner: str
    reporter: str
    product_id: str
    product_version: int
    value_path: str
    units: str
    max_report_age: int
    endpoint_hash: str
    report_count: int
    last_value: int | None
    last_report_at: int | None   # unix seconds


def _word(raw: bytes, i: int) -> int:
    return int.from_bytes(raw[32 * i: 32 * (i + 1)], "big")


def _string_at(raw: bytes, offset: int) -> str:
    length = int.from_bytes(raw[offset:offset + 32], "big")
    if offset + 32 + length > len(raw):
        raise NotVerified("contract didn't answer like a RHODEX trigger")
    return raw[offset + 32: offset + 32 + length].decode("utf-8", errors="replace")


def parse_product_config(h: str) -> dict:
    """productConfig() -> (string productId, uint256 version, string valuePath,
    string units, uint256 maxReportAge, bytes32 endpointHash)."""
    raw = _hex_bytes(h)
    if len(raw) < 32 * 6:
        raise NotVerified("contract didn't answer like a RHODEX trigger")
    return {
        "product_id": _string_at(raw, _word(raw, 0)),
        "product_version": _word(raw, 1),
        "value_path": _string_at(raw, _word(raw, 2)),
        "units": _string_at(raw, _word(raw, 3)),
        "max_report_age": _word(raw, 4),
        "endpoint_hash": "0x" + raw[160:192].hex(),
    }


def verify_trigger(network: str, address: str) -> TriggerFacts:
    """Read a trigger from the chain. Only RHODEX triggers pass: it must answer
    TriggerBase's getters, and our company wallet must be both its reporter
    (that wallet keeps it fresh) and its owner (only the owner can change the
    reporter, so nobody else can swap it after it's saved). EVM only for now; Solana triggers come with the
    Solana launch. Raises NotVerified or VerifyUnavailable."""
    if not network or not address:
        raise NotVerified("network and address are required")
    cfg = _network(network)
    if cfg["family"] != "evm":
        raise NotVerified("only EVM triggers can be registered for now")
    if not (address.startswith("0x") and len(address) == 42):
        raise NotVerified("not an EVM address")
    code = _rpc(cfg["rpc"], "eth_getCode", [address, "latest"])
    if not code or code in ("0x", "0x0"):
        raise NotVerified("no contract at that address on this network")

    def call(sel):
        try:
            out = _rpc(cfg["rpc"], "eth_call", [{"to": address, "data": sel}, "latest"])
        except VerifyUnavailable as e:
            if "revert" in str(e).lower():
                raise NotVerified("contract didn't answer like a RHODEX trigger") from e
            raise
        if not out or out == "0x":
            raise NotVerified("contract didn't answer like a RHODEX trigger")
        return out

    product = parse_product_config(call(SEL_PRODUCT_CONFIG))
    owner, reporter = _abi_address(call(SEL_OWNER)), _abi_address(call(SEL_REPORTER))
    if cfg["company"] and reporter.lower() != cfg["company"].lower():
        raise NotVerified("that trigger's reporter isn't the RHODEX company wallet, so we can't keep it fresh")
    if cfg["company"] and owner.lower() != cfg["company"].lower():
        raise NotVerified("that trigger isn't owned by the RHODEX company wallet")
    count = int(call(SEL_REPORT_COUNT), 16)
    last_value = last_at = None
    if count:
        report = _hex_bytes(call(SEL_LATEST_REPORT))   # (value, reportedAt, reporter, monitorRef)
        last_value, last_at = _word(report, 0), _word(report, 1)
    return TriggerFacts(network=network, address=address, environment=cfg["environment"], owner=owner, reporter=reporter,
                        report_count=count, last_value=last_value, last_report_at=last_at, **product)


# ── bond lifecycle status ────────────────────────────────────────────────────

def read_bond_status(network: str, address: str) -> str:
    """CatBond.status() as a name: funding / subscription / active / matured /
    triggered. EVM only. Raises NotVerified or VerifyUnavailable."""
    cfg = _network(network)
    if cfg["family"] != "evm":
        raise NotVerified("bond status can only be read for EVM bonds for now")
    if not (address.startswith("0x") and len(address) == 42):
        raise NotVerified("not an EVM address")
    try:
        out = _rpc(cfg["rpc"], "eth_call", [{"to": address, "data": SEL_STATUS}, "latest"])
    except VerifyUnavailable as e:
        if "revert" in str(e).lower():
            raise NotVerified("contract didn't answer like a CatBond") from e
        raise
    if not out or out == "0x":
        raise NotVerified("contract didn't answer like a CatBond")
    code = int(out, 16)
    if code >= len(BOND_STATUSES):
        raise NotVerified(f"unknown bond status {code}")
    return BOND_STATUSES[code]

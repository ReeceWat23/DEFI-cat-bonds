"""Deploy one DEAL 011 (API-based) bond from a deal file.

A deal file names the trigger spec and pins its hash, then gives the money
terms (who, how much, how long). This script:

  1. Validates the spec as a new deal and checks its hash matches the pin, so
     only the spec that was reviewed can be deployed.
  2. Works out every constructor value: the trigger's valuePath is the spec
     hash, the bond's threshold is 1e9, max_report_age and review_window_days
     become seconds.
  3. Runs script/DeployDeal.s.sol with those values.
  4. Reads every value back from the chain and stops if one differs. A
     receipt proves a transaction happened, not that it set what we meant.
  5. Writes deployments/<chain id>/<deal id>.json, which the reporter reads.

  6. On a live chain, lists it on the site: registers the trigger and creates
     the bond's record, reading both back from the chain as the API does.

Usage (from the repo root, with anvil running on 127.0.0.1:8545):
    python3 "DEAL 011/deploy.py" "DEAL 011/deals/mta-demo.local.json"
    python3 "DEAL 011/deploy.py" <deal.json> --check     # validate and print, no chain

Base Sepolia (84532) needs more, all checked before anything is sent:
    DEPLOYER_PK=0x... python3 "DEAL 011/deploy.py" "DEAL 011/deals/mta-surge.base-sepolia.json" --yes
  - the deal's "chain_id" picks the chain (RPC_URL_BASE_SEPOLIA, else the public
    endpoint); an --rpc on any other chain is refused before anything is sent
  - the spec must be approved in the dashboard (trigger_specs.status = approved)
  - company and reporter must be the RHODEX company wallet, or the site won't list it
  - a real token, a "listing" block, and a deal_id that isn't just digits
  - --yes, since it spends gas and can't be undone
    python3 "DEAL 011/deploy.py" --list "DEAL 011/deployments/84532/<deal>.json"   # retry the listing only

Base mainnet isn't allowed yet.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from decimal import Decimal, InvalidOperation

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "ui", "api"))
import _spec  # noqa: E402

THRESHOLD = 10**9                     # 1.0 as a 1e9 ratio: every DEAL 011 bond
UNITS = "ratio_1e9"                   # set by ApiTrigger
DAY = 86_400
ALLOWED_CHAINS = {31337: "local anvil", 84532: "Base Sepolia"}
LOCAL_CHAIN = 31337
NETWORKS = {84532: "eip155:84532"}            # the site's name for each live chain
# Where a deal that names its chain goes when --rpc isn't given.
CHAIN_RPCS = {84532: ("RPC_URL_BASE_SEPOLIA", "https://sepolia.base.org")}
DEFAULT_RPC = "http://127.0.0.1:8545"
# Anvil's first default account. Only ever used on chain 31337.
ANVIL_PK = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"

_ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}")
_DEAL_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
_FIELDS = {
    "deal_id", "spec", "spec_hash", "seller_name", "sponsor", "company", "reporter",
    "token", "token_decimals", "coupon_bps", "coverage", "min_investment",
    "subscription_days", "term_days", "exposure", "local_fund", "local_fund_amount", "listing",
    "chain_id",
}
_REQUIRED = {
    "deal_id", "spec", "spec_hash", "seller_name", "sponsor", "company",
    "coupon_bps", "coverage", "min_investment", "subscription_days", "term_days",
}
# Set by this script; never inherited from the caller's shell.
_ENV_KEYS = {
    "SPONSOR", "COMPANY", "REPORTER", "TOKEN", "COUPON_BPS", "COVERAGE", "MIN_INVEST",
    "SUB_DURATION", "TERM_DURATION", "REVIEW_WINDOW", "SELLER_NAME", "DEAL_ID",
    "SPEC_HASH", "PRODUCT_ID", "PRODUCT_VERSION", "MAX_REPORT_AGE", "ENDPOINT",
    "EXPOSURE_REGIONS", "EXPOSURE_PCTS", "LOCAL_FUND", "LOCAL_FUND_AMOUNT",
}


class DealError(ValueError):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


# ── reading and checking a deal file ─────────────────────────────────────────

def load(deal_path: str) -> tuple[dict, dict]:
    """(deal, spec). The spec path in the deal file is relative to the deal file."""
    with open(deal_path) as f:
        deal = json.load(f)
    if not isinstance(deal, dict) or not isinstance(deal.get("spec"), str):
        raise DealError(["deal file must be an object with a \"spec\" path"])
    spec_path = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(deal_path)), deal["spec"]))
    with open(spec_path) as f:
        spec = _spec.parse(f.read())
    return deal, spec


def _whole(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _seconds(days) -> int | None:
    """Days as whole seconds, or None if it isn't a positive number that lands on a second."""
    if isinstance(days, bool) or not isinstance(days, (int, float, str)):
        return None
    try:
        s = Decimal(str(days)) * DAY
    except InvalidOperation:
        return None
    return int(s) if s > 0 and s == s.to_integral_value() else None


def check(deal: dict, spec: dict) -> list[str]:
    """Every problem with the deal, as readable text. Empty means it can deploy."""
    errors = [f"spec: {e}" for e in _spec.validate(spec, new_deal=True)]
    unknown = set(deal) - _FIELDS
    if unknown:
        errors.append(f"unknown fields: {', '.join(sorted(unknown))}")
    missing = _REQUIRED - set(deal)
    if missing:
        errors.append(f"missing fields: {', '.join(sorted(missing))}")
        return errors

    if not errors:
        actual = _spec.spec_hash(spec)
        if deal["spec_hash"] != actual:
            errors.append(f"spec_hash: the deal pins {deal['spec_hash']!r} but the spec hashes to {actual!r}. "
                          "The spec changed since it was pinned; review it and update the pin")

    if not (isinstance(deal["deal_id"], str) and _DEAL_ID.fullmatch(deal["deal_id"])):
        errors.append("deal_id: lowercase letters, digits and dashes, up to 64")
    if not (isinstance(deal["seller_name"], str) and 0 < len(deal["seller_name"]) <= 80):
        errors.append("seller_name: 1 to 80 characters")
    for k in ("sponsor", "company", "reporter", "token"):
        v = deal.get(k)
        if v is not None and not (isinstance(v, str) and _ADDRESS.fullmatch(v)):
            errors.append(f"{k}: not an address")
    if isinstance(deal["sponsor"], str) and deal["sponsor"].lower() == str(deal["company"]).lower():
        errors.append("sponsor and company must be different wallets")

    if "chain_id" in deal and deal["chain_id"] not in ALLOWED_CHAINS:
        errors.append(f"chain_id: one of {sorted(ALLOWED_CHAINS)}")
    decimals = deal.get("token_decimals", 6)
    if not (_whole(decimals) and 0 <= decimals <= 18):
        errors.append("token_decimals: whole number 0 to 18")
    if not (_whole(deal["coupon_bps"]) and 1 <= deal["coupon_bps"] <= 10_000):
        errors.append("coupon_bps: whole number 1 to 10000")
    for k in ("coverage", "min_investment"):
        if not (_whole(deal[k]) and deal[k] > 0):
            errors.append(f"{k}: whole tokens, above 0")
    if _whole(deal["coverage"]) and _whole(deal["min_investment"]) and deal["min_investment"] > deal["coverage"]:
        errors.append("min_investment: can't be more than coverage")
    for k in ("subscription_days", "term_days"):
        if _seconds(deal[k]) is None:
            errors.append(f"{k}: a positive number of days that lands on a whole second")

    exposure = deal.get("exposure", [])
    if not isinstance(exposure, list) or not all(
            isinstance(e, dict) and set(e) == {"region", "pct"}
            and isinstance(e["region"], str) and e["region"] and "," not in e["region"]
            and _whole(e["pct"]) and 0 <= e["pct"] <= 100 for e in exposure):
        errors.append("exposure: a list of {region, pct}, pct 0 to 100, no commas in region")
    elif sum(e["pct"] for e in exposure) > 100:
        errors.append("exposure: percentages add up to more than 100")

    if deal.get("token") is not None and ("local_fund" in deal or "local_fund_amount" in deal):
        errors.append("local_fund only applies when token is null (a local test token)")
    fund = deal.get("local_fund", [])
    if not (isinstance(fund, list) and all(isinstance(a, str) and _ADDRESS.fullmatch(a) for a in fund)):
        errors.append("local_fund: a list of addresses")
    if "local_fund_amount" in deal and not (_whole(deal["local_fund_amount"]) and deal["local_fund_amount"] >= 0):
        errors.append("local_fund_amount: whole tokens")
    return errors


def plan(deal: dict, spec: dict) -> dict:
    """Everything the deploy sets, keyed by the script's environment names.
    Raises DealError if the deal can't deploy."""
    errors = check(deal, spec)
    if errors:
        raise DealError(errors)
    product = _spec.get_product(spec["product"]["id"], spec["product"]["version"])
    unit = 10 ** deal.get("token_decimals", 6)
    env = {
        "SPONSOR": deal["sponsor"],
        "COMPANY": deal["company"],
        "REPORTER": deal.get("reporter") or deal["company"],
        "COUPON_BPS": str(deal["coupon_bps"]),
        "COVERAGE": str(deal["coverage"] * unit),
        "MIN_INVEST": str(deal["min_investment"] * unit),
        "SUB_DURATION": str(_seconds(deal["subscription_days"])),
        "TERM_DURATION": str(_seconds(deal["term_days"])),
        "REVIEW_WINDOW": str(spec["rules"]["review_window_days"] * DAY),
        "SELLER_NAME": deal["seller_name"],
        "DEAL_ID": deal["deal_id"],
        "SPEC_HASH": _spec.spec_hash(spec),
        "PRODUCT_ID": product["product_id"],
        "PRODUCT_VERSION": str(product["version"]),
        "MAX_REPORT_AGE": str(product["max_report_age"] * DAY),   # product files count days
        "ENDPOINT": product["source_url"],
    }
    if deal.get("token"):
        env["TOKEN"] = deal["token"]
    else:
        if deal.get("local_fund"):
            env["LOCAL_FUND"] = ",".join(deal["local_fund"])
        env["LOCAL_FUND_AMOUNT"] = str(deal.get("local_fund_amount", 0) * unit)
    exposure = deal.get("exposure", [])
    if exposure:
        env["EXPOSURE_REGIONS"] = ",".join(e["region"] for e in exposure)
        env["EXPOSURE_PCTS"] = ",".join(str(e["pct"]) for e in exposure)
    return env


def company_wallet() -> str:
    import _onchain
    return os.environ.get("COMPANY_WALLET_EVM") or _onchain.EVM_COMPANY_DEFAULT


def check_live(deal: dict, spec: dict, spec_status=None) -> list[str]:
    """What a live chain needs on top of check(). spec_status(hash) -> draft /
    approved / rejected / None; defaults to the dashboard's trigger_specs."""
    errors = []
    company = company_wallet()
    if not deal.get("token"):
        errors.append("token: a live chain needs a real token address (on Base Sepolia: RDX "
                      "0xFF1B1F6CAF27C50e51f88D59477B6ac985aba643, or USDC "
                      "0x036CbD53842c5426634e7929541eC2318f3dCF7e)")
    for k in ("company", "reporter"):
        if str(deal.get(k) or deal["company"]).lower() != company.lower():
            errors.append(f"{k}: must be the RHODEX company wallet {company}; the site only lists bonds "
                          "and triggers that wallet owns and reports to")
    if str(deal["deal_id"]).isdigit():
        errors.append("deal_id: not just digits on a live chain; the site would read it as an existing record's id")
    listing = deal.get("listing")
    if not (isinstance(listing, dict) and set(listing) <= {"cedant", "description"}
            and all(isinstance(listing.get(k), str) and listing[k].strip() for k in ("cedant", "description"))):
        errors.append("listing: {\"cedant\": ..., \"description\": ...} for the bond page")
    if not errors:
        if spec_status is None:
            import _store
            spec_status = _store.spec_status
        status = spec_status(_spec.spec_hash(spec))
        if status != "approved":
            errors.append(f"spec: it is {status or 'not saved'} in the dashboard; a person must approve "
                          "these exact terms before they go on a live chain")
    return errors


# ── the chain ────────────────────────────────────────────────────────────────

def _redact(args, text: str = "") -> tuple[str, str]:
    """The command line and output with every private key blanked. Foundry only
    takes keys as arguments, and error messages end up in logs (public ones on
    GitHub Actions for a public repo), so a key must never be printed."""
    keys = [args[i + 1] for i, a in enumerate(args[:-1]) if a == "--private-key"]
    shown = " ".join("<private key>" if a in keys else a for a in args)
    for k in keys:
        bare = k[2:] if k.lower().startswith("0x") else k
        text = re.sub(re.escape(bare), "<private key>", text, flags=re.IGNORECASE)
    return shown, text


def _cast(*args: str, rpc: str | None = None) -> str:
    cmd = ["cast", *args] + (["--rpc-url", rpc] if rpc else [])
    out = subprocess.run(cmd, capture_output=True, text=True)
    if out.returncode != 0:
        shown, err = _redact(list(args), out.stderr.strip())
        raise RuntimeError(f"cast {shown} failed: {err}")
    return out.stdout.strip()


def call(address: str, signature: str, rpc: str) -> list:
    return json.loads(_cast("call", address, signature, "--json", rpc=rpc))


def chain_id(rpc: str) -> int:
    return int(_cast("chain-id", rpc=rpc))


def run_forge(env_values: dict, rpc: str, private_key: str) -> None:
    env = {k: v for k, v in os.environ.items() if k not in _ENV_KEYS}
    env.update(env_values)
    cmd = ["forge", "script", "script/DeployDeal.s.sol:DeployDeal",
           "--rpc-url", rpc, "--broadcast", "--private-key", private_key, "-v"]
    # Not check=True: CalledProcessError prints the whole command, key included.
    if subprocess.run(cmd, cwd=HERE, env=env).returncode != 0:
        raise RuntimeError(f"{_redact(cmd)[0]} failed; see forge's output above")


def created(chain: int) -> dict[str, str]:
    """Contract name -> address, from Foundry's record of the run just made."""
    path = os.path.join(HERE, "broadcast", "DeployDeal.s.sol", str(chain), "run-latest.json")
    with open(path) as f:
        txs = json.load(f)["transactions"]
    return {tx["contractName"]: tx["contractAddress"] for tx in txs if tx.get("transactionType") == "CREATE"}


def verify(bond: str, trigger: str, env: dict, rpc: str) -> list[str]:
    """Every on-chain value that differs from the plan. Empty means it matches."""
    def same(a, b):
        return str(a).lower() == str(b).lower()

    problems = []
    product_id, version, value_path, units, max_age, endpoint_hash = call(
        trigger, "productConfig()(string,uint256,string,string,uint256,bytes32)", rpc)
    want_endpoint = _cast("keccak", env["ENDPOINT"])
    checks = [
        ("trigger productId", product_id, env["PRODUCT_ID"]),
        ("trigger version", version, env["PRODUCT_VERSION"]),
        ("trigger valuePath (spec hash)", value_path, env["SPEC_HASH"]),
        ("trigger units", units, UNITS),
        ("trigger maxReportAge", max_age, env["MAX_REPORT_AGE"]),
        ("trigger endpointHash", endpoint_hash, want_endpoint),
        ("trigger owner", call(trigger, "owner()(address)", rpc)[0], env["COMPANY"]),
        ("trigger reporter", call(trigger, "reporter()(address)", rpc)[0], env["REPORTER"]),
        ("trigger reportCount", call(trigger, "reportCount()(uint256)", rpc)[0], "0"),
    ]
    for label, sig, want in [
        ("bond trigger", "trigger()(address)", trigger),
        ("bond threshold", "threshold()(uint256)", str(THRESHOLD)),
        ("bond reviewWindow", "reviewWindow()(uint256)", env["REVIEW_WINDOW"]),
        ("bond sponsor", "sponsor()(address)", env["SPONSOR"]),
        ("bond companyWallet", "companyWallet()(address)", env["COMPANY"]),
        ("bond couponRateBps", "couponRateBps()(uint16)", env["COUPON_BPS"]),
        ("bond coverageAmount", "coverageAmount()(uint256)", env["COVERAGE"]),
        ("bond minInvestment", "minInvestment()(uint256)", env["MIN_INVEST"]),
        ("bond subscriptionDuration", "subscriptionDuration()(uint256)", env["SUB_DURATION"]),
        ("bond termDuration", "termDuration()(uint256)", env["TERM_DURATION"]),
        ("bond dealId", "dealId()(string)", env["DEAL_ID"]),
        ("bond sellerName", "sellerName()(string)", env["SELLER_NAME"]),
        ("bond status (Funding)", "status()(uint8)", "0"),
    ]:
        checks.append((label, call(bond, sig, rpc)[0], want))
    if "TOKEN" in env:
        checks.append(("bond token", call(bond, "usdc()(address)", rpc)[0], env["TOKEN"]))
    for label, got, want in checks:
        if not same(got, want):
            problems.append(f"{label}: chain has {got!r}, expected {want!r}")
    return problems


def rpc_for(deal: dict) -> str:
    """The RPC for the chain a deal names; local anvil when it names none."""
    if deal.get("chain_id") in CHAIN_RPCS:
        env_key, public = CHAIN_RPCS[deal["chain_id"]]
        return os.environ.get(env_key) or public
    return DEFAULT_RPC


def deploy(deal_path: str, rpc: str = DEFAULT_RPC, private_key: str | None = None,
           out_dir: str | None = None, confirmed: bool = False) -> dict:
    """Deploy, verify and write the record. Returns the record."""
    deal, spec = load(deal_path)
    env = plan(deal, spec)

    chain = chain_id(rpc)
    if chain not in ALLOWED_CHAINS:
        raise SystemExit(f"chain {chain} isn't allowed yet; only {ALLOWED_CHAINS}")
    meant = deal.get("chain_id")
    if meant is not None and meant != chain:
        raise SystemExit(f"this deal is for {ALLOWED_CHAINS.get(meant, meant)} (chain {meant}), but "
                         f"{rpc} is {ALLOWED_CHAINS[chain]} (chain {chain}). Nothing was sent.")
    live = chain != LOCAL_CHAIN
    if live:
        problems = check_live(deal, spec)
        if problems:
            raise SystemExit(f"can't deploy to {ALLOWED_CHAINS[chain]}:\n  " + "\n  ".join(problems))
        if not confirmed:
            raise SystemExit(f"this deploys to {ALLOWED_CHAINS[chain]} and spends gas. Check the plan "
                             "(--check), then rerun with --yes")
    # DEPLOYER_PK is for live chains only: a local anvil always uses its own funded key,
    # even when the shell (or a loaded .env) carries a real deployer key.
    key = private_key or (os.environ.get("DEPLOYER_PK") if live else ANVIL_PK)
    if not key:
        raise SystemExit("set DEPLOYER_PK")

    run_forge(env, rpc, key)
    made = created(chain)
    bond, trigger = made["CatBond"], made["ApiTrigger"]
    token = env.get("TOKEN") or made["RDX"]

    problems = verify(bond, trigger, env, rpc)
    if problems:
        raise SystemExit("VERIFICATION FAILED:\n  " + "\n  ".join(problems))

    record = {
        "deal_id": deal["deal_id"],
        "chain_id": chain,
        "bond": bond,
        "trigger": trigger,
        "token": token,
        "token_decimals": deal.get("token_decimals", 6),
        "spec_hash": env["SPEC_HASH"],
        "spec": spec,                       # the exact terms, so the reporter never re-reads a file that may change
        "threshold": THRESHOLD,
        "review_window_seconds": int(env["REVIEW_WINDOW"]),
        "max_report_age_seconds": int(env["MAX_REPORT_AGE"]),
        "endpoint": env["ENDPOINT"],
        "sponsor": env["SPONSOR"],
        "company": env["COMPANY"],
        "reporter": env["REPORTER"],
        "deployed_block": int(_cast("block-number", rpc=rpc)),
        "coverage": deal["coverage"],
        "subscription_days": deal["subscription_days"],
        "term_days": deal["term_days"],
        "listing": deal.get("listing"),
    }
    out_dir = out_dir or os.path.join(HERE, "deployments", str(chain))
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{deal['deal_id']}.json")
    with open(path, "w") as f:
        json.dump(record, f, indent=2)
        f.write("\n")
    record["record_path"] = path
    if live:
        try:
            record["site"] = list_on_site(path)
        except Exception as e:     # the bond exists either way; the listing can be retried
            record["site"] = {"error": f"{e.__class__.__name__}: {e}"}
    return record


def list_on_site(record_path: str, now=None) -> dict:
    """Registers the record's trigger and bond with the site, each read from the
    chain first (the same checks the API runs). Safe to repeat."""
    import _bonds as bonds
    import _onchain as onchain
    import _triggers as triggers
    from datetime import datetime, timedelta, timezone

    with open(record_path) as f:
        record = json.load(f)
    network = NETWORKS.get(record["chain_id"])
    if not network:
        raise SystemExit(f"chain {record['chain_id']} ({ALLOWED_CHAINS.get(record['chain_id'], 'unknown')}) "
                         "isn't listed on the site; only live chains are. Deploy the deal to Base "
                         "Sepolia first, then --list the record it writes in deployments/84532/")
    trig = triggers.upsert_trigger(triggers.row_from_facts(
        onchain.verify_trigger(network, record["trigger"]), scope="deal"))
    facts = onchain.verify_bond(network, record["bond"])
    if facts.trigger.lower() != record["trigger"].lower():
        raise SystemExit(f"the bond settles on {facts.trigger}, not the record's trigger {record['trigger']}")
    triggers.require_saved(network, facts.trigger)
    start = now or datetime.now(timezone.utc)
    maturity = start + timedelta(days=float(record["subscription_days"]) + float(record["term_days"]))
    listing = record.get("listing") or {}
    result = bonds.reconcile_bond(
        network=network, environment=facts.environment, contract_address=record["bond"],
        deal_id=facts.deal_id, trigger_address=facts.trigger,
        product_id=record["spec"]["product"]["id"], product_version=record["spec"]["product"]["version"],
        cedant=listing.get("cedant", ""), description=listing.get("description", ""),
        maturity=maturity.strftime("%Y-%m-%d"), value=record["coverage"])
    return {"network": network, "trigger_status": trig.get("status"), "bond_row": result["bond"]["id"],
            "state": result["state"]}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("deal", nargs="?", help="deal file, e.g. DEAL 011/deals/mta-demo.local.json")
    ap.add_argument("--rpc", help="default: the deal's own chain (chain_id), else local anvil")
    ap.add_argument("--check", action="store_true", help="validate and print the plan; touch no chain")
    ap.add_argument("--yes", action="store_true", help="required to deploy to a live chain")
    ap.add_argument("--list", metavar="RECORD", help="only (re)list a deployed bond on the site")
    args = ap.parse_args(argv)
    if args.list:
        print(json.dumps(list_on_site(args.list), indent=2))
        return
    if not args.deal:
        ap.error("give a deal file")

    try:
        deal, spec = load(args.deal)
        env = plan(deal, spec)
    except (DealError, _spec.SpecError) as e:
        raise SystemExit("can't deploy:\n  " + "\n  ".join(e.errors))

    if args.check:
        print(json.dumps(env, indent=2))
        if "listing" in deal:          # meant for a live chain: check that too
            problems = check_live(deal, spec)
            if problems:
                raise SystemExit("\nnot ready for a live chain:\n  " + "\n  ".join(problems))
        print(f"\nOK: {deal['deal_id']} is ready to deploy (spec {env['SPEC_HASH'][:12]}…)")
        return

    record = deploy(args.deal, rpc=args.rpc or rpc_for(deal), confirmed=args.yes)
    print(f"\nVerified on chain {record['chain_id']}: every constructor value matches the plan.")
    print(f"  bond     {record['bond']}")
    print(f"  trigger  {record['trigger']}  (valuePath = spec {record['spec_hash'][:12]}…)")
    print(f"  token    {record['token']}")
    print(f"  record   {os.path.relpath(record['record_path'])}")
    site = record.get("site")
    if site and "error" in site:
        print(f"\nNot listed on the site yet: {site['error']}\nFix that, then: deploy.py --list {record['record_path']}")
    elif site:
        print(f"  site     bond row {site['bond_row']} ({site['state']}), trigger {site['trigger_status']}")


if __name__ == "__main__":
    main()

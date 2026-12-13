"""
RHODEX Bonds store — Supabase backend (moved off Bubble 2026-11-17).

Table: public.rpos  (migration: supabase/migrations/20261117000000_rpos_cleanup_snake_case.sql)
Files: private Storage bucket "rpo-documents"; rows hold the object path
       in loss_history_path / sov_path.

Talks to Supabase's REST layer (PostgREST) with plain `requests`, so no
new dependency. Server-side only: it uses the service-role / secret key,
which bypasses RLS. rpos has RLS on with no policies, so the browser
can't read it even with the publishable key. Same rule as before: the
browser never talks to the bond store directly, it goes through server.py.

Env (.env at repo root):
    SUPABASE_URL                 https://<project_ref>.supabase.co
    SUPABASE_SERVICE_ROLE_KEY    legacy service_role JWT  (or)
    SUPABASE_SECRET_KEY          new-style sb_secret_... key

Functions return plain records, and what you write is what you read back
(no read/write naming quirks).

Every row names its chain: `network` is a CAIP-2 id (networks.py) and
`environment` is 'local' | 'testnet' | 'mainnet'. Both are required on
create, and contract addresses are unique per network, not globally.

The bond id is Postgres's bigint `id`. CatBond.dealId is a string on-chain,
so callers pass str(id) to the contract. Every function here accepts the
id as either a str or an int.
"""

import os

import requests
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), "..", "..", ".env"))   # local only; Vercel injects env vars

TABLE = "rpos"
DOCUMENTS_BUCKET = "rpo-documents"

STATUS_OK        = 0
STATUS_TRIGGERED = 1
STATUS_MATURED   = 2
VALID_STATUSES = (STATUS_OK, STATUS_TRIGGERED, STATUS_MATURED)

ENVIRONMENTS = ("local", "testnet", "mainnet")

DEFAULT_TRIGGER_TYPE = "natcat"

# Bond reads embed the bond's trigger row (public.triggers, via the
# rpos.trigger_id foreign key) as `trigger`: one request, and null when the
# trigger was never saved. trigger_id itself is filled by the database
# (migration 20261210010000_triggers_freshness.sql), never by this module.
BOND_SELECT = "*,trigger:triggers(*)"

# Columns a caller may write. id / created_at / updated_at are DB-managed.
WRITABLE_COLUMNS = (
    "cedant", "description", "maturity", "value", "status_triggered",
    "contract_address", "trigger_address", "trigger_type",
    "product_id", "product_version", "loss_history_path", "sov_path",
    "network", "environment",
)


class BondNotFound(LookupError):
    pass


class BondConflict(ValueError):
    """The bond row can't take this contract: it's already linked to another one,
    or the contract doesn't match what the draft said (network / trigger)."""


def _same_address(a: str | None, b: str | None) -> bool:
    return (a or "").lower() == (b or "").lower() if (a or "").startswith("0x") else a == b


def _config() -> tuple[str, str]:
    url = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
    # Tolerate the dashboard's "API URL" pasted with its REST path attached.
    for suffix in ("/rest/v1", "/rest"):
        if url.endswith(suffix):
            url = url[: -len(suffix)]
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or os.environ.get("SUPABASE_SECRET_KEY", "")
    if not url or not key:
        raise EnvironmentError(
            "SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY (or SUPABASE_SECRET_KEY) "
            "must be set — check your .env file"
        )
    return url, key


def _headers(key: str, *, return_rows: bool = False) -> dict:
    headers = {"apikey": key, "Content-Type": "application/json"}
    # Legacy service_role keys are JWTs and also go in Authorization.
    # New sb_secret_ keys are not JWTs and must only be sent as apikey.
    if key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {key}"
    if return_rows:
        headers["Prefer"] = "return=representation"
    return headers


def _request(method: str, *, params: dict | None = None, body: dict | None = None,
             return_rows: bool = False, table: str = TABLE, prefer: str | None = None) -> list[dict]:
    url, key = _config()
    headers = _headers(key, return_rows=return_rows)
    if prefer:
        headers["Prefer"] = ",".join(filter(None, [headers.get("Prefer"), prefer]))
    resp = requests.request(
        method,
        f"{url}/rest/v1/{table}",
        headers=headers,
        params=params,
        json=body,
        timeout=10,
    )
    if not resp.ok:
        # PostgREST error bodies ({code, message, details, hint}) are far more
        # useful than a bare status line, so surface them.
        raise requests.HTTPError(f"{resp.status_code} from Supabase: {resp.text}", response=resp)
    return resp.json() if resp.content else []


def _single(rows: list[dict], bond_id) -> dict:
    if not rows:
        raise BondNotFound(f"no bond with id {bond_id}")
    return rows[0]


# ── Bond object builder ──────────────────────────────────────────────────────

def build_bond_payload(
    cedant: str = "",
    description: str = "",
    maturity: str = "",
    value: float = 0,
    status_triggered: int = STATUS_OK,
    contract_address: str = "",
    trigger_address: str = "",
    trigger_type: str = DEFAULT_TRIGGER_TYPE,
    product_id: str = "",
    product_version: int | None = None,
    loss_history_path: str = "",
    sov_path: str = "",
    network: str = "",
    environment: str = "",
) -> dict:
    """
    Build a row for rpos. Unset fields become NULL instead of "":
    Postgres rejects "" for a date column, and a NULL
    contract_address stays compatible with its UNIQUE constraint, where
    two "" values would collide.
    """
    if status_triggered not in VALID_STATUSES:
        raise ValueError(f"status_triggered must be one of {VALID_STATUSES}, got {status_triggered!r}")
    _check_environment(environment)
    row = {
        "cedant":            cedant,
        "description":       description,
        "maturity":          maturity,
        "value":             value,
        "status_triggered":  status_triggered,
        "contract_address":  contract_address,
        "trigger_address":   trigger_address,
        "trigger_type":      trigger_type,
        "product_id":        product_id,
        "product_version":   product_version,
        "loss_history_path": loss_history_path,
        "sov_path":          sov_path,
        "network":           network,
        "environment":       environment,
    }
    return {k: (None if v == "" else v) for k, v in row.items()}


def _check_environment(environment) -> None:
    if environment not in ("", None) and environment not in ENVIRONMENTS:
        raise ValueError(f"environment must be one of {ENVIRONMENTS}, got {environment!r}")


# ── API calls ─────────────────────────────────────────────────────────────────

def create_bond(bond: dict) -> dict:
    """Insert a bond row. Returns the stored row, including its new `id`."""
    unknown = set(bond) - set(WRITABLE_COLUMNS)
    if unknown:
        raise ValueError(f"unknown bond fields: {sorted(unknown)}")
    missing = [col for col in ("network", "environment") if not bond.get(col)]
    if missing:
        raise ValueError(f"a bond needs {' and '.join(missing)} (which chain it lives on)")
    _check_environment(bond["environment"])
    return _request("POST", body=bond, return_rows=True)[0]


def link_contract_address(
    bond_id,
    contract_address: str,
    trigger_address: str | None = None,
    product_id: str | None = None,
    product_version: int | None = None,
    network: str | None = None,
) -> dict:
    """
    Attach the deployed CatBond address to a bond row, plus (optionally) the
    trigger it settles on, that trigger's product, and the network it was
    deployed to (in case it differs from the one the draft was created on).
    Fields left as None are not touched, so a record that already has them
    keeps them. Returns the updated row.

    Safe against hijacking: a row that already has a contract is never
    repointed (linking the same contract again is a no-op), and a draft only
    takes a contract on the network and trigger it was created for. Raises
    BondNotFound or BondConflict.
    """
    row = get_bond(bond_id)
    if row.get("contract_address"):
        if _same_address(row["contract_address"], contract_address):
            return row
        raise BondConflict(f"bond {bond_id} is already linked to {row['contract_address']}")
    if network and row.get("network") and row["network"] != network:
        raise BondConflict(f"bond {bond_id} was created for {row['network']}, not {network}")
    if trigger_address and row.get("trigger_address") and not _same_address(row["trigger_address"], trigger_address):
        raise BondConflict(f"bond {bond_id} was created for trigger {row['trigger_address']}, not {trigger_address}")
    body = {"contract_address": contract_address}
    for col, val in (("trigger_address", trigger_address), ("product_id", product_id),
                     ("product_version", product_version), ("network", network)):
        if val not in (None, ""):
            body[col] = int(val) if col == "product_version" else val
    # contract_address=is.null makes the write itself refuse a row someone else
    # linked since we read it.
    rows = _request("PATCH", params={"id": f"eq.{int(bond_id)}", "contract_address": "is.null"},
                    body=body, return_rows=True)
    if not rows:
        raise BondConflict(f"bond {bond_id} was linked by someone else just now")
    return rows[0]


def find_by_address(network: str, contract_address: str) -> dict | None:
    """The row for a deployed bond, or None if it never landed in Supabase.
    (network, contract_address) is the table's unique key."""
    if not network or not contract_address:
        raise ValueError("network and contract_address are required")
    rows = _request("GET", params={
        "network": f"eq.{network}", "contract_address": f"eq.{contract_address}", "select": BOND_SELECT,
    })
    return rows[0] if rows else None


def reconcile_bond(
    network: str,
    environment: str,
    contract_address: str,
    deal_id=None,
    trigger_address: str | None = None,
    product_id: str | None = None,
    product_version: int | None = None,
    cedant: str = "",
    description: str = "",
    maturity: str = "",
    value: float = 0,
    allow_create: bool = True,
) -> dict:
    """
    Make sure a deployed bond has exactly one linked Supabase row. Idempotent,
    so it is safe to call after any deploy, from a retry loop, or by hand from
    the "Sync" button; calling it twice never makes a second row.

      1. a row already holds (network, contract_address) -> 'ok'. Trigger
         details are filled in only where the row has none.
      2. else `deal_id` (the draft row's id, embedded on-chain as CatBond.dealId)
         names a row with no address yet -> link it -> 'linked'.
      3. else (draft never existed, or the deal id isn't a row id) -> create
         a row from what the caller knows -> 'created'.

    Returns {"state": 'ok' | 'linked' | 'created', "bond": row}.
    Raises ValueError if the draft row is already linked to a different bond.
    """
    _check_environment(environment)
    if not contract_address or not network:
        raise ValueError("network and contract_address are required")
    details = {"trigger_address": trigger_address, "product_id": product_id,
               "product_version": product_version}

    existing = find_by_address(network, contract_address)
    if existing:
        missing = {k: (int(v) if k == "product_version" else v) for k, v in details.items()
                   if v not in (None, "") and existing.get(k) in (None, "")}
        if missing:
            existing = _single(_request("PATCH", params={"id": f"eq.{existing['id']}"},
                                        body=missing, return_rows=True), existing["id"])
        return {"state": "ok", "bond": existing}

    if str(deal_id or "").isdigit():
        try:
            draft = get_bond(deal_id)
        except BondNotFound:
            draft = None
        if draft:
            if draft.get("contract_address"):
                raise ValueError(f"bond {deal_id} is already linked to {draft['contract_address']}")
            row = link_contract_address(deal_id, contract_address, network=network,
                                        **{k: v for k, v in details.items()})
            return {"state": "linked", "bond": row}

    if not allow_create:
        raise ValueError("this bond has no draft record, and new bond records need the admin key")
    if not environment:
        raise ValueError("environment is required to create a missing bond row")
    payload = build_bond_payload(
        cedant=cedant, description=description, maturity=maturity, value=value,
        contract_address=contract_address, network=network, environment=environment,
        trigger_address=trigger_address or "", product_id=product_id or "",
        product_version=int(product_version) if product_version not in (None, "") else None,
    )
    try:
        return {"state": "created", "bond": create_bond(payload)}
    except requests.HTTPError as e:
        # Lost a race with another reconcile: the unique key now has a row.
        if e.response is not None and e.response.status_code == 409:
            row = find_by_address(network, contract_address)
            if row:
                return {"state": "ok", "bond": row}
        raise


def update_bond_status(bond_id, status_code: int) -> dict:
    """Set status_triggered (0 ok / 1 triggered / 2 matured). Returns the updated row."""
    if status_code not in VALID_STATUSES:
        raise ValueError(f"status_code must be one of {VALID_STATUSES}, got {status_code!r}")
    rows = _request("PATCH", params={"id": f"eq.{int(bond_id)}"},
                    body={"status_triggered": status_code}, return_rows=True)
    return _single(rows, bond_id)


# CatBond status -> the legacy status_triggered code
_LEGACY_CODE = {"triggered": STATUS_TRIGGERED, "matured": STATUS_MATURED}
FINAL_STATUSES = ("matured", "triggered")   # the contract never leaves these


def refresh_status(row: dict, now: str | None = None) -> dict:
    """Read a linked bond's status from the chain and save it. Only writes
    status_changed_at when the status actually changed. Returns the updated
    row, or the row as is if it has no contract yet."""
    import _onchain
    from datetime import datetime, timezone
    if not row.get("contract_address") or not row.get("network"):
        return row
    status = _onchain.read_bond_status(row["network"], row["contract_address"])
    stamp = now or datetime.now(timezone.utc).isoformat()
    body = {"chain_status": status, "status_triggered": _LEGACY_CODE.get(status, STATUS_OK),
            "status_checked_at": stamp}
    if row.get("chain_status") != status:
        body["status_changed_at"] = stamp
    rows = _request("PATCH", params={"id": f"eq.{int(row['id'])}"}, body=body, return_rows=True)
    return rows[0] if rows else {**row, **body}


def refresh_all(network: str | None = None) -> list[dict]:
    """The sweep: re-read every deployed bond that hasn't reached a final
    status (local chains skipped). One failure doesn't stop the rest."""
    import _onchain
    params = {"select": "*", "contract_address": "not.is.null", "environment": "neq.local",
              "or": "(chain_status.is.null,chain_status.not.in.(matured,triggered))"}
    if network:
        params["network"] = f"eq.{network}"
    out = []
    for row in _request("GET", params=params):
        try:
            new = refresh_status(row)
            out.append({"id": row["id"], "was": row.get("chain_status"), "status": new["chain_status"]})
        except (_onchain.NotVerified, _onchain.VerifyUnavailable, requests.HTTPError) as e:
            out.append({"id": row["id"], "was": row.get("chain_status"), "error": str(e)})
    return out


def get_bond(bond_id) -> dict:
    """Read one bond row by id. Raises BondNotFound if it doesn't exist."""
    rows = _request("GET", params={"id": f"eq.{int(bond_id)}", "select": BOND_SELECT})
    return _single(rows, bond_id)


def list_bonds(bond_type: str = DEFAULT_TRIGGER_TYPE, environment: str | None = None,
               network: str | None = None, deployed_only: bool = False) -> list[dict]:
    """Every bond with this trigger_type, newest first, optionally narrowed
    to one environment and/or network. `deployed_only` drops draft rows that
    were never linked to a contract (what the public API lists)."""
    _check_environment(environment)
    params = {
        "trigger_type": f"eq.{bond_type}",
        "select": BOND_SELECT,
        "order": "created_at.desc",
    }
    if environment:
        params["environment"] = f"eq.{environment}"
    if network:
        params["network"] = f"eq.{network}"
    if deployed_only:
        params["contract_address"] = "not.is.null"
    return _request("GET", params=params)


def clear_local_bonds(network_prefix: str, keep_network: str | None = None) -> list[dict]:
    """
    Delete throwaway local rows whose network starts with `network_prefix`
    (e.g. 'eip155:31337:' for every anvil run), optionally keeping the
    current run's network. Scoped by prefix so restarting anvil doesn't wipe
    a running Solana localnet's rows. Never touches testnet or mainnet rows.
    Returns the deleted rows.
    """
    if not network_prefix:
        raise ValueError("network_prefix is required")
    conditions = [f"network.like.{network_prefix}*"]
    if keep_network:
        conditions.append(f"network.neq.{keep_network}")
    params = {"environment": "eq.local", "and": f"({','.join(conditions)})"}
    return _request("DELETE", params=params, return_rows=True)


# ── Fake end-to-end flow (live — creates one real row) ─────────────────────────

if __name__ == "__main__":
    import json
    import secrets

    row = create_bond(build_bond_payload(
        cedant="Raydion",
        description="Smoke-test bond created by bonds.py __main__.",
        maturity="2027-08-20",
        value=500_000,
        network="eip155:31337:smoketest",
        environment="local",
    ))
    print("Created:", json.dumps(row, indent=2, default=str))

    fake_address = "0x" + secrets.token_hex(20)
    linked = link_contract_address(row["id"], fake_address)
    assert linked["contract_address"] == fake_address
    update_bond_status(row["id"], STATUS_OK)

    read_back = get_bond(str(row["id"]))
    assert read_back["contract_address"] == fake_address
    print(f"Round-trip OK: bond {row['id']} -> {fake_address}")
    print(f"natcat bonds listed: {len(list_bonds())}")

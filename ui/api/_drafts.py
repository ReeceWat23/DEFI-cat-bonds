"""
Saved trigger specs: public.trigger_specs in Supabase
(migration: supabase/migrations/20261215000000_trigger_specs.sql).

Keyed by the spec's hash, so the same terms can only be saved once and a change
is always a new row. Status goes draft -> approved or rejected, and stays there.

Library module. Same service-role access as _bonds.py, reusing its client.
"""

from datetime import datetime, timezone

import requests

import _bonds as bonds
import _spec

TABLE = "trigger_specs"
DECISIONS = ("approved", "rejected")
AUTHOR_KINDS = ("person", "agent")


class DraftExists(ValueError):
    pass


class DraftNotOpen(LookupError):
    """No draft with that hash, or it was already decided."""


def _request(method: str, **kwargs) -> list[dict]:
    try:
        return bonds._request(method, table=TABLE, **kwargs)
    except requests.HTTPError as e:
        if e.response is not None and e.response.status_code == 404:
            raise EnvironmentError("the trigger_specs table isn't in Supabase yet; run "
                                   "supabase/migrations/20261215000000_trigger_specs.sql") from e
        raise


def list_drafts() -> list[dict]:
    return _request("GET", params={"select": "*", "order": "created_at.desc", "limit": "200"})


def save(spec: dict, name: str, notes: str = "", author: str = "", author_kind: str = "person") -> dict:
    errors = _spec.validate(spec, new_deal=True)
    if not isinstance(name, str) or not name.strip():
        errors.append("give the draft a name")
    if author_kind not in AUTHOR_KINDS:
        errors.append(f"author_kind must be one of {AUTHOR_KINDS}")
    if errors:
        raise _spec.SpecError(errors)
    try:
        return _request("POST", return_rows=True, body={
            "hash": _spec.spec_hash(spec), "spec": spec, "name": name.strip(), "notes": str(notes or "").strip(),
            "product_id": spec["product"]["id"], "author": str(author or "").strip(), "author_kind": author_kind,
        })[0]
    except requests.HTTPError as e:
        if e.response is not None and e.response.status_code == 409:
            raise DraftExists("these exact terms are already saved") from e
        raise


def decide(spec_hash: str, status: str, reviewer: str = "", note: str = "") -> dict:
    if status not in DECISIONS:
        raise ValueError(f"status must be one of {DECISIONS}")
    rows = _request("PATCH", return_rows=True,
                          params={"hash": f"eq.{spec_hash}", "status": "eq.draft"},
                          body={"status": status, "reviewer": str(reviewer or "").strip(),
                                "reviewer_note": str(note or "").strip(),
                                "reviewed_at": datetime.now(timezone.utc).isoformat()})
    if not rows:
        raise DraftNotOpen("that draft doesn't exist or was already decided")
    return rows[0]

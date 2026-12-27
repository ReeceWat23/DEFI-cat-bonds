"""Public reads for API-based (DEAL 011) bonds: a deal's spec by its hash, and a
report's evidence file by its monitorRef.

Both are looked up by a hash that is already on chain (the trigger's valuePath,
the report's monitorRef), and both are checked against that hash before being
returned, so a wrong or edited file is never served as the real one.

Looked for first in DEAL 011/ in the repo (deployments/, specs/, evidence/), or
DEAL011_DIR, which is how local deals work. Then in Supabase (_store.py):
evidence in deal_evidence, and specs in trigger_specs, approved ones only. The
deployed site only has Supabase.
"""

from __future__ import annotations

import glob
import json
import os
import re

import _spec
import _store

_HASH = re.compile(r"[0-9a-f]{64}")


def _root() -> str:
    return os.environ.get("DEAL011_DIR") or os.path.join(os.path.dirname(__file__), "..", "..", "DEAL 011")


def _clean(h: str) -> str:
    h = h.lower().removeprefix("0x")
    if not _HASH.fullmatch(h):
        raise ValueError("expected 64 hex characters")
    return h


def find_spec(spec_hash: str) -> dict | None:
    """The spec whose hash is spec_hash, from a deployment record or specs/. None if unknown."""
    want = _clean(spec_hash)
    root = _root()
    for path in sorted(glob.glob(os.path.join(root, "deployments", "*", "*.json"))):
        try:
            with open(path) as f:
                spec = json.load(f).get("spec")
            if spec and _spec.spec_hash(spec) == want:
                return spec
        except (OSError, ValueError, _spec.SpecError):
            continue
    for path in sorted(glob.glob(os.path.join(root, "specs", "*.json"))):
        try:
            with open(path) as f:
                spec = _spec.parse(f.read())
            if _spec.spec_hash(spec) == want:
                return spec
        except (OSError, _spec.SpecError):
            continue
    return _hosted(_store.approved_spec, want)


def _hosted(read, key: str):
    """Supabase, if it's configured. A local checkout without it just has no hosted copy."""
    try:
        return read(key)
    except EnvironmentError as e:
        if "must be set" in str(e):
            return None
        raise


def find_evidence(monitor_ref: str) -> dict | None:
    """The evidence file whose canonical SHA-256 is monitor_ref. None if unknown."""
    want = _clean(monitor_ref)
    for path in glob.glob(os.path.join(_root(), "evidence", "*", "*", f"{want}.json")):
        try:
            with open(path) as f:
                evidence = json.load(f)
        except (OSError, ValueError):
            continue
        if _spec.sha256(evidence) == want:
            return evidence
    return _hosted(_store.get_evidence, want)


def deal_view(spec: dict) -> dict:
    """What a bond page needs to describe the deal: the spec plus each leg's
    product wording, so the page never has to know a product."""
    product = _spec.get_product(spec["product"]["id"], spec["product"]["version"])
    return {
        "spec": spec,
        "spec_hash": _spec.spec_hash(spec),
        "product": {
            "id": product["product_id"], "version": product["version"], "name": product["name"],
            "source_url": product["source_url"], "max_report_age_days": product["max_report_age"],
        },
        "legs": [{
            **leg,
            "units_label": product["metrics"][leg["metric"]].get("units_label", leg["units"]),
            "metric_description": product["metrics"][leg["metric"]].get("description", ""),
        } for leg in spec["legs"]],
    }

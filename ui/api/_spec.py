"""
Trigger specs: the one file that describes an API-based deal (DEAL 011/PLAN.md §3).

A person in the dashboard and a structuring agent write the same JSON, and both
go through validate(). The spec's hash is fixed on the trigger contract at
deploy (valuePath), so validate() is strict: unknown fields, floats and features
the evaluator doesn't have yet are errors, never ignored.

Nothing here knows about NOAA. What a data source offers comes from its product
file in _products/.

Library module (leading underscore, so Vercel doesn't serve it).
"""

import hashlib
import json
import os
import re

PRODUCTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_products")

SPEC_VERSION = 1
MAX_LEGS = 3
COMBINE = ("all", "any")
# What the evaluator implements today. Widen these together with _evaluator.py.
AGGREGATES = ("max",)
OPS = (">=",)
SOURCE_OFFLINE = ("keep_peak_so_far",)

DEFAULT_REVIEW_WINDOW_DAYS = 45      # editable per deal, fixed once the bond is deployed
REVIEW_WINDOW_DAYS = (1, 365)
EVENT_WINDOW_HOURS = (1, 24 * 30)

_DECIMAL = re.compile(r"(0|[1-9][0-9]{0,11})(\.[0-9]{1,6})?")

_TOP = {"spec_version", "product", "combine", "event_window_hours", "legs", "rules"}
_PRODUCT = {"id", "version"}
_LEG = {"source_id", "label", "metric", "aggregate", "op", "threshold", "units", "resolution"}
_RULES = {"source_offline", "review_window_days"}


class SpecError(ValueError):
    """The spec isn't valid. `errors` lists every problem found."""

    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


class ProductNotFound(LookupError):
    pass


# ── products ─────────────────────────────────────────────────────────────────

def list_products() -> list[dict]:
    out = []
    for name in sorted(os.listdir(PRODUCTS_DIR)):
        if name.endswith(".json"):
            with open(os.path.join(PRODUCTS_DIR, name), encoding="utf-8") as f:
                out.append(json.load(f))
    return out


def get_product(product_id: str, version: int) -> dict:
    for p in list_products():
        if p["product_id"] == product_id and p["version"] == version:
            return p
    raise ProductNotFound(f"no product {product_id!r} version {version!r}")


# ── reading and hashing ──────────────────────────────────────────────────────

def _no_duplicates(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise SpecError([f"{key!r} appears twice in the same object"])
        out[key] = value
    return out


def parse(text: str) -> dict:
    """JSON text -> a validated spec. Raises SpecError."""
    try:
        spec = json.loads(text, object_pairs_hook=_no_duplicates)
    except json.JSONDecodeError as e:
        raise SpecError([f"not valid JSON: {e}"]) from e
    require_valid(spec)
    return spec


def canonical(obj) -> bytes:
    """The exact bytes that get hashed: sorted keys, no whitespace, UTF-8."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def sha256(obj) -> str:
    return hashlib.sha256(canonical(obj)).hexdigest()


def spec_hash(spec: dict) -> str:
    """64 hex characters, no 0x: what goes in the trigger's valuePath."""
    require_valid(spec)
    return sha256(spec)


# ── validation ───────────────────────────────────────────────────────────────

def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _fields(obj, allowed: set, where: str, errors: list[str]) -> bool:
    """Exactly the allowed fields. False if obj can't be looked into further."""
    if not isinstance(obj, dict):
        errors.append(f"{where} must be an object")
        return False
    errors += [f"{where}: missing {f!r}" for f in sorted(allowed - obj.keys())]
    errors += [f"{where}: unknown field {f!r}" for f in sorted(obj.keys() - allowed)]
    return True


def _one_of(obj: dict, field: str, allowed, where: str, errors: list[str]) -> None:
    if field in obj and obj[field] not in tuple(allowed):
        errors.append(f"{where}: {field} must be one of {list(allowed)}, got {obj[field]!r}")


def _int_between(obj: dict, field: str, bounds: tuple[int, int], where: str, errors: list[str]) -> None:
    lo, hi = bounds
    if field in obj and not (_is_int(obj[field]) and lo <= obj[field] <= hi):
        errors.append(f"{where}: {field} must be a whole number from {lo} to {hi}, got {obj[field]!r}")


def _validate_leg(leg, where: str, product: dict | None, errors: list[str]) -> None:
    if not _fields(leg, _LEG, where, errors):
        return
    for f in ("source_id", "label"):
        if f in leg and not (isinstance(leg[f], str) and leg[f].strip()):
            errors.append(f"{where}: {f} must be non-empty text")
    _one_of(leg, "aggregate", AGGREGATES, where, errors)
    _one_of(leg, "op", OPS, where, errors)
    if "threshold" in leg:
        t = leg["threshold"]
        if not (isinstance(t, str) and _DECIMAL.fullmatch(t)):
            errors.append(f"{where}: threshold must be a decimal in quotes, like \"8.0\", got {t!r}")
        elif not t.strip("0."):
            errors.append(f"{where}: threshold must be above zero")
    if product is None or "metric" not in leg:
        return
    metric = product["metrics"].get(leg["metric"]) if isinstance(leg["metric"], str) else None
    if metric is None:
        errors.append(f"{where}: {product['product_id']} has no metric {leg['metric']!r}; "
                      f"it has {sorted(product['metrics'])}")
        return
    _one_of(leg, "units", (metric["units"],), where, errors)
    _one_of(leg, "resolution", metric["resolutions"], where, errors)


def validate(spec, new_deal: bool = False) -> list[str]:
    """Every problem with the spec, as readable text. Empty means valid.
    new_deal also refuses a deprecated product. Live bonds skip that check: they
    must stay evaluable after their product is superseded."""
    errors: list[str] = []
    if not _fields(spec, _TOP, "spec", errors):
        return errors

    if "spec_version" in spec and not (_is_int(spec["spec_version"]) and spec["spec_version"] == SPEC_VERSION):
        errors.append(f"spec: spec_version must be {SPEC_VERSION}, got {spec['spec_version']!r}")
    _one_of(spec, "combine", COMBINE, "spec", errors)
    _int_between(spec, "event_window_hours", EVENT_WINDOW_HOURS, "spec", errors)

    product = None
    if "product" in spec and _fields(spec["product"], _PRODUCT, "product", errors):
        ref = spec["product"]
        if "version" in ref and not _is_int(ref["version"]):
            errors.append(f"product: version must be a whole number, got {ref['version']!r}")
        elif _PRODUCT <= ref.keys():
            try:
                product = get_product(ref["id"], ref["version"])
            except ProductNotFound as e:
                errors.append(f"product: {e}")
            else:
                if new_deal and product["status"] != "active":
                    errors.append(f"product: {ref['id']} version {ref['version']} is {product['status']}")

    legs = spec.get("legs")
    if "legs" in spec:
        if not isinstance(legs, list) or not 1 <= len(legs) <= MAX_LEGS:
            errors.append(f"spec: legs must be a list of 1 to {MAX_LEGS}")
        else:
            seen = set()
            for i, leg in enumerate(legs, 1):
                _validate_leg(leg, f"leg {i}", product, errors)
                if isinstance(leg, dict):
                    key = (str(leg.get("source_id")), str(leg.get("metric")))
                    if key in seen:
                        errors.append(f"leg {i}: {key[0]} is already used by another leg")
                    seen.add(key)

    if "rules" in spec and _fields(spec["rules"], _RULES, "rules", errors):
        _one_of(spec["rules"], "source_offline", SOURCE_OFFLINE, "rules", errors)
        _int_between(spec["rules"], "review_window_days", REVIEW_WINDOW_DAYS, "rules", errors)
    return errors


def require_valid(spec) -> None:
    errors = validate(spec)
    if errors:
        raise SpecError(errors)

"""
Saved history for the structuring dashboard.

Reading a gauge's full history takes the source 10 to 20 seconds, far too slow
for a slider. It's fetched once a day per source and kept in memory and on disk;
replays and charts read from here. Settlement never does: live bonds always read
the source directly (_sources.fetch_legs).

Env:
    HISTORY_CACHE_DIR   default <system temp>/rhodex-history (on Vercel that is
                        /tmp, kept only while the instance is warm)
"""

import json
import os
import tempfile
import threading
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import _sources
import _spec
from _sources import Reading, SourceError

START = datetime(1950, 1, 1, tzinfo=timezone.utc)
MAX_AGE = timedelta(hours=24)

_memory: dict[str, tuple[datetime, list[Reading]]] = {}
_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)
_catalogs: dict[str, tuple[datetime, dict]] = {}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def catalog(product: dict) -> dict:
    name = product["adapter"]
    hit = _catalogs.get(name)
    if hit and _now() - hit[0] < timedelta(hours=1):
        return hit[1]
    fresh = _sources.CATALOGS[name]()
    _catalogs[name] = (_now(), fresh)
    return fresh


def _path(key: str) -> str:
    base = os.environ.get("HISTORY_CACHE_DIR") or os.path.join(tempfile.gettempdir(), "rhodex-history")
    return os.path.join(base, _spec.sha256(key) + ".json")


def _load(key: str):
    try:
        with open(_path(key), encoding="utf-8") as f:
            saved = json.load(f)
        rows = [Reading(_sources.parse_time(t), None if v is None else Decimal(v), q) for t, v, q in saved["rows"]]
        return _sources.parse_time(saved["at"]), rows
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError):
        return None   # missing or damaged: fetch again


def _save(key: str, at: datetime, rows: list[Reading]) -> None:
    path = _path(key)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.{threading.get_ident()}"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"at": at.isoformat(),
                       "rows": [[r.time.isoformat(), None if r.value is None else str(r.value), r.quality]
                                for r in rows]}, f)
        os.replace(tmp, path)
    except OSError:
        pass   # no disk: memory still has it


def get(product: dict, source_id: str, metric: str) -> list[Reading]:
    """The source's history at the product's replay resolution. Raises SourceError."""
    if source_id not in {s["id"] for s in catalog(product)["sources"]}:
        raise SourceError(f"{product['name']} has no source {source_id!r}")
    resolution = product["metrics"][metric]["replay_resolution"]
    key = "|".join([product["product_id"], str(product["version"]), source_id, metric, resolution])
    with _locks[key]:   # a chart and a replay asking at once make one request
        hit = _memory.get(key) or _load(key)
        if not hit or _now() - hit[0] >= MAX_AGE:
            hit = (_now(), _sources.ADAPTERS[product["adapter"]](source_id, metric, START, _now(), resolution))
            _save(key, *hit)
        _memory[key] = hit
        return hit[1]


def annual_peaks(rows: list[Reading]) -> list[dict]:
    """The highest reading of each year, for the chart."""
    best: dict[int, Reading] = {}
    for r in rows:
        if r.value is not None and (r.time.year not in best or r.value > best[r.time.year].value):
            best[r.time.year] = r
    return [{"year": y, "value": float(r.value), "date": r.time.strftime("%Y-%m-%d")} for y, r in sorted(best.items())]

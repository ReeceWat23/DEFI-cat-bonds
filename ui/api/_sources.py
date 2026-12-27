"""
Data source adapters: the only code that knows how a particular API works.

Every adapter is one function with the same signature and the same answer:

    fetch(source_id, metric, start, end, resolution) -> [Reading], oldest first

To add a data source: write a product file in _products/, write its fetch and
catalog functions here, and add them to ADAPTERS and CATALOGS under the
product's "adapter" name. catalog() lists what can be picked:

    {"locations": [{id, name, source_ids}], "sources": [{id, name, region, lat, lng}]}

An empty list and an exception mean different things, and settlement relies on it:
    []           the source answered and has no readings (gauge offline)
    SourceError  we couldn't get a full answer, so nothing may be reported

Env:
    WATER_LEVEL_API_URL   default http://localhost:3000
"""

import json
import os
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import NamedTuple

import requests

TIMEOUT = 120   # long daily ranges take NOAA a while


class Reading(NamedTuple):
    time: datetime           # UTC
    value: Decimal | None    # None: the source has a row but no value
    quality: str             # "verified" | "preliminary"


class SourceError(RuntimeError):
    """The source couldn't be read in full. Never treat this as "no event"."""


def parse_time(text: str) -> datetime:
    """ISO date or date-time to UTC. A value without a zone is taken as UTC."""
    t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t.astimezone(timezone.utc)


# ── NOAA tide gauges, through our water-level-api ────────────────────────────

_WATER_LEVEL_MAX_DAYS = {"6min": 366}   # per call; daily has no limit
_WATER_LEVEL_UNITS = {"datum": "MLLW", "units": "english"}   # = ft_mllw


def water_level_api(source_id: str, metric: str, start: datetime, end: datetime,
                    resolution: str) -> list[Reading]:
    if metric != "water_level":
        raise SourceError(f"water-level-api has no metric {metric!r}")
    base = os.environ.get("WATER_LEVEL_API_URL", "http://localhost:3000").rstrip("/")
    url = f"{base}/stations/{requests.utils.quote(source_id, safe='')}/historical"
    max_days = _WATER_LEVEL_MAX_DAYS.get(resolution)

    by_time: dict[datetime, Reading] = {}
    cursor = start
    while cursor <= end:
        stop = min(end, cursor + timedelta(days=max_days - 1)) if max_days else end
        for r in _water_level_call(url, cursor, stop, resolution):
            by_time[r.time] = r
        if stop == end:
            break
        cursor = stop   # both ends are inclusive; by_time drops the shared reading
    return [by_time[t] for t in sorted(by_time)]


def _water_level_call(url: str, start: datetime, end: datetime, resolution: str) -> list[Reading]:
    fmt = "%Y-%m-%d" if resolution == "daily" else "%Y-%m-%dT%H:%M"
    params = {"start": start.strftime(fmt), "end": end.strftime(fmt), "resolution": resolution}
    try:
        resp = requests.get(url, params=params, timeout=TIMEOUT)
        # Decimal, not float: a reading must mean the same number to everyone.
        body = json.loads(resp.text, parse_float=Decimal)
    except (requests.RequestException, ValueError) as e:
        raise SourceError(f"water-level-api didn't answer ({e.__class__.__name__})") from e

    if resp.status_code != 200:
        message = str(body.get("error", "")) if isinstance(body, dict) else ""
        # The API reports an outage as a 502 too; only this wording means "no readings".
        if resp.status_code == 502 and "no data was found" in message.lower():
            return []
        raise SourceError(f"water-level-api returned {resp.status_code}: {message}")

    try:
        for field, expected in _WATER_LEVEL_UNITS.items():
            if body[field] != expected:
                raise SourceError(f"expected {field} {expected}, got {body[field]!r}")
        return [Reading(parse_time(r["t"]),
                        None if r["v"] is None else Decimal(r["v"]),
                        "verified" if r["q"] == "v" else "preliminary")
                for r in body["readings"]]
    except (KeyError, TypeError, ValueError, ArithmeticError) as e:
        raise SourceError(f"water-level-api sent an unexpected response ({e!r})") from e


def water_level_catalog() -> dict:
    base = os.environ.get("WATER_LEVEL_API_URL", "http://localhost:3000").rstrip("/")
    try:
        stations, locations = (requests.get(f"{base}/{p}", timeout=10) for p in ("stations", "locations"))
        stations.raise_for_status()
        locations.raise_for_status()
        stations, locations = stations.json(), locations.json()
        if isinstance(stations, dict):
            stations = stations["stations"]
        if isinstance(locations, dict):
            locations = locations["locations"]
        return {
            "locations": [{"id": l["id"], "name": l["name"], "source_ids": [str(s["id"]) for s in l["stations"]]}
                          for l in locations],
            # Great Lakes gauges (ids 90xxxxx) have no MLLW datum, so NOAA refuses them.
            "sources": [{"id": str(s["id"]), "name": s["name"], "region": s.get("state") or "",
                         "lat": s.get("lat"), "lng": s.get("lng")}
                        for s in stations if not str(s["id"]).startswith("90")],
        }
    except (requests.RequestException, ValueError, KeyError, TypeError) as e:
        raise SourceError(f"water-level-api didn't answer ({e.__class__.__name__})") from e


# ── Weather stations: NOAA NCEI daily summaries (GHCN-Daily) ─────────────────

_NCEI_METRICS = {"daily_max_temp": "TMAX"}   # our metric -> GHCN element, in °F with units=standard
_NCEI_CHUNK_YEARS = 10
_CATALOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_catalogs")


def ncei_daily(source_id: str, metric: str, start: datetime, end: datetime,
               resolution: str) -> list[Reading]:
    """One reading per day from NCEI's public data service. Each day is dated at
    its start (00:00 UTC). A value that failed NOAA's quality checks (a quality
    flag is set) comes back as a reading with no value, never as a number."""
    element = _NCEI_METRICS.get(metric)
    if element is None:
        raise SourceError(f"NCEI daily summaries have no metric {metric!r}")
    if resolution != "daily":
        raise SourceError(f"NCEI daily summaries have no resolution {resolution!r}")
    url = os.environ.get("NCEI_API_URL", "https://www.ncei.noaa.gov/access/services/data/v1")
    by_day: dict[datetime, Reading] = {}
    cursor = start.date()
    while cursor <= end.date():
        stop = min(end.date(), date(cursor.year + _NCEI_CHUNK_YEARS, 1, 1) - timedelta(days=1))
        for r in _ncei_call(url, source_id, element, cursor, stop):
            by_day[r.time] = r
        cursor = stop + timedelta(days=1)
    return [by_day[t] for t in sorted(by_day) if start <= t <= end]


def _ncei_call(url: str, station: str, element: str, start, end) -> list[Reading]:
    params = {"dataset": "daily-summaries", "stations": station, "dataTypes": element,
              "startDate": start.isoformat(), "endDate": end.isoformat(),
              "units": "standard", "format": "json", "includeAttributes": "true"}
    try:
        resp = requests.get(url, params=params, timeout=TIMEOUT)
        body = json.loads(resp.text, parse_float=Decimal) if resp.status_code == 200 else None
    except (requests.RequestException, ValueError) as e:
        raise SourceError(f"NCEI didn't answer ({e.__class__.__name__})") from e
    if resp.status_code != 200:
        raise SourceError(f"NCEI returned {resp.status_code}: {resp.text[:200]}")
    if not isinstance(body, list):
        raise SourceError("NCEI sent an unexpected response (not a list)")
    out = []
    try:
        for row in body:
            if row.get("STATION") != station:
                raise SourceError(f"NCEI answered for station {row.get('STATION')!r}, not {station!r}")
            day = parse_time(row["DATE"])
            raw = row.get(element)
            # Attributes are "measurement flag, quality flag, source flag, time".
            qflag = (row.get(f"{element}_ATTRIBUTES") or ",,").split(",")[1].strip()
            value = None if raw in (None, "") or qflag else Decimal(str(raw).strip())
            out.append(Reading(day, value, "verified"))
    except (KeyError, TypeError, ValueError, ArithmeticError, IndexError) as e:
        raise SourceError(f"NCEI sent an unexpected response ({e!r})") from e
    return out


def ncei_catalog() -> dict:
    """The stations the dashboard offers, grouped by data center market. From a
    checked list in _catalogs/, so it needs no network."""
    with open(os.path.join(_CATALOG_DIR, "weather_stations.json"), encoding="utf-8") as f:
        stations = json.load(f)["stations"]
    return {
        "locations": [{"id": s["id"].lower(), "name": s["market"], "source_ids": [s["id"]]} for s in stations],
        "sources": [{"id": s["id"], "name": s["name"], "region": s["region"], "lat": s["lat"], "lng": s["lng"]}
                    for s in stations],
    }


ADAPTERS = {"water_level_api": water_level_api, "ncei_daily": ncei_daily}
CATALOGS = {"water_level_api": water_level_catalog, "ncei_daily": ncei_catalog}


def fetch_legs(spec: dict, product: dict, start: datetime, end: datetime,
               replay: bool = False) -> list[list[Reading]]:
    """One list of readings per leg, in leg order. replay=True uses the product's
    coarser history resolution. Any leg that can't be read raises SourceError."""
    adapter = ADAPTERS[product["adapter"]]
    out = []
    for leg in spec["legs"]:
        resolution = product["metrics"][leg["metric"]]["replay_resolution"] if replay else leg["resolution"]
        out.append(adapter(leg["source_id"], leg["metric"], start, end, resolution))
    return out

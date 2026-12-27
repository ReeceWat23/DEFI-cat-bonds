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
import math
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


# ── Tide gauges, straight from NOAA CO-OPS ──────────────────────────────────
#
# The same requests water-level-api makes (its src/noaa.js), so the readings are
# identical, without a service of our own in between: the reporter, the monitor
# and the deployed site can all reach NOAA directly. Values are parsed the way
# that API's JavaScript did (shortest float text), so evidence files match.

_COOPS = {"6min": ("water_level", 31), "daily": ("daily_max_min", 3650)}   # product, days per request
_COOPS_NO_DATA = "no data was found"


def _coops_value(text) -> Decimal | None:
    try:
        f = float(text)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f):
        return None
    return Decimal(int(f)) if f.is_integer() else Decimal(repr(f))   # as JSON.stringify writes it: 5, not 5.0


def _coops_time(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)


def _coops_call(station: str, params: dict):
    """One datagetter request: its `data`, or None when NOAA has no data for it."""
    url = os.environ.get("NOAA_COOPS_URL", "https://api.tidesandcurrents.noaa.gov/api/prod/datagetter")
    query = {"station": station, **params, "datum": _WATER_LEVEL_UNITS["datum"], "time_zone": "gmt",
             "units": _WATER_LEVEL_UNITS["units"], "format": "json", "application": "rhodex"}
    try:
        resp = requests.get(url, params=query, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise SourceError(f"NOAA didn't answer ({e.__class__.__name__})") from e
    try:
        body = resp.json()
    except ValueError:
        body = None
    message = str(((body or {}).get("error") or {}).get("message") or "").strip() if isinstance(body, dict) else ""
    if resp.ok and _COOPS_NO_DATA in message.lower():
        return None
    if not resp.ok or not isinstance(body, dict) or body.get("error"):
        raise SourceError(f"NOAA returned {resp.status_code}: {message or resp.reason}")
    if not isinstance(body.get("data"), (list, dict)):
        raise SourceError("NOAA sent an unexpected response (no data field)")
    return body["data"]


def _coops_daily(data) -> dict[str, Reading]:
    """daily_max_min -> {date: the day's maximum}. NOAA may split the arrays across objects."""
    merged = {}
    for block in data if isinstance(data, list) else [data]:
        merged.update(block)
    rows = merged.get("dailyMax6Min") or merged.get("dailyMaxHourly")
    if not isinstance(rows, list):
        raise SourceError("NOAA sent an unexpected response (no daily maxima)")

    def pick(row, field):
        v = row.get(f"{field}6Min")
        return v if v is not None else row.get(f"{field}Hourly")
    return {pick(r, "date"): Reading(_coops_time(f"{pick(r, 'date')} {pick(r, 'time')}"),
                                     _coops_value(pick(r, "value")), "verified") for r in rows}


def noaa_coops(source_id: str, metric: str, start: datetime, end: datetime, resolution: str) -> list[Reading]:
    """Observed water level, ft above MLLW, from NOAA. 6min: every reading in
    [start, end]. daily: NOAA's verified daily maximum for each day, computed from
    6-minute data where NOAA has it and from hourly heights before that."""
    if metric != "water_level":
        raise SourceError(f"NOAA tide gauges have no metric {metric!r}")
    if resolution not in _COOPS:
        raise SourceError(f"NOAA tide gauges have no resolution {resolution!r}")
    product, chunk = _COOPS[resolution]
    out: dict[datetime, Reading] = {}
    day = start.date()
    while day <= end.date():
        last = min(end.date(), day + timedelta(days=chunk - 1))
        if resolution == "daily":
            dates = {"begin_date": day.strftime("%Y%m%d"), "end_date": last.strftime("%Y%m%d")}
            by_date = {}
            hourly = _coops_call(source_id, {"product": product, **dates})
            six = _coops_call(source_id, {"product": product, "interval": "6", **dates})
            by_date.update(_coops_daily(hourly) if hourly is not None else {})
            by_date.update(_coops_daily(six) if six is not None else {})   # 6-minute wins
            rows = by_date.values()
        else:
            b = start if day == start.date() else datetime.combine(day, datetime.min.time(), timezone.utc)
            e = end if last == end.date() else datetime.combine(last, datetime.max.time(), timezone.utc)
            data = _coops_call(source_id, {"product": product, "begin_date": b.strftime("%Y%m%d %H:%M"),
                                           "end_date": e.strftime("%Y%m%d %H:%M")})
            if data is not None and not isinstance(data, list):
                raise SourceError("NOAA sent an unexpected response (data is not a list)")
            try:
                rows = [Reading(_coops_time(r["t"]), _coops_value(r.get("v")),
                                "verified" if r.get("q") == "v" else "preliminary") for r in data or []]
            except (KeyError, TypeError, ValueError) as err:
                raise SourceError(f"NOAA sent an unexpected response ({err!r})") from err
        for r in rows:
            out[r.time] = r
        day = last + timedelta(days=1)
    return [out[t] for t in sorted(out)]


def noaa_coops_catalog() -> dict:
    """Every water-level station we offer, from a checked copy in _catalogs/, so it needs no network."""
    with open(os.path.join(_CATALOG_DIR, "noaa_tide_stations.json"), encoding="utf-8") as f:
        cat = json.load(f)
    return {"locations": cat["locations"],
            "sources": [{"id": s["id"], "name": s["name"], "region": s.get("state") or "",
                         "lat": s.get("lat"), "lng": s.get("lng")} for s in cat["stations"]]}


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


ADAPTERS = {"noaa_coops": noaa_coops, "water_level_api": water_level_api, "ncei_daily": ncei_daily}
CATALOGS = {"noaa_coops": noaa_coops_catalog, "water_level_api": water_level_catalog, "ncei_daily": ncei_catalog}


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

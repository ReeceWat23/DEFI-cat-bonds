# Spec: NOAA water-level product + multi-station triggers

## 1. Product definition

New file: `api/products/private/noaa_water_level.v1.json`, same format as `natcat_loss.v3.json`.

```json
{
  "product_id": "noaa_water_level",
  "version": 1,
  "status": "active",
  "name": "NOAA CO-OPS tide gauge water level",
  "endpoint": "http://localhost:3000/stations/{stationId}/historical",
  "method": "GET",
  "auth": null,
  "call_parameters": { "start": "{active_start}", "end": "{now}", "resolution": "6min" },
  "value_paths": { "peak_level_ft": "max(readings[].v)" },
  "units": "ft_above_mllw",
  "update_frequency": "6min",
  "max_report_age": 3600,
  "locations_endpoint": "http://localhost:3000/locations",
  "ui_component": "WaterLevelParams"
}
```

New things here:
- `{stationId}` in the URL gets filled in per leg.
- `max(...)`: the value is the **peak reading over the risk period**, not the latest reading. `value_path.py` needs a small `max` aggregate added.
- `ui_component` tells the Build page which parameters component to show (see §3).

## 2. The trigger spec (saved as one JSON blob)

Saved on the bond record: a new `rpos.trigger_spec jsonb` column. The same shape works for NatCat (1 leg) and NOAA (1–3 legs), so we don't need a separate table per product.

```json
{
  "spec_version": 1,
  "product": { "product_id": "noaa_water_level", "version": 1, "endpoint": "http://localhost:3000/stations/{stationId}/historical" },
  "location": { "id": "nyc", "name": "New York City" },
  "combine": "all",
  "legs": [
    {
      "station_id": "8518750",
      "station_name": "The Battery",
      "metric": "peak_level_ft",
      "op": ">=",
      "threshold": 8.0,
      "query": { "resolution": "6min" }
    },
    {
      "station_id": "8531680",
      "station_name": "Sandy Hook",
      "metric": "peak_level_ft",
      "op": ">=",
      "threshold": 12.0,
      "query": { "resolution": "6min" }
    }
  ],
  "rules": {
    "data_quality": "verified_or_preliminary",
    "gauge_outage": "leg_fails",
    "datum": "MLLW",
    "units": "ft"
  },
  "created_at": "2026-11-20T00:00:00Z"
}
```

- `combine`: `"all"` (AND, the MTA case) or `"any"` (OR).
- `legs`: 1 to 3. A NatCat bond is just one leg with no station.
- `start`/`end` aren't stored. They come from the bond's `active_start` and maturity, so the spec is reusable.
- We hash the spec (sha256) and save the hash on chain in `monitor_ref` with each report, so anyone can prove which spec a report was computed from.

## 3. Build page UI

The Deal Parameters section picks its component based on `product.ui_component`:

- `NatCatParams`: the current trigger type + layers (pulled out of today's code, no behavior change)
- `WaterLevelParams`: new

`WaterLevelParams` flow:
1. **City** dropdown from `GET /locations`. Advanced users can add any station by ID from `GET /stations`.
2. **Stations**: checkbox list with a small map (reuse `LiveBondsMap`). Max 3 picked, and checkboxes lock once you hit 3.
3. **Per-station trigger**: a ft input for each station, plus a history chart (reuse `HistoricalChart`) of that gauge's daily peaks with the threshold line drawn on it, so you can see how often it would've hit.
4. **AND / ANY** toggle (only shows with 2+ stations).
5. **Backtest line**: "This trigger would have paid in: 2012 (Sandy), …", computed from the daily history.
6. Accept → writes `trigger_spec` → Review → Post deal.

The browser calls the water-level API through our API proxy, not directly (same rule as the NatCat key, even though NOAA doesn't need one).

## 4. Settlement flow (no contract changes)

The current Solana `Trigger` takes one `u128` value and the bond checks `value >= threshold`. We can fit multi-station triggers into that without touching the contract:

**Post the trigger ratio instead of a raw height.**

- For each leg: `ratio_i = peak_i / threshold_i`
- `combine: all` → posted value = `min(ratio_i)`
- `combine: any` → posted value = `max(ratio_i)`
- Scale by 1e9 like today. The bond threshold is always `1.0` (1e9).

So Battery 13.99 / 8 = 1.75 and Sandy Hook 12.03 / 12 = 1.0025, giving min = 1.0025 ≥ 1, so it pays. Bonus: the value also tells you how close a deal is ("0.94 = 94% of the way to paying"), which is nice for the dashboard.

Pipeline:
```
monitor (per leg)  →  GET /stations/{id}/historical?start=active_start&end=now
evaluator          →  peaks → ratios → combine → value, plus sha256(spec) as monitor_ref
company wallet     →  post_report(value, monitor_ref)  on the deal's own Trigger PDA
anyone             →  check_trigger / settle  (existing instructions)
```

Each NOAA deal gets its **own trigger** (a private product), since the value depends on that deal's stations and thresholds.

Later (v2, contract work): store each leg's value on chain and do the AND/OR in the program. Only needed if sponsors want the per-gauge numbers visible on chain.

## 5. Rules and limits

- Max **3 stations** per bond.
- A multi-station trigger is **one layer only**. No layering on top of multi-param for now.
- One product per bond (no mixing NOAA + NatCat legs yet).
- Levels are ft above MLLW. The UI should say so next to every input (14 ft ≠ 14 ft of flooding).
- Great Lakes stations fail upstream, so hide them from the picker.

## 6. Structuring dashboard (later)

Admin-only page for us:
- List of products and their health (the monitor already tracks this)
- A sandbox to point at a new API, map the value path, and save it as a draft product
- **Replay**: run a draft trigger spec against any past date range (e.g. Sandy) and see the result
- Live deals with their current ratio

## 7. Open questions (edit inline)

1. **Peak vs. sustained?** Real surge bonds sometimes use a sustained level, not a one-reading spike. Start with peak?
2. **Preliminary or verified only?** Verified is about a month behind. Proposal: report on preliminary, but final settlement waits for verified (or a set number of days).
3. **Gauge outage** (Sandy Hook during Sandy): leg fails, use last good reading, or fall back to a backup station? Proposal: last good reading within the window counts.
4. **Hosting:** the API is on localhost for the demo. Where does it live for launch?
5. Is "no more than 3 stations or multi single layer triggers" read right in §5?

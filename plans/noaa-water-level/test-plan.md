# Test plan: full pipeline on the Solana build (DEAL001)

Goal: build the MTA-style bond in the UI, post it on Solana localnet, replay Sandy through the monitor, and watch it settle. No contract changes.

## Setup
- `cd ~/water-level-api/backend && npm run dev`  (port 3000)
- `solana-test-validator` + deploy DEAL001 `cat_bond`
- RHODEX API + UI running (`ui/`: `npm run dev`)

## Steps

| # | Do | Expect |
|---|---|---|
| 1 | Build page → product **NOAA** → city **NYC** | 3 gauges listed with map |
| 2 | Pick Battery + Sandy Hook, set 8 ft / 12 ft, combine **AND** | Charts show threshold lines; backtest shows 2012 |
| 3 | Try to pick a 4th station (add one by ID) | Blocked at 3 |
| 4 | Accept → Review | `trigger_spec` JSON matches spec.md §2 |
| 5 | Post deal | Trigger PDA + Bond PDA created, bond threshold = 1e9, `rpos.trigger_spec` saved, spec hash recorded |
| 6 | Run evaluator with the window forced to 2012-10-28 → 2012-10-31 (replay mode) | Two API calls, peaks ≈ 13.99 / 12.03, value ≈ 1.0025e9 |
| 7 | Company wallet `post_report` | Report PDA written, `monitor_ref` = spec hash |
| 8 | `check_trigger` → `settle` | Triggered = true, payout to sponsor |

## Negative cases
- **Calm window** (e.g. last week): value < 1e9 → not triggered, bond can mature normally.
- **Just under** (Sandy Hook threshold 12.1 ft at hourly): AND fails. Good for proving resolution matters (6-min peak may differ from hourly).
- **ANY mode** with the same calm + storm data: one leg is enough.
- **Gauge down**: stub one station to 502 → evaluator follows the outage rule from spec.md §7.3 and doesn't post a bad value.
- **Stale report**: wait past `max_report_age` → `settle` refuses.
- **Tampered spec**: change a threshold in Supabase → spec hash no longer matches `monitor_ref`, so it gets flagged.

## Unit tests (offline)
- Evaluator: ratio math, min/max combine, 1e9 scaling, null readings skipped
- `value_path.py`: new `max()` aggregate
- Spec validator: 1–3 legs, thresholds > 0, single layer, known station IDs
- Water-level API already has offline tests against a fake NOAA (`npm test`)

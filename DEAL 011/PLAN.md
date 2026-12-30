# DEAL 011: API-based deals, anchored on NOAA

Status: **phases 1 and 2 (the core and the structuring dashboard) are built.** **Phase 3 is done:** the review window, deploy script, reporter, monitor and bond page are built, and Sandy runs end to end on a local chain. **Phase 4 is done:** weather-station temperature, the data center building block, went in with a product file and an adapter and no core changes (§7.7). Next is phase 5, the structuring agent. Written 2026-12-15. DEAL 011 is its own bond type, separate from DEAL 000: its contracts started as copies and now add the review window (§4.1) and `ApiTrigger`. DEAL 000 is unchanged. EVM only for now. Edit the decisions in §8 inline.

## 1. The anchor thesis

We are building **general infrastructure for API-based deals**. NOAA tide gauges are the anchor: the first real deal type, and the proof that the infrastructure works.

A sponsor with an unusual risk wants to be paid on *their* risk, measured *their* way. If a public or contracted API measures that risk, we should be able to turn it into a bond by writing a file, not by writing a new system.

There is a real deal to anchor on. In 2013 the MTA raised $200M through MetroCat Re, a storm-surge bond that paid on tide-gauge readings: 8.5 ft across The Battery, Sandy Hook and Rockaway Inlet, **or** 15.5 ft across East Creek and Kings Point ([Artemis](https://www.artemis.bm/deal_directory/metrocat-re-ltd-series-2013-1/)). The MTA came back with new deals in [2017](https://www.artemis.bm/deal-directory/metrocat-re-ltd-series-2017-1), [2020](https://www.artemis.bm/deal-directory/metrocat-re-ltd-series-2020-1) and [2023](https://www.artemis.bm/deal-directory/metrocat-re-ltd-series-2023-1/), the last one running to April 2026.

The MTA deal shows what the technology can do. It is an example, not the template: nothing in the core is shaped around it.

**Test for every design choice:** would this still work, unchanged, for a data center deal? If not, it belongs in the NOAA adapter and not in the core.

## 2. How plug and play works

Every deal is one JSON file, the **trigger spec**. Everything else reads that file.

```
 person in the dashboard ─┐
                          ├─► trigger spec ─► validate ─► replay history ─► approve ─► deploy ─► monitor ─► settle
 structuring agent ───────┘
```

| Part | Shared by all deals | New for each data source |
|---|---|---|
| Contracts (bond + trigger) | yes | |
| Spec format, validator, hash | yes | |
| Evaluator (readings → one number) | yes | |
| Replay, reporting, dashboard | yes | |
| Product file: what the API is, its metrics and units | | one JSON file |
| Adapter: fetch readings in our common shape | | one small module |

Every adapter returns the same shape, so the evaluator never knows which API it came from:

```
fetch(source_id, metric, start, end, resolution) → [{ time, value, quality }]
```

### The same format for a data center deal

Only the product, sources, metrics and thresholds change. For example, a cooling-risk bond could have one leg on peak temperature at the nearest weather station and one on hours above a limit. An uptime bond could have a leg on outage minutes from a monitoring provider.

Those deals need things NOAA doesn't: totals and time-above-a-limit as well as peaks, "falls below" as well as "rises above", and private APIs with keys. The spec has a field for each from day one (`aggregate`, `op`, product `auth`). Version 1 only implements `max` and `>=`, and the validator rejects the rest.

## 3. The trigger spec

```json
{
  "spec_version": 1,
  "product": { "id": "noaa_water_level", "version": 1 },
  "combine": "all",
  "event_window_hours": 72,
  "legs": [
    { "source_id": "8518750", "label": "The Battery", "metric": "water_level",
      "aggregate": "max", "op": ">=", "threshold": "8.0", "units": "ft_mllw", "resolution": "6min" },
    { "source_id": "8531680", "label": "Sandy Hook", "metric": "water_level",
      "aggregate": "max", "op": ">=", "threshold": "12.0", "units": "ft_mllw", "resolution": "6min" }
  ],
  "rules": {
    "source_offline": "keep_peak_so_far",
    "review_window_days": 45
  }
}
```

- One to three legs, one product per spec, one layer. `combine` is `all` or `any`.
- Thresholds are strings, so every machine hashes and calculates the same number.
- City name, notes, author and dates live next to the spec in the database, not inside it. They can change without changing the deal.

**Storage:** a new `trigger_specs` table, keyed by the spec's hash, with `draft` / `approved` / `rejected` and who wrote it (person or agent). This replaces the earlier idea of a column on `rpos`, because drafts exist before any bond does. Approved specs are never edited; a change is a new spec.

## 4. From readings to a payout

The trigger contract stays as it is. It holds one number and the bond checks `value >= threshold`. We post **how close the deal is to paying**, scaled by 1e9, and set every bond's threshold to 1e9 (1.0).

1. Per leg: peak reading ÷ threshold.
2. `all` takes the lowest leg, and the legs must peak within the same `event_window_hours`. `any` takes the highest leg.
3. Post the highest result so far. Always round down, so 0.9999999999 can never become a payout.

**Sandy, real 6-minute readings:** Battery 14.055 ÷ 8 = 1.757, Sandy Hook 13.231 ÷ 12 = 1.103. The lower one is 1.103, so it pays. Posted value: `1102583333`.

**What goes on chain, using fields that already exist:**

| Field | Value | Proves |
|---|---|---|
| Trigger `valuePath` (fixed at deploy) | SHA-256 of the spec, 64 hex characters | The terms were fixed before investors deposited |
| Report `monitorRef` | SHA-256 of the evidence file: readings, per-leg results, spec hash | Which readings produced this number |
| Trigger `endpointHash` | Hash of NOAA's public URL, not our localhost API | Anyone can check against the source |

The 64-character hash also fits Solana's `value_path` limit, if this deal type ever moves there. For now it is EVM only.

The evidence file holds a hash of each gauge's readings, so phase 3 must also store the readings themselves.

### 4.1 Review window (new contract code)

When a trigger is crossed, the bond goes into review before any money moves. The company checks the readings by hand, then confirms or corrects them.

```
Active ── threshold crossed ──► In review ── confirmed, or window ends ──► Triggered (sponsor paid)
                                    └── corrected report below threshold ──► Active
```

1. **Start:** anyone can call `startReview()` once the latest report is at or above the threshold. The bond records that report and the review deadline.
2. **Confirm:** the company calls `settle()` at any point in the window and the sponsor is paid. If the data is clear, this can be the same day.
3. **Correct:** if the readings were wrong, the company posts a corrected report with its evidence, then calls `clearReview()`. The bond only returns to Active if the new report is below the threshold. There is no way to simply say no, so every reversal leaves a public record.
4. **No answer:** once the window ends, anyone can call `finalizeReview()`, which decides on the latest report, even if it is older than `max_report_age`: at or above the threshold pays the sponsor, a corrected report below it returns the bond to Active. Company silence cannot freeze a payout.

The window length is `review_window_days` in the spec: editable from 1 to 365 days while the deal is a draft, then fixed at deploy so nobody can change it on investors. The default is 45 days, because NOAA takes about a month to verify readings. A bond in review cannot be marked matured. Bonds that never cross the threshold are unaffected.

As built (`src/catbond/CatBond.sol`, tests in `test/ReviewWindow.t.sol`):

- `InReview` is added at the end of `Status`, so 0 to 4 keep their meaning for the UI.
- The constructor takes `_reviewWindow` in seconds, after `_termDuration`, and rejects anything outside 1 to 365 days.
- `review()` returns the report that started the review (value and time), when it started, and the deadline.
- The company can still call `settle()` straight from Active on a fresh crossing report: a review confirmed on the spot. From review, `settle()` refuses if the latest report has been corrected below the threshold.
- `clearReview()` needs a later report than the one that started the review (counted by the trigger's report count, so a correction in the same second still counts), below the threshold, before the deadline.
- Investors can keep claiming vested coupon while the bond is in review.

This only touches `CatBond.sol`, and only the DEAL 011 copy. DEAL 000 and live bonds do not change: they stay a separate bond type. No Solana version for now.

## 5. What changed from `plans/noaa-water-level/spec.md`

This plan wins where the two differ. These came from reading the code and running the numbers.

1. **`max_report_age: 3600` would have meant 3,600 days.** Our product files measure it in days. NOAA uses `2`, with a report posted daily and right after a threshold is crossed.
2. **The spec hash moves to the trigger itself.** Sending it with each report would not show that the terms were unchanged since launch.
3. **Both gauges must peak in the same storm.** Without an event window, a multi-year bond could pay on Battery in one year and Sandy Hook in another.
4. **An offline gauge must not freeze the bond.** The contract cannot settle *or* mature without a fresh report, so investor money would be stuck. The review window covers a triggered bond, but normal maturity still needs a fresh report. If NOAA answers but has no readings, we keep the peak so far and keep reporting. If the call itself fails, we post nothing and alert.
5. **The monitor needs per-deal storage.** It currently keys readings by product and metric, so two NOAA deals would overwrite each other. It also requires an API key on every product, and NOAA has none.
6. **The UI assumes dollars.** Deal, Admin and map views would show a NOAA threshold of 1.0 as "$1B". They need to read the trigger's units.

### What the history says about the example trigger

NOAA daily highs, 1950 to October 2026 (some days missing), both gauges required within about 3 days:

| Battery / Sandy Hook | Years it would have paid |
|---|---|
| 8 ft / 12 ft (our example) | 1: 2012 |
| 9 ft / 9 ft | 5: 1953, 1960, 1992, 2011, 2012 |
| 8.5 ft / 8.5 ft | 11 |
| 8 ft / 8 ft | 21 |

**Paying once in about 76 years is what a cat bond should look like.** That is roughly 1.3% a year. For comparison, the modelled expected loss was 0.888% on the MTA's 2020 bond and 2.25% on its 2017 bond (which also covered earthquakes). Ours is a simple count of past events, not a modelled figure, so it is a sanity check and not something to quote to investors. The 8 to 9 ft versions pay far too often to be cat bonds.

One thing to know when presenting it: Sandy Hook at 12 ft sets the risk. Battery was far above 8 ft the only time that happened, so in this history the second gauge never changes the result. It still shows off multi-source triggers and confirms the storm on a second gauge. The dashboard shows how much each leg contributes, as information and not as a warning.

Sandy Hook also went offline at 13.231 ft, its highest reading, so its true peak is unknown. The existing test plan expects a 12.1 ft threshold to miss; at 6-minute data it pays. Use 13.3 ft for that test.

## 6. Agentic structuring

An agent is another author of the same file, with no special path.

- **It gets:** the spec format, the product list, and the validate and replay tools.
- **It returns:** a draft spec, its replay results, and a short reason for each gauge and threshold.
- **It cannot:** approve, deploy, post reports, or add an API. A person does those.

Replay results come from our evaluator, never from the agent's own arithmetic.

## 7. Build order

Each phase ends with something we can check.

| # | Build | Done when |
|---|---|---|
| 0 | `DEAL 011/` with copied contracts | **Done.** 57 of 57 tests pass, files identical to DEAL 000 |
| 1 | **Core:** spec validator and hash, evaluator, NOAA product file and adapter, replay | **Done.** Replaying Sandy gives `1102583333`; the table in §5 is reproduced |
| 2 | **Structuring dashboard** (§7.1) | **Built.** Saving drafts needs the `trigger_specs` migration run in Supabase |
| 3 | **On-chain run:** review window with tests (**done**), deploy script (**done**, §7.3), reporter (**done**, §7.4), Sandy end to end (**done**), monitor (**done**, §7.5), unit-aware UI (**done**, §7.6) | On local Anvil: Sandy goes into review and pays, a corrected report returns to Active, an ignored review still pays, a calm week matures (**all pass**, `sandy_e2e.py`) |
| 4 | **Second data source:** weather-station daily maximum temperature (**done**, §7.7) | It ships with a product file and adapter only, and no core changes (**met**: no core file changed) |
| 5 | **Structuring agent** (**built**, §7.8) | It drafts a valid MTA spec from a plain-English brief (**not yet run live**: needs Claude credentials) |
| 6 | **Base Sepolia** (code **built**, §7.9; first deploy waits on the steps listed there), then the approvals queue in `plans/noaa-water-level/README.md` | One full deal on testnet |

Phase 4 is the real test of the thesis, so the second source should be **a different kind of risk, not more water gauges**. Weather-station temperature is the best candidate: it is public, and it is the first building block for a data center cooling deal. USGS gauges can come later if a sponsor needs them.

**Where code goes:** the core goes in `ui/api/` beside `_triggers.py`, because the deployed site can only reach that folder and the monitor already imports from it. `DEAL 011/` holds only this deal's contracts, scripts and specs. `run.sh` was not copied: it calls `api/deploy_deal.py`, which always deploys DEAL 000. DEAL 011 has its own `deploy.py` (§7.3).

### 7.1 Dashboard, first version

Staff only, at `/structure`, linked from Admin. Same ghost theme and sections as Build a Bond:

1. **Risk modeling (soon).** A small workbench that turns historical data into loss distributions, which then feed trigger levels in Structuring. A placeholder today.
2. **Structuring.** Four tabs: **Sources** (up to three), **Trigger** (a level per source on its history, all or any, event window, review window), **Replay** (years paid, closest misses, what each source adds) and **Save** (save, copy or paste the deal as JSON). Pasting is also how an agent's draft gets in.
3. **Management.** Saved deals with approve and reject, data source status, and live triggers.

**To run it:** `python3 ui/api/index.py` and `npm run dev` in `ui/`. NOAA is read directly (§7.9). Saving and reviewing deals also needs `ADMIN_API_KEY` in `.env` and `supabase/migrations/20261215000000_trigger_specs.sql` run in the Supabase SQL Editor.

Deal terms (raise, coupon, dates) and deploying come with phase 3.

### 7.2 Using the core today

From the repo root (NOAA is read directly):

```bash
# When would this deal have paid since 1950? (about 30 seconds)
python3 ui/api/_replay.py "DEAL 011/specs/mta-demo.v1.json"

# Evaluate one period exactly as a live bond would
python3 ui/api/_replay.py "DEAL 011/specs/mta-demo.v1.json" --settle --from 2012-10-28 --to 2012-11-01

python3 -m pytest ui/api/test_structuring.py
```

| File in `ui/api/` | Job |
|---|---|
| `_products/*.json` | What each data source offers. Separate from `api/products`, which the NatCat monitor polls |
| `_spec.py` | Validate and hash a spec |
| `_sources.py` | Adapters, one function per data source |
| `_evaluator.py` | Readings in, one number and its evidence hash out |
| `_replay.py` | Replay against history, and the commands above |

The dashboard replays from saved history (`_history.py`), fetched once a day per station, so changes show in about a second. Settlement always reads the source directly.

### 7.3 Deploying a deal

A **deal file** (`deals/*.json`) names a spec, pins its hash, and gives the money terms: sponsor, company, token, coupon, coverage, minimum, subscription and term in days, exposure. `deploy.py` refuses it if the spec is invalid or no longer matches the pinned hash, so only a reviewed spec can be deployed. The review window comes from the spec, not the deal file, because it is part of what investors buy.

```bash
python3 "DEAL 011/deploy.py" "DEAL 011/deals/mta-demo.local.json" --check   # validate and print, no chain
anvil &
python3 "DEAL 011/deploy.py" "DEAL 011/deals/mta-demo.local.json"           # deploy, verify, write the record
python3 -m pytest "DEAL 011/test_deploy.py"                                  # includes two runs on a throwaway anvil
```

It deploys `ApiTrigger` (valuePath = spec hash, units `ratio_1e9`, `max_report_age` converted from days) and `CatBond` (threshold 1e9, review window from the spec) through the generic `script/DeployDeal.s.sol`. On a local chain with `"token": null` it also deploys a test RDX and funds `local_fund`. It then reads every constructor value back from the chain and stops on any difference, and writes `deployments/<chain id>/<deal id>.json` with the addresses and the exact spec for the reporter. Only chain 31337 is allowed until phase 6.

Not yet: linking the bond to its `trigger_specs` row in Supabase, which belongs with the approvals queue in phase 6.

### 7.4 Reporting

`report.py` posts one report for a deployed bond. It reads the record from `deploy.py`, evaluates the spec from the bond's `activeStart` to now, saves the evidence file, then calls `postReport(value, monitorRef)`.

```bash
python3 "DEAL 011/report.py" "DEAL 011/deployments/31337/mta-demo-local.json"            # live, cover period to now
python3 "DEAL 011/report.py" <record> --dry-run                                           # evaluate and save, post nothing
python3 "DEAL 011/report.py" <record> --correct "reason"                                  # post a lower value (a correction)
python3 "DEAL 011/report.py" --verify "DEAL 011/evidence/31337/<deal>/<ref>.json"         # anyone can re-check a report
python3 "DEAL 011/sandy_e2e.py"                                                           # the five scenarios below
```

- **The evidence file** holds the spec, the period, every reading used, the per-leg peaks and scores, the value, where the readings came from, and any correction reason. `monitorRef` is the SHA-256 of the file in canonical JSON, and the file is saved before posting, so every on-chain report has its file. `--verify` recomputes the hash and the value from the file alone; changing one reading fails it.
- **It refuses to post** if the record's spec doesn't hash to the trigger's on-chain `valuePath`, if the signer isn't the trigger's reporter, if the bond isn't Active or in review, or if any source can't be read in full (an unreachable API is never "no event").
- **Lowering a report needs `--correct "reason"`.** That is how the company corrects a review, so every reversal carries a reason.
- **Only a local chain** may replay another period (`--from`/`--to`) or read a fixture file. The evidence file records both. On any other chain the period is always the bond's own cover period.

**Sandy end to end** (`sandy_e2e.py`, also run by `test_report.py`) starts a throwaway anvil and deploys a bond for each scenario, using real NOAA readings in `fixtures/` (Sandy 2012 and a calm week in June 2013):

| Scenario | Result |
|---|---|
| Sandy pays after review | Value `1102583333`. A stranger starts the review, no money moves, the company confirms, the sponsor gets 1,000,000 RDX and the investor the full 50,000 RDX coupon |
| A correction returns to Active | A lower report without a reason is refused. With a reason it posts `532250000`; `settle()` then refuses and `clearReview()` returns the bond to Active |
| An ignored review still pays | Finalizing is refused on day 44. After 45 days of company silence a stranger finalizes and the sponsor is paid |
| A calm term matures | A review can't start. At maturity the investor withdraws 1,050,000 RDX |
| An unreadable source posts nothing | With NOAA unreachable the reporter stops; the report count is unchanged |

Run live, the same Sandy period gives the same `1102583333` (through water-level-api, and again on 2026-12-27 reading NOAA directly).

### 7.5 Monitoring

`monitor.py` keeps every bond in `deployments/<chain id>/` reported and moving. One pass reads each bond on chain and does what is due:

| Bond is | The monitor |
|---|---|
| Active | Posts a report when the last one is older than half of `max_report_age` (1 day for NOAA), so a report never goes stale between passes. If the value crosses the threshold, it starts the review at once. Past maturity, it tells the company the bond can be marked matured |
| In review | Posts nothing. Re-evaluates, and tells the company if the readings no longer support the payout or the deadline is under 7 days away. Once the deadline passes, it calls `finalizeReview()` |
| Anything else | Nothing |

It only does what anyone may do. It never calls `settle()`, `clearReview()` or `markMatured()`, and never posts a lower value: each of those is an alert for the company. A source that can't be read is an error alert that says when the latest report goes stale, and nothing is posted.

```bash
python3 "DEAL 011/monitor.py"                     # one pass; exit code 1 if any alert is an error
python3 "DEAL 011/monitor.py" --dry-run           # say what it would do, send nothing
python3 "DEAL 011/monitor.py" --loop --every 900  # keep running
# or cron, every 15 minutes:
# */15 * * * * cd /path/to/repo && python3 "DEAL 011/monitor.py" >> "DEAL 011/monitor/cron.log" 2>&1
```

Alerts are printed and appended to `monitor/<chain id>/alerts.jsonl`. Tested in `test_monitor.py` against a throwaway anvil: a calm bond stays fresh, a storm starts the review and later finalizes, revised readings go to the company, a source outage posts nothing. Run live against NOAA on 2026-12-23 it posted `259416666` (The Battery 3.44 ft, Sandy Hook 3.11 ft) and the next pass found nothing due.

**Where it runs:** a GitHub Actions schedule for Base Sepolia (§7.9). A failed run is the alert: GitHub emails it. Slack can come later.

### 7.6 The bond page

`/deal` recognises an API deal by its trigger's units (`ratio_1e9`) and shows it in the deal's own terms. DEAL 000 bonds render exactly as before.

- **Terms:** "Pays if The Battery ≥ 8.0 ft and Sandy Hook ≥ 12.0 ft, within 72 hours", read from the spec whose hash is on the trigger.
- **Gauge readings:** each gauge's peak this cover period against its trigger level, with the time and verified or preliminary, from the latest report's evidence file, plus a link to that file.
- **Trigger status:** a score bar with the 1.0 mark, report age against `max_report_age`, and the spec hash. Below trigger, crossed, in review, paid out or matured.
- **Review:** when a report crosses, anyone can start the review. In review it shows when it started, the deadline and days left, and what happens if the company is silent. The company wallet sees Confirm payout and Clear review (enabled only once a corrected report is below the trigger); after the deadline anyone sees Finalize review.
- Coupon claims stay open during review. The NatCat news panel is hidden on API deals.

The API serves the spec and evidence by their on-chain hashes and checks each file against its hash first: `GET /api/structuring/deal/<spec hash>` and `GET /api/structuring/evidence/<monitorRef>` (`ui/api/_evidence.py`). Checked in a browser against a local chain: a crossed Sandy bond, a calm bond, the same bond in review (ghost theme), and a DEAL 000 bond unchanged.

**Not yet:** the deployed site has no `DEAL 011/` folder, so evidence and specs need to move to storage (phase 6). Supabase's `rpos.chain_status` doesn't allow `in_review` yet; that matters once DEAL 011 bonds are linked to rows, also phase 6. The company buttons weren't clicked in the browser (no wallet in the test browser); the same contract calls pass on chain in `sandy_e2e.py`.

### 7.7 Adding a data source (phase 4: weather-station temperature)

What it took to add NOAA weather-station temperature, the building block for data center heat deals:

| Added | File |
|---|---|
| Product file | `ui/api/_products/weather_station_temp.v1.json`: metric `daily_max_temp`, units `deg_f` (°F), daily |
| Adapter + catalog | `ncei_daily` and `ncei_catalog` in `ui/api/_sources.py`, registered in `ADAPTERS` / `CATALOGS` |
| Station list | `ui/api/_catalogs/weather_stations.json`: 18 stations near data center markets, each checked against NOAA's station search |
| Example deal | `specs/ashburn-heat.v1.json`, `deals/ashburn-heat.local.json`, real readings in `fixtures/dulles_*.json` |

Nothing in the spec validator, evaluator, replay, history, reporter, deploy script, monitor, contracts, dashboard or bond page changed. The dashboard offered the new source, replayed it and drew its chart in °F as soon as the product file existed; the bond page showed it in °F.

**The source:** NOAA NCEI's daily summaries (GHCN-Daily `TMAX`), read directly from NCEI's public data service, no key. This is the official daily maximum, the usual reference for weather contracts. A value that fails NOAA's quality checks is treated as missing. Each day is dated at its start, so a day that began before cover doesn't count.

**The example:** Washington Dulles (next to the Ashburn data center cluster), pays at **104 °F**. Since 1960 that happened in 1983, 1988 and 2011 (105 °F on 2011-07-22), about 1 year in 22; closest miss 103 °F. Reported live from NCEI, July 2011 gives `1009615384`. `test_heat.py` deploys it on a local chain: the heat wave goes into review and pays, a 95 °F summer doesn't, and the monitor starts the review by itself.

**Limits to know:**
- **Lag:** NCEI's daily values arrive about 10 to 14 days after the day (2026-12-27 showed data to 2026-12-16). Fine inside a 45-day review, but a payout follows a heat wave by weeks, not days.
- **No real-time readings yet:** NOAA's real-time observations API keeps only about 7 days, so it can't rebuild the peak over a whole cover period on its own. Real-time needs us to keep the readings we report (the evidence files already hold them), which is a core change for later. NCEI's hourly data returned nothing for the last 90 days.
- **Heat only:** the spec supports `max` and `>=` with positive thresholds, so a freeze trigger (minimum temperature, `<=`, below zero) and "3 days in a row above 100 °F" each need a new `aggregate` or `op`: small core changes when a deal needs them.

### 7.8 The structuring agent (phase 5)

`ui/api/_agent.py`, the Agent tab on the dashboard, and `POST /api/structuring/agent` (admin key). A person writes a brief in plain English; the agent returns a draft spec, a name, a summary, why it chose that structure, and for each leg why that source and why that level.

**What it can use:** six tools, all read-only: `list_products`, `search_sources`, `source_history` (yearly peaks from the same history the dashboard charts), `validate_spec`, `replay_spec` (the dashboard's replay, exactly), and `submit_draft`, which checks the draft is valid and has a reason for every leg before accepting it. It has no tool that saves, approves, deploys, reports or reaches any URL.

**Numbers are ours:** after it submits, the server replays the draft again and returns that replay. The dashboard shows only that replay, labelled as ours.

**A person stays in charge:** "Review this draft" loads it into the Trigger, Replay and Save tabs like any other draft. Saving records it with `author_kind: agent`, so Management marks it "(agent)". It then goes through the same approve or reject step as a person's draft.

**How it runs:** Claude Opus 5.6 (`claude-opus-5-6`) through the Anthropic Python SDK, effort `high`, prompt caching across turns, Anthropic's server-side fallback if a request is refused, strict tool schemas, and at most 24 model calls per brief. A draft takes a minute or two; the result reports the tokens used. Opus 5.6 needs 30-day data retention on the Claude account. The brief and the tool results (public NOAA data) go to Anthropic; no keys or customer data do.

**Run it:** set `ANTHROPIC_API_KEY` in `.env` (or sign in with the `ant` CLI), then use the Agent tab, or

    python3 ui/api/_agent.py "The MTA needs cover for its lower Manhattan tunnels against a Sandy-class storm surge"

`test_agent.py` covers the harness with a scripted fake model (no API calls).

### 7.9 Base Sepolia (phase 6)

What a deal needs on a real network, built 2026-12-27. Nothing has been deployed yet: the first deploy needs the steps at the end.

**NOAA directly, no water-level-api.** The tide-gauge product now uses the adapter `noaa_coops` in `ui/api/_sources.py`, which makes the same NOAA requests water-level-api made (daily maxima from 6-minute data where NOAA has it, hourly before that). Compared side by side on 2026-12-27 over about 78,000 readings (The Battery and Sandy Hook during Sandy, a recent stretch with preliminary data, and the full daily record of three gauges), every reading matched exactly, as did the station list. Sandy still settles at `1102583333`. The reporter, the monitor and the deployed site can all reach NOAA with nothing of ours in between. `water_level_api` stays registered for offline work.

**Deploying** (`deploy.py`, chain 84532). Before anything is sent:
- The spec must be **approved** in the dashboard. This is the approval step for terms: an unreviewed spec can't go on a live chain.
- Company and reporter must be the RHODEX company wallet. The site only lists bonds and triggers that wallet owns and reports to.
- The token must be a real deployed token. The MTA testnet deal uses RDX, the RHODEX test dollar on Base Sepolia (`0xFF1B1F6CAF27C50e51f88D59477B6ac985aba643`, 6 decimals): plenty in the demo wallets to size it like a real deal ($100M cover, $250k minimum). Base Sepolia USDC works too. The deal needs a `listing` block (cedant, description). Its `deal_id` can't be all digits, or the site would read it as an existing record's id.
- `--yes` is required, and the deployer key comes only from `DEPLOYER_PK`, never the anvil key.

After the usual read-back of every constructor value, it **lists the deal on the site**. It registers the trigger (scope `deal`) and creates the bond's record, reading each back from the chain with the same checks the API runs. `deploy.py --list <record>` retries that step. The record goes in `deployments/84532/`, which is committed: it is what the monitor reads.

**Evidence and terms on the site.** Reports store their evidence file in Supabase (`deal_evidence`) as the exact canonical text, and read it back, **before** posting. If storing fails, nothing is posted. The bond page finds a deal's terms in `trigger_specs` (approved only) and a report's evidence in `deal_evidence`. Both are checked against the on-chain hash before they are shown. Local files are still read first, so local deals work as before.

**Status.** The site's bond status understands `in_review` (CatBond status 5). The monitor copies the chain's status and the trigger's latest report onto the site after each pass on a live chain.

**Hosting the monitor.** `.github/workflows/deal011-monitor.yml` runs one pass every 6 hours. Exit 1 means an error; exit 2 (`--fail-on-action`) means the company has a decision to make, such as a review that started. Either way GitHub emails. Schedules only run from the default branch, so it starts when this branch merges.

**Tests:** `test_live.py` (19): live-chain refusals, listing order, evidence stored before posting, no anvil key on a live chain, site sync. `ui/api/test_store.py` (5) covers storage, and the evidence tests cover the hosted lookups.

**Limit to fix before mainnet: evidence size.** Each evidence file holds every reading since cover began, so storage grows with the square of the term. A 30-day testnet term comes to about 15 MB in total; a one-year bond would reach gigabytes. Before mainnet, store each day's readings once and have the evidence file list them by hash. That changes the evidence format, not the spec or the contracts. The testnet deal is 30 days for this reason.

**First deploy, in order:**
1. Run `supabase/migrations/20261215000000_trigger_specs.sql` (if not yet) and `20261227000000_deal011_testnet.sql` in the Supabase SQL Editor. Add `ADMIN_API_KEY` to `.env`.
2. In the dashboard, load the MTA example, save it, and approve it.
3. Fill in `sponsor` in `deals/mta-surge.base-sepolia.json`: your Base Sepolia wallet. It can't be the company wallet. `deploy.py <deal> --check` should then pass.
4. Fund the deployer with a little Base Sepolia ETH, and the company wallet too: it posts the reports.
5. `DEPLOYER_PK=… python3 "DEAL 011/deploy.py" "DEAL 011/deals/mta-surge.base-sepolia.json" --rpc https://sepolia.base.org --yes`
6. First report: `REPORTER_PK=… python3 "DEAL 011/monitor.py" --rpc https://sepolia.base.org`, once the bond is Active (fund the coupon, invest, and wait out the 1-day subscription).
7. For the schedule, add the secrets listed in the workflow file.

### 7.10 Dashboard, second version (next)

The first version (§7.1) covers drafting: sources, trigger, replay, agent, save and approve. This version covers what happens after approval, and it comes before any public pages: the public views reuse its parts. It draws on `plans/launch-readiness/README.md` §3 and `plans/noaa-water-level/spec.md` §6.

In build order:

1. **Live deals** (**built** 2026-12-27; Management, replacing "Live triggers"). One row per deployed API deal, on every network:
   - its status, including In review with the days left
   - its current score against 1.0
   - how old the last report is against `max_report_age`, flagged when stale
   - each gauge's latest peak against its threshold
   - links to the evidence and the bond page

   Data: a new `GET /api/structuring/live`, joining the site's bond and trigger rows with the latest evidence. Staff see what the monitor sees, without a terminal.

   As built: `ui/api/_live.py` finds the site's listed bonds on API triggers, plus local deployment records when not on Vercel. It reads each bond from its chain: status, review, latest report, product config. Terms and evidence come by their on-chain hashes. It caches for 30 seconds; Refresh skips the cache. Each deal lists what needs attention: in review with days left, crossed but no review started, stale, no report yet, a gauge with no readings, terms or evidence missing. A bond that can't be read is listed with its reason, not hidden. The bond page now opens from `/deal?bond=0x…`. Tests: `test_live_deals.py` (8).
2. **Readings over time.** A chart of each gauge across the cover period against its threshold, with every report marked, built from the evidence files. It goes on Live deals first. The bond page reuses it.
3. **Deal terms and deploy.** The Save tab gains the money terms (sponsor, coverage, minimum, coupon, subscription and term days, cedant, description) and the network. Once the spec is approved, it produces the deal file `deploy.py` reads, shows the exact command, and runs the same checks as `--check`. Deploying from the browser with a wallet, as Admin does for DEAL 000, can come after testnet.
4. **Readiness matrix.** Products × networks: is there a live, fresh deal, and is the product's source answering?
5. **Risk modeling.** The workbench now marked "soon": history into a loss distribution that feeds trigger levels. It is the largest piece and doesn't block the others.

**Then the public pages:** a list of live deals, and the readings chart on the bond page.

## 8. Decisions

**Decided (2026-12-15)**

| Question | Decision |
|---|---|
| How are payouts checked? | A review window in the contract, verified by hand by the company (§4.1) |
| How long is the review window? | 45 days by default, editable per deal |
| When does cover start? | Immediately, when the bond goes Active |
| How closely do we follow the MTA deal? | It is the showcase. Keep the core general |
| How often should the example pay? | Rarely. Keep 8 ft / 12 ft |
| How does DEAL 011 relate to DEAL 000? | Separate bond types. DEAL 000 is not changed to match (2026-12-23) |
| Which chains? | EVM only for now; no Solana port (2026-12-23) |

**Still my defaults, change any of them here**

| # | Question | Default | Why |
|---|---|---|---|
| 1 | What if the company never responds? | The sponsor is paid on the latest report | Otherwise silence blocks a valid claim |
| 2 | Peak or sustained level? | Peak 6-minute reading | Simplest to check; sustained can be a later `aggregate` |
| 3 | Gauge goes offline? | Peak so far counts | Gauges fail in the events that matter; Sandy Hook did |
| 4 | Same-event window for `all`? | 72 hours, set per deal | Covers one storm; other risks will need other values |
| 5 | Where does `water-level-api` run? | **Nowhere: the product reads NOAA directly** (2026-12-27, §7.9) | Same requests, identical readings, one less service |

**Two limits to be open about.** The company posts the reports and also runs the review, so investors and sponsors are trusting us; the window makes our actions visible, not independent. And with cover starting immediately, a bond can go Active while a storm is already forecast, so staff should check the forecast before opening a deal to investors.

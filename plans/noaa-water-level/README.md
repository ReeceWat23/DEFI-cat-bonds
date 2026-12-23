# NOAA Water-Level Bonds (MTA demo)

Status: **plan only.** No contract code changes yet.

**Current plan: [DEAL 011/PLAN.md](../../DEAL%20011/PLAN.md)** (2026-12-15). It wins where it differs from the files here.

## What we're building


General infra for API based deals and validating this with our noaa deals ( this is our anchor )

A new product in the Build a Bond page: **NOAA tide gauges**.

1. Pick NOAA as the product.
2. Pick a city (e.g. NYC), which lists its gauges.
3. Pick up to 3 stations and set a trigger height for each one.
4. Accept. We save the whole setup (city, stations, query params, product + API info) as **one JSON blob** on the bond in Supabase.
5. During the deal, our monitor calls the water-level API for each station, checks each leg, and posts one result to the bond's trigger on Solana.

The test case is an MTA-style storm-surge bond: NYC, The Battery > 8 ft **and** Sandy Hook > 12 ft, so it pays.

## Why it matters (business case)

Right now every bond reads a single number (NatCat loss). That's fine for general deals, but the real money is in **custom deals**: a sponsor like the MTA wants to be paid on *their* risk, measured *their* way.

This turns us into a **structuring service**:

- **We wire up specialized data sources** (NOAA tide gauges today; wind, rain, quake, and WeatherNext later) as versioned products. Each new source is a JSON product file plus a small adapter, not a rewrite.
- **We build multi-condition triggers** ("gauge A and gauge B both over X") that a sponsor couldn't easily set up themselves.
- **Settlement can be checked by anyone.** Every saved trigger keeps the exact API call it settles on, and every reading keeps gauge, time, value, and whether NOAA has verified it, so anyone can rerun the check later.
- **Same rails, any peril.** The bond contract doesn't care where the number comes from. General deals use shared products, custom deals get a bespoke one. That's the general vs. specialized split we already built.

Down the line this probably needs a **structuring dashboard** (see [spec.md §6](spec.md#6-structuring-dashboard-later)): a sandbox where we try out new APIs, replay past storms against a draft trigger, and see how often it would have paid before we take it to a sponsor.

## Files

- [spec.md](spec.md): data structure, UI, settlement flow, rules, open questions
- [test-plan.md](test-plan.md): end-to-end test on the Solana build (DEAL001)

## Next stage: bond approvals terminal

The NOAA stage adds new UIs (structured deal types, custom triggers), so it also adds a **terminal for new bonds**: a staff-only queue where every new bond waits for approval before it shows on the site.

**Why:** anyone can deploy a CatBond that names our company wallet, because the wallet is just a constructor argument. The launch protections (2026-12-12) stop that bond from taking over an existing listing and require its trigger to be one we saved, but a stranger can still list a *new* bond on one of our real triggers with whatever name and description they like. Approval is the control that closes that.

**Launch (controlled tests):** no queue. The protections in `ui/api/index.py` are enough with a small, known set of testers. If abuse shows up, set `BOND_CREATE_KEY_REQUIRED=1` in Vercel: creating a bond record then needs the admin key, so only staff can post.

**Build:**
- `rpos.approval_status`: `pending` | `approved` | `rejected`, `approved_at`, `approved_by`, `reviewer_note`. New rows start `pending`. Existing bonds are backfilled to `approved`.
- Public `GET /api/bonds` and the bond page list `approved` only. A sponsor sees their own pending bond by link.
- Approvals terminal (new Admin section, or the structuring page): newest first, each row shows the on-chain facts next to what the sponsor typed (company wallet, trigger and its status, sponsor address, raise, maturity, cedant, description) and flags mismatches. Approve / reject with a note.
- Approve and reject are admin-key writes (a signed company-wallet message later, with the rest of staff auth).
- Custom (structured) deals: the same queue, plus a check that the trigger spec hash matches the on-chain `monitor_ref`.
- Notify staff when something is pending (email or push; decide at build).

**Open questions:** auto-approve bonds from allow-listed sponsor addresses? SLA for review? Should a rejected bond be hidden or marked as rejected on its page?

## API check (2026-11-20)

The local `water-level-api` (`~/water-level-api/backend`, port 3000) wasn't running, so I started it and checked:

| Check | Result |
|---|---|
| `GET /health` | ok |
| `GET /locations` | `nyc` → The Battery 8518750, Sandy Hook 8531680, Kings Point 8516945 |
| `GET /stations` | full station list returns |
| `GET /locations/nyc/historical` Sandy, 10/29–10/30/2012 hourly | Battery peak **13.99 ft**, Sandy Hook **12.03 ft** (gauge died after 24 readings), Kings Point **14.31 ft**, all verified |
| `GET /stations/8518750/latest` | 4.25 ft, preliminary, about 5 min old |
| Unknown station | 404 |

Heads up: Sandy Hook during Sandy only *just* clears 12 ft (12.03 at hourly) before the gauge went offline. That makes it a great test for resolution and gauge-outage rules.

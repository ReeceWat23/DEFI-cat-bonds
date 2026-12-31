# Launch readiness plan

Status: **plan only.** Written 2026-12-01. Edit the open questions inline (§7).

Order of work, as agreed:

1. Solana bonds launch the same way mainnet (EVM) bonds do
2. Products + deal types stored separately in Supabase, with trigger-readiness checks
3. Internal structuring page (evolution of Admin + Build a Bond)
4. Simplify the home page (last)

---

## 0. Where we are (verified in the repo)


| Area                     | State                                                                                                                                                                                            |
| ------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Solana program (DEAL001) | Payer-seeded `create_bond`, sponsor is an address. 24 LiteSVM tests. Deployed to devnet.                                                                                                         |
| Devnet                   | 2 test bonds + 2 canonical triggers (`economic`, `industry`) in `ui/src/chains/solana/devnet.json`. **One full lifecycle on Circle USDC is still unchecked** (DEAL001/README TODO).              |
| Post deal (Build page)   | Defaults to Solana when a Solana network exists (ReviewSection). Handshake: draft row in Supabase → deploy on-chain → link address back.                                                         |
| Triggers                 | Canonical triggers are **hardcoded per network** (`devnet.json` / `constants/abis.js`). Nothing in Supabase says which triggers exist or which product they serve.                               |
| Products                 | JSON files in `api/products/public/` (only `natcat_loss` v1-v3). `rpos.product_id` / `product_version` / `trigger_type` are loose text columns. `private/` is empty.                             |
| Supabase                 | `rpos` (bonds), `natcat` (loss reports). No products, deal types or triggers tables. MCP couldn't reach the DB today ("possibly not accessible"), so table list above comes from the migrations. |
| NOAA                     | Plan only, `trigger_spec jsonb` on `rpos`, one blob per deal.                                                                                                                                    |


---



## 1. Solana launch parity with EVM

Goal: a sponsor can post a Solana deal from Build a Bond, investors can fund it, it settles, and nothing needs a terminal.

Checklist (each needs a test or a manual run logged in `TESTING.md`):

- [x] **Full devnet lifecycle with Circle USDC**: create → fund coupon → invest → report → trigger or mature → claim/withdraw. This is the one unchecked TODO in DEAL001.
- [x] **Post deal on Solana end to end from the UI** (not `setup-devnet.ts`): draft row → deploy → link, with a wallet that is *not* the deployer.
- [x] **Failure paths in the handshake**: deploy succeeds but link-bond fails (today fire-and-forget, `ReviewSection.jsx:163`). Needs a retry or a "reconcile" action, otherwise a live bond has no Supabase row.
- [ ] **Mainnet config**: `registry.js` has no Solana mainnet entry. Needs RPC (paid, not the public one), program deploy, upgrade authority plan (multisig vs. deployer key), mainnet USDC mint.
- [ ] **Company wallet / reporter key** on Solana mainnet: where it lives, who can sign, rotation. Same question for the monitor key.
- [ ] **Canonical triggers for mainnet** deployed and recorded (see §2, which replaces the hardcoded list).
- [ ] **Parity pass**: roles and permissions match EVM CatBond (memory: Solana/EVM parity rule). Run the Foundry-vs-LiteSVM test gap list (24 vs ~70) and decide which gaps block launch.
- [ ] **Audit / review decision** for the Anchor program before mainnet funds.

---



## 2. Products, deal types and triggers in Supabase



### The problem

A bond currently names a trigger address and (loosely) a product. Nothing answers:

- "When a Solana economic-loss deal ships, is there a live trigger ready for it?"
- "Is that trigger being reported to, and is the data fresh?"
- "Which deals share this master trigger?"

Master / aggregate triggers serve many deals, so **we (the company) must make every generic product live** (deploy the trigger, run the monitor, post reports) before any deal that depends on it can be posted.

### Proposed tables

```
products          one row per (product_id, version): the API definition
                  endpoint, method, auth secret NAME, value_paths, units,
                  update_frequency, max_report_age, status, definition jsonb
                  (api/products/*.json stays source of truth; table is a synced index)

deal_types        what a sponsor can pick in Build a Bond
                  id, name (e.g. 'econ_loss', 'ilw_industry', 'noaa_water_level'),
                  product_id + metric, kind ('generic' | 'structured'),
                  param_schema jsonb (what the structuring UI collects),
                  ui_component, status

triggers          every deployed trigger, any chain
                  id, network (CAIP-2), address, product_id, product_version,
                  metric, scope ('master' | 'deal'), owner,
                  status ('deploying'|'live'|'stale'|'retired'),
                  last_report_at, last_value, reporter, created_at
                  unique (network, address)

deal_type_triggers  (the readiness link)
                  deal_type_id, network, trigger_id
                  -> "econ_loss on Solana devnet is served by trigger X"
```

`rpos` gains `deal_type_id`, `trigger_id` (fk), `trigger_spec jsonb` (NOAA / structured params), and keeps `network`. `product_id`, `product_version`, `trigger_type` text columns get backfilled then dropped.

### Readiness check (the thing you asked about)

A view `deal_type_readiness(deal_type_id, network)` returns `ready` only when:

1. a `triggers` row exists on that network for the deal type's product + metric,
2. `status = 'live'`,
3. `last_report_at` is within the product's `max_report_age`,
4. the product is `active` (not deprecated).

Enforced in three places:

- **Build a Bond**: deal types with no ready trigger on the chosen network are disabled with the reason ("no live trigger on Solana mainnet yet").
- **Post deal**: re-checks right before deploy (server-side, in `POST /bonds`), so a stale UI can't ship a deal with nothing behind it.
- **Admin / structuring page**: a readiness matrix, deal types x networks, so we see gaps before a sponsor does.

For **deal-scoped triggers** (private / structured): Post deal creates the trigger first, then the bond, then marks the trigger live once the monitor is attached. The bond isn't shown publicly until its trigger is `live`.

### Less on chain

With `products` + `trigger_spec` in Supabase, the chain only needs: trigger address, threshold, and a `monitor_ref` hash of the spec. API URL, params, station lists and value paths are fetched from Supabase by the monitor and evaluator. Proves what a report was computed from via `sha256(trigger_spec)` (as in the NOAA plan §2).

### NOAA plan fit

`plans/noaa-water-level/spec.md` becomes the first **structured** deal type:
`deal_types.kind = 'structured'`, `param_schema` describes city / stations / thresholds, the saved blob is `rpos.trigger_spec`. §4 (min/max ratio settlement) works unchanged. Its §7 open questions still apply, plus hosting of `water-level-api` for launch.

### Work items

1. Migration: `products`, `deal_types`, `triggers`, `deal_type_triggers`, `deal_type_readiness` view, `rpos` columns, RLS (read public for products/deal_types/readiness, writes service-role only).
2. Sync script: `api/products/*.json` → `products` table; seed `deal_types` for econ + industry.
3. Backfill: register existing canonical triggers (devnet Solana, anvil, any testnet EVM) into `triggers`; backfill `rpos.trigger_id`.
4. API: `GET /deal-types?network=` (with readiness), `POST /triggers` (register after deploy), readiness re-check inside `POST /bonds`.
5. Monitor: write `last_report_at` / `last_value` / status transitions back to `triggers`.
6. Build page: read deal types from the API instead of `TRIGGER_TYPES` in `historicalLoss.js`.

---



## 3. Internal structuring page

Evolution of `AdminPage.jsx` (1107 lines, hand-rolled step flow) and `BuildBondPage.jsx` (public workshop). Staff-only (password gate stays for now).

Sections:

1. **Products**: list, health from the monitor, add / draft a product (endpoint, value path, sample call).
2. **Deal types**: define a structured type, attach param schema + UI component.
3. **Triggers**: deploy a master trigger or a per-deal trigger on any network, register it, post the first report, see readiness.
4. **Readiness matrix**: deal types x networks (from §2).
5. **Structure a deal**: build a bond for a sponsor using a deal type, backtest / replay a past event against the draft `trigger_spec` (NOAA spec §6), then Post.
6. **Live deals**: current ratio / value, last report, stale flags.

Admin's deploy-trigger and manage-bond steps move into this page; Build a Bond stays the public workshop and shares components (`HistoricalChart`, `LiveBondsMap`).

---



## 4. Home page simplification (last)

Do after 2 and 3 so we know what the home page needs to point at. Scope TBD in §7 (what to cut). Lapis theme and brutalist button rules stay.

---



## 5. Suggested sequencing

1. Devnet full lifecycle + handshake failure fix (small, unblocks confidence)
2. Supabase schema + backfill + readiness view
3. API readiness enforcement + Build page reads deal types
4. Solana mainnet config + canonical triggers registered
5. NOAA product as first structured deal type
6. Structuring page
7. Home page



## 6. Risks

- Hardcoded trigger addresses in `devnet.json` / `abis.js` drift from the `triggers` table. Fix: the table becomes the source, files become generated.
- Reporter key is a single point of failure for every live deal. Need an alert on staleness before bonds miss reports.
- `water-level-api` is on localhost, not launchable as is.
- Supabase DB was unreachable from the MCP today; check the project isn't paused before migrations.



## 7. Open questions (edit inline)

1. **Mainnet launch scope:** Solana mainnet only at launch, or EVM mainnet too? (EVM mainnet config also looks absent from `registry.js`.)
2. **Master triggers:** one per (product, metric, network), or one per deal type? E.g. do economic-loss and ILW share the NatCat product trigger set?
3. **Deal-scoped triggers:** should a bond be hidden from the public home page until its trigger is `live`?
4. **Program audit** before mainnet: required, or devnet-only for the first launch?
5. **Upgrade authority** on mainnet: multisig (which signers?) or deployer key for now?
6. **Home page:** what's the goal (convert sponsors? show live bonds? both?) and what should go?
7. **NOAA hosting** and the NOAA spec §7 questions (peak vs sustained, preliminary vs verified, outages).


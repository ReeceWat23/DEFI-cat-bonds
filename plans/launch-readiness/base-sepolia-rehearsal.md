# Base Sepolia rehearsal

Goal: run the whole EVM flow on a real network (Base Sepolia, chain 84532) before Base mainnet. Log results in `TESTING.md`.

Nothing here costs real money. Use the **deployed preview** (it has the Supabase env vars) or `npm run dev` with `python3 api/server.py`.

## 0. Prep

- [ ] Wallet on **Base Sepolia** with a little ETH (any Base Sepolia faucet; Coinbase CDP faucet works).
- [ ] Test USDC from https://faucet.circle.com (pick Base Sepolia). Token: `0x036CbD53842c5426634e7929541eC2318f3dCF7e`.
- [ ] Reporter wallet is `0xE1ea925Bc3Ef4706ca6a22E72FC83828098377B9`. It needs a little Base Sepolia ETH, and you need its key for step 4 (manual report from the wallet, or the monitor).
- [ ] Two wallets are enough: **A** deploys + sponsors, **B** (the reporter, above) posts reports. A third (investor) is better for the full lifecycle, since sponsor and company can't invest.

## 1. Deploy the two canonical triggers (Admin, EVM)

1. `/admin`, Deploy section, switch to **EVM**, connect wallet A on Base Sepolia.
2. Company Wallet = `0xE1ea…77B9` (default). Deal Type = Economic Loss, click **Deploy Trigger**, confirm. Copy the address.
3. Switch Deal Type to Industry Loss, deploy again, copy the address.
4. Paste both into `BASE_SEPOLIA_TRIGGERS` in `ui/src/constants/abis.js`, commit, redeploy.

Check: Admin Trigger status shows each trigger with owner and reporter = `0xE1ea…`.

## 2. Post a small bond (Admin)

Post deal on `/build` needs a $1M raise, so use Admin:

- Sponsor = wallet A, USDC preset "Base Sepolia", coverage `100`, min investment `10`, coupon `500` bps, sub days `0.01`, term days `0.02`, loss threshold e.g. `370` for economic loss ($B).
- Leave Deal ID blank so a Supabase row is created. Admin uses the trigger address saved by the last Deploy Trigger (the "Use canonical" button is Solana-only), so deploy or re-select the right deal type's trigger first.
- After deploy: the page should show **"✓ In Supabase (bond #N)"**. If not, press **Sync to Supabase**.

Check: row in `rpos` has `network = eip155:84532`, `environment = testnet`, `contract_address` set, trigger and product fields filled.

## 3. Fund and invest

- Sponsor: **Fund Coupon Budget** (coupon + 0.5% origination fee).
- Investor wallet: deposit test USDC within the subscription window.
- The deal page `/deal` loads the bond; confirm the description comes from the Supabase record.

## 4. Report and settle

- Reporter wallet B: Admin Manage, **Post report**. Two runs:
  - a value **below** the threshold, then mature: investors get principal + coupon back.
  - (second bond) a value **at or above** the threshold, then trigger: sponsor gets principal.
- Anyone: **Check trigger** / **Settle**.

## 5. Write down

- [ ] Gas used for CatBond and trigger deploys (compare to my ~2.2-2.5M / ~0.8-1M estimates).
- [ ] Anything that needed a manual step (chain switch, Sync, stale trigger error).
- [ ] Wrong-chain behavior: open `/build` on a chain with no triggers and confirm Post deal stays disabled with a clear message.

When clean, repeat steps 1 to 2 on Base mainnet using `BASE_TRIGGERS`.

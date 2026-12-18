import { useState, useEffect, useRef } from 'react'
import { Link } from 'react-router-dom'
import {
  useWallet, useBond, useTrigger, useTriggerHistory, useBondPosition,
  useBondActions, useTriggerActions, useCreateTrigger, useCreateBond,
  makeBondRef, resolveBondRef, isValidAddress, sameAddress, FAMILY, NETWORKS, defaultNetwork,
  useNetworkIdentity, useEvmNetwork,
} from '../chains'
import { TESTNET_USDC, RHODEX_COMPANY_WALLET, tokenSymbol } from '../constants/abis'
import {
  formatUSDC, safeParseUSDC, parseUSDC, formatDate, formatBps, formatAge,
  statusLabel, statusColor, daysToSeconds, formatUSDWhole,
} from '../lib/utils'
import { checkPassword, nicknameGreeting } from '../adminConfig'
import { TRIGGER_TYPES, NATCAT_LOSS_PRODUCT } from '../data/historicalLoss'
import { Accordion, AccordionSection } from '../components/build-bond/Accordion'
import { GhostButton, FilledButton, Panel } from '../components/build-bond/primitives'
import LiveBondsMap from '../components/build-bond/LiveBondsMap'
import BondRecordStatus from '../components/BondRecordStatus'
import TriggerDirectory from '../components/TriggerDirectory'
import MainnetNotice, { confirmMainnet } from '../components/MainnetNotice'
import { createDealRecord, linkWithRetry, registerTrigger, refreshTrigger, refreshBondStatus, listTriggers } from '../lib/bondRecord'

// Iteration 2 (sprint plan §3): "use the ghost design system already
// applied on the Build page... match its tokens, spacing and typography
// exactly — no new visual language." Reusing .workshop-page as the scoping
// class (not just copying its look) means this page automatically gets
// every --wkb-* token and helper class index.css already defines, with
// zero duplication and zero drift if that palette ever changes.

// Default chain for the rest of the page (wallet buttons, Manage fallback).
// The Deploy section has its own EVM / Solana switch; Manage and Trigger
// status follow the chain of whatever bond/trigger they're showing.
const ADMIN_FAMILY = FAMILY.EVM
const SOLANA_NET = defaultNetwork(FAMILY.SOLANA)

// ── Shared components ─────────────────────────────────────────────────────────

function ConnectButton({ family = ADMIN_FAMILY, label }) {
  const { address, isConnected, connect, disconnect } = useWallet(family)

  if (isConnected) {
    return (
      <div className="flex items-center gap-3">
        <span className="text-sm wkb-mono text-[var(--wkb-ink-muted)]">
          {label && <span className="font-sans mr-1.5">{label}</span>}
          {address?.slice(0, 6)}...{address?.slice(-4)}
        </span>
        <GhostButton onClick={() => disconnect()}>Disconnect</GhostButton>
      </div>
    )
  }
  return <GhostButton highlight onClick={() => connect()}>{label ? `Connect ${label}` : 'Connect wallet'}</GhostButton>
}

function FormField({ label, value, onChange, type = 'text', placeholder = '', hint, className = '' }) {
  return (
    <div className={className}>
      <label className="block text-xs text-[var(--wkb-ink-muted)] mb-1">{label}</label>
      <input
        type={type}
        value={value}
        onChange={onChange}
        placeholder={placeholder}
        className="w-full rounded-[8px] border border-[var(--wkb-hairline)] bg-transparent px-3 py-2 text-sm text-[var(--wkb-ink)] placeholder-[var(--wkb-ink-muted)] focus:outline-none focus:border-[var(--wkb-ink-muted)]"
      />
      {hint && <p className="text-xs text-[var(--wkb-ink-muted)] mt-0.5">{hint}</p>}
    </div>
  )
}

function TxBanner({ isWriting, isConfirming, isConfirmed, hash, error }) {
  if (error) {
    const msg = error?.shortMessage || error?.message || String(error)
    return (
      <div className="rounded-[8px] p-3 text-sm bg-red-50 border border-red-200 text-red-700 mt-3">
        Error: {msg}
      </div>
    )
  }
  if (isWriting) return <div className="rounded-[8px] p-3 text-sm bg-[var(--wkb-blue-wash)] border border-[var(--wkb-hairline)] text-[var(--wkb-ink-muted)] mt-3">Waiting for wallet confirmation…</div>
  if (isConfirming) return <div className="rounded-[8px] p-3 text-sm bg-[var(--wkb-blue-wash)] border border-[var(--wkb-hairline)] text-[var(--wkb-ink-muted)] mt-3">Confirming on-chain… <span className="wkb-mono">{hash?.slice(0, 12)}...</span></div>
  if (isConfirmed) return <div className="rounded-[8px] p-3 text-sm bg-green-50 border border-green-200 text-green-700 mt-3">Transaction confirmed! <span className="wkb-mono">{hash?.slice(0, 12)}...</span></div>
  return null
}

// ── Password gate ─────────────────────────────────────────────────────────────

function PasswordGate({ onUnlock }) {
  const [name, setName] = useState('')
  const [pw, setPw] = useState('')
  const [error, setError] = useState(false)

  async function handleSubmit(e) {
    e.preventDefault()
    const ok = await checkPassword(pw)
    // "Who are you" is purely cosmetic — never a second factor. A blank or
    // unrecognized name still unlocks fine with no greeting, same as before
    // this field existed.
    if (ok) { onUnlock(nicknameGreeting(name)) } else { setError(true) }
  }

  return (
    <div className="max-w-sm mx-auto mt-24">
      <Panel raised className="p-8">
        <div className="text-center mb-6">
          <div className="text-3xl mb-3">🔒</div>
          <h2 className="text-lg font-semibold text-[var(--wkb-ink)]">Admin Access</h2>
          <p className="text-sm text-[var(--wkb-ink-muted)] mt-1">Enter your admin password to continue.</p>
        </div>
        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-xs text-[var(--wkb-ink-muted)] mb-1">Who are you?</label>
            <input
              type="text"
              value={name}
              onChange={e => setName(e.target.value)}
              placeholder="Optional"
              className="w-full px-4 py-3 rounded-[10px] border border-[var(--wkb-hairline)] bg-transparent text-[var(--wkb-ink)] placeholder-[var(--wkb-ink-muted)] focus:outline-none focus:border-[var(--wkb-ink-muted)]"
            />
          </div>
          <div>
            <label className="block text-xs text-[var(--wkb-ink-muted)] mb-1">Password</label>
            <input
              type="password"
              value={pw}
              onChange={e => { setPw(e.target.value); setError(false) }}
              placeholder="Password"
              className="w-full px-4 py-3 rounded-[10px] border border-[var(--wkb-hairline)] bg-transparent text-[var(--wkb-ink)] placeholder-[var(--wkb-ink-muted)] focus:outline-none focus:border-[var(--wkb-ink-muted)]"
            />
          </div>
          {error && <p className="text-red-600 text-sm">Incorrect password.</p>}
          <FilledButton type="submit" className="w-full">Unlock</FilledButton>
        </form>
        <p className="text-xs text-[var(--wkb-ink-muted)] text-center mt-4 opacity-70">
          Change password in <code className="wkb-mono">src/adminConfig.js</code> before launch.
        </p>
      </Panel>
    </div>
  )
}

// ── Deploy Section ────────────────────────────────────────────────────────────

function DeploySection() {
  // Chain this section deploys on. Solana is the launch chain, so it's the
  // default whenever a Solana network is configured (same as Post deal).
  const [family, setFamily] = useState(SOLANA_NET ? FAMILY.SOLANA : FAMILY.EVM)
  const onSolana = family === FAMILY.SOLANA
  const solanaNetId = onSolana ? SOLANA_NET?.id : undefined
  const addrHint = onSolana ? 'base58 address' : '0x...'
  const evmNet = useEvmNetwork()
  const activeNet = onSolana ? SOLANA_NET : evmNet
  const { address, isConnected } = useWallet(family)

  const [form, setForm] = useState({
    sponsor: '',
    companyWallet: '',
    usdc: SOLANA_NET ? SOLANA_NET.mint ?? '' : '',
    couponBps: '500',
    coverage: '75000',
    minInvestment: '25000',
    subDays: '7',
    termDays: '365',
    dealType: '1',       // 0 = IndustryLoss, 1 = EconomicLoss
    lossThresholdB: '',  // threshold in billions of USD
    sellerName: '',       // CatBond.sellerName
    dealId: '',           // CatBond.dealId — web2 Deal store record id, if any
  })

  // The saved addresses are shared with /build and Manage, so one posted on
  // another chain family (a Solana deal) isn't an EVM contract: ignore it.
  const savedFor = (key, fam) => {
    const v = localStorage.getItem(key) || ''
    return isValidAddress(v, fam) ? v : ''
  }
  const [triggerAddr, setTriggerAddr] = useState(() => savedFor('catbond_trigger', family))
  const [bondAddr, setBondAddr] = useState(() => savedFor('catbond_address', family))

  // On a real EVM network, pre-fill that network's token unless one is typed in.
  useEffect(() => {
    if (!onSolana && evmNet?.mint && evmNet.environment !== 'local') setForm(f => ({ ...f, usdc: f.usdc || evmNet.mint }))
  }, [onSolana, evmNet?.id])
  const symbol = tokenSymbol(form.usdc)

  // Switching chain swaps the company wallet and collateral mint defaults
  // and re-reads whichever saved addresses belong to the new chain.
  function chooseFamily(next) {
    if (next === family) return
    const nextSolana = next === FAMILY.SOLANA
    setFamily(next)
    setTriggerAddr(savedFor('catbond_trigger', next))
    setBondAddr(savedFor('catbond_address', next))
    setForm(f => ({
      ...f,
      sponsor: '',
      companyWallet: nextSolana ? SOLANA_NET?.companyWallet ?? '' : RHODEX_COMPANY_WALLET,
      usdc: nextSolana ? SOLANA_NET?.mint ?? '' : '',
    }))
  }

  // Pre-fill sponsor from the connected address, company wallet from the
  // fixed constant — never the connected address. That field stays editable
  // (this is a manual/admin tool), but the default must never default to
  // whoever happens to be connected, or a manual deploy could silently give
  // the seller's own wallet trigger-owner rights.
  useEffect(() => {
    if (address) {
      setForm(f => ({
        ...f,
        sponsor: f.sponsor || address,
        companyWallet: f.companyWallet
          || (onSolana ? SOLANA_NET?.companyWallet ?? '' : RHODEX_COMPANY_WALLET),
      }))
    }
  }, [address, onSolana])

  // Trigger creation (a contract deploy on EVM)
  const createTrigger = useCreateTrigger(family, solanaNetId)
  const {
    isWriting: triggerPending, isConfirming: triggerConfirming, isConfirmed: triggerConfirmed,
    hash: triggerTxHash, error: triggerError,
  } = createTrigger.tx

  useEffect(() => {
    if (createTrigger.createdAddress) {
      const addr = createTrigger.createdAddress
      setTriggerAddr(addr)
      localStorage.setItem('catbond_trigger', addr)
      if (!onSolana) saveTrigger(addr, 'deal')
    }
  }, [createTrigger.createdAddress])

  // Save the trigger to Supabase (public.triggers). Automatic after a deploy
  // ('deal' scope); "Save as canonical" re-saves it as the 'master' trigger
  // for this deal type on the connected network.
  const [triggerNote, setTriggerNote] = useState('')
  async function saveTrigger(addr, scope) {
    setTriggerNote('Saving trigger...')
    try {
      const { network } = await networkIdentity()
      const row = await registerTrigger({
        network, address: addr, scope,
        dealType: form.dealType === '0' ? 'industry' : 'economic',
      })
      setTriggerNote(`Saved trigger #${row.id} (${row.scope}, ${row.product_id} v${row.product_version}, ${row.report_count} reports)`)
    } catch (e) {
      setTriggerNote(`Trigger not saved: ${e.message}`)
    }
  }

  // Bond creation
  const createBond = useCreateBond(family, solanaNetId)
  const networkIdentity = useNetworkIdentity(family, solanaNetId)
  // What the Supabase row needs once the bond is on-chain; set by handleDeployBond.
  const pendingLink = useRef(null)
  const [deployLink, setDeployLink] = useState(null)   // the link, once the bond address is known
  const [linkNote, setLinkNote] = useState('')
  const [recordKey, setRecordKey] = useState(0)        // bump to re-check the record
  const {
    isWriting: bondPending, isConfirming: bondConfirming, isConfirmed: bondConfirmed,
    hash: bondTxHash, error: bondError,
  } = createBond.tx

  useEffect(() => {
    if (createBond.createdAddress) {
      const addr = createBond.createdAddress
      setBondAddr(addr)
      localStorage.setItem('catbond_address', addr)
      // Step 3 of the deploy handshake: attach the address to the Supabase
      // row, retrying, and queue it if the API stays down (lib/bondRecord.js).
      const base = pendingLink.current
      if (base) {
        const link = { ...base, contractAddress: addr }
        setDeployLink(link)
        setLinkNote('Linking to Supabase…')
        linkWithRetry(link).then(r => {
          setLinkNote(r.ok ? '' : r.permanent ? `Supabase refused this bond: ${r.error}` : `Auto-link failed (${r.error}). Queued: use Sync below.`)
          setRecordKey(k => k + 1)
        })
      }
    }
  }, [createBond.createdAddress])

  const set = key => e => setForm(f => ({ ...f, [key]: e.target.value }))

  // Saved addresses can outlive the chain they were deployed on (every anvil
  // restart wipes state), so check something actually lives at each one.
  // `exists` is undefined while loading, false when nothing is there.
  const { trigger: savedTrigger } = useTrigger(family, isValidAddress(triggerAddr, family) ? triggerAddr : undefined, solanaNetId)
  const { bond: savedBond } = useBond(makeBondRef(bondAddr))
  const triggerMissing = !!triggerAddr && savedTrigger?.exists === false
  const bondMissing    = !!bondAddr && savedBond?.exists === false

  function handleDeployTrigger() {
    if (!confirmMainnet(activeNet, `Deploy a ${form.dealType === '0' ? 'industry' : 'economic'}-loss trigger.`)) return
    if (!isValidAddress(form.companyWallet, family)) return alert('Enter a valid company wallet address')
    // dealType still selects which of the product's two metrics this
    // trigger reports on — it's just a valuePath snapshot now, not a
    // constructor arg the trigger stores directly. See historicalLoss.js.
    const triggerType = form.dealType === '0' ? TRIGGER_TYPES.industry : TRIGGER_TYPES.economic
    createTrigger.create({
      // EVM: company wallet is owner and reporter. Solana: the connected wallet
      // signs the trigger into existence, so it is the owner; the company
      // wallet is still the reporter.
      owner:        onSolana ? address : form.companyWallet,
      reporter:     form.companyWallet,
      productId:    NATCAT_LOSS_PRODUCT.productId,
      version:      NATCAT_LOSS_PRODUCT.version,
      valuePath:    triggerType.valuePath,
      units:        NATCAT_LOSS_PRODUCT.units,
      maxReportAge: NATCAT_LOSS_PRODUCT.maxReportAgeSeconds,
      endpoint:     NATCAT_LOSS_PRODUCT.endpoint,
    })
  }

  async function handleDeployBond() {
    if (!confirmMainnet(activeNet, `Deploy a ${form.coverage} ${symbol} bond with sponsor ${form.sponsor || '(unset)'}.`)) return
    if (!triggerAddr) return alert('Deploy trigger first (Step 1)')
    if (!isValidAddress(triggerAddr, family)) return alert(`The saved trigger is not a ${onSolana ? 'Solana' : 'EVM'} address. Run Step 1 to deploy one.`)
    if (triggerMissing) return alert(`No trigger found at ${triggerAddr} on the connected network — it's probably from an earlier chain. Run Step 1 to deploy a fresh one.`)
    if (!isValidAddress(form.sponsor, family)) return alert('Invalid sponsor address')
    if (!isValidAddress(form.companyWallet, family)) return alert('Invalid company wallet address')
    if (!isValidAddress(form.usdc, family)) return alert(onSolana ? 'Invalid collateral mint address' : 'Invalid token address')
    const thresholdB = parseFloat(form.lossThresholdB)
    if (!form.lossThresholdB || isNaN(thresholdB) || thresholdB <= 0)
      return alert('Enter a loss threshold in billions (e.g. 370 for $370B)')
    try {
      const threshold = BigInt(Math.round(thresholdB * 1e9)) // whole USD — now lives on the bond, not the trigger
      const couponBps = parseInt(form.couponBps)
      const coverage = parseUSDC(form.coverage)
      const minInv = parseUSDC(form.minInvestment)
      const subDur = daysToSeconds(form.subDays)
      const termDur = daysToSeconds(form.termDays)
      // Same sanity rules the Solana program enforces in create_bond. On EVM a
      // negative value otherwise only fails inside viem's uint256 encoder,
      // with an unhelpful "not in safe 256-bit unsigned integer range" error.
      if (!(subDur > 0n)) return alert('Subscription duration must be more than 0 days')
      if (!(termDur > 0n)) return alert('Term duration must be more than 0 days')
      if (!(coverage > 0n)) return alert('Coverage amount must be more than 0')
      if (!(minInv > 0n) || minInv > coverage) return alert('Min investment must be more than 0 and no larger than the coverage amount')
      if (isNaN(couponBps) || couponBps < 0 || couponBps > 10000) return alert('Coupon rate must be between 0 and 10000 BPS')
      // Handshake step 1: a draft row first, so its id goes on-chain as the
      // dealId. A numeric Deal ID typed in the form is an existing draft; any
      // other text is used as-is and the row is created after deploy.
      const { network, environment } = await networkIdentity()
      let dealId = form.dealId.trim()
      const maturity = new Date(Date.now() + (Number(form.subDays) + Number(form.termDays)) * 86_400_000)
        .toISOString().slice(0, 10)
      const trigger = {
        address: triggerAddr,
        productId: savedTrigger?.productId,
        productVersion: savedTrigger?.version !== undefined ? Number(savedTrigger.version) : undefined,
      }
      const cedant = form.sellerName || 'Sponsor'
      const description = `${dealTypeLabel} bond, ${form.termDays}-day term.`
      const value = Number(form.coverage)
      if (!dealId) {
        try {
          dealId = await createDealRecord({ cedant, description, maturity, value, trigger, network, environment })
        } catch (e) {
          return alert(`Couldn't create the bond record, so nothing was deployed: ${e.message}${e.permanent ? '' : '\nIs the bond API running (python3 ui/api/index.py)?'}`)
        }
      }
      pendingLink.current = { network, environment, dealId, trigger, cedant, description, maturity, value }
      setDeployLink(null)
      setLinkNote('')
      createBond.create({
        sponsor:              form.sponsor,
        companyWallet:        form.companyWallet,
        trigger:              triggerAddr,
        threshold,
        mint:                 form.usdc,
        couponRateBps:        couponBps,
        coverageAmount:       coverage,
        minInvestment:        minInv,
        subscriptionDuration: subDur,
        termDuration:         termDur,
        sellerName:           form.sellerName,
        dealId,
        exposure:             [],
      })
    } catch (e) {
      alert('Invalid parameter: ' + e.message)
    }
  }

  // Saved triggers on the connected network (Supabase), canonical ones first.
  // Reloads after a save (triggerNote changes). Solana triggers aren't saved yet.
  const [savedTriggers, setSavedTriggers] = useState([])
  useEffect(() => {
    let live = true
    const id = onSolana ? null : activeNet?.id
    if (!id) { setSavedTriggers([]); return }
    listTriggers()
      .then(rows => {
        if (!live) return
        setSavedTriggers(rows
          .filter(r => r.status !== 'retired' && (r.network === id || r.network.startsWith(`${id}:`)))
          .sort((a, b) => (b.scope === 'master') - (a.scope === 'master')))
      })
      .catch(() => { if (live) setSavedTriggers([]) })
    return () => { live = false }
  }, [onSolana, activeNet?.id, triggerNote])

  function pickSavedTrigger(addr) {
    const row = savedTriggers.find(r => r.address === addr)
    if (!row) return
    setTriggerAddr(row.address)
    localStorage.setItem('catbond_trigger', row.address)
    setTriggerNote('')
    // Keep the deal type matching the trigger that was picked.
    if (row.deal_type) setForm(f => ({ ...f, dealType: row.deal_type === 'industry' ? '0' : '1' }))
  }

  // The network's shared trigger for this deal type: the saved canonical one,
  // else the hardcoded registry entry (local chains, Solana). Using it beats
  // deploying a fresh trigger per deal.
  const dealTypeKey = form.dealType === '0' ? 'industry' : 'economic'
  const canonicalTrigger =
    savedTriggers.find(r => r.scope === 'master' && r.deal_type === dealTypeKey)?.address
    ?? activeNet?.triggers?.[dealTypeKey]
  function useCanonicalTrigger() {
    setTriggerAddr(canonicalTrigger)
    localStorage.setItem('catbond_trigger', canonicalTrigger)
  }

  const dealTypeLabel = form.dealType === '0' ? 'Industry Loss (insured)' : 'Economic Loss (total)'

  const estimatedBudget = (() => {
    try {
      const cov = parseUSDC(form.coverage)
      const bps = BigInt(parseInt(form.couponBps) || 0)
      return cov * bps / 10000n   // flat rate on coverage, not annualised
    } catch { return null }
  })()

  return (
    <div>
      <MainnetNotice net={activeNet} className="mb-3" />
      <div className="flex items-center gap-2 mb-4">
        <span className="text-xs text-[var(--wkb-ink-muted)] mr-1">Deploy on</span>
        {[[FAMILY.SOLANA, 'Solana'], [FAMILY.EVM, 'EVM']].map(([fam, name]) => (
          fam === family
            ? <FilledButton key={fam}>{name}</FilledButton>
            : <GhostButton key={fam} onClick={() => chooseFamily(fam)}>{name}</GhostButton>
        ))}
        {onSolana && (
          <span className="text-xs text-[var(--wkb-ink-muted)] ml-2">
            {SOLANA_NET ? SOLANA_NET.label : 'No Solana network configured'} · connect the Solana wallet above
          </span>
        )}
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mb-5">
        <FormField
          label="Sponsor Address"
          value={form.sponsor}
          onChange={set('sponsor')}
          placeholder={addrHint}
          hint="Deposits coupon budget; receives principal if triggered"
        />
        <FormField
          label="Company Wallet"
          value={form.companyWallet}
          onChange={set('companyWallet')}
          placeholder={addrHint}
          hint="Authorized to call settle() and markMatured()"
        />

        {/* USDC with testnet presets */}
        <div className="sm:col-span-2">
          <label className="block text-xs text-[var(--wkb-ink-muted)] mb-1">{onSolana ? 'USDC Mint' : `${symbol} Address`}</label>
          <div className="flex gap-2">
            <input
              type="text"
              value={form.usdc}
              onChange={set('usdc')}
              placeholder={addrHint}
              className="flex-1 rounded-[8px] border border-[var(--wkb-hairline)] bg-transparent px-3 py-2 text-sm wkb-mono text-[var(--wkb-ink)] placeholder-[var(--wkb-ink-muted)] focus:outline-none focus:border-[var(--wkb-ink-muted)]"
            />
            {!onSolana && <select
              onChange={e => e.target.value && setForm(f => ({ ...f, usdc: e.target.value }))}
              className="rounded-[8px] border border-[var(--wkb-hairline)] bg-transparent px-3 py-2 text-xs text-[var(--wkb-ink-muted)] cursor-pointer focus:outline-none focus:border-[var(--wkb-ink-muted)]"
              defaultValue=""
            >
              <option value="" disabled>Testnet preset</option>
              {Object.entries(TESTNET_USDC).map(([name, addr]) => (
                <option key={addr} value={addr}>{name}</option>
              ))}
            </select>}
          </div>
        </div>

        <FormField
          label="Coupon Rate (BPS)"
          value={form.couponBps}
          onChange={set('couponBps')}
          type="number"
          hint="800 = 8% flat on total coverage for the full term"
        />
        <FormField
          label={`Coverage Amount (${symbol})`}
          value={form.coverage}
          onChange={set('coverage')}
          type="number"
          hint="Max principal the bond accepts (e.g. 75000)"
        />
        <FormField
          label={`Min Investment (${symbol})`}
          value={form.minInvestment}
          onChange={set('minInvestment')}
          type="number"
          hint="Minimum per-investor deposit"
        />
        <div className="grid grid-cols-2 gap-3 sm:col-span-2 sm:grid-cols-2">
          <FormField
            label="Subscription Duration (days)"
            value={form.subDays}
            onChange={set('subDays')}
            type="number"
            hint="Window investors have to deposit"
          />
          <FormField
            label="Term Duration (days)"
            value={form.termDays}
            onChange={set('termDays')}
            type="number"
            hint="Bond term after subscription closes"
          />
        </div>
        <FormField
          label="Seller Name"
          value={form.sellerName}
          onChange={set('sellerName')}
          placeholder="Raydion"
          hint="CatBond.sellerName — shown on the deal page"
        />
        <FormField
          label="Deal ID (optional)"
          value={form.dealId}
          onChange={set('dealId')}
          placeholder="web2 Deal store record id, if any"
          hint="Blank: a Supabase bond record is created and its id used. A number: links that existing draft. Other text: used as-is, record created after deploy."
        />

        {/* Trigger + threshold configuration — dealType picks the trigger's
            metric (Step 1); threshold is a bond-level field (Step 2). Kept
            in one panel since they're one conceptual decision to the admin. */}
        <div className="sm:col-span-2 rounded-[10px] border border-[var(--wkb-hairline)] p-4 space-y-3" style={{ background: 'var(--wkb-panel)' }}>
          <div className="text-xs font-semibold text-[var(--wkb-ink-muted)] uppercase tracking-wide">Trigger &amp; Threshold</div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs text-[var(--wkb-ink-muted)] mb-1">Deal Type</label>
              <select
                value={form.dealType}
                onChange={set('dealType')}
                className="w-full rounded-[8px] border border-[var(--wkb-hairline)] bg-transparent px-3 py-2 text-sm text-[var(--wkb-ink)] focus:outline-none focus:border-[var(--wkb-ink-muted)]"
              >
                <option value="1">Economic Loss (total)</option>
                <option value="0">Industry Loss (insured)</option>
              </select>
              <p className="text-xs text-[var(--wkb-ink-muted)] mt-0.5">
                {form.dealType === '0' ? 'Uses insured loss figures' : 'Uses total economic loss figures'} — sets the trigger's value_path (Step 1)
              </p>
            </div>
            <FormField
              label="Loss Threshold ($B)"
              value={form.lossThresholdB}
              onChange={set('lossThresholdB')}
              type="number"
              placeholder="e.g. 370"
              hint={`Bond fires when reported ${dealTypeLabel} ≥ this amount (Step 2)`}
            />
          </div>
        </div>

        {/* Estimated budget */}
        {estimatedBudget !== null && (
          <div className="sm:col-span-2 rounded-[10px] p-4 text-sm border border-[var(--wkb-hairline)]" style={{ background: 'var(--wkb-blue-wash)' }}>
            <div className="flex justify-between">
              <span className="text-[var(--wkb-ink-muted)]">Estimated coupon budget sponsor must deposit:</span>
              <span className="font-semibold text-[var(--wkb-ink)]">{formatUSDC(estimatedBudget)}</span>
            </div>
            <div className="flex justify-between mt-1">
              <span className="text-[var(--wkb-ink-muted)] text-xs opacity-70">+ 0.5% origination fee on top</span>
              <span className="text-[var(--wkb-ink-muted)] text-xs">{formatUSDC((estimatedBudget * 10050n) / 10000n)} total {symbol} needed</span>
            </div>
          </div>
        )}
      </div>

      {/* Step 1: Deploy Trigger */}
      <div className="rounded-[10px] border border-[var(--wkb-hairline)] p-4 mb-3" style={{ background: 'var(--wkb-panel)' }}>
        <div className="flex items-center justify-between gap-4">
          <div className="min-w-0">
            <div className="text-sm font-medium text-[var(--wkb-ink)]">Step 1 — Deploy Trigger</div>
            <div className="text-xs text-[var(--wkb-ink-muted)] mt-0.5">
              Owner &amp; reporter: Company Wallet. Reports {dealTypeLabel.toLowerCase()} from the{' '}
              <span className="wkb-mono">natcat_loss</span> product.
              Threshold is set on the bond in Step 2, not here — one trigger can back bonds at different thresholds.
            </div>
            {triggerAddr && !triggerMissing && (
              <div className="wkb-mono text-xs text-[var(--wkb-blue)] mt-1 break-all">✓ {triggerAddr}</div>
            )}
            {triggerMissing && (
              <div className="text-xs text-red-600 mt-1 break-all">
                ✗ <span className="wkb-mono">{triggerAddr}</span> — no trigger at this address on the connected network
                (saved from an earlier chain?). Deploy a fresh one.
              </div>
            )}
            {triggerNote && <div className="text-xs text-[var(--wkb-ink-muted)] mt-1">{triggerNote}</div>}
            {savedTriggers.length > 0 && (
              <select
                aria-label="Use a saved trigger"
                value={savedTriggers.find(r => sameAddress(r.address, triggerAddr, family))?.address ?? ''}
                onChange={e => pickSavedTrigger(e.target.value)}
                className="mt-2 w-full border border-[var(--wkb-hairline)] bg-transparent px-2 py-1.5 text-xs text-[var(--wkb-ink)]"
              >
                <option value="">Use a saved trigger…</option>
                {savedTriggers.map(r => (
                  <option key={r.id} value={r.address}>
                    {r.deal_type ?? 'trigger'}{r.scope === 'master' ? ' · canonical' : ''} · {r.status} · {r.address.slice(0, 6)}…{r.address.slice(-4)}
                  </option>
                ))}
              </select>
            )}
          </div>
          {!onSolana && triggerAddr && !triggerMissing && (
            <GhostButton className="flex-shrink-0" onClick={() => saveTrigger(triggerAddr, 'master')}>Save as canonical</GhostButton>
          )}
          {canonicalTrigger && triggerAddr !== canonicalTrigger && (
            <GhostButton className="flex-shrink-0" onClick={useCanonicalTrigger}>Use canonical</GhostButton>
          )}
          <GhostButton
            highlight
            className="flex-shrink-0"
            onClick={handleDeployTrigger}
            disabled={!isConnected || triggerPending || triggerConfirming}
          >
            {triggerPending ? 'Confirm...' : triggerConfirming ? 'Deploying...' : triggerAddr ? 'Re-deploy' : 'Deploy Trigger'}
          </GhostButton>
        </div>
        <TxBanner
          isWriting={triggerPending}
          isConfirming={triggerConfirming}
          isConfirmed={triggerConfirmed}
          hash={triggerTxHash}
          error={triggerError}
        />
      </div>

      {/* Step 2: Deploy Bond */}
      <div className="rounded-[10px] border border-[var(--wkb-hairline)] p-4" style={{ background: 'var(--wkb-panel)', opacity: triggerAddr && !triggerMissing ? 1 : 0.5 }}>
        <div className="flex items-center justify-between gap-4">
          <div className="min-w-0">
            <div className="text-sm font-medium text-[var(--wkb-ink)]">Step 2 — Deploy CatBond</div>
            <div className="text-xs text-[var(--wkb-ink-muted)] mt-0.5">Uses trigger address from Step 1.</div>
            {bondAddr && !bondMissing && (
              <div className="wkb-mono text-xs text-[var(--wkb-blue)] mt-1 break-all">✓ {bondAddr}</div>
            )}
            {bondMissing && (
              <div className="text-xs text-red-600 mt-1 break-all">
                ✗ <span className="wkb-mono">{bondAddr}</span> — no bond at this address on the connected network.
              </div>
            )}
          </div>
          <FilledButton
            className="flex-shrink-0"
            onClick={handleDeployBond}
            disabled={!isConnected || !triggerAddr || bondPending || bondConfirming}
          >
            {bondPending ? 'Confirm...' : bondConfirming ? 'Deploying...' : bondAddr ? 'Re-deploy' : 'Deploy Bond'}
          </FilledButton>
        </div>
        <TxBanner
          isWriting={bondPending}
          isConfirming={bondConfirming}
          isConfirmed={bondConfirmed}
          hash={bondTxHash}
          error={bondError}
        />
      </div>

      {deployLink && deployLink.contractAddress === bondAddr && (
        <div className="mt-3">
          {linkNote && <div className="text-xs text-[var(--wkb-ink-muted)]">{linkNote}</div>}
          <BondRecordStatus link={deployLink} refreshKey={recordKey} />
        </div>
      )}

      {bondAddr && !bondMissing && !triggerMissing && (
        <div className="mt-4 rounded-[10px] border border-green-200 bg-green-50 p-4 text-sm">
          <div className="font-semibold text-green-700 mb-2">Deployment complete — addresses saved.</div>
          <div className="space-y-1 wkb-mono text-xs text-[var(--wkb-ink-muted)]">
            <div>Trigger: <span className="text-green-700">{triggerAddr}</span></div>
            <div>Bond:    <span className="text-green-700">{bondAddr}</span></div>
          </div>
          <p className="text-xs text-[var(--wkb-ink-muted)] mt-2">
            Deal Page will load this bond automatically. Sponsor must now call{' '}
            <strong className="text-[var(--wkb-ink)]">Fund Coupon Budget</strong> in the Manage section below.
          </p>
        </div>
      )}
    </div>
  )
}

// ── Manage Section ────────────────────────────────────────────────────────────

function AdminAction({ title, description, onClick, disabled, label, danger = false }) {
  return (
    <div className="rounded-[10px] border border-[var(--wkb-hairline)] p-4" style={{ background: 'var(--wkb-panel)' }}>
      <div className="font-medium text-sm mb-1 text-[var(--wkb-ink)]">{title}</div>
      <p className="text-xs text-[var(--wkb-ink-muted)] mb-3 leading-relaxed">{description}</p>
      {danger ? (
        <button
          onClick={onClick}
          disabled={disabled}
          className="w-full py-2 rounded-[8px] text-sm font-semibold disabled:opacity-40 transition-colors bg-red-600 hover:bg-red-700 text-white"
        >
          {label}
        </button>
      ) : (
        <GhostButton className="w-full" onClick={onClick} disabled={disabled}>
          {label}
        </GhostButton>
      )}
    </div>
  )
}

/** dealType no longer exists on-chain (§2.4) — the trigger's productConfig
 *  snapshots a valuePath instead, which encodes the same choice. Matches it
 *  back against historicalLoss.js's TRIGGER_TYPES for display purposes. */
function triggerTypeLabelFromValuePath(valuePath) {
  const match = Object.values(TRIGGER_TYPES).find(t => t.valuePath === valuePath)
  return match?.label ?? valuePath ?? '—'
}

function ManageSection() {
  const [bondAddress, setBondAddress] = useState(localStorage.getItem('catbond_address') || '')
  const [triggerAddress, setTriggerAddress] = useState(localStorage.getItem('catbond_trigger') || '')
  const [reportLossB, setReportLossB] = useState('')
  const [reportNote, setReportNote] = useState('')

  // The pasted bond address decides the chain (0x… = EVM, base58 = Solana),
  // and with it which wallet acts.
  // A bare Solana address is pinned to the network that actually holds it
  // (localnet and devnet can both be configured), found asynchronously; the
  // plain ref is used until then so the family is right immediately.
  const [bondRef, setBondRef] = useState(() => makeBondRef(bondAddress))
  useEffect(() => {
    let live = true
    setBondRef(makeBondRef(bondAddress))
    resolveBondRef(bondAddress).then(ref => { if (live) setBondRef(ref) })
    return () => { live = false }
  }, [bondAddress])
  const family = bondRef?.family ?? ADMIN_FAMILY
  const { address, isConnected } = useWallet(family)
  const validBond = !!bondRef
  const validTrigger = isValidAddress(triggerAddress, family)

  // Bond reads — includes the bond's own trigger address so we always check the right contract.
  // threshold/lastCheck are new (§2.5) — the bond now owns its own threshold
  // and records the result of every checkTrigger() call.
  const { bond: bondData, refetch: refetchBond } = useBond(validBond ? bondRef : null)
  const {
    status: bondStatus, sponsor: bondSponsor, companyWallet: bondCompany, mint: bondUsdc,
    requiredCouponBudget, totalDeposited, coverageAmount, maturity,
    trigger: bondTriggerAddr, threshold: bondThreshold, lastCheck,
  } = bondData ?? {}
  const lastCheckTriggered = lastCheck?.triggered
  const lastCheckAt        = lastCheck?.checkedAt
  const hasBeenChecked = lastCheckAt !== undefined && Number(lastCheckAt) > 0

  // Always read from the address the bond holds — never the UI input — to prevent mismatches.
  const effectiveTriggerAddr = bondTriggerAddr ?? (validTrigger ? triggerAddress : undefined)

  // `latest` is undefined while the report log is empty, so check hasReports
  // before trusting it.
  const { trigger: triggerData, refetch: refetchTrigger } = useTrigger(family, effectiveTriggerAddr, bondRef?.network)
  const reportCount      = triggerData?.reportCount
  const latestValue      = triggerData?.latest?.value
  const latestReportedAt = triggerData?.latest?.reportedAt
  const productId        = triggerData?.productId
  const productVersion   = triggerData?.version
  const valuePath        = triggerData?.valuePath
  const hasReports = reportCount !== undefined && Number(reportCount) > 0

  // Gas-free, client-side comparison — NOT the on-chain confirmed answer.
  // Distinct from lastCheck (below), which only updates when someone actually
  // pays gas to call checkTrigger(). Surfacing both, clearly labeled, is the
  // design call from this session's §2.6 audit (see TESTING.md).
  const likelyTriggered = hasReports && bondThreshold !== undefined ? latestValue >= bondThreshold : undefined

  // §3.4 "health label... show the margin" — reuses the same values as
  // likelyTriggered above, just bucketed into three bands instead of two.
  const marginPct = hasReports && bondThreshold ? (Number(latestValue) / Number(bondThreshold)) * 100 : undefined
  const health = marginPct === undefined ? undefined : marginPct >= 100 ? 'Triggered' : marginPct >= 80 ? 'Watch' : 'Healthy'
  const healthColor = { Healthy: 'bg-green-100 text-green-800', Watch: 'bg-amber-100 text-amber-800', Triggered: 'bg-red-100 text-red-800' }[health]

  // USDC allowance/balance for the connected wallet (sponsor flow)
  const { position, refetch: refetchUsdc } = useBondPosition(validBond ? bondRef : null, address, bondUsdc)
  const usdcAllowance = position?.tokenAllowance
  const usdcBalance   = position?.tokenBalance

  const actions = useBondActions(validBond ? bondRef : null, bondUsdc)
  const { isWriting: isPending, isConfirming, isConfirmed, hash: txHash, error: writeError } = actions.tx
  const isBusy = isPending || isConfirming
  const refreshTriggerRecord = useRefreshTriggerRecord(family)
  const refreshBondRecord = useRefreshBondRecord(family)

  useEffect(() => {
    if (isConfirmed) {
      refetchBond(); refetchTrigger(); refetchUsdc(); setReportLossB(''); setReportNote('')
      refreshTriggerRecord(effectiveTriggerAddr)
      refreshBondRecord(bondRef?.address)
    }
  }, [isConfirmed])

  const statusNum = Number(bondStatus ?? 0)
  const isCompanyWallet = sameAddress(address, bondCompany)
  const isSponsor = sameAddress(address, bondSponsor)
  const now = BigInt(Math.floor(Date.now() / 1000))
  const pastMaturity = maturity && Number(maturity) > 0 && now >= maturity

  function fundBudget() {
    if (!requiredCouponBudget) return
    const totalNeeded = (requiredCouponBudget * 10050n) / 10000n
    if (actions.requiresApproval && (usdcAllowance ?? 0n) < totalNeeded) {
      actions.approve(totalNeeded * 2n)
    } else {
      actions.fundCouponBudget()
    }
  }

  const needsBudgetApprove = actions.requiresApproval && requiredCouponBudget && (usdcAllowance ?? 0n) < (requiredCouponBudget * 10050n) / 10000n

  return (
    <div>
      {/* Address inputs */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mb-6">
        <FormField
          label="Bond Address"
          value={bondAddress}
          onChange={e => { setBondAddress(e.target.value); localStorage.setItem('catbond_address', e.target.value) }}
          placeholder="0x..."
        />
        <FormField
          label="Trigger Address"
          value={triggerAddress}
          onChange={e => { setTriggerAddress(e.target.value); localStorage.setItem('catbond_trigger', e.target.value) }}
          placeholder="0x..."
        />
      </div>

      {/* Bond state summary */}
      {bondData && validBond && bondData.exists === false && (
        <div className="rounded-[10px] p-4 mb-5 border border-red-200 bg-red-50 text-sm text-red-700">
          No CatBond found at <span className="wkb-mono">{bondAddress}</span> on the connected network.
          It may be from an earlier anvil run, a deploy that reverted, or a different chain — check
          the address, or deploy a new bond in section 01.
        </div>
      )}

      {bondData && validBond && bondData.exists && (
        <div className="rounded-[10px] p-4 mb-5 border border-[var(--wkb-hairline)] text-sm space-y-2" style={{ background: 'var(--wkb-panel)' }}>
          <div className="flex flex-wrap gap-3 items-center">
            <span className={`px-2.5 py-0.5 rounded-full text-xs font-semibold ${statusColor(bondStatus)}`}>
              {statusLabel(bondStatus)}
            </span>
            <span className="text-[var(--wkb-ink)]">
              {formatUSDC(totalDeposited)} / {formatUSDC(coverageAmount)} deposited
            </span>
            {maturity && Number(maturity) > 0 && (
              <span className="text-[var(--wkb-ink-muted)] text-xs">Maturity: {formatDate(maturity)}</span>
            )}
          </div>
          <div className="text-xs text-[var(--wkb-ink-muted)] space-y-0.5">
            <div>Sponsor: <span className="wkb-mono text-[var(--wkb-ink)]">{bondSponsor}</span></div>
            <div>Company wallet: <span className="wkb-mono text-[var(--wkb-ink)]">{bondCompany}</span></div>
            <div>Bond trigger: <span className="wkb-mono text-[var(--wkb-ink)]">{bondTriggerAddr ?? '—'}</span></div>

            {/* Two distinct answers, deliberately not collapsed into one —
                see this session's §2.6 audit in TESTING.md. lastCheck is the
                on-chain confirmed answer (only as fresh as the last time
                anyone paid gas to call checkTrigger()); the line below it is
                a free, client-side comparison against the latest report. */}
            <div>
              On-chain check:{' '}
              {hasBeenChecked ? (
                <span className={lastCheckTriggered ? 'text-red-600 font-semibold' : 'text-green-700'}>
                  {lastCheckTriggered ? '🔴 FIRED' : '🟢 Not fired'} (checked {formatAge(lastCheckAt)})
                </span>
              ) : (
                <span className="text-[var(--wkb-ink-muted)]">never checked yet</span>
              )}
            </div>
            {bondThreshold != null && (
              <div>
                Threshold: <span className="text-[var(--wkb-ink)]">{formatUSDWhole(bondThreshold)}</span>
                {productId && (
                  <>
                    {' · '}Reports <span className="text-[var(--wkb-ink)]">{triggerTypeLabelFromValuePath(valuePath)}</span>
                    {' '}via <span className="wkb-mono text-[var(--wkb-ink)]">{productId}</span> v{Number(productVersion ?? 0)}
                  </>
                )}
              </div>
            )}
            {hasReports ? (
              <div className="flex flex-wrap items-center gap-2">
                <span>
                  Latest report: <span className="text-[var(--wkb-ink)]">{formatUSDWhole(latestValue)}</span>
                  {' '}({formatAge(latestReportedAt)})
                  {' — '}
                  <span className={likelyTriggered ? 'text-amber-600' : 'text-[var(--wkb-ink-muted)]'}>
                    {likelyTriggered ? 'at/above threshold, unconfirmed' : 'below threshold'}
                  </span>
                </span>
                {health && (
                  <span className={`px-2 py-0.5 rounded-full text-xs font-semibold ${healthColor}`}>
                    {health} ({marginPct.toFixed(0)}%)
                  </span>
                )}
              </div>
            ) : (
              <div className="text-[var(--wkb-ink-muted)]">No reports posted to this trigger yet.</div>
            )}
            {bondTriggerAddr && validTrigger &&
              !sameAddress(bondTriggerAddr, triggerAddress) && (
              <div className="text-amber-600 mt-1">
                ⚠ Trigger address field doesn't match the bond's trigger. Actions will use your field value; status above reflects the bond's actual trigger.
              </div>
            )}
          </div>

          {isConnected && !isCompanyWallet && !isSponsor && (
            <p className="text-amber-600 text-xs pt-1">
              Connected wallet is neither sponsor nor company wallet — some actions will revert.
            </p>
          )}
          {!isConnected && (
            <p className="text-amber-600 text-xs pt-1">Connect wallet to take actions.</p>
          )}
          <div className="text-xs text-[var(--wkb-ink-muted)] pt-1">
            {family === FAMILY.SOLANA ? 'Your token balance' : `${tokenSymbol(bondUsdc)} balance`}: {formatUSDC(usdcBalance)} ·{' '}
            {actions.requiresApproval ? <>Allowance to bond: {formatUSDC(usdcAllowance)}</> : 'No approval needed (Solana)'}
          </div>
        </div>
      )}

      <TxBanner
        isWriting={isPending}
        isConfirming={isConfirming}
        isConfirmed={isConfirmed}
        hash={txHash}
        error={writeError}
      />

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 mt-5">
        {/* Fund Coupon Budget */}
        <AdminAction
          title="Fund Coupon Budget"
          description={`Sponsor deposits coupon budget to open subscription window. Required: ${formatUSDC(requiredCouponBudget)} + 0.5% fee. Your ${tokenSymbol(bondUsdc)} balance: ${formatUSDC(usdcBalance)}.`}
          onClick={fundBudget}
          disabled={isBusy || !isConnected || statusNum !== 0}
          label={needsBudgetApprove ? `① Approve ${tokenSymbol(bondUsdc)}` : actions.requiresApproval ? '② Fund Coupon Budget' : 'Fund Coupon Budget'}
        />

        {/* Close Subscription */}
        <AdminAction
          title="Close Subscription"
          description="Anyone can call this once the subscription window closes. Starts the active bond phase and refunds unused coupon budget."
          onClick={() => actions.closeSubscription()}
          disabled={isBusy || !isConnected || statusNum !== 1}
          label="Close Subscription"
        />

        {/* Mark Matured */}
        <AdminAction
          title="Mark Matured"
          description={`Company wallet confirms the bond has matured (after ${maturity && Number(maturity) > 0 ? formatDate(maturity) : 'maturity'}). Enables investor principal withdrawals.`}
          onClick={() => actions.markMatured()}
          disabled={isBusy || !isConnected || !isCompanyWallet || statusNum !== 2 || !pastMaturity}
          label="Mark Matured"
        />

        {/* Settle */}
        <AdminAction
          title="Settle (Trigger Fired)"
          description={`Company wallet calls checkTrigger() and, if it comes back true, transfers all investor principal to the sponsor. Reverts on-chain if the trigger hasn't actually fired — the button doesn't pre-block on a possibly-stale local read.${likelyTriggered === false ? ' Latest report is currently below threshold.' : ''}`}
          onClick={() => actions.settle()}
          disabled={isBusy || !isConnected || !isCompanyWallet || statusNum !== 2}
          label="Settle — Send Principal to Sponsor"
          danger
        />

        {/* Self-check — callable by anyone, not just the company wallet. This
            is the §2.6 "Self-check button calls checkTrigger()" — also the
            same mechanic this session verified live with an investor
            independently confirming a trigger fired rather than trusting
            the company wallet's word. */}
        <AdminAction
          title="Self-check (checkTrigger)"
          description="Anyone can call this — pulls the trigger's latest report since this bond went Active, reverts if stale or missing, and records the confirmed result as lastCheck above."
          onClick={() => actions.checkTrigger()}
          disabled={isBusy || !isConnected || statusNum < 2}
          label="Run checkTrigger()"
        />

        {/* Post Report (primary trigger path) — only active when bond is Active */}
        <div className="rounded-[10px] border border-[var(--wkb-hairline)] p-4 sm:col-span-2" style={{ background: 'var(--wkb-panel)' }}>
          <div className="font-medium text-sm mb-1 text-[var(--wkb-ink)]">Post Report</div>

          {statusNum !== 2 ? (
            <p className="text-xs text-amber-600 leading-relaxed">
              Reporting is only available once the bond is <strong>Active</strong>.
              {statusNum === 1 && ' Close the subscription window first.'}
              {statusNum === 0 && ' Sponsor must fund the coupon budget first.'}
            </p>
          ) : (
            <>
              <p className="text-xs text-[var(--wkb-ink-muted)] mb-3 leading-relaxed">
                Calls the trigger's own <span className="wkb-mono">postReport()</span> — reporter wallet only
                (the company wallet, for a trigger deployed here). This is a manual test report, not one pulled
                from the automated monitor (<span className="wkb-mono">api/monitor/</span>), so the note below
                is hashed into <span className="wkb-mono">monitorRef</span> just to label it — it isn't a real
                traceable monitor-buffer entry the way a production report would be.
                {bondThreshold != null && (
                  <span className="text-[var(--wkb-ink)]"> Threshold: <strong>{formatUSDWhole(bondThreshold)}</strong>.</span>
                )}
              </p>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 mb-3">
                <FormField
                  label="Loss Value ($B)"
                  type="number"
                  value={reportLossB}
                  onChange={e => setReportLossB(e.target.value)}
                  placeholder="e.g. 142"
                  hint="Total in billions of USD"
                />
                <FormField
                  className="sm:col-span-2"
                  label="Note (hashed into monitorRef)"
                  value={reportNote}
                  onChange={e => setReportNote(e.target.value)}
                  placeholder="e.g. manual test — Gallagher Re H1 2026"
                />
              </div>
              <FilledButton
                className="w-full"
                onClick={() => {
                  const lossB = parseFloat(reportLossB)
                  if (isNaN(lossB) || lossB <= 0) return alert('Enter a loss value in billions')
                  const lossUSD = BigInt(Math.round(lossB * 1e9))
                  actions.postReport(triggerAddress, lossUSD, reportNote)
                }}
                disabled={isBusy || !isConnected || !validTrigger}
              >
                Post Report
              </FilledButton>
            </>
          )}
        </div>
      </div>

      <div className="mt-4 text-center">
        <button
          onClick={() => { refetchBond(); refetchTrigger(); refetchUsdc(); }}
          className="text-xs text-[var(--wkb-ink-muted)] hover:text-[var(--wkb-ink)] underline"
        >
          Refresh
        </button>
      </div>
    </div>
  )
}

function formatDuration(seconds) {
  const s = Math.abs(Math.round(seconds))
  if (s < 3600) return `${Math.floor(s / 60)}m`
  if (s < 86400) return `${Math.floor(s / 3600)}h`
  return `${Math.floor(s / 86400)}d`
}

/** §3.2 dashboard-lite for the two canonical public triggers — the only
 *  triggers enumerable without a registry backend (deferred, see plan).
 *  Everything here is a plain on-chain read; no server involved. */
function TriggerCard({ label, address, family = ADMIN_FAMILY, network }) {
  const [expanded, setExpanded] = useState(false)
  const [testThreshold, setTestThreshold] = useState('')
  const triggerActions = useTriggerActions(family, network)
  const { isWriting: isPending, isConfirming, isConfirmed, hash: txHash, error: writeError } = triggerActions.tx
  const [reportLossB, setReportLossB] = useState('')
  const [reportNote, setReportNote] = useState('')

  const { trigger, refetch } = useTrigger(family, address, network)
  const {
    productId, version: productVersion, valuePath, units, maxReportAge,
    reportCount, reporter, owner,
  } = trigger ?? {}
  const latestValue = trigger?.latest?.value
  const latestReportedAt = trigger?.latest?.reportedAt
  const hasReports = reportCount !== undefined && Number(reportCount) > 0

  const history = useTriggerHistory(family, address, reportCount, { limit: 10, enabled: expanded }, network)

  const now = Math.floor(Date.now() / 1000)
  const secondsUntilStale = hasReports && maxReportAge !== undefined
    ? Number(maxReportAge) - (now - Number(latestReportedAt))
    : undefined
  const isStale = secondsUntilStale !== undefined && secondsUntilStale <= 0
  const isOutdated = productVersion !== undefined && Number(productVersion) < NATCAT_LOSS_PRODUCT.version

  const refreshTriggerRecord = useRefreshTriggerRecord(family)
  useEffect(() => {
    if (isConfirmed) { refetch(); setReportLossB(''); setReportNote(''); refreshTriggerRecord(address) }
  }, [isConfirmed])

  const testResult = testThreshold !== '' && !isNaN(parseFloat(testThreshold)) && hasReports
    ? latestValue >= BigInt(Math.round(parseFloat(testThreshold) * 1e9))
    : undefined

  return (
    <div className="rounded-[10px] border border-[var(--wkb-hairline)] p-4" style={{ background: 'var(--wkb-panel)' }}>
      <button onClick={() => setExpanded(e => !e)} className="w-full flex items-center justify-between gap-4 text-left">
        <div className="min-w-0">
          <div className="text-sm font-medium text-[var(--wkb-ink)] flex items-center gap-2 flex-wrap">
            {label}
            {isStale && <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-red-100 text-red-800">STALE</span>}
            {isOutdated && <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-amber-100 text-amber-800">outdated version</span>}
          </div>
          <div className="text-xs text-[var(--wkb-ink-muted)] mt-0.5 wkb-mono break-all">{address}</div>
        </div>
        <span className="flex-shrink-0 text-xs text-[var(--wkb-ink-muted)]">{expanded ? 'Close' : 'Expand'}</span>
      </button>

      <div className="text-xs text-[var(--wkb-ink-muted)] mt-2 space-y-0.5">
        {hasReports ? (
          <div>
            Latest report: <span className="text-[var(--wkb-ink)]">{formatUSDWhole(latestValue)}</span>
            {' '}({formatAge(latestReportedAt)})
            {secondsUntilStale !== undefined && (
              <> · {isStale ? <span className="text-red-600">stale by {formatDuration(secondsUntilStale)}</span> : <>stale in {formatDuration(secondsUntilStale)}</>}</>
            )}
          </div>
        ) : (
          <div>No reports posted to this trigger yet.</div>
        )}
      </div>

      {expanded && (
        <div className="mt-4 pt-4 border-t border-[var(--wkb-hairline)] space-y-4">
          <div className="text-xs text-[var(--wkb-ink-muted)] space-y-0.5">
            <div>Product: <span className="wkb-mono text-[var(--wkb-ink)]">{productId}</span> v{Number(productVersion ?? 0)}</div>
            <div>Value path: <span className="wkb-mono text-[var(--wkb-ink)]">{valuePath}</span></div>
            <div>Units: {units} · Max report age: {maxReportAge !== undefined ? formatDuration(Number(maxReportAge)) : '—'}</div>
            <div>Reporter: <span className="wkb-mono text-[var(--wkb-ink)]">{reporter}</span></div>
            <div>Owner: <span className="wkb-mono text-[var(--wkb-ink)]">{owner}</span></div>
          </div>

          <div>
            <div className="text-xs font-semibold text-[var(--wkb-ink-muted)] uppercase tracking-wide mb-2">Report history</div>
            {history.length === 0 ? (
              <p className="text-xs text-[var(--wkb-ink-muted)]">No reports yet.</p>
            ) : (
              <div className="space-y-1 text-xs">
                {history.map((r, i) => {
                  const { value, reportedAt } = r ?? {}
                  return (
                    <div key={i} className="flex justify-between wkb-tabular">
                      <span className="text-[var(--wkb-ink)]">{formatUSDWhole(value)}</span>
                      <span className="text-[var(--wkb-ink-muted)]">{formatDate(reportedAt)}</span>
                    </div>
                  )
                })}
              </div>
            )}
          </div>

          <div className="rounded-[10px] border border-[var(--wkb-hairline)] p-3" style={{ background: 'var(--wkb-blue-wash)' }}>
            <div className="text-xs font-semibold text-[var(--wkb-ink-muted)] uppercase tracking-wide mb-2">Test trigger</div>
            <p className="text-xs text-[var(--wkb-ink-muted)] mb-2">Dry check against the latest report — no transaction, no gas.</p>
            <div className="flex items-center gap-2">
              <input
                type="number" step="0.1" value={testThreshold} onChange={e => setTestThreshold(e.target.value)}
                placeholder="Threshold ($B)"
                className="w-40 rounded-[8px] border border-[var(--wkb-hairline)] bg-transparent px-3 py-1.5 text-sm text-[var(--wkb-ink)] placeholder-[var(--wkb-ink-muted)] focus:outline-none focus:border-[var(--wkb-ink-muted)]"
              />
              {testResult !== undefined && (
                <span className={testResult ? 'text-red-600 text-sm font-semibold' : 'text-green-700 text-sm font-semibold'}>
                  {testResult ? 'Would trigger' : 'Would not trigger'}
                </span>
              )}
            </div>
          </div>

          <div>
            <div className="text-xs font-semibold text-[var(--wkb-ink-muted)] uppercase tracking-wide mb-2">Post report</div>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 mb-2">
              <FormField label="Loss Value ($B)" type="number" value={reportLossB} onChange={e => setReportLossB(e.target.value)} placeholder="e.g. 142" />
              <FormField className="sm:col-span-2" label="Note" value={reportNote} onChange={e => setReportNote(e.target.value)} placeholder="e.g. manual test — Gallagher Re H1 2026" />
            </div>
            <FilledButton
              className="w-full"
              onClick={() => {
                const lossB = parseFloat(reportLossB)
                if (isNaN(lossB) || lossB <= 0) return
                const lossUSD = BigInt(Math.round(lossB * 1e9))
                triggerActions.postReport(address, lossUSD, reportNote)
              }}
              disabled={isPending || isConfirming || !reportLossB}
            >
              Post Report
            </FilledButton>
            <TxBanner isWriting={isPending} isConfirming={isConfirming} isConfirmed={isConfirmed} hash={txHash} error={writeError} />
          </div>
        </div>
      )}
    </div>
  )
}

/** Every saved trigger (Supabase), searchable. Opening one shows its on-chain
 *  detail and Post Report, which needs the wallet on that trigger's network. */
function TriggerStatusSection() {
  const walletNet = useEvmNetwork()
  return (
    <TriggerDirectory
      renderDetail={row => {
        // local rows are 'eip155:31337:<run id>'; the registry id has no suffix
        const net = NETWORKS.find(n => row.network === n.id || row.network.startsWith(`${n.id}:`))
        if (!walletNet || walletNet.id !== net?.id) {
          return (
            <p className="text-xs text-[var(--wkb-ink-muted)]">
              Switch your wallet to {net?.label ?? row.network} to see report history and post a report.
            </p>
          )
        }
        return (
          <TriggerCard
            label={TRIGGER_TYPES[row.deal_type]?.label ?? 'Trigger'}
            address={row.address}
            family={FAMILY.EVM}
          />
        )
      }}
    />
  )
}

/** Refresh a trigger's Supabase row after a report lands (EVM only; a trigger
 *  that was never saved is a no-op). Best effort: the sweep catches misses. */
function useRefreshTriggerRecord(family) {
  const networkIdentity = useNetworkIdentity(family)
  return async (address) => {
    if (family !== FAMILY.EVM || !isValidAddress(address, family)) return
    try {
      const { network } = await networkIdentity()
      await refreshTrigger({ network, address })
    } catch (e) {
      console.warn('trigger refresh failed', e)
    }
  }
}

/** Same for a bond: after a bond action confirms (deposit, mark matured, settle…),
 *  save its new lifecycle status. Best effort: the monitor's sweep catches misses. */
function useRefreshBondRecord(family) {
  const networkIdentity = useNetworkIdentity(family)
  return async (address) => {
    if (family !== FAMILY.EVM || !isValidAddress(address, family)) return
    try {
      const { network } = await networkIdentity()
      await refreshBondStatus({ network, address })
    } catch (e) {
      console.warn('bond status refresh failed', e)
    }
  }
}

// ── Main Page ─────────────────────────────────────────────────────────────────

export default function AdminPage() {
  const [unlocked, setUnlocked] = useState(false)
  const [greeting, setGreeting] = useState(null)

  return (
    <div className="workshop-page min-h-screen">
      <header className="max-w-3xl mx-auto px-6 pt-8 pb-2 flex items-start justify-between gap-6">
        <div>
          <Link to="/deal" className="text-xs wkb-mono text-[var(--wkb-ink-muted)] hover:text-[var(--wkb-ink)]">← Deal Page</Link>
          <h1 className="text-2xl font-semibold text-[var(--wkb-ink)] mt-2 flex items-center gap-3">
            Admin
            {unlocked && (
              <span className="text-xs px-2 py-0.5 rounded-full bg-green-50 text-green-700 border border-green-200 font-medium">Unlocked</span>
            )}
          </h1>
          {greeting && <p className="text-sm text-[var(--wkb-ink-muted)] mt-1">{greeting}</p>}
        </div>
        {unlocked && (
          <div className="flex flex-col items-end gap-2">
            <ConnectButton family={FAMILY.EVM} label="EVM" />
            <ConnectButton family={FAMILY.SOLANA} label="Solana" />
          </div>
        )}
      </header>

      {!unlocked ? (
        <PasswordGate onUnlock={g => { setGreeting(g); setUnlocked(true) }} />
      ) : (
        <main className="max-w-3xl mx-auto px-6 pb-24 pt-6">
          <LiveBondsMap />
          <Accordion className="space-y-4">
            <AccordionSection id="deploy" number="01" title="Deploy new bond">
              <div className="pt-4">
                <DeploySection />
              </div>
            </AccordionSection>
            <AccordionSection id="manage" number="02" title="Manage bond">
              <div className="pt-4">
                <ManageSection />
              </div>
            </AccordionSection>
            <AccordionSection id="triggers" number="03" title="Trigger status">
              <div className="pt-4">
                <TriggerStatusSection />
              </div>
            </AccordionSection>
          </Accordion>
        </main>
      )}
    </div>
  )
}

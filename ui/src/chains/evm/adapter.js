// EVM adapter: today's wagmi calls, moved out of the pages and mapped onto
// the chain-neutral shapes in ../types.js. Behaviour matches what the pages
// did inline before Phase A, except that reverted transactions are now
// reported as errors rather than as confirmed (see useEvmReceipt).

import { useEffect, useState } from 'react'
import {
  useAccount, useConnect, useDisconnect,
  useReadContracts, useWriteContract, useWaitForTransactionReceipt,
  useDeployContract, usePublicClient, useSwitchChain,
} from 'wagmi'
import { readContract } from '@wagmi/core'
import { config } from './config'
import { injected } from 'wagmi/connectors'
import { isAddress, keccak256, toHex, decodeErrorResult } from 'viem'
import {
  CATBOND_ABI, CATBOND_BYTECODE, TRIGGER_ABI, TRIGGER_BYTECODE, ERC20_ABI,
} from '../../constants/abis'
import { REVIEW_ABI } from '../../constants/reviewAbi'
import { NETWORKS } from '../registry'
import { FAMILY } from '../types'

const ANVIL_CHAIN_ID = 31337

export const isEvmAddress = (s) => isAddress(s)

/** Hex addresses are case-insensitive (checksum casing is cosmetic). */
export const sameEvmAddress = (a, b) => !!a && !!b && a.toLowerCase() === b.toLowerCase()

/** 'eip155:84532' (or a local 'eip155:31337:anvil') → 84532. null/unknown → undefined = the wallet's chain. */
export const evmChainIdOf = (network) => {
  const id = Number(String(network ?? '').split(':')[1])
  return Number.isInteger(id) && id > 0 ? id : undefined
}

/** Pin each contract read to a chain when it's known. */
const onChain = (chainId, contracts) => (chainId ? contracts.map(c => ({ ...c, chainId })) : contracts)

/**
 * The network that holds a CatBond at this address: every EVM network in the
 * registry is asked at once, the first in registry order that answers wins.
 * The local chain is only asked from a local page. null when none has it.
 */
export async function findEvmBondNetwork(address) {
  const local = ['localhost', '127.0.0.1'].includes(globalThis.location?.hostname)
  const nets = NETWORKS.filter(n => n.family === FAMILY.EVM && (local || n.environment !== 'local'))
  const found = await Promise.all(nets.map(n =>
    readContract(config, { chainId: n.chainId, address, abi: CATBOND_ABI, functionName: 'status' })
      .then(() => n.id, () => null)))
  return found.find(Boolean) ?? null
}

/** A free-text note → the bytes32 monitorRef postReport() takes. */
const noteToMonitorRef = (note) => keccak256(toHex(note.trim() || 'manual-admin-report'))

/** Pulls a Solidity custom-error name (e.g. 'NothingToClaim') off a viem error. */
export function evmErrorName(err) {
  return err?.cause?.data?.errorName || err?.cause?.name || ''
}

// Custom errors from every contract the UI talks to, for decoding reverts.
const REVERT_ABI = [...CATBOND_ABI, ...TRIGGER_ABI, ...REVIEW_ABI].filter(x => x.type === 'error')

/** An Error shaped like viem's, so evmErrorName() and page error tables work on it. */
function revertedError(errorName) {
  const msg = errorName ? `Transaction reverted on-chain: ${errorName}` : 'Transaction reverted on-chain.'
  const err = new Error(msg)
  err.shortMessage = msg
  err.cause = { data: { errorName }, name: errorName }
  return err
}

/**
 * Waits for a receipt and reports a revert as an error. wagmi's
 * useWaitForTransactionReceipt alone reports success for ANY mined receipt,
 * including reverted ones, so the pages used to show "confirmed" (and, for
 * deploys, a non-existent contract address) when a transaction had failed.
 * On revert, the tx is replayed at the previous block to recover the
 * contract's custom error name (e.g. InvalidTrigger).
 */
function useEvmReceipt(hash) {
  const client = usePublicClient()
  const { isLoading, isSuccess, data: receipt } = useWaitForTransactionReceipt({ hash })
  const reverted = isSuccess && receipt?.status === 'reverted'
  const [revertName, setRevertName] = useState(null)

  useEffect(() => {
    setRevertName(null)
    if (!reverted || !client) return
    let cancelled = false
    ;(async () => {
      let name = ''
      try {
        const tx = await client.getTransaction({ hash })
        await client.call({
          account: tx.from, to: tx.to ?? undefined, data: tx.input, value: tx.value, gas: tx.gas,
          blockNumber: receipt.blockNumber - 1n,
        })
      } catch (e) {
        const data = typeof e?.walk === 'function'
          ? e.walk(x => typeof x?.data === 'string' && x.data.startsWith('0x'))?.data
          : e?.data
        try { name = decodeErrorResult({ abi: REVERT_ABI, data }).errorName } catch { /* unknown error */ }
      }
      if (!cancelled) setRevertName(name)
    })()
    return () => { cancelled = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [reverted, hash])

  return {
    isConfirming: isLoading,
    isConfirmed: isSuccess && receipt?.status === 'success',
    receipt,
    revertError: reverted ? revertedError(revertName ?? '') : null,
  }
}

// ── Wallet ───────────────────────────────────────────────────────────────────

/** Why a connect attempt failed, in words a person can act on. */
export function evmConnectProblem(err) {
  if (!err) return null
  const code = err.code ?? err.cause?.code
  const name = err.name ?? ''
  if (name === 'ProviderNotFoundError') return NO_WALLET
  if (code === 4001 || name === 'UserRejectedRequestError') return 'The wallet declined the connection. Click Connect wallet to try again.'
  if (code === -32002 || name === 'ResourceUnavailableRpcError')
    return 'Your wallet already has a connection request waiting. Open the wallet extension and approve it there.'
  return err.shortMessage || err.message || 'The wallet could not connect.'
}

const NO_WALLET = 'No wallet found in this browser. Open the page in Chrome, Brave or Firefox with ' +
  'MetaMask (or another wallet extension) installed. Preview browsers inside editors can\'t reach wallet extensions.'

export function useEvmWallet() {
  const { address, isConnected, connector } = useAccount()
  const { connectors, connect: wagmiConnect, error, reset } = useConnect()
  const { disconnect } = useDisconnect()
  const [missing, setMissing] = useState(false)
  const [choosing, setChoosing] = useState(false)
  // Wallets that announce themselves (EIP-6963): MetaMask, Phantom, Rabby…
  // each as its own connector. The generic 'injected' one is whoever holds
  // window.ethereum, which Phantom takes over even when MetaMask is wanted.
  const wallets = connectors.filter(c => c.type === 'injected' && c.id !== 'injected')
  const connect = (id) => {
    reset()
    setMissing(false)
    setChoosing(false)
    if (id) {
      const chosen = connectors.find(c => c.id === id)
      if (chosen) wagmiConnect({ connector: chosen })
      return
    }
    if (wallets.length > 1) return setChoosing(true)
    if (wallets.length === 1) return wagmiConnect({ connector: wallets[0] })
    const has = typeof window !== 'undefined' && !!window.ethereum
    setMissing(!has)
    if (has) wagmiConnect({ connector: connectors.find(c => c.id === 'injected') ?? injected() })
  }
  // wagmi remembers the last wallet in localStorage as a plain object. Until
  // (or unless) it really reconnects, it has an address but no methods, and
  // any write throws "connector.getChainId is not a function". Not connected.
  const ready = isConnected && typeof connector?.getChainId === 'function'
  return {
    address: ready ? address : undefined,
    isConnected: ready,
    connect,
    disconnect: () => disconnect(),
    /** Set while the person is picking between several installed wallets. */
    choices: choosing && !ready ? wallets.map(c => ({ id: c.id, name: c.name, icon: c.icon })) : null,
    cancelChoice: () => setChoosing(false),
    /** Why the last connect failed (no wallet, declined, a request already open), or null. */
    problem: ready ? null : missing ? NO_WALLET : evmConnectProblem(error),
  }
}

/**
 * The registry entry for the wallet's current EVM chain (triggers, mint,
 * company wallet), or null if it's a chain RHODEX doesn't list.
 */
export function useEvmNetwork() {
  const { chainId } = useAccount()
  return NETWORKS.find(n => n.family === FAMILY.EVM && n.chainId === chainId) ?? null
}

/**
 * Resolves the CAIP-2 id + environment of the wallet's current EVM chain,
 * for the bond store (plan §2.5). Anvil gets a per-run suffix from its
 * block-0 hash, the same id api/networks.py computes. Throws on a chain the
 * registry doesn't list, rather than guessing its environment.
 * @returns {() => Promise<{network: string, environment: string}>}
 */
export function useEvmNetworkIdentity() {
  const { chainId } = useAccount()
  const client = usePublicClient({ chainId })
  return async () => {
    if (!client) throw new Error('no EVM connection to identify the network')
    const id = chainId ?? await client.getChainId()
    if (id === ANVIL_CHAIN_ID) {
      const block0 = await client.getBlock({ blockNumber: 0n })
      return { network: `eip155:${id}:${block0.hash.slice(2, 18)}`, environment: 'local' }
    }
    const known = NETWORKS.find(n => n.family === FAMILY.EVM && n.chainId === id)
    if (!known) throw new Error(`chain ${id} isn't a network RHODEX supports`)
    return { network: known.id, environment: known.environment }
  }
}

// ── Reads ────────────────────────────────────────────────────────────────────

const BOND_FIELDS = [
  'status', 'sponsor', 'companyWallet', 'usdc', 'couponRateBps', 'coverageAmount',
  'minInvestment', 'requiredCouponBudget', 'subscriptionEnd', 'maturity',
  'settlementTime', 'totalDeposited', 'termDuration', 'trigger', 'threshold',
  'lastCheck', 'sellerName', 'verified', 'getExposure', 'dealId',
]

/** @param {import('../types').BondRef|null} ref */
export function useEvmBond(ref) {
  const address = ref?.address
  const { data, refetch } = useReadContracts({
    contracts: address
      ? onChain(evmChainIdOf(ref?.network), BOND_FIELDS.map(functionName => ({ address, abi: CATBOND_ABI, functionName })))
      : [],
  })

  let bond
  if (data) {
    const r = Object.fromEntries(BOND_FIELDS.map((f, i) => [f, data[i]?.result]))
    // lastCheck() is a multi-output getter → viem returns a positional tuple.
    const lc = r.lastCheck
    bond = {
      // false = nothing CatBond-shaped at this address on the connected
      // network (wrong chain, stale address, or a failed deploy).
      exists:               data.some(x => x.status === 'success'),
      status:               r.status === undefined ? undefined : Number(r.status),
      sponsor:              r.sponsor,
      companyWallet:        r.companyWallet,
      mint:                 r.usdc,
      couponRateBps:        r.couponRateBps,
      coverageAmount:       r.coverageAmount,
      minInvestment:        r.minInvestment,
      requiredCouponBudget: r.requiredCouponBudget,
      subscriptionEnd:      r.subscriptionEnd,
      maturity:             r.maturity,
      settlementTime:       r.settlementTime,
      totalDeposited:       r.totalDeposited,
      termDuration:         r.termDuration,
      trigger:              r.trigger,
      threshold:            r.threshold,
      lastCheck: lc && {
        value: lc[0], reportedAt: lc[1], triggered: lc[2], checkedAt: lc[3], checkedBy: lc[4],
      },
      sellerName:           r.sellerName,
      verified:             r.verified,
      exposure:             (r.getExposure ?? []).map(e => ({ region: e.region, pct: Number(e.pct) })),
      dealId:               r.dealId,
    }
  }
  return { bond, refetch }
}

export function useEvmTrigger(triggerAddress, network) {
  const { data, refetch } = useReadContracts({
    contracts: triggerAddress ? onChain(evmChainIdOf(network), [
      { address: triggerAddress, abi: TRIGGER_ABI, functionName: 'reportCount' },
      { address: triggerAddress, abi: TRIGGER_ABI, functionName: 'latestReport' },
      { address: triggerAddress, abi: TRIGGER_ABI, functionName: 'productConfig' },
      { address: triggerAddress, abi: TRIGGER_ABI, functionName: 'reporter' },
      { address: triggerAddress, abi: TRIGGER_ABI, functionName: 'owner' },
    ]) : [],
  })
  let trigger
  if (data) {
    const [reportCount, latestReport, productConfig, reporter, owner] = data.map(r => r.result)
    // latestReport() has a single struct output → viem decodes a named object.
    // It reverts (→ undefined) while the log is empty.
    // productConfig() is multi-output → positional tuple:
    //   [productId, version, valuePath, units, maxReportAge, endpointHash]
    const pc = productConfig ?? []
    trigger = {
      exists:       data.some(x => x.status === 'success'),
      reportCount,
      latest: latestReport && {
        value: latestReport.value, reportedAt: latestReport.reportedAt, monitorRef: latestReport.monitorRef,
      },
      productId:    pc[0],
      version:      pc[1],
      valuePath:    pc[2],
      units:        pc[3],
      maxReportAge: pc[4],
      reporter,
      owner,
    }
  }
  return { trigger, refetch }
}

/**
 * The review window of a DEAL 011 bond. Only reads while `enabled` (an API
 * deal): DEAL 000 bonds have no review() and would just revert.
 * @returns {{ review: {window: bigint, value: bigint, reportedAt: bigint, startedAt: bigint, deadline: bigint}|undefined, refetch: Function }}
 */
export function useEvmReview(bondAddress, enabled, network) {
  const { data, refetch } = useReadContracts({
    contracts: bondAddress && enabled ? onChain(evmChainIdOf(network), [
      { address: bondAddress, abi: REVIEW_ABI, functionName: 'reviewWindow' },
      { address: bondAddress, abi: REVIEW_ABI, functionName: 'review' },
    ]) : [],
  })
  let review
  if (data && data[0]?.status === 'success') {
    const r = data[1]?.result ?? []   // review() is multi-output → positional tuple
    review = { window: data[0].result, value: r[0], reportedAt: r[1], startedAt: r[2], deadline: r[3] }
  }
  return { review, refetch }
}

/** Newest-first slice of a trigger's report log. Only reads while `enabled`. */
export function useEvmTriggerHistory(triggerAddress, reportCount, { limit = 10, enabled = true } = {}, network) {
  const count = Number(reportCount ?? 0)
  const { data } = useReadContracts({
    contracts: triggerAddress && enabled
      ? onChain(evmChainIdOf(network), Array.from({ length: Math.min(count, limit) }, (_, i) => ({
          address: triggerAddress, abi: TRIGGER_ABI, functionName: 'reports', args: [BigInt(count - 1 - i)],
        })))
      : [],
  })
  // reports(i) is a public-array getter → positional tuple [value, reportedAt, reporter, monitorRef].
  return (data ?? []).map(r => r.result && { value: r.result[0], reportedAt: r.result[1] })
}

export function useEvmPosition(ref, owner, mint) {
  const bond = ref?.address
  const { data, refetch } = useReadContracts({
    contracts: bond && owner && mint ? onChain(evmChainIdOf(ref?.network), [
      { address: bond, abi: CATBOND_ABI, functionName: 'principalOf',        args: [owner] },
      { address: bond, abi: CATBOND_ABI, functionName: 'alreadyClaimed',     args: [owner] },
      { address: bond, abi: CATBOND_ABI, functionName: 'principalWithdrawn', args: [owner] },
      { address: mint, abi: ERC20_ABI,   functionName: 'balanceOf',          args: [owner] },
      { address: mint, abi: ERC20_ABI,   functionName: 'allowance',          args: [owner, bond] },
    ]) : [],
  })
  let position
  if (data) {
    const [principal, claimed, withdrawn, tokenBalance, tokenAllowance] = data.map(r => r.result)
    position = { principal, claimed, withdrawn, tokenBalance, tokenAllowance }
  }
  return { position, refetch }
}

// ── Writes ───────────────────────────────────────────────────────────────────

/**
 * One write slot: the latest call's state drives one tx banner. With a
 * chainId, the wallet is asked to switch to it first, so a bond on Base
 * Sepolia is never written to from whatever chain the wallet happens to be on.
 */
function useEvmWriteSlot(chainId) {
  const { writeContract: write, isPending, data: hash, error } = useWriteContract()
  const { isConfirming, isConfirmed, revertError } = useEvmReceipt(hash)
  const { chainId: walletChain } = useAccount()
  const { switchChainAsync, isPending: switching } = useSwitchChain()
  const [switchError, setSwitchError] = useState(null)
  const writeContract = async (args) => {
    setSwitchError(null)
    if (chainId && walletChain !== chainId) {
      try {
        await switchChainAsync({ chainId })
      } catch (e) {
        setSwitchError(e)
        return
      }
    }
    write(chainId ? { ...args, chainId } : args)
  }
  return {
    writeContract,
    tx: { isWriting: isPending || switching, isConfirming, isConfirmed, hash, error: switchError ?? error ?? revertError },
  }
}

const postReportCall = (triggerAddress, value, note) => ({
  address: triggerAddress, abi: TRIGGER_ABI, functionName: 'postReport',
  args: [value, noteToMonitorRef(note)],
})

/**
 * Bond actions sharing one write slot, same as the single useWriteContract
 * each page used before. postReport lives here too so the Admin manage
 * panel's report button shares the bond actions' banner, as it always has.
 */
export function useEvmActions(ref, mint) {
  const { writeContract, tx } = useEvmWriteSlot(evmChainIdOf(ref?.network))

  const bond = ref?.address
  const call = (functionName, args) =>
    writeContract({ address: bond, abi: CATBOND_ABI, functionName, ...(args ? { args } : {}) })

  return {
    tx,
    /** ERC-20 needs an allowance before the bond can pull tokens. */
    requiresApproval: true,
    approve: (amount) =>
      writeContract({ address: mint, abi: ERC20_ABI, functionName: 'approve', args: [bond, amount] }),
    fundCouponBudget:  () => call('fundCouponBudget'),
    deposit:           (amount, maxAccepted) => call('deposit', [amount, maxAccepted]),
    closeSubscription: () => call('closeSubscription'),
    claimCoupon:       () => call('claimCoupon'),
    withdrawPrincipal: () => call('withdrawPrincipal'),
    checkTrigger:      () => call('checkTrigger'),
    markMatured:       () => call('markMatured'),
    settle:            () => call('settle'),
    // Review window: DEAL 011 bonds only (see useEvmReview).
    startReview:    () => writeContract({ address: bond, abi: REVIEW_ABI, functionName: 'startReview' }),
    clearReview:    () => writeContract({ address: bond, abi: REVIEW_ABI, functionName: 'clearReview' }),
    finalizeReview: () => writeContract({ address: bond, abi: REVIEW_ABI, functionName: 'finalizeReview' }),
    postReport: (triggerAddress, value, note) => writeContract(postReportCall(triggerAddress, value, note)),
  }
}

/** Trigger-only actions, for screens with no bond in context. */
export function useEvmTriggerActions() {
  const { writeContract, tx } = useEvmWriteSlot()
  return {
    tx,
    postReport: (triggerAddress, value, note) => writeContract(postReportCall(triggerAddress, value, note)),
  }
}

// ── Creation ─────────────────────────────────────────────────────────────────
// On EVM, creating a trigger or bond means deploying a contract; on Solana it
// will be an instruction that initialises a PDA. Either way the page gets
// back the new address once it's confirmed.

function useEvmDeploySlot() {
  const { deployContract, isPending, data: hash, error } = useDeployContract()
  const { isConfirming, isConfirmed, receipt, revertError } = useEvmReceipt(hash)
  return {
    deployContract,
    tx: { isWriting: isPending, isConfirming, isConfirmed, hash, error: error ?? revertError },
    // A reverted deploy still carries the address the contract *would* have
    // had; only report one when the deploy actually succeeded.
    createdAddress: isConfirmed ? receipt?.contractAddress : undefined,
  }
}

/**
 * @param {object} p
 * @param {string} p.owner  @param {string} p.reporter
 * @param {string} p.productId  @param {number|bigint} p.version
 * @param {string} p.valuePath  @param {string} p.units
 * @param {number|bigint} p.maxReportAge  seconds
 * @param {string} p.endpoint  product endpoint URL (hashed on-chain)
 */
export function useEvmCreateTrigger() {
  const { deployContract, tx, createdAddress } = useEvmDeploySlot()
  return {
    tx,
    createdAddress,
    create: (p) => deployContract({
      abi: TRIGGER_ABI,
      bytecode: TRIGGER_BYTECODE,
      args: [p.owner, p.reporter, p.productId, p.version, p.valuePath, p.units, p.maxReportAge, p.endpoint],
    }),
  }
}

/**
 * @param {object} p  sponsor, companyWallet, trigger, threshold, mint,
 *   couponRateBps, coverageAmount, minInvestment, subscriptionDuration,
 *   termDuration, sellerName, dealId, exposure: [{region, pct}]
 */
export function useEvmCreateBond() {
  const { deployContract, tx, createdAddress } = useEvmDeploySlot()
  return {
    tx,
    createdAddress,
    create: (p) => deployContract({
      abi: CATBOND_ABI,
      bytecode: CATBOND_BYTECODE,
      args: [
        p.sponsor, p.companyWallet, p.trigger, p.threshold, p.mint, p.couponRateBps,
        p.coverageAmount, p.minInvestment, p.subscriptionDuration, p.termDuration,
        p.sellerName, p.dealId, p.exposure,
      ],
    }),
  }
}

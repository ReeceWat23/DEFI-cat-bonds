// Deal Page pieces for API-based (DEAL 011) bonds: the trigger described in
// the spec's own units (feet for tide gauges, °F for weather stations), a score
// instead of a dollar loss, the latest report's per-source evidence, and the
// review window.
// DEAL 000 bonds never render these (see isApiTrigger in lib/apiDeal.js).

import { ActionButton, Surface, Tag } from '../theme/primitives'
import { formatDate, formatAge } from '../lib/utils'
import { toScore, formatScore, conditionText, timeLeft } from '../lib/apiDeal'

const MUTED = 'text-[var(--rhodex-text-dark-muted)]'
const DARK = 'text-[var(--rhodex-text-dark)]'
const RULE = 'border-t-2 border-[var(--rhodex-text-dark)]/10'

const short = (h) => (h ? `${h.slice(0, 8)}…${h.slice(-6)}` : '—')
const day = (iso) => (iso ? new Date(iso).toLocaleDateString(undefined, { dateStyle: 'medium', timeZone: 'UTC' }) : '—')
const when = (iso) => (iso ? new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short', timeZone: 'UTC' }) + ' UTC' : '—')

/** Bar from 0 to `max` with a mark at `mark`, both in score units. */
function ScoreBar({ score, mark = 1, max = 1.5 }) {
  const pct = score === undefined ? 0 : Math.min(100, (score / max) * 100)
  const crossed = score !== undefined && score >= mark
  return (
    <div className="relative w-full h-2.5 border border-[var(--rhodex-text-dark)]/20 bg-black/5">
      <div className={`h-full transition-all ${crossed ? 'bg-amber-500' : 'bg-[var(--rhodex-accent)]'}`} style={{ width: `${pct}%` }} />
      <div className="absolute top-[-3px] bottom-[-3px] w-[2px] bg-red-600" style={{ left: `${(mark / max) * 100}%` }} title="pays at 1.0" />
    </div>
  )
}

// ── Hero: the condition, in the deal's units ─────────────────────────────────

export function ApiCondition({ deal, dealError }) {
  if (!deal) {
    return (
      <p className={`text-sm ${MUTED}`}>
        {dealError ? `Deal terms not available here (${dealError.message}).` : 'Loading deal terms…'}
      </p>
    )
  }
  const leg = deal.legs[0]
  return (
    <div className="space-y-1.5">
      <p className={`text-sm ${MUTED} leading-relaxed`}>
        Pays if <strong className={DARK}>{conditionText(deal)}</strong>.
      </p>
      <p className={`text-xs ${MUTED}`}>
        Peak {leg.resolution} readings{leg.metric_description ? ` · ${leg.metric_description.split('(')[0].trim().toLowerCase()}` : ''}
      </p>
    </div>
  )
}

// ── Main column: per-source readings from the latest evidence file ───────────

export function GaugeReadings({ deal, evidence, evidenceError, evidenceUrl, hasReports }) {
  const legs = evidence?.result?.legs
  return (
    <div>
      <h3 className={`font-semibold ${DARK} mb-1`}>Readings vs trigger</h3>
      <p className={`text-xs ${MUTED} mb-4`}>
        Highest readings this cover period, from the latest report. Each source counts at its trigger level
        {deal?.spec?.combine === 'all' && (deal?.legs?.length ?? 0) > 1 ? '; every source must reach its level within the same window' : ''}.
      </p>

      {!hasReports && <p className={`text-sm ${MUTED}`}>No report posted yet.</p>}
      {hasReports && !legs && (
        <p className={`text-sm ${MUTED}`}>
          {evidenceError ? `The evidence file for the latest report isn't on this server (${evidenceError.message}).` : 'Loading the latest evidence…'}
        </p>
      )}

      {legs && (
        <div className="space-y-4">
          {legs.map((leg, i) => {
            const spec = deal?.legs?.[i]
            const unit = spec?.units_label ?? ''
            const score = toScore(leg.score)
            return (
              <div key={leg.source_id}>
                <div className="flex items-baseline justify-between gap-3 text-sm mb-1.5">
                  <span className={`font-medium ${DARK}`}>
                    {leg.label} <span className={`text-xs font-normal ${MUTED}`}>#{leg.source_id}</span>
                  </span>
                  <span className={`text-xs ${MUTED} tabular-nums whitespace-nowrap`}>
                    peak <strong className={DARK}>{leg.peak ? `${leg.peak.value} ${unit}` : '—'}</strong>
                    {' '}/ trigger <strong className={DARK}>{spec ? `${spec.threshold} ${unit}` : '—'}</strong>
                  </span>
                </div>
                <ScoreBar score={score} />
                <div className={`flex justify-between text-[11px] ${MUTED} mt-1`}>
                  <span>
                    {leg.offline ? 'no readings this period' : leg.peak ? `${spec?.resolution === 'daily' ? day(leg.peak.time) : when(leg.peak.time)} · ${leg.peak.quality}` : ''}
                  </span>
                  <span className="tabular-nums">{score === undefined ? '' : `score ${score.toFixed(3)}`}</span>
                </div>
              </div>
            )
          })}
          <p className={`text-[11px] ${MUTED} pt-3 ${RULE}`}>
            Period {when(evidence.result.start)} → {when(evidence.result.end)} · {evidence.all_verified ? 'verified' : 'preliminary'} data ·{' '}
            {evidenceUrl ? <a className="underline hover:text-[var(--rhodex-text-dark)]" href={evidenceUrl} target="_blank" rel="noopener noreferrer">evidence file</a> : 'evidence file'}
            {evidence.correction && <> · correction: “{evidence.correction}”</>}
          </p>
        </div>
      )}
    </div>
  )
}

// ── Right column: trigger status as a score ──────────────────────────────────

const STATE_STYLE = {
  safe:      { label: 'Below trigger', dot: 'bg-green-500', tag: 'border-green-600 text-green-700 bg-green-50' },
  crossed:   { label: 'Crossed',       dot: 'bg-amber-500', tag: 'border-amber-600 text-amber-700 bg-amber-50' },
  review:    { label: 'In review',     dot: 'bg-amber-500', tag: 'border-amber-600 text-amber-700 bg-amber-50' },
  settled:   { label: 'Paid out',      dot: 'bg-red-500',   tag: 'border-red-600 text-red-700 bg-red-50' },
  matured:   { label: 'Matured',       dot: 'bg-purple-500', tag: 'border-purple-600 text-purple-700 bg-purple-50' },
}

export function ApiTriggerWidget({ deal, statusNum, latest, maxReportAge, threshold, specHash }) {
  const score = toScore(latest?.value)
  const crossed = latest && threshold !== undefined && latest.value >= threshold
  const state = statusNum === 4 ? 'settled' : statusNum === 3 ? 'matured' : statusNum === 5 ? 'review' : crossed ? 'crossed' : 'safe'
  const style = STATE_STYLE[state]
  const now = Math.floor(Date.now() / 1000)
  const stale = latest && maxReportAge !== undefined && now > Number(latest.reportedAt) + Number(maxReportAge)

  return (
    <Surface className="p-5">
      <div className="flex items-center justify-between mb-3">
        <span className={`text-sm font-semibold ${DARK}`}>Trigger Status</span>
        <Tag className={style.tag}><span className={`w-2 h-2 rounded-full inline-block ${style.dot}`} /> {style.label}</Tag>
      </div>

      <p className={`text-xs ${MUTED} mb-3 leading-relaxed`}>
        {deal ? <>Pays at score 1.0: <strong className={DARK}>{conditionText(deal)}</strong>.</> : 'Pays at score 1.0.'}
      </p>

      <div className="mb-3">
        <div className={`flex justify-between text-xs ${MUTED} mb-1`}>
          <span>{latest ? `Score ${formatScore(latest.value)}` : 'No report yet'}</span>
          <span>pays at 1.000</span>
        </div>
        <ScoreBar score={score} />
      </div>

      <div className={`${RULE} pt-3 space-y-1.5 text-xs`}>
        <div className="flex justify-between">
          <span className={MUTED}>Latest report</span>
          <span className={`font-semibold ${DARK}`}>{latest ? formatAge(latest.reportedAt) : '—'}</span>
        </div>
        <div className="flex justify-between">
          <span className={MUTED}>Reports stay valid</span>
          <span className={`font-semibold ${stale ? 'text-red-600' : DARK}`}>
            {maxReportAge !== undefined ? `${Number(maxReportAge) / 86400} days${stale ? ' · stale' : ''}` : '—'}
          </span>
        </div>
        <div className="flex justify-between">
          <span className={MUTED}>Terms (spec hash)</span>
          <span className={`font-mono ${DARK}`} title={specHash}>{short(specHash)}</span>
        </div>
      </div>

      <p className={`mt-3 pt-3 ${RULE} text-xs ${MUTED} leading-relaxed`}>
        Data: {deal?.product?.name ?? 'the deal’s data source'}. Each report links to an evidence file with every
        reading used; its hash is on chain, so anyone can recompute the score.
      </p>
    </Surface>
  )
}

// ── Investment card: the review window ───────────────────────────────────────

/**
 * Active with a crossing report → anyone may start the review.
 * InReview → the company confirms or corrects; after the deadline anyone may finalize.
 */
export function ReviewPanel({ statusNum, review, latest, threshold, maxReportAge, isConnected, isCompany, isBusy, actions }) {
  const now = Math.floor(Date.now() / 1000)
  const days = review?.window !== undefined ? Number(review.window) / 86400 : undefined
  const crossed = latest && threshold !== undefined && latest.value >= threshold
  const fresh = latest && maxReportAge !== undefined && now <= Number(latest.reportedAt) + Number(maxReportAge)

  if (statusNum === 2) {
    if (!crossed) {
      return (
        <p className={`text-sm ${MUTED}`}>
          Bond is active. If a report crosses the trigger, the bond goes into a {days ?? '…'}-day review before any money moves.
        </p>
      )
    }
    return (
      <div className="space-y-3">
        <p className="text-sm text-amber-700">
          The latest report crosses the trigger (score {formatScore(latest.value)}). Anyone can start the {days ?? '…'}-day review;
          no money moves until it ends.
        </p>
        <ActionButton size="px-4 py-2 text-sm" onClick={() => actions.startReview()} disabled={!isConnected || !fresh || isBusy}>
          Start review
        </ActionButton>
        {!fresh && <p className={`text-xs ${MUTED}`}>The report is stale; a fresh one is needed first.</p>}
        {!isConnected && <p className={`text-xs ${MUTED}`}>Connect a wallet to start it.</p>}
      </div>
    )
  }

  if (statusNum !== 5 || !review) return null
  const over = now >= Number(review.deadline)
  const corrected = latest && threshold !== undefined && latest.value < threshold

  return (
    <div className="space-y-3">
      <div className="p-3 border-2 border-amber-300 bg-amber-50 text-sm text-amber-800 space-y-1">
        <div className="font-semibold">In review</div>
        <div>
          Started {formatDate(review.startedAt)} on a report of score {formatScore(review.value)}.{' '}
          {over
            ? 'The window has ended without a company decision.'
            : <>The company confirms or corrects by <strong>{formatDate(review.deadline)}</strong> ({timeLeft(review.deadline, now)} left).</>}
        </div>
        <div className="text-xs">
          {over
            ? 'Anyone can now finalize it on the latest report: at or above 1.0 pays the sponsor, a corrected report returns the bond to Active.'
            : 'If the company says nothing, anyone can finalize it once the window ends. Investors keep earning coupon meanwhile.'}
        </div>
        {corrected && (
          <div className="text-xs font-medium">
            A corrected report (score {formatScore(latest.value)}) is posted, below the trigger.
          </div>
        )}
      </div>

      {over && (
        <ActionButton size="px-4 py-2 text-sm" onClick={() => actions.finalizeReview()} disabled={!isConnected || isBusy}>
          Finalize review
        </ActionButton>
      )}

      {isCompany && !over && (
        <div className="flex flex-wrap gap-2">
          <ActionButton tone="danger" size="px-4 py-2 text-sm" onClick={() => actions.settle()} disabled={isBusy || corrected}>
            Confirm payout
          </ActionButton>
          <ActionButton tone="ghost" size="px-4 py-2 text-sm" onClick={() => actions.clearReview()} disabled={isBusy || !corrected}>
            Clear review
          </ActionButton>
          <p className={`w-full text-xs ${MUTED}`}>
            {corrected
              ? 'The corrected report is below the trigger, so the review can be cleared.'
              : 'To clear the review, post a corrected report with its reason first (report.py --correct).'}
          </p>
        </div>
      )}
    </div>
  )
}


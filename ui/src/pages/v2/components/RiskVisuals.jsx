import { useEffect, useRef, useState } from 'react'
import { useReducedMotion } from '../lib/motion'
import s from './Services.module.css'

// Small SVG/CSS animations for the Service 01 tabs. Each one replays when it
// remounts (the parent changes its `key` on tab or risk change) and starts
// only once it scrolls into view. Illustrative numbers, not live data.

/** True once the element has been on screen. */
export function useInView(ref) {
  const [seen, setSeen] = useState(false)
  useEffect(() => {
    if (!ref.current) return
    const io = new IntersectionObserver(([e]) => { if (e.isIntersecting) { setSeen(true); io.disconnect() } },
      { threshold: 0.3 })
    io.observe(ref.current)
    return () => io.disconnect()
  }, [ref])
  return seen
}

/** Counts 0 → target over `ms` once `run` is true. */
function useCountUp(target, run, ms = 1200, delay = 0) {
  const reduce = useReducedMotion()
  const [v, setV] = useState(0)
  useEffect(() => {
    if (!run) return
    if (reduce) { setV(target); return }
    let raf, t0
    const timer = setTimeout(() => {
      const step = (t) => {
        t0 ??= t
        const p = Math.min(1, (t - t0) / ms)
        setV(target * (1 - Math.pow(1 - p, 3)))
        if (p < 1) raf = requestAnimationFrame(step)
      }
      raf = requestAnimationFrame(step)
    }, delay)
    return () => { clearTimeout(timer); cancelAnimationFrame(raf) }
  }, [target, run, ms, delay, reduce])
  return v
}

const money = (m) => (m >= 1 ? `$${m.toFixed(1)}M` : `$${Math.round(m * 1000)}K`)

// ── Structure: chance-of-outcome curve, exposure bar, premium ────────────────

const W = 420, H = 190, PAD = 14, BASE = H - 30   // baseline; labels sit under it

/** A right-skewed "how bad could it get" curve: most years mild, a thin tail of bad ones. */
function curvePoints() {
  const pts = []
  for (let i = 0; i <= 80; i++) {
    const x = i / 80
    const y = Math.pow(x * 4 + 0.05, 1.6) * Math.exp(-x * 6.2)
    pts.push([x, y])
  }
  const max = Math.max(...pts.map((p) => p[1]))
  return pts.map(([x, y]) => [PAD + x * (W - 2 * PAD), BASE - (y / max) * (BASE - PAD - 18)])
}
const CURVE = curvePoints()
const toPath = (pts) => pts.map((p, i) => `${i ? 'L' : 'M'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ')

export function StructureVisual({ risk }) {
  const box = useRef(null)
  const run = useInView(box)
  const premium = useCountUp(risk.premium, run, 1100, 900)
  const tx = PAD + risk.triggerAt * (W - 2 * PAD)
  const tail = CURVE.filter((p) => p[0] >= tx)
  const tailPath = tail.length ? `${toPath(tail)} L${tail.at(-1)[0]},${BASE} L${tail[0][0]},${BASE} Z` : ''

  return (
    <div ref={box} className={`${s.visual} ${run ? s.play : ''}`}>
      <div className="label opacity-70">Possible outcomes in a year</div>
      <svg viewBox={`0 0 ${W} ${H}`} className="mt-2 w-full" role="img"
        aria-label={`Most years nothing happens. If ${risk.metric.toLowerCase()} crosses the trigger, the deal pays out.`}>
        <line x1={PAD} y1={BASE} x2={W - PAD} y2={BASE} className={s.axis} />
        <path d={tailPath} className={s.tail} />
        <path d={toPath(CURVE)} pathLength="1" className={s.curve} />
        <line x1={tx} y1={PAD} x2={tx} y2={BASE} className={s.trigger} />
        <text x={tx + 6} y={PAD + 10} className={s.svgLabel}>Trigger: {risk.trigger}</text>
        <text x={PAD} y={H - 10} className={s.svgMuted}>← Most years: no payout</text>
        <text x={W - PAD} y={H - 10} textAnchor="end" className={`${s.svgLabel} ${s.tailText}`}>Pays out →</text>
      </svg>

      <div className="mt-5 flex items-baseline justify-between text-[12px]">
        <span className="label opacity-70">Coverage raised</span>
        <span className="tabular-nums">{money(risk.coverage)}</span>
      </div>
      <div className={s.barTrack}><div className={s.barFill} style={{ '--to': `${risk.exposurePct}%` }} /></div>
      <div className="mt-1 text-[11px] opacity-60">covers {risk.exposurePct}% of your exposure</div>

      <div className="mt-5 flex items-end justify-between border-t border-navy/15 pt-4">
        <span className="label opacity-70">Premium you pay investors</span>
        <span className="text-[clamp(30px,4vw,44px)] font-light leading-none tabular-nums text-accent whitespace-nowrap">
          {premium.toFixed(0)}%<span className="ml-1 text-[12px] text-navy opacity-60">/ yr</span>
        </span>
      </div>
    </div>
  )
}

// ── List: subscription window filling up ─────────────────────────────────────

const DEPOSITS = [2.5, 1, 4, 0.5, 3, 1.5, 5, 2, 3.5, 2]   // $M, sums to 25

export function ListVisual() {
  const box = useRef(null)
  const run = useInView(box)
  const raised = useCountUp(25, run, 2600, 200)
  const investors = Math.min(DEPOSITS.length, Math.round((raised / 25) * DEPOSITS.length))
  const days = Math.max(0, Math.round(14 - (raised / 25) * 14))

  return (
    <div ref={box} className={`${s.visual} ${run ? s.play : ''}`}>
      <div className="flex items-baseline justify-between">
        <span className="label opacity-70">Subscription window</span>
        <span className="label tabular-nums">{days ? `${days} days left` : 'Closed: deal starts'}</span>
      </div>

      <div className="mt-6 text-[clamp(30px,4vw,44px)] font-light leading-none tabular-nums text-accent whitespace-nowrap">
        {money(raised)}<span className="ml-2 text-[13px] text-navy opacity-60">of $25.0M</span>
      </div>
      <div className={`${s.barTrack} mt-4 h-3`}><div className={s.barGrow} style={{ width: `${(raised / 25) * 100}%` }} /></div>

      <div className="mt-6 grid grid-cols-5 gap-2">
        {DEPOSITS.map((d, i) => (
          <div key={i} className={`${s.chip} ${i < investors ? s.chipOn : ''}`}>
            <span className="label opacity-60">Investor</span>
            <span className="text-[12px] tabular-nums">{money(d)}</span>
          </div>
        ))}
      </div>
      <p className="mt-5 text-[11px] opacity-60">Money sits in the deal&rsquo;s contract, not with RHODEX.</p>
    </div>
  )
}

// ── Manage: premium paid over the term, risk watched against the trigger ─────

const MW = 420, MH = 150
const READINGS = [38, 44, 31, 52, 47, 60, 41, 55, 49, 63, 46, 58]  // % of trigger level, by month

export function ManageVisual() {
  const box = useRef(null)
  const run = useInView(box)
  const paid = useCountUp(2.5, run, 3000, 300)
  const step = (MW - 28) / (READINGS.length - 1)
  const pts = READINGS.map((r, i) => [14 + i * step, MH - 14 - (r / 100) * (MH - 40)])
  const trigY = MH - 14 - (MH - 40)

  return (
    <div ref={box} className={`${s.visual} ${run ? s.play : ''}`}>
      <div className="flex items-baseline justify-between">
        <span className="label opacity-70">The risk, watched live</span>
        <span className="label opacity-70">12-month term</span>
      </div>
      <svg viewBox={`0 0 ${MW} ${MH}`} className="mt-2 w-full" role="img"
        aria-label="Monthly readings of the covered risk, all below the trigger line, so investors keep their money.">
        <line x1="14" y1={trigY} x2={MW - 14} y2={trigY} className={s.trigger} />
        <text x={MW - 14} y={trigY - 6} textAnchor="end" className={s.svgLabel}>Trigger</text>
        <path d={toPath(pts)} pathLength="1" className={`${s.curve} ${s.slow}`} />
        {pts.map(([x, y], i) => (
          <circle key={i} cx={x} cy={y} r="2.6" className={s.dot} style={{ animationDelay: `${0.2 + i * 0.22}s` }} />
        ))}
        <line x1="14" y1={MH - 14} x2={MW - 14} y2={MH - 14} className={s.axis} />
        <text x={MW - 14} y={MH - 2} textAnchor="end" className={s.svgMuted}>Maturity</text>
      </svg>

      <div className="mt-5 grid grid-cols-2 gap-4 border-t border-navy/15 pt-4">
        <div>
          <div className="label opacity-70">Premium paid out</div>
          <div className="mt-2 text-[clamp(24px,3vw,34px)] font-light leading-none tabular-nums text-accent whitespace-nowrap">{money(paid)}</div>
        </div>
        <div>
          <div className="label opacity-70">At maturity</div>
          <div className="mt-2 text-[13px] leading-snug">No trigger, so investors withdraw their $25.0M.</div>
        </div>
      </div>
    </div>
  )
}

// ── Structure: what the sponsor discloses (loss history + where the exposure is) ──

export function DisclosureVisual({ disclosure: d }) {
  const box = useRef(null)
  const run = useInView(box)
  const perHour = useCountUp(d.perHour ?? 0, run && !!d.perHour, 1000, 200)
  const max = Math.max(...d.history.points.map((p) => p[1])) || 1
  const fmt = (v) => (d.history.unit === 'h' ? `${v}h` : v ? `$${v}M` : '$0')

  return (
    <div ref={box} className={`${s.visual} ${run ? s.play : ''}`}>
      <div className="flex items-baseline justify-between">
        <span className="label opacity-70">What you disclose</span>
        <span className="label opacity-50">Example</span>
      </div>

      {d.perHour != null && (
        <div className="mt-4 flex items-end justify-between border-b border-navy/15 pb-4">
          <span className="text-[12px] leading-snug opacity-80">Each hour down costs you<br />in lost business</span>
          <span className="text-[clamp(26px,3.4vw,38px)] font-light leading-none tabular-nums text-accent whitespace-nowrap">
            ${Math.round(perHour)}K<span className="ml-1 text-[12px] text-navy opacity-60">/ hr</span>
          </span>
        </div>
      )}

      <div className="mt-4 grid gap-6 sm:grid-cols-2">
        <div>
          <div className="text-[11px] opacity-70">{d.history.label}</div>
          <div className="mt-3 flex h-[84px] items-end gap-2">
            {d.history.points.map(([yr, v], i) => (
              <div key={yr} className="flex h-full flex-1 flex-col items-center justify-end gap-1">
                <span className="text-[9px] tabular-nums opacity-70">{fmt(v)}</span>
                <div className={s.col} style={{ '--h': `${Math.max(3, (v / max) * 100)}%`, animationDelay: `${0.1 + i * 0.08}s` }} />
                <span className="text-[9px] opacity-60">{yr}</span>
              </div>
            ))}
          </div>
        </div>
        <div>
          <div className="text-[11px] opacity-70">Where your exposure is</div>
          <div className="mt-3 grid gap-2">
            {d.regions.map(([name, pct], i) => (
              <div key={name}>
                <div className="flex justify-between text-[11px]"><span>{name}</span><span className="tabular-nums">{pct}%</span></div>
                <div className={`${s.barTrack} mt-1 h-[5px]`}>
                  <div className={s.barFill} style={{ '--to': `${pct}%`, animationDelay: `${0.3 + i * 0.1}s` }} />
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}

import { useState } from 'react'
import { SectionMarker } from './Chain'
import { StructureVisual, DisclosureVisual, ListVisual, ManageVisual } from './RiskVisuals'
import { CONTACT_HREF } from './contact'
import s from './Services.module.css'

/** Small ⓘ that shows `text` on hover or keyboard focus. */
function InfoTip({ text }) {
  return (
    <span className={s.info}>
      <button type="button" className={s.infoBtn} aria-label={text}>i</button>
      <span role="tooltip" className={s.infoTip}>{text}</span>
    </span>
  )
}

const ARTEMIS_URL = 'https://www.artemis.bm/deal-directory/'

// Example risks for the Structure tab. Illustrative terms, not live deals.
const RISKS = [
  {
    id: 'hurricane', name: 'Hurricane wind speed', metric: 'Wind speed at landfall',
    measured: 'Strongest sustained wind when a storm makes landfall in an area you choose.',
    source: 'NOAA National Hurricane Center',
    example: 'Pays if a storm with 130+ mph winds makes landfall in Miami-Dade.',
    trigger: '130 mph', triggerAt: 0.66, coverage: 25, exposurePct: 60, premium: 8,
    disclosure: { history: { label: 'Storm losses, last 5 years', unit: '$M', points: [['2020', 4.1], ['2021', 0.8], ['2022', 12.6], ['2023', 1.2], ['2024', 6.3]] }, regions: [['Miami-Dade', 45], ['Broward', 30], ['Palm Beach', 25]] },
  },
  {
    id: 'quake', name: 'Earthquake', metric: 'Earthquake magnitude',
    measured: 'Magnitude and location of an earthquake.',
    source: 'U.S. Geological Survey (USGS)',
    example: 'Pays if a magnitude 7.0+ quake hits within 50 km of San Francisco.',
    trigger: 'M7.0', triggerAt: 0.74, coverage: 40, exposurePct: 45, premium: 6,
    disclosure: { history: { label: 'Quake losses, last 5 years', unit: '$M', points: [['2020', 0.3], ['2021', 0], ['2022', 2.4], ['2023', 0.1], ['2024', 0.9]] }, regions: [['San Francisco', 60], ['Oakland', 25], ['San Jose', 15]] },
  },
  {
    id: 'rain', name: 'Rainfall & flooding', metric: 'Rainfall',
    measured: 'Inches of rain, or water level, at weather and tide stations you name.',
    source: 'NOAA weather and tide stations',
    example: 'Pays if more than 10 inches of rain fall in 72 hours at JFK.',
    trigger: '10 in / 72h', triggerAt: 0.6, coverage: 10, exposurePct: 70, premium: 9,
    disclosure: { history: { label: 'Flood losses, last 5 years', unit: '$M', points: [['2020', 1.1], ['2021', 3.8], ['2022', 0.6], ['2023', 2.2], ['2024', 0.9]] }, regions: [['Queens', 50], ['Brooklyn', 30], ['Manhattan', 20]] },
  },
  {
    id: 'cloud', name: 'Cloud outage', metric: 'Cloud downtime',
    measured: 'How long a cloud region is down, from the provider’s public status data.',
    source: 'Cloud provider status history',
    example: 'Pays if a region you depend on is down more than 12 hours in a month.',
    trigger: '12 hrs down', triggerAt: 0.56, coverage: 5, exposurePct: 80, premium: 12,
    disclosure: { perHour: 180, history: { label: 'Hours down, last 5 years', unit: 'h', points: [['2021', 6], ['2022', 14], ['2023', 3], ['2024', 9], ['2025', 2]] }, regions: [['us-east-1', 70], ['eu-west-1', 30]] },
  },
  {
    id: 'industry', name: 'Industry-wide losses', metric: 'Industry losses',
    measured: 'Total insured losses from one disaster, across the whole industry.',
    source: 'Published industry loss estimates',
    example: 'Pays if one U.S. hurricane causes more than $50B in insured losses.',
    trigger: '$50B', triggerAt: 0.7, coverage: 50, exposurePct: 35, premium: 10,
    disclosure: { history: { label: 'Your losses in big storm years', unit: '$M', points: [['2017', 18.2], ['2018', 4.5], ['2021', 7.9], ['2022', 22.4], ['2024', 9.6]] }, regions: [['Florida', 40], ['Texas', 25], ['Gulf Coast', 20], ['Northeast', 15]] },
  },
]

const TABS = [
  { id: 'structure', n: '01', label: 'Structure' },
  { id: 'list', n: '02', label: 'List' },
  { id: 'manage', n: '03', label: 'Manage' },
]

export default function Services() {
  const [tab, setTab] = useState('structure')
  const [riskId, setRiskId] = useState(RISKS[0].id)
  const risk = RISKS.find((r) => r.id === riskId)

  return (
    <section id="services" className="relative px-4 py-24 md:px-14">
      <div className="section-frame mx-auto w-full max-w-[1180px] p-6 text-navy md:p-14">
        <SectionMarker n="01" title="Structure, list & invest" />
        <p className="max-w-[62ch] text-[14px] leading-relaxed opacity-85">
          Insurers know these as catastrophe bonds or insurance-linked securities. Investors may
          see something like an option or an event contract. <b className="font-semibold opacity-100">On RHODEX they&rsquo;re called RPOs:</b>{' '}
          you pay investors a premium to take on a risk you choose. If the event happens, their money
          pays you. If it doesn&rsquo;t, they get their money back plus the premium.
        </p>

        <div className={`${s.tabs} mt-12`} role="tablist">
          {TABS.map((t) => (
            <button key={t.id} role="tab" aria-selected={tab === t.id}
              className={`${s.tab} ${tab === t.id ? s.tabOn : ''}`} onClick={() => setTab(t.id)}>
              <span className={`label mr-2 opacity-60 ${s.tabNum}`}>{t.n}</span>
              <span className="text-[15px]">{t.label}</span>
            </button>
          ))}
        </div>

        <div key={tab} className={`${s.panel} mt-10 grid gap-10 md:grid-cols-2 md:gap-14`} role="tabpanel">
          {tab === 'structure' && (
            <>
              <div>
                <h3 className="flex items-center gap-2 text-[16px] font-normal leading-tight">
                  Pick the risk you want covered.
                  <InfoTip text="It has to be something a public source measures, so nobody argues later about whether it happened." />
                </h3>
                <div className="mt-4 flex flex-wrap gap-2">
                  {RISKS.map((r) => (
                    <button key={r.id} className={`${s.risk} ${r.id === riskId ? s.riskOn : ''}`}
                      aria-pressed={r.id === riskId} onClick={() => setRiskId(r.id)}>{r.name}</button>
                  ))}
                  <a className={s.risk} href={CONTACT_HREF}>Something else? Reach out</a>
                </div>
              </div>
              <StructureVisual key={risk.id} risk={risk} />
              {/* Second row: each heading sits level with its panel. */}
              <div>
                <h3 className="flex items-center gap-2 text-[16px] font-normal leading-tight">
                  Disclose your exposure.
                  <InfoTip text="Share your loss history and what you have exposed, so investors can judge the price." />
                </h3>
              </div>
              <DisclosureVisual key={`d-${risk.id}`} disclosure={risk.disclosure} />
            </>
          )}

          {tab === 'list' && (
            <>
              <div>
                <h3 className="text-[clamp(20px,2.2vw,28px)] font-light leading-tight">Raise the coverage from investors.</h3>
              </div>
              <ListVisual />
            </>
          )}

          {tab === 'manage' && (
            <>
              <div>
                <div className="grid max-w-[50ch] gap-4 text-[13px] leading-relaxed opacity-85">
                  <p><b className="font-medium">Investors</b> collect their premium as it builds up over the term, and withdraw their money at maturity if nothing happened.</p>
                  <p><b className="font-medium">Everyone</b> sees the same live readings of the risk agreed at the start.</p>
                  <p><b className="font-medium">If the event happens,</b> the deal settles from that data. No long claims process.</p>
                </div>
              </div>
              <ManageVisual />
            </>
          )}
        </div>

        <div className="mt-14 grid gap-2 border-t border-navy/15 pt-6 text-[13px] leading-relaxed md:grid-cols-[auto_1fr] md:gap-8">
          <span className="label pt-0.5 opacity-60">Have a broker?</span>
          <p className="max-w-[70ch] opacity-85">
            They can fill all of this in for you. Want to see what deals in this market look like?{' '}
            <a className="underline underline-offset-2" href={ARTEMIS_URL} target="_blank" rel="noopener noreferrer">
              Artemis keeps a public directory
            </a>{' '}of catastrophe bonds.
          </p>
        </div>
      </div>
    </section>
  )
}

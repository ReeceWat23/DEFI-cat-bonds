import { SectionMarker } from './Chain'
import { CONTACT_HREF } from './contact'

const BENEFITS = [
  ['Trade any time', 'Ownership changes hands in minutes, any day, instead of through a slow manual process.'],
  ['Smaller pieces', 'Split a position into smaller units so more investors can take part.'],
  ['One shared record', 'Who owns what sits on a public ledger that everyone can check.'],
  ['Automatic payouts', 'Interest and principal go straight to whoever holds the token.'],
  ['Same bond underneath', 'The original deal and its terms don’t change. The token mirrors them.'],
  ['Rules built in', 'Limit holders to approved, verified investors where the deal requires it.'],
]

export default function Tokenize() {
  return (
    <section id="tokenize" className="relative px-4 pb-24 md:px-14">
      <div className="section-frame mx-auto w-full max-w-[1180px] p-6 text-navy md:p-14">
        <SectionMarker n="02" title="Tokenize existing deals" />
        <div className="grid gap-8 md:grid-cols-[1.1fr_1fr] md:gap-14">
          <h2 className="max-w-[20ch] text-[clamp(28px,3.8vw,48px)] font-light leading-[1.1]">
            Already issued a cat bond? Make it easier to trade.
          </h2>
          <div className="text-[14px] leading-relaxed opacity-85">
            <p>
              For catastrophe bonds already placed in the market, we create a <b className="font-medium">digital twin</b>:
              tokens that represent ownership of the bond&rsquo;s principal and the interest it pays.
            </p>
            <a href={CONTACT_HREF}
              className="mt-6 inline-block rounded-lg bg-accent px-4 py-3 text-[11px] uppercase tracking-[.06em] text-white">
              Talk to us about tokenizing
            </a>
          </div>
        </div>

        <div className="mt-12 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {BENEFITS.map(([title, body]) => (
            <div key={title} className="glass p-5">
              <div className="text-[15px] font-medium leading-tight">{title}</div>
              <p className="mt-2 text-[12.5px] leading-snug opacity-80">{body}</p>
            </div>
          ))}
        </div>
      </div>
    </section>
  )
}

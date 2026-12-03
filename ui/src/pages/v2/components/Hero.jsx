import s from './Hero.module.css'

const THESIS_URL = 'https://substack.com/@reec3w/note/c-360114700?utm_source=notes-share-action&r=7vkuuj'

/**
 * Opening screen. Static: the soft cyclone stays as a backdrop and turns very
 * slowly (CSS only, off under reduced motion). No scroll pinning or lightning.
 */
export default function Hero() {
  return (
    <section className={s.stage} aria-label="RHODEX">
      <div className={s.cyclone} aria-hidden>
        <div className={s.core} /><div className={s.arms} /><div className={`${s.arms} ${s.armsInner}`} /><div className={s.eye} />
      </div>

      <div className={s.intro}>
        <h1>The future of risk coverage.</h1>
        <p className={s.lead}>
          Structure your risk and sell it, or cover someone else&rsquo;s risk and get paid for it.
          Manage the whole deal in one place.
        </p>
        <div className={s.cta}>
          <a className={`${s.btn} ${s.btnSolid}`} href="#services">Services</a>
          <a className={s.btn} href={THESIS_URL} target="_blank" rel="noopener noreferrer">Read the thesis</a>
        </div>
      </div>
    </section>
  )
}

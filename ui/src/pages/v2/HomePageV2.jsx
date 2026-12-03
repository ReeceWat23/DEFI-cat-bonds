import SmoothScroll from './components/SmoothScroll'
import TopBar from './components/TopBar'
import Hero from './components/Hero'
import Services from './components/Services'
import Tokenize from './components/Tokenize'
import Scale from './components/Scale'
import HowItWorks from './components/HowItWorks'
import './v2.css'

// Home page for strategic partners: what RHODEX does, in two services, then
// the market-size "unlock" and the interactive block. Styles are scoped
// under .rhodex-v2 (v2.css) so nothing leaks onto other routes.
export default function HomePageV2() {
  return (
    <div className="rhodex-v2">
      <SmoothScroll>
        <main className="relative">
          <TopBar />
          <Hero />
          <Services />
          <Tokenize />
          <Scale />
          <HowItWorks />
          <footer className="mx-6 flex justify-between border-t border-ink/25 px-0 py-10 text-[10.5px] tracking-label text-ink md:mx-14">
            <span>DIGITAL / TRANSPARENT / DEMOCRATIZED</span>
            <span>PLANET XEDHOR — GLOBAL MARKETS</span>
          </footer>
        </main>
      </SmoothScroll>
    </div>
  )
}

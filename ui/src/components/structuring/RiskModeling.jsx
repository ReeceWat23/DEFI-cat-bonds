// Placeholder for the modeling workbench. Nothing here is wired up: it says
// what is coming and how it will feed the Structuring section.
const STEPS = [
  ['Load history', 'Start from the same sources used for structuring, or upload a loss history.'],
  ['Fit a distribution', 'Model how often events happen and how large they are, beyond what the record shows.'],
  ['Send to structuring', 'Carry the modeled odds and expected loss into a deal’s trigger levels.'],
]

export default function RiskModeling() {
  return (
    <div className="pt-4">
      <p className="text-sm text-[var(--wkb-ink)] max-w-xl">
        A small workbench for turning historical data into loss distributions. Until it’s ready, the replay in
        Structuring counts past events, which is a sanity check and not an expected loss.
      </p>
      <ol className="mt-5 grid gap-5 sm:grid-cols-3">
        {STEPS.map(([title, text]) => (
          <li key={title} className="border-t border-dashed border-[var(--wkb-ink-muted)]/40 pt-3">
            <p className="text-sm font-medium text-[var(--wkb-ink)]">{title}</p>
            <p className="text-sm text-[var(--wkb-ink-muted)] mt-1">{text}</p>
          </li>
        ))}
      </ol>
    </div>
  )
}

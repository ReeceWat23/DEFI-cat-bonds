// The installed wallets to pick from, when there's more than one (MetaMask
// and Phantom both claim the page's default slot, so it can't be guessed).
export default function WalletChoices({ choices, onPick, onCancel }) {
  if (!choices) return null
  return (
    <div role="dialog" aria-label="Choose a wallet"
      className="absolute right-0 top-full mt-2 z-20 w-64 border border-[var(--wkb-hairline,#d4d4d8)] bg-white p-2 text-left shadow-sm">
      <p className="px-2 pb-1 text-xs text-neutral-500">Choose a wallet</p>
      {choices.map(w => (
        <button key={w.id} type="button" onClick={() => onPick(w.id)}
          className="flex w-full items-center gap-2 px-2 py-2 text-sm text-neutral-900 hover:bg-neutral-100">
          {w.icon && <img src={w.icon} alt="" className="h-5 w-5" />}
          {w.name}
        </button>
      ))}
      <button type="button" onClick={onCancel} className="mt-1 w-full px-2 py-1 text-xs text-neutral-500 hover:text-neutral-900">
        Cancel
      </button>
    </div>
  )
}

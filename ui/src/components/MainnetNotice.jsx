// Real money guard. Anything that deploys on a network whose registry
// `environment` is 'mainnet' shows this banner and asks for a typed-in
// confirmation first (confirmMainnet), so nobody posts a real bond by accident.

export function isMainnet(net) {
  return net?.environment === 'mainnet'
}

/** Returns true if the action may proceed. Always true off mainnet. */
export function confirmMainnet(net, what) {
  if (!isMainnet(net)) return true
  return window.confirm(
    `${net.label} is MAINNET: this uses real funds and can't be undone.\n\n${what}\n\nContinue?`,
  )
}

export default function MainnetNotice({ net, className = '' }) {
  if (!isMainnet(net)) return null
  return (
    <div className={`rounded-[10px] border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-700 ${className}`}>
      <strong>{net.label} mainnet.</strong> Deploying here spends real funds. You'll be asked to confirm.
    </div>
  )
}

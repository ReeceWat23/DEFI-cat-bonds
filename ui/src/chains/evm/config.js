// wagmi config — moved unchanged from lib/wagmi.js, plus Base mainnet.
//
// Base mainnet reads/writes go through VITE_BASE_RPC_URL (ui/.env.local,
// gitignored). A browser app can't hide this key, so restrict it to our
// domains in the provider's dashboard. Falls back to the public RPC, which
// is rate-limited: fine for a quick look, not for investors.
import { createConfig, http } from 'wagmi'
import { base, sepolia, baseSepolia, arbitrumSepolia, foundry } from 'wagmi/chains'
import { injected } from 'wagmi/connectors'

export const config = createConfig({
  chains: [foundry, base, sepolia, baseSepolia, arbitrumSepolia],
  connectors: [injected()],
  transports: {
    [foundry.id]: http('http://127.0.0.1:8545'),
    [base.id]: http(import.meta.env.VITE_BASE_RPC_URL || undefined),
    [sepolia.id]: http(),
    [baseSepolia.id]: http(),
    [arbitrumSepolia.id]: http(),
  },
})

#!/usr/bin/env bash
# RDX demo token on Base Sepolia: test money for demos, no real value.
#
#   ./demo-rdx.sh status                     is it deployed, and who holds what
#   ./demo-rdx.sh deploy                     create it (1B RDX each to company, sponsor, investor)
#   ./demo-rdx.sh mint <address> <amount>    give a wallet more, in whole RDX (company wallet only)
#
# deploy and mint open your browser so MetaMask signs; no private key is needed.
# deploy can be sent from any wallet with a little Base Sepolia ETH.
#
# The address is fixed in advance (CREATE2: same code + same salt = same address),
# so the UI already points at it (DEMO_RDX in ui/src/constants/abis.js).
# demo/rdx-initcode.hex is src/DemoRDX.sol compiled, plus its constructor
# arguments. Don't regenerate it: any change moves the address.
set -euo pipefail
cd "$(dirname "$0")"

RPC="${BASE_SEPOLIA_RPC:-https://sepolia.base.org}"
TOKEN=0xFF1B1F6CAF27C50e51f88D59477B6ac985aba643
FACTORY=0x4e59b44847b379578588920cA78FbF26c0B4956C   # the standard CREATE2 deployer, same on every chain
SALT=0xa3a68da59456b94e3e2d643d2eb6309cefc32aa508e6285298c42dee81b9a5fb   # keccak("rhodex-demo-rdx-v1")
COMPANY=0xE1ea925Bc3Ef4706ca6a22E72FC83828098377B9
SPONSOR=0x9106ca8aEA4dbd6C4885b535a70632C6D7610220
INVESTOR=0x923F2DAdB7D38d8Dd4629dFD1027537EaA722D66
read -ra SIGNER <<< "${SIGNER:---browser}"

usage() { sed -n '2,7p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }
deployed() { [ "$(cast code "$TOKEN" --rpc-url "$RPC")" != "0x" ]; }

[ $# -ge 1 ] || usage
chain=$(cast chain-id --rpc-url "$RPC") || { echo "Can't reach $RPC" >&2; exit 1; }
[ "$chain" = "84532" ] || { echo "Chain $chain isn't Base Sepolia (84532); refusing." >&2; exit 1; }

status() {
  if ! deployed; then echo "RDX isn't deployed yet. Run: ./demo-rdx.sh deploy"; return; fi
  echo "RDX is live on Base Sepolia: $TOKEN"
  echo "https://sepolia.basescan.org/token/$TOKEN"
  for who in "Company $COMPANY" "Sponsor $SPONSOR" "Investor $INVESTOR"; do
    read -r name addr <<< "$who"
    raw=$(cast call "$TOKEN" 'balanceOf(address)(uint256)' "$addr" --rpc-url "$RPC" | cut -d' ' -f1)
    printf '  %-9s %s  %s RDX, %s ETH\n' "$name" "$addr" "$(cast format-units "$raw" 6)" "$(cast balance "$addr" --ether --rpc-url "$RPC" | cut -c1-8)"
  done
}

case "$1" in
  status) status ;;
  deploy)
    if deployed; then echo "Already deployed."; status; exit 0; fi
    code=$(cat demo/rdx-initcode.hex)
    cast send "$FACTORY" "${SALT}${code#0x}" --chain 84532 --rpc-url "$RPC" "${SIGNER[@]}" >/dev/null
    for _ in 1 2 3 4 5 6 7 8 9 10; do deployed && break; sleep 2; done   # public RPC nodes can lag
    deployed || { echo "Sent, but nothing is at $TOKEN yet. Check with: ./demo-rdx.sh status" >&2; exit 1; }
    status ;;
  mint)
    [ $# -eq 3 ] && [[ "$2" =~ ^0x[0-9a-fA-F]{40}$ ]] && [[ "$3" =~ ^[1-9][0-9]*$ ]] || usage
    deployed || { echo "RDX isn't deployed yet. Run: ./demo-rdx.sh deploy" >&2; exit 1; }
    echo "Minting $3 RDX to $2. Sign with the company wallet ($COMPANY)."
    cast send "$TOKEN" 'mint(address,uint256)' "$2" "${3}000000" --chain 84532 --rpc-url "$RPC" "${SIGNER[@]}" >/dev/null
    echo "Done." ;;
  *) usage ;;
esac

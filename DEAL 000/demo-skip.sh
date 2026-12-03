#!/usr/bin/env bash
# Jump anvil's clock forward during a demo (past a subscription window or term).
#
#   ./demo-skip.sh 90s | 15m | 2h | 3d
set -euo pipefail
RPC="${ANVIL_RPC:-http://127.0.0.1:8545}"

[[ "${1:-}" =~ ^([0-9]+)([smhd])$ ]] || { echo "Usage: $0 <number><s|m|h|d>, e.g. $0 3d" >&2; exit 2; }
case "${BASH_REMATCH[2]}" in s) unit=1 ;; m) unit=60 ;; h) unit=3600 ;; d) unit=86400 ;; esac
seconds=$(( 10#${BASH_REMATCH[1]} * unit ))

chain=$(cast chain-id --rpc-url "$RPC" 2>/dev/null) || { echo "No chain at $RPC. Start it with ./run.sh" >&2; exit 1; }
[ "$chain" = "31337" ] || { echo "Chain $chain isn't anvil; refusing." >&2; exit 1; }

cast rpc anvil_increaseTime "$seconds" --rpc-url "$RPC" >/dev/null
cast rpc evm_mine --rpc-url "$RPC" >/dev/null
echo "Skipped $1. Chain time is now $(date -r "$(cast block latest -f timestamp --rpc-url "$RPC")")."
echo "Reload the deal page to see it."

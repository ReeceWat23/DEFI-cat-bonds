#!/usr/bin/env bash
# Post a loss reading to a trigger on anvil, as the company (reporter) wallet,
# without its private key (anvil impersonation). Demo only.
#
#   ./demo-report.sh <trigger_address> <loss_in_billions>
#   ./demo-report.sh 0xa513E6E4b8f2a923D98304ec87F64353C4D5C853 250   # below a $370B threshold
#   ./demo-report.sh 0xa513E6E4b8f2a923D98304ec87F64353C4D5C853 400   # at/above it: bond can be settled
#
# Bonds only count reports posted after they became Active, so post once the
# subscription has closed.
set -euo pipefail
RPC="${ANVIL_RPC:-http://127.0.0.1:8545}"
COMPANY="${COMPANY:-0xE1ea925Bc3Ef4706ca6a22E72FC83828098377B9}"

[ $# -eq 2 ] && [[ "$2" =~ ^[0-9]+$ ]] || { echo "Usage: $0 <trigger_address> <loss_in_billions>" >&2; exit 2; }
chain=$(cast chain-id --rpc-url "$RPC" 2>/dev/null) || { echo "No chain at $RPC" >&2; exit 1; }
[ "$chain" = "31337" ] || { echo "Chain $chain isn't anvil; refusing." >&2; exit 1; }

value="${2}000000000"   # whole USD, the unit bond thresholds use
ref=$(cast keccak "demo-report-$(date +%s)")

cast rpc anvil_impersonateAccount "$COMPANY" --rpc-url "$RPC" >/dev/null
trap 'cast rpc anvil_stopImpersonatingAccount "$COMPANY" --rpc-url "$RPC" >/dev/null' EXIT
cast send "$1" "postReport(uint256,bytes32)" "$value" "$ref" --from "$COMPANY" --unlocked --rpc-url "$RPC" >/dev/null
echo "Posted \$${2}B to $1. Reports on this trigger: $(cast call "$1" 'reportCount()(uint256)' --rpc-url "$RPC")"

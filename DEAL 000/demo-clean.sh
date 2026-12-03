#!/usr/bin/env bash
# Remove anvil demo bonds from Supabase. Only rows with environment=local on an
# anvil network (eip155:31337:*) are touched; testnet and mainnet never are.
#
#   ./demo-clean.sh         preview what would be removed (deletes nothing)
#   ./demo-clean.sh --yes   remove them
set -euo pipefail
cd "$(dirname "$0")/.."

case "${1:-}" in
  ""|--yes) ;;
  *) echo "Usage: $0 [--yes]" >&2; exit 2 ;;
esac

PYTHONPATH=ui/api python3 - "${1:-}" <<'PY'
import sys
import _bonds as bonds

PREFIX = "eip155:31337:"
rows = bonds._request("GET", params={
    "environment": "eq.local", "network": f"like.{PREFIX}*",
    "select": "id,cedant,value,contract_address,created_at", "order": "id"})
if not rows:
    print("No anvil bonds in Supabase.")
    sys.exit()
for r in rows:
    print(f"  #{r['id']}  {r['cedant'] or '-'}  value={r['value']}  "
          f"{r['contract_address'] or '(draft)'}  {r['created_at'][:10]}")
if sys.argv[1] != "--yes":
    print(f"\n{len(rows)} anvil bond(s). Nothing deleted. Run again with --yes to remove them.")
    sys.exit()
print(f"\nDeleted {len(bonds.clear_local_bonds(PREFIX))} anvil bond(s).")
PY

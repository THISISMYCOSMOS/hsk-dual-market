#!/usr/bin/env bash
# Runs the four mandate attack scenarios against the previous v2 InstitutionalSettlement (default
# ref 31f3226), in a throwaway Foundry project. Expected: every test FAILS (the attack settles).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
REF="${1:-31f3226}"
FORGE="${FORGE:-$(command -v forge || echo ~/.foundry/bin/forge)}"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/src" "$TMP/test"
cp "$ROOT/contracts/foundry.toml" "$TMP/"
git -C "$ROOT" show "$REF:contracts/src/InstitutionalSettlement.sol" > "$TMP/src/InstitutionalSettlement.sol"
git -C "$ROOT" show "$REF:contracts/test/InstitutionalDemo.sol" > "$TMP/test/InstitutionalDemo.sol"
cp "$ROOT/scripts/integration/v2_attacks/V2Attacks.t.sol" "$TMP/test/"
cd "$TMP"
"$FORGE" test --offline --match-contract V2AttacksTest

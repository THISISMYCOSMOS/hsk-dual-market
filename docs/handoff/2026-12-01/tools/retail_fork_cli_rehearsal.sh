#!/usr/bin/env bash
# Run retail_testnet_run.sh unchanged against a disposable local anvil fork of chain 133.
set -euo pipefail
. ~/.hsk-env.sh
PORT=8765
anvil --fork-url https://testnet.hsk.xyz --port $PORT --silent > /tmp/anvil-retail.log 2>&1 &
AN=$!
SUB=~/hsk-wt/retail-deploy/.runtime/testnet-submissions
trap 'kill $AN 2>/dev/null || true; [ -d $SUB ] && mkdir -p ~/hsk-tools/rehearsal && mv $SUB ~/hsk-tools/rehearsal/retail-fork-submissions-$(date +%s)' EXIT
for _ in $(seq 1 60); do cast chain-id --rpc-url http://127.0.0.1:$PORT >/dev/null 2>&1 && break; sleep 1; done
cast rpc anvil_nodeInfo --rpc-url http://127.0.0.1:$PORT > /dev/null   # fails unless this is a local anvil
rm -f ~/hsk-tools/testnet/retail-fork-state.json ~/hsk-tools/testnet/retail-fork-state-auth.json
RPC=http://127.0.0.1:$PORT STATE=$HOME/hsk-tools/testnet/retail-fork-state.json bash ~/hsk-tools/retail_testnet_run.sh
echo "== fork balances after"
for a in 0xD15092afaEdC224c4EE2ADA548bA595702a65309 0x1B0911f05562a9089C37EAd8d6316E98CC73E50f 0xBFFdb7C17Bd81E1E7A106262b4e5801010d0ed51 0xbC6ac7659bB9dDB979DceC73B0743da4C5a463A3; do
  echo "$a $(cast balance $a --rpc-url http://127.0.0.1:$PORT --ether)"; done

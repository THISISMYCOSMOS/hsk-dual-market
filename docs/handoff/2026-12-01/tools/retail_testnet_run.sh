#!/usr/bin/env bash
# Retail path on HSK testnet (133) with the reduced sizes. Resumable: each phase records its result in STATE
# and is skipped when already done. Usage:
#   RPC=http://127.0.0.1:8765 STATE=~/hsk-tools/testnet/retail-fork-state.json ~/hsk-tools/retail_testnet_run.sh   # fork rehearsal
#   ~/hsk-tools/retail_testnet_run.sh                                                                                 # public testnet
set -euo pipefail
. ~/.hsk-env.sh
RPC=${RPC:-https://testnet.hsk.xyz}
STATE=${STATE:-$HOME/hsk-tools/testnet/retail-state.json}
WT=~/hsk-wt/retail-deploy
P=~/hsk-tools/wallets
WHSK=0xCA8aAceEC5Db1e91B9Ed3a344bA026c4a2B3ebF6
DEPLOYER=0xD15092afaEdC224c4EE2ADA548bA595702a65309
OPERATOR=0x1B0911f05562a9089C37EAd8d6316E98CC73E50f
SELLER=0xBFFdb7C17Bd81E1E7A106262b4e5801010d0ed51
BUYER=0xbC6ac7659bB9dDB979DceC73B0743da4C5a463A3
export HSK_TESTNET_RPC=$RPC
mkdir -p "$(dirname "$STATE")"
[ -f "$STATE" ] || python3 -c "import json; json.dump({'rpc':'$RPC','operator':'$OPERATOR','commit':'$(git -C $WT rev-parse --short HEAD)','sizes':{'LIQUIDITY_WHSK':6*10**16,'SELL_WHSK':3*10**16,'BUY_WHSK':18*10**15,'SELL_MIN_USDT_MICRO':1500,'BUY_MAX_USDT_MICRO':1800,'MINT_USDT_MICRO':1000000,'DEPLOY_BUDGET_WEI':10**16,'GAS_PRICE_CAP_WEI':3*10**9}}, open('$STATE','w'), indent=2)"
get() { python3 -c "import json,sys; print(json.load(open('$STATE')).get('$1',''))"; }
put() { python3 -c "import json; d=json.load(open('$STATE')); d['$1']='$2'; json.dump(d, open('$STATE','w'), indent=2)"; }
[ "$(cast chain-id --rpc-url $RPC)" = 133 ] || { echo "not chain 133"; exit 1; }
acct() { echo "--account hsk-retail-$1 --password-file $P/hsk-retail-$1.password"; }
txhash() { python3 -c "import sys,json; d=json.load(sys.stdin); assert d['status'] in ('0x1',1,'1'), d; print(d['transactionHash'])"; }
cd $WT/contracts

if [ -z "$(get pool)" ]; then
  echo "== A: test USDT + WHSK/tUSDT pool"
  out=$(DEPLOYER=$DEPLOYER USDT_MICRO_PER_WHSK=80713 LIQUIDITY_WHSK=60000000000000000 MINT_TO=$BUYER MINT_USDT_MICRO=1000000 \
    forge script script/DeployTestnetMarket.s.sol:DeployTestnetMarket --rpc-url $RPC --broadcast --slow $(acct deployer) --json 2>&1)
  read -r usdt pool < <(printf '%s\n' "$out" | python3 -c "
import sys,json
for l in sys.stdin:
    try: d=json.loads(l)
    except ValueError: continue
    if isinstance(d,dict) and 'returns' in d: print(d['returns']['usdt']['value'], d['returns']['pool']['value']); break")
  [ -n "$pool" ] || { printf '%s\n' "$out" | tail -20; exit 1; }
  put usdt "$usdt"; put pool "$pool"
fi
USDT=$(get usdt); POOL=$(get pool); echo "usdt $USDT pool $POOL"
export HSK_TESTNET_USDT=$USDT HSK_TESTNET_POOL=$POOL   # the fixed executor verifies chain-133 USDT/pool against these

if [ -z "$(get settlement)" ]; then
  echo "== B: QuotedRetailSettlement"
  out=$(TESTNET_USDT=$USDT TESTNET_POOL=$POOL DEPLOYER=$DEPLOYER PAUSE_ADMIN=$DEPLOYER SETTLEMENT_OPERATOR=$OPERATOR \
    FEE_RECIPIENT=$DEPLOYER DEPLOY_BUDGET_WEI=10000000000000000 GAS_PRICE_CAP_WEI=3000000000 \
    forge script script/DeployQuoted.s.sol:DeployQuoted --rpc-url $RPC --broadcast --slow $(acct deployer) --json 2>&1)
  settlement=$(printf '%s\n' "$out" | python3 -c "
import sys,json
for l in sys.stdin:
    try: d=json.loads(l)
    except ValueError: continue
    if isinstance(d,dict) and 'returns' in d: print(d['returns']['deployed']['value']); break")
  [ -n "$settlement" ] || { printf '%s\n' "$out" | tail -20; exit 1; }
  put settlement "$settlement"
  put codeHash "$(cast keccak $(cast code $settlement --rpc-url $RPC))"
fi
S=$(get settlement); echo "settlement $S codeHash $(get codeHash)"

size() { python3 -c "import json; print(json.load(open('$STATE'))['sizes']['$1'])"; }
SELL=$(size SELL_WHSK); BUYMAX=$(size BUY_MAX_USDT_MICRO)
[ -n "$(get sellerWrapTx)" ] || put sellerWrapTx "$(cast send $WHSK 'deposit()' --value $SELL --rpc-url $RPC $(acct seller) --json | txhash)"
[ -n "$(get sellerApproveTx)" ] || put sellerApproveTx "$(cast send $WHSK 'approve(address,uint256)' $S $SELL --rpc-url $RPC $(acct seller) --json | txhash)"
[ -n "$(get buyerApproveTx)" ] || put buyerApproveTx "$(cast send $USDT 'approve(address,uint256)' $S $BUYMAX --rpc-url $RPC $(acct buyer) --json | txhash)"
echo "wrap $(get sellerWrapTx) approvals $(get sellerApproveTx) $(get buyerApproveTx)"

cd $WT
AUTH=${STATE%.json}-auth.json
echo "== C: sign and preview (no transaction)"
.runtime/venv/bin/python ~/hsk-tools/retail_auth.py "$STATE" "$AUTH"
.runtime/venv/bin/python -m backend.app.execution.authorized "$AUTH" | tail -1 | python3 -c "
import sys,json; d=json.loads(sys.stdin.read()); print(d['status'], d['comparison']['selected']['kind'], 'gasEstimate', d['gasEstimate'])"

echo "== D: submit (operator)"
for try in 1 2 3 4 5; do
  if out=$(timeout 600 env HSK_ENABLE_TESTNET_TRADING=true HSK_TEAM_SETTLEMENT=$S HSK_TEAM_CODE_HASH=$(get codeHash) \
      HSK_TEAM_WALLETS=$SELLER,$BUYER HSK_TEAM_MAX_WHSK_RAW=$SELL \
      setsid -w .runtime/venv/bin/python -m backend.app.execution.authorized "$AUTH" --submit \
      --keystore ~/.foundry/keystores/hsk-retail-operator < $P/hsk-retail-operator.password 2>&1); then
    # setsid: no controlling terminal, so getpass reads the password file from stdin instead of /dev/tty
    printf '%s\n' "$out" | tail -3 | cut -c1-1500; put submitted yes; break
  fi
  if printf '%s' "$out" | grep -q STALE_SNAPSHOT; then echo "stale snapshot before sending (try $try), retrying"; sleep 1; continue; fi
  printf '%s\n' "$out" | tail -8; exit 1
done

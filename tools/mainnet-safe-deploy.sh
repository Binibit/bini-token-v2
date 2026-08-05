#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

MODE="${1:-PLAN}"
CONFIG="${BINI_MAINNET_GOVERNANCE_CONFIG:-config/governance.mainnet.json}"
SECRET_DIR="${BINI_MAINNET_SECRET_DIR:-$HOME/.config/bini-token-v2-mainnet}"
KEYSTORE_DIR="$SECRET_DIR/keystores"
PASSWORD_FILE="$SECRET_DIR/keystore-password"
RPC_FILE="$SECRET_DIR/mainnet-rpc-url"
RUN_RECEIPT="$ROOT/broadcast/DeploySafeTopology.s.sol/1/run-latest.json"
DEPLOYER_ACCOUNT="${DEPLOYER_ACCOUNT:-bini-mainnet-deployer}"
MIN_BROADCAST_BALANCE_WEI="${BINI_MAINNET_SAFE_MIN_BALANCE_WEI:-100000000000000000}"

case "$MODE" in
  PLAN|BROADCAST) ;;
  plan) MODE="PLAN" ;;
  broadcast) MODE="BROADCAST" ;;
  *)
    echo "usage: $0 [PLAN|BROADCAST]" >&2
    exit 2
    ;;
esac

for path in "$RPC_FILE" "$PASSWORD_FILE" "$KEYSTORE_DIR/$DEPLOYER_ACCOUNT" "$CONFIG"; do
  if [[ ! -e "$path" ]]; then
    echo "missing required file: $path" >&2
    exit 1
  fi
done

export MAINNET_RPC_URL="$(cat "$RPC_FILE")"
export BINI_TEST_KEYSTORE_DIR="$KEYSTORE_DIR"
export BINI_TEST_KEYSTORE_PASSWORD_FILE="$PASSWORD_FILE"
export DEPLOYER_ACCOUNT
export DEPLOYER_ADDRESS="$(
  cast wallet address \
    --keystore "$KEYSTORE_DIR/$DEPLOYER_ACCOUNT" \
    --password-file "$PASSWORD_FILE"
)"
export EXPECTED_CHAIN_ID=1

CHAIN_ID="$(cast chain-id --rpc-url "$MAINNET_RPC_URL")"
if [[ "$CHAIN_ID" != "1" ]]; then
  echo "wrong chain id: expected 1, got $CHAIN_ID" >&2
  exit 1
fi

BALANCE_WEI="$(cast balance "$DEPLOYER_ADDRESS" --rpc-url "$MAINNET_RPC_URL")"
RATIFIED="$(jq -r '.ratified' "$CONFIG")"

echo "network: mainnet"
echo "chainId: $CHAIN_ID"
echo "deployer: $DEPLOYER_ADDRESS"
echo "deployerBalanceWei: $BALANCE_WEI"
echo "ratified: $RATIFIED"
echo "mode: $MODE"

if [[ "$MODE" == "PLAN" ]]; then
  export EXECUTION_MODE=PLAN
  export CONFIRM_MAINNET=no
  unset CONFIRM_MAINNET_SAFE_DEPLOY || true
  exec ./bin/bini-v2 safes deploy --network mainnet --governance "$CONFIG" --mode PLAN
fi

START_INDEX="${BINI_SAFE_START_INDEX:-}"
if [[ -z "$START_INDEX" && -f "$RUN_RECEIPT" ]]; then
  START_INDEX=0
  while read -r proxy; do
    code="$(cast code "$proxy" --rpc-url "$MAINNET_RPC_URL" 2>/dev/null || true)"
    if [[ "$code" == "0x" || -z "$code" ]]; then
      break
    fi
    START_INDEX=$((START_INDEX + 1))
  done < <(python3 - <<'PY'
import json, re, pathlib
path = pathlib.Path("broadcast/DeploySafeTopology.s.sol/1/run-latest.json")
doc = json.loads(path.read_text())
value = doc.get("returns", {}).get("deployed", {}).get("value", "")
for match in re.findall(r"0x[0-9a-fA-F]{40}", value):
    print(match)
PY
  )
fi
export BINI_SAFE_START_INDEX="$START_INDEX"

if [[ "$RATIFIED" != "true" ]]; then
  echo "mainnet governance config is not ratified" >&2
  exit 1
fi

if [[ "$BALANCE_WEI" -lt "$MIN_BROADCAST_BALANCE_WEI" && "${BINI_ALLOW_LOW_MAINNET_SAFE_BALANCE:-no}" != "yes" ]]; then
  echo "deployer balance is below $MIN_BROADCAST_BALANCE_WEI wei; set BINI_ALLOW_LOW_MAINNET_SAFE_BALANCE=yes to override" >&2
  exit 1
fi

export EXECUTION_MODE=BROADCAST
export CONFIRM_MAINNET=yes
export CONFIRM_MAINNET_SAFE_DEPLOY=yes

echo "About to broadcast 12 Safe proxy deployments on Ethereum mainnet."
echo "Resuming from index: $BINI_SAFE_START_INDEX"
read -r -p "Type DEPLOY_MAINNET_SAFES to continue: " CONFIRMATION
if [[ "$CONFIRMATION" != "DEPLOY_MAINNET_SAFES" ]]; then
  echo "aborted" >&2
  exit 1
fi

./bin/bini-v2 safes deploy --network mainnet --governance "$CONFIG" --mode BROADCAST
./bin/bini-v2 safes verify --network mainnet --manifest artifacts/mainnet/infrastructure/safes.json

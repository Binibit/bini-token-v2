#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

MODE="${1:-SIMULATE}"
CONFIG="${BINI_MAINNET_PHASE1_CONFIG:-config/mainnet.phase1.json}"
SAFE_MANIFEST="${BINI_MAINNET_SAFE_MANIFEST:-artifacts/mainnet/infrastructure/safes.json}"
SECRET_DIR="${BINI_MAINNET_SECRET_DIR:-$HOME/.config/bini-token-v2-mainnet}"
KEYSTORE_DIR="$SECRET_DIR/keystores"
PASSWORD_FILE="$SECRET_DIR/keystore-password"
RPC_FILE="$SECRET_DIR/mainnet-rpc-url"
DEPLOYER_ACCOUNT="${DEPLOYER_ACCOUNT:-bini-mainnet-deployer}"

case "$MODE" in
  PLAN|SIMULATE|BROADCAST) ;;
  plan) MODE="PLAN" ;;
  simulate) MODE="SIMULATE" ;;
  broadcast) MODE="BROADCAST" ;;
  *)
    echo "usage: $0 [PLAN|SIMULATE|BROADCAST]" >&2
    exit 2
    ;;
esac

for path in "$RPC_FILE" "$PASSWORD_FILE" "$KEYSTORE_DIR/$DEPLOYER_ACCOUNT" "$CONFIG" "$SAFE_MANIFEST"; do
  if [[ ! -e "$path" ]]; then
    echo "missing required file: $path" >&2
    exit 1
  fi
done

if [[ -n "$(git status --porcelain)" ]]; then
  echo "git working tree is dirty; commit or stash before mainnet Phase 1 deploy" >&2
  git status --short >&2
  exit 1
fi

export MAINNET_RPC_URL="$(cat "$RPC_FILE")"
export BINI_TEST_KEYSTORE_DIR="$KEYSTORE_DIR"
export BINI_TEST_KEYSTORE_PASSWORD_FILE="$PASSWORD_FILE"
export DEPLOYER_ACCOUNT
export DEPLOYER_ADDRESS="$(
  cast wallet address \
    --keystore "$KEYSTORE_DIR/$DEPLOYER_ACCOUNT" \
    --password-file "$PASSWORD_FILE"
)"
export EXPECTED_GIT_COMMIT="$(git rev-parse HEAD)"
export EXPECTED_CHAIN_ID=1

CHAIN_ID="$(cast chain-id --rpc-url "$MAINNET_RPC_URL")"
if [[ "$CHAIN_ID" != "1" ]]; then
  echo "wrong chain id: expected 1, got $CHAIN_ID" >&2
  exit 1
fi

CONFIG_DEPLOYER="$(jq -r '.deployerAddress' "$CONFIG")"
CONFIG_DEPLOYER_LOWER="$(printf '%s' "$CONFIG_DEPLOYER" | tr '[:upper:]' '[:lower:]')"
DEPLOYER_ADDRESS_LOWER="$(printf '%s' "$DEPLOYER_ADDRESS" | tr '[:upper:]' '[:lower:]')"
if [[ "$CONFIG_DEPLOYER_LOWER" != "$DEPLOYER_ADDRESS_LOWER" ]]; then
  echo "DEPLOYER_ADDRESS does not match config.deployerAddress" >&2
  echo "keystore: $DEPLOYER_ADDRESS" >&2
  echo "config:   $CONFIG_DEPLOYER" >&2
  exit 1
fi

BALANCE_WEI="$(cast balance "$DEPLOYER_ADDRESS" --rpc-url "$MAINNET_RPC_URL")"
MIN_BALANCE_WEI="$(jq -r '.minDeployerBalanceWei' "$CONFIG")"
BALANCE_ETH="$(cast to-unit "$BALANCE_WEI" ether)"

echo "network: mainnet"
echo "chainId: $CHAIN_ID"
echo "mode: $MODE"
echo "commit: $EXPECTED_GIT_COMMIT"
echo "deployer: $DEPLOYER_ADDRESS"
echo "deployerBalanceWei: $BALANCE_WEI"
echo "deployerBalanceEth: $BALANCE_ETH"
echo "minBalanceWei: $MIN_BALANCE_WEI"

if [[ "$BALANCE_WEI" -lt "$MIN_BALANCE_WEI" ]]; then
  echo "deployer balance is below config minimum" >&2
  exit 1
fi

if [[ "$MODE" == "BROADCAST" ]]; then
  export EXECUTION_MODE=BROADCAST
  export CONFIRM_MAINNET=yes
else
  export EXECUTION_MODE="$MODE"
  export CONFIRM_MAINNET=no
fi

if [[ "${BINI_MAINNET_FULL_SAFE_VERIFY:-no}" == "yes" ]]; then
  echo "verifying full Safe topology..."
  ./bin/bini-v2 safes verify --network mainnet --manifest "$SAFE_MANIFEST" >/dev/null
else
  echo "skipping full Safe topology verify; Phase 1 preflight still checks Safe code and thresholds"
fi

echo "running Phase 1 preflight..."
./bin/bini-v2 preflight --network mainnet --config "$CONFIG" --mode "$MODE" >/dev/null

if [[ "$MODE" == "BROADCAST" ]]; then
  echo "About to broadcast BINI V2 Phase 1 deployment on Ethereum mainnet."
  echo "This deploys TimelockController, BiniTokenV2 implementation and ERC1967 proxy."
  read -r -p "Type DEPLOY_MAINNET_PHASE1 to continue: " CONFIRMATION
  if [[ "$CONFIRMATION" != "DEPLOY_MAINNET_PHASE1" ]]; then
    echo "aborted" >&2
    exit 1
  fi
fi

./bin/bini-v2 deploy --network mainnet --config "$CONFIG" --mode "$MODE"

if [[ "$MODE" == "BROADCAST" ]]; then
  ./bin/bini-v2 verify --network mainnet --config "$CONFIG"
  ./bin/bini-v2 status --network mainnet --config "$CONFIG"
fi

#!/usr/bin/env bash
set -euo pipefail

SOURCE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ROOT="$SOURCE_ROOT"
cd "$SOURCE_ROOT"

MODE="${1:-SAFE_PROPOSAL}"
CONFIG="${BINI_MAINNET_PHASE1_CONFIG:-config/mainnet.phase1.json}"
LEDGER="${BINI_MAINNET_SUPPLY_LEDGER:-data/bini-v2-supply-ledger.json}"
SECRET_DIR="${BINI_MAINNET_SECRET_DIR:-$HOME/.config/bini-token-v2-mainnet}"
KEYSTORE_DIR="$SECRET_DIR/keystores"
PASSWORD_FILE="$SECRET_DIR/keystore-password"
RPC_FILE="$SECRET_DIR/mainnet-rpc-url"
RPC_URLS_FILE="${BINI_MAINNET_RPC_URLS_FILE:-$SECRET_DIR/mainnet-rpc-urls}"
DEPLOYER_ACCOUNT="${DEPLOYER_ACCOUNT:-bini-mainnet-deployer}"
DEPLOYMENT_ARTIFACT_REL="artifacts/deployments/mainnet/deployment.json"
SAFE_MANIFEST_REL="artifacts/mainnet/infrastructure/safes.json"
DISTRIBUTION_ARTIFACT_REL="artifacts/distributions/mainnet/distribution-bini-v2-phase1-nine-safe-v1.json"
SOURCE_DISTRIBUTION_ARTIFACT="$SOURCE_ROOT/$DISTRIBUTION_ARTIFACT_REL"

case "$MODE" in
  PLAN|SAFE_PROPOSAL|VERIFY|STATUS) ;;
  plan) MODE="PLAN" ;;
  safe-proposal|safe_proposal|proposal|propose) MODE="SAFE_PROPOSAL" ;;
  verify) MODE="VERIFY" ;;
  status) MODE="STATUS" ;;
  BROADCAST|broadcast|SAFE_EXECUTE|safe-execute|execute)
    echo "direct mainnet distribution execution is disabled; execute the generated package through Safe UI" >&2
    exit 2
    ;;
  *)
    echo "usage: $0 [PLAN|SAFE_PROPOSAL|VERIFY|STATUS]" >&2
    exit 2
    ;;
esac

for path in "$PASSWORD_FILE" "$KEYSTORE_DIR/$DEPLOYER_ACCOUNT" "$CONFIG" "$LEDGER"; do
  if [[ ! -e "$path" ]]; then
    echo "missing required file: $path" >&2
    exit 1
  fi
done

if [[ ! -f "$SOURCE_ROOT/$DEPLOYMENT_ARTIFACT_REL" ]]; then
  echo "missing deployment artifact: $SOURCE_ROOT/$DEPLOYMENT_ARTIFACT_REL" >&2
  exit 1
fi

WORKTREE_DIR=""
cleanup() {
  if [[ -n "$WORKTREE_DIR" ]]; then
    git -C "$SOURCE_ROOT" worktree remove --force "$WORKTREE_DIR" >/dev/null 2>&1 || rm -rf "$WORKTREE_DIR"
  fi
}
trap cleanup EXIT

DEPLOYMENT_COMMIT="$(jq -r '.gitCommit' "$SOURCE_ROOT/$DEPLOYMENT_ARTIFACT_REL")"
CURRENT_COMMIT="$(git -C "$SOURCE_ROOT" rev-parse HEAD)"
if [[ "$CURRENT_COMMIT" != "$DEPLOYMENT_COMMIT" ]]; then
  WORKTREE_DIR="$(mktemp -d -t bini-mainnet-deploy-commit.XXXXXX)"
  rm -rf "$WORKTREE_DIR"
  git -C "$SOURCE_ROOT" worktree add --detach "$WORKTREE_DIR" "$DEPLOYMENT_COMMIT" >/dev/null
  if ! git -C "$WORKTREE_DIR" submodule update --init --recursive >/dev/null 2>&1; then
    echo "submodule checkout failed in deployment worktree; copying local lib/ fallback" >&2
    rm -rf "$WORKTREE_DIR/lib"
    cp -R "$SOURCE_ROOT/lib" "$WORKTREE_DIR/lib"
  fi

  mkdir -p "$WORKTREE_DIR/$(dirname "$DEPLOYMENT_ARTIFACT_REL")"
  cp "$SOURCE_ROOT/$DEPLOYMENT_ARTIFACT_REL" "$WORKTREE_DIR/$DEPLOYMENT_ARTIFACT_REL"

  if [[ -f "$SOURCE_DISTRIBUTION_ARTIFACT" ]]; then
    mkdir -p "$WORKTREE_DIR/$(dirname "$DISTRIBUTION_ARTIFACT_REL")"
    cp "$SOURCE_DISTRIBUTION_ARTIFACT" "$WORKTREE_DIR/$DISTRIBUTION_ARTIFACT_REL"
  fi

  if [[ -f "$SOURCE_ROOT/$SAFE_MANIFEST_REL" && ! -f "$WORKTREE_DIR/$SAFE_MANIFEST_REL" ]]; then
    mkdir -p "$WORKTREE_DIR/$(dirname "$SAFE_MANIFEST_REL")"
    cp "$SOURCE_ROOT/$SAFE_MANIFEST_REL" "$WORKTREE_DIR/$SAFE_MANIFEST_REL"
  fi

  ROOT="$WORKTREE_DIR"
  cd "$ROOT"
  echo "using deployment commit worktree: $DEPLOYMENT_COMMIT"
fi

DISTRIBUTION_ARTIFACT="$ROOT/$DISTRIBUTION_ARTIFACT_REL"

copy_distribution_back() {
  if [[ "$ROOT" == "$SOURCE_ROOT" || ! -f "$DISTRIBUTION_ARTIFACT" ]]; then
    return
  fi
  mkdir -p "$(dirname "$SOURCE_DISTRIBUTION_ARTIFACT")"
  if [[ -f "$SOURCE_DISTRIBUTION_ARTIFACT" ]]; then
    if ! cmp -s "$DISTRIBUTION_ARTIFACT" "$SOURCE_DISTRIBUTION_ARTIFACT"; then
      echo "source distribution artifact differs; refusing to overwrite: $SOURCE_DISTRIBUTION_ARTIFACT" >&2
      exit 1
    fi
  else
    cp "$DISTRIBUTION_ARTIFACT" "$SOURCE_DISTRIBUTION_ARTIFACT"
  fi
}

RPC_CANDIDATES=()
if [[ -f "$RPC_URLS_FILE" ]]; then
  while IFS= read -r candidate || [[ -n "$candidate" ]]; do
    [[ -z "$candidate" || "${candidate:0:1}" == "#" ]] && continue
    RPC_CANDIDATES+=("$candidate")
  done < "$RPC_URLS_FILE"
elif [[ -f "$RPC_FILE" ]]; then
  RPC_CANDIDATES+=("$(cat "$RPC_FILE")")
else
  echo "missing RPC file: $RPC_URLS_FILE or $RPC_FILE" >&2
  exit 1
fi

if [[ "${#RPC_CANDIDATES[@]}" -eq 0 ]]; then
  echo "no RPC candidates found" >&2
  exit 1
fi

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
export CONFIRM_MAINNET=no

if [[ "$MODE" == "PLAN" ]]; then
  export EXECUTION_MODE=PLAN
  exec ./bin/bini-v2 distribute \
    --network mainnet \
    --config "$CONFIG" \
    --ledger "$LEDGER" \
    --mode PLAN
fi

if [[ "$MODE" == "STATUS" ]]; then
  export EXECUTION_MODE=SIMULATE
  for candidate in "${RPC_CANDIDATES[@]}"; do
    export MAINNET_RPC_URL="$candidate"
    if cast chain-id --rpc-url "$MAINNET_RPC_URL" >/dev/null 2>&1; then
      exec ./bin/bini-v2 status --network mainnet --config "$CONFIG" --mode SIMULATE
    fi
  done
  echo "all RPC candidates failed status" >&2
  exit 1
fi

run_with_rpc_candidates() {
  local rpc_index=0
  local log
  log="$(mktemp -t bini-mainnet-distribution.XXXXXX)"
  trap 'rm -f "$log"' RETURN

  for candidate in "${RPC_CANDIDATES[@]}"; do
    rpc_index=$((rpc_index + 1))
    export MAINNET_RPC_URL="$candidate"

    if ! chain_id="$(cast chain-id --rpc-url "$MAINNET_RPC_URL" 2>/dev/null)"; then
      echo "RPC #$rpc_index failed chain-id; trying next"
      continue
    fi
    if [[ "$chain_id" != "1" ]]; then
      echo "RPC #$rpc_index returned chain $chain_id; trying next"
      continue
    fi

    if "$@" >"$log" 2>&1; then
      echo "mainnet distribution $MODE passed with RPC #$rpc_index"
      cat "$log"
      return 0
    fi

    echo "RPC #$rpc_index failed $MODE; trying next"
  done

  echo "all RPC candidates failed mainnet distribution $MODE" >&2
  cat "$log" >&2
  return 1
}

if [[ "$MODE" == "SAFE_PROPOSAL" ]]; then
  export EXECUTION_MODE=SAFE_PROPOSAL
  run_with_rpc_candidates \
    ./bin/bini-v2 distribute \
      --network mainnet \
      --config "$CONFIG" \
      --ledger "$LEDGER" \
      --mode SAFE_PROPOSAL

  if [[ -f "$DISTRIBUTION_ARTIFACT" ]]; then
    copy_distribution_back
    echo "safePackage: $DISTRIBUTION_ARTIFACT_REL"
    jq -r '"sourceSafe: " + .safeTransactionBuilder.meta.createdFromSafeAddress,
           "txCount: " + (.safeTransactionBuilder.transactions | length | tostring),
           "totalRaw: " + .plan.totalRaw' "$SOURCE_DISTRIBUTION_ARTIFACT"
  fi
  exit 0
fi

if [[ "$MODE" == "VERIFY" ]]; then
  export EXECUTION_MODE=SIMULATE
  VERIFY_OUTPUT="$(mktemp -t bini-mainnet-verify.XXXXXX)"
  trap 'rm -f "$VERIFY_OUTPUT"' EXIT
  run_with_rpc_candidates \
    ./bin/bini-v2 verify \
      --network mainnet \
      --config "$CONFIG" \
      --ledger "$LEDGER" \
      --expected-market-state PRE_MARKET >"$VERIFY_OUTPUT"
  cat "$VERIFY_OUTPUT"

  VERIFY_ARTIFACT="$(tail -n 1 "$VERIFY_OUTPUT")"
  if [[ -f "$VERIFY_ARTIFACT" ]]; then
    STATUS="$(jq -r '.distribution.status' "$VERIFY_ARTIFACT")"
    if [[ "$STATUS" != "DISTRIBUTED" ]]; then
      echo "distribution is not complete: $STATUS" >&2
      exit 1
    fi
    if [[ "$ROOT" != "$SOURCE_ROOT" && "$VERIFY_ARTIFACT" == "$ROOT/"* ]]; then
      VERIFY_REL="${VERIFY_ARTIFACT#$ROOT/}"
      mkdir -p "$SOURCE_ROOT/$(dirname "$VERIFY_REL")"
      cp "$VERIFY_ARTIFACT" "$SOURCE_ROOT/$VERIFY_REL"
      echo "verificationArtifact: $VERIFY_REL"
    fi
  fi
fi

#!/usr/bin/env python3
"""Fail-closed direct holder distribution manifest and Safe package tooling."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import stat
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import rc3_automation as rc3

ROOT = Path(__file__).resolve().parents[1]
ZERO_ADDRESS = "0x" + "0" * 40
ZERO_HASH = "0x" + "0" * 64
ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
HASH_RE = re.compile(r"^(?:0x|sha256:)[0-9a-fA-F]{64}$")
TRANSFER_SELECTOR = "0xa9059cbb"
MAX_RECIPIENTS_PER_BATCH = 20
EXECUTION_STATE_FILENAME = "execution-state.json"
ECONOMIC_REPLAY_FINGERPRINT_VERSION = "1.0"
MULTISEND_CALL_ONLY = "0x9641d764fc13c8B624c04430C7356C1C7C8102e2"
MULTISEND_CALL_ONLY_RUNTIME_CODE_HASH = "0xecd5bd14a08c5d2122379900b2f272bdf107a7e92423c10dd5fe3254386c9939"
EXECUTION_SUCCESS_TOPIC = "0x442e715f626346e8c54381002da614f62bee8d27386535b2521ec8540898556e"
TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
SAFE_TRANSACTION_SERVICE_ROOT = "https://api.safe.global/tx-service/eth/api/v1"
ALLOWED_PUBLIC_RPC_HOSTS = {
    "eth-mainnet.public.blastapi.io",
    "eth.drpc.org",
    "eth-pokt.nodies.app",
    "ethereum-rpc.publicnode.com",
}
TOP_FIELDS = {
    "manifestVersion", "network", "chainId", "snapshotBlock", "snapshotBlockHash",
    "sourceAllocationId", "sourceSafe", "tokenProxy", "conversionRule", "recipientCount",
    "totalAmountRaw", "batchSizeLimit", "manifestHash", "ownerApprovalReference", "records",
}
EXECUTOR_FIELDS = {"kind", "address", "runtimeCodeHash", "operation"}
PACKAGE_BINDING_FIELDS = {
    "batchNumber", "expectedSafeNonce", "path", "fileSha256", "canonicalJsonSha256",
    "plannedOuterExecutor", "executedOuterExecutor", "execution", "receiptEvidence",
}
RECEIPT_EVIDENCE_BINDING_FIELDS = {
    "path", "fileSha256", "canonicalJsonSha256", "safeTxHash",
    "transactionHash", "blockNumber", "blockHash",
}
SOURCE_OUTFLOW_FIELDS = {
    "outflowId", "classification", "relationshipToManifest", "sourceAllocationId",
    "sourceSafe", "tokenProxy", "recipient", "amountRaw", "safeNonce",
    "reason", "receiptEvidence",
}
RECONCILIATION_CHECKS = [
    "FROZEN_MANIFEST_AND_PREFLIGHT_DIGESTS",
    "FROZEN_PACKAGE_FILE_AND_CANONICAL_DIGESTS",
    "SOURCE_COMMIT_AND_NONCE_RANGE",
    "PUBLIC_SAFE_SERVICE_AND_RPC_EVIDENCE_DIGESTS",
    "SAFE_TX_HASH_AND_EXECUTION_SUCCESS",
    "OUTER_EXECUTOR_TARGET_OPERATION_AND_RUNTIME_HASH",
    "EXACT_TRANSFER_EVENTS_AND_BALANCE_DELTAS",
    "TOKEN_SUPPLY_MARKET_PAUSE_IMPLEMENTATION_AND_ROLE_INVARIANTS",
    "SEPARATE_SOURCE_OUTFLOWS_AND_ALLOCATION_ACCOUNTING",
]
RECORD_FIELDS = {
    "holderId", "legacyV1Address", "destinationAddress", "v1RawAmount", "v2RawAmount",
    "sourceAllocationId", "sourceSafe", "proofType", "addressOverride",
    "addressOverrideProofHash", "batch", "indexInBatch", "status",
}
ALLOCATION_TO_SAFE_PURPOSE = {
    "rewards-year-1": "REWARDS_Y1_SAFE",
    "rewards-year-2-reserve": "REWARDS_Y2_RESERVE_SAFE",
    "rewards-year-3-reserve": "REWARDS_Y3_RESERVE_SAFE",
    "rewards-year-4-reserve": "REWARDS_Y4_RESERVE_SAFE",
    "team-founders-reserve": "TEAM_FOUNDERS_RESERVE_SAFE",
    "marketing-operations": "MARKETING_OPERATIONS_SAFE",
    "marketing-milestone-reserve": "MARKETING_MILESTONE_RESERVE_SAFE",
    "ecosystem-reserve": "ECOSYSTEM_RESERVE_SAFE",
    "dex-liquidity-reserve": "LIQUIDITY_RESERVE_SAFE",
}


class DistributionError(rc3.RC3Error):
    pass


def _reject_private_artifact_path(path: Path, field: str) -> None:
    """Reject the private legacy-wallet artifact prefix before any filesystem read."""
    candidate = path if path.is_absolute() else ROOT / path
    lexical = Path(os.path.abspath(candidate))
    forbidden = Path(
        os.path.abspath(ROOT / "artifacts/mainnet/market-making-wallets-1000")
    )
    if lexical == forbidden or forbidden in lexical.parents:
        raise DistributionError(f"{field} is inside the forbidden private wallet artifact prefix")


def _reject_symlink_components(path: Path, field: str) -> None:
    """Inspect parents before children so a symlink cannot hide the private prefix."""
    _reject_private_artifact_path(path, field)
    candidate = Path(os.path.abspath(path if path.is_absolute() else ROOT / path))
    root = Path(os.path.abspath(ROOT))
    try:
        relative = candidate.relative_to(root)
    except ValueError:
        cursor = Path(candidate.anchor)
        pending = list(candidate.parts[1:])
        reject_symlinks = False
    else:
        cursor = root
        pending = list(relative.parts)
        reject_symlinks = True

    followed_links = 0
    while pending:
        component = pending.pop(0)
        next_path = cursor / component
        _reject_private_artifact_path(next_path, field)
        try:
            mode = os.lstat(next_path).st_mode
        except FileNotFoundError:
            return
        except OSError as exc:
            raise DistributionError(f"cannot inspect {field} path component {next_path}: {exc}") from exc
        if not stat.S_ISLNK(mode):
            cursor = next_path
            continue
        if reject_symlinks:
            raise DistributionError(f"{field} must not traverse a symlink")
        followed_links += 1
        if followed_links > 40:
            raise DistributionError(f"{field} contains too many symlink indirections")
        try:
            target_value = os.readlink(next_path)
        except OSError as exc:
            raise DistributionError(f"cannot inspect {field} symlink {next_path}: {exc}") from exc
        target = Path(target_value)
        if not target.is_absolute():
            target = cursor / target
        target = Path(os.path.abspath(target))
        _reject_private_artifact_path(target, field)
        cursor = Path(target.anchor)
        pending = list(target.parts[1:]) + pending


def _int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (str, int)) or not str(value).isdigit():
        raise DistributionError(f"{field} must be an unsigned decimal integer")
    return int(value)


def _address(value: Any, field: str) -> str:
    if not isinstance(value, str) or not ADDRESS_RE.fullmatch(value) or value.lower() == ZERO_ADDRESS:
        raise DistributionError(f"{field} must be a nonzero Ethereum address")
    return value


def _hash(value: Any, field: str) -> str:
    if not isinstance(value, str) or not HASH_RE.fullmatch(value):
        raise DistributionError(f"{field} must be a 32-byte hash")
    return value


def _sha256_bytes(value: bytes) -> str:
    return "sha256:" + hashlib.sha256(value).hexdigest()


def canonical_json_sha256(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return _sha256_bytes(encoded)


def file_sha256(path: Path) -> str:
    _reject_symlink_components(path, "frozen artifact")
    try:
        return _sha256_bytes(path.read_bytes())
    except OSError as exc:
        raise DistributionError(f"cannot hash frozen artifact {path}: {exc}") from exc


def _zero_address_allowed(value: Any, field: str) -> str:
    if not isinstance(value, str) or not ADDRESS_RE.fullmatch(value):
        raise DistributionError(f"{field} must be an Ethereum address")
    return value


def _hex_data(value: Any, field: str) -> str:
    if (
        not isinstance(value, str)
        or not value.startswith("0x")
        or len(value[2:]) % 2
        or not re.fullmatch(r"[0-9a-fA-F]*", value[2:])
    ):
        raise DistributionError(f"{field} must be even-length hexadecimal data")
    return value


def _hex_quantity(value: Any, field: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"0x[0-9a-fA-F]+", value):
        raise DistributionError(f"{field} must be a hexadecimal quantity")
    return value


def _canonical_safe_transaction(value: dict[str, Any]) -> dict[str, Any]:
    rc3.validate_normalized_safe_transaction(value)
    return {
        "to": str(value["to"]).lower(),
        "value": str(_int(value["value"], "Safe transaction value")),
        "data": str(value["data"]).lower(),
        "operation": _int(value["operation"], "Safe transaction operation"),
        "safeTxGas": str(_int(value["safeTxGas"], "Safe transaction safeTxGas")),
        "baseGas": str(_int(value["baseGas"], "Safe transaction baseGas")),
        "gasPrice": str(_int(value["gasPrice"], "Safe transaction gasPrice")),
        "gasToken": str(value["gasToken"]).lower(),
        "refundReceiver": str(value["refundReceiver"]).lower(),
        "nonce": str(_int(value["nonce"], "Safe transaction nonce")),
    }


def _validate_public_rpc_url(value: str) -> str:
    try:
        parsed = urllib.parse.urlsplit(value)
    except ValueError as exc:
        raise DistributionError("public RPC URL is invalid") from exc
    if (
        parsed.scheme != "https"
        or parsed.hostname not in ALLOWED_PUBLIC_RPC_HOSTS
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
    ):
        raise DistributionError(
            "receipt capture accepts only an allowlisted public HTTPS RPC URL without credentials"
        )
    return value.rstrip("/")


def _read_public_json(url: str) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "bini-v2-public-evidence/1.0"},
    )
    last_error: Exception | None = None
    for attempt in range(5):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                value = json.loads(response.read().decode("utf-8"))
            if not isinstance(value, dict):
                raise DistributionError("public evidence endpoint returned a non-object")
            return value
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError) as exc:
            last_error = exc
            if attempt == 4:
                break
            time.sleep(2**attempt)
    raise DistributionError(f"public evidence endpoint failed after retries: {type(last_error).__name__}")


def _rpc_object(rpc: str, method: str, *parameters: str) -> dict[str, Any]:
    value = rc3.run_json(
        ["cast", "rpc", method, *parameters, "--rpc-url", rpc],
        f"public RPC {method}",
    )
    if not isinstance(value, dict):
        raise DistributionError(f"public RPC {method} returned no object")
    return value


def _normalize_rpc_log(value: Any, field: str) -> dict[str, Any]:
    required = {
        "address", "topics", "data", "blockNumber", "transactionHash",
        "transactionIndex", "blockHash", "logIndex", "removed",
    }
    if not isinstance(value, dict) or not required <= set(value):
        raise DistributionError(f"{field} fields are incomplete")
    topics = value["topics"]
    if not isinstance(topics, list) or not topics:
        raise DistributionError(f"{field}.topics must be a non-empty array")
    result = {
        "address": _address(value["address"], f"{field}.address"),
        "topics": [_hash(item, f"{field}.topics") for item in topics],
        "data": _hex_data(value["data"], f"{field}.data"),
        "blockNumber": _hex_quantity(value["blockNumber"], f"{field}.blockNumber"),
        "transactionHash": _hash(value["transactionHash"], f"{field}.transactionHash"),
        "transactionIndex": _hex_quantity(value["transactionIndex"], f"{field}.transactionIndex"),
        "blockHash": _hash(value["blockHash"], f"{field}.blockHash"),
        "logIndex": _hex_quantity(value["logIndex"], f"{field}.logIndex"),
        "removed": value["removed"],
    }
    if result["removed"] is not False:
        raise DistributionError(f"{field} is removed/non-canonical")
    return result


def _normalize_rpc_receipt(value: dict[str, Any]) -> dict[str, Any]:
    fields = {
        "blockHash", "blockNumber", "contractAddress", "cumulativeGasUsed",
        "effectiveGasPrice", "from", "gasUsed", "logs", "logsBloom", "status",
        "to", "transactionHash", "transactionIndex", "type",
    }
    if not fields <= set(value):
        raise DistributionError("public RPC receipt fields are incomplete")
    if value["contractAddress"] is not None:
        raise DistributionError("Safe execution receipt unexpectedly created a contract")
    logs = value["logs"]
    if not isinstance(logs, list) or not logs:
        raise DistributionError("public RPC receipt logs are missing")
    result = {
        "blockHash": _hash(value["blockHash"], "receipt.blockHash"),
        "blockNumber": _hex_quantity(value["blockNumber"], "receipt.blockNumber"),
        "contractAddress": None,
        "cumulativeGasUsed": _hex_quantity(value["cumulativeGasUsed"], "receipt.cumulativeGasUsed"),
        "effectiveGasPrice": _hex_quantity(value["effectiveGasPrice"], "receipt.effectiveGasPrice"),
        "from": _address(value["from"], "receipt.from"),
        "gasUsed": _hex_quantity(value["gasUsed"], "receipt.gasUsed"),
        "logs": [_normalize_rpc_log(item, f"receipt.logs[{index}]") for index, item in enumerate(logs)],
        "logsBloom": _hex_data(value["logsBloom"], "receipt.logsBloom"),
        "status": _hex_quantity(value["status"], "receipt.status"),
        "to": _address(value["to"], "receipt.to"),
        "transactionHash": _hash(value["transactionHash"], "receipt.transactionHash"),
        "transactionIndex": _hex_quantity(value["transactionIndex"], "receipt.transactionIndex"),
        "type": _hex_quantity(value["type"], "receipt.type"),
    }
    if result["status"].lower() != "0x1":
        raise DistributionError("public RPC receipt is not successful")
    return result


def _normalize_block_header(value: dict[str, Any]) -> dict[str, Any]:
    fields = {
        "number", "hash", "parentHash", "timestamp", "stateRoot", "receiptsRoot",
        "transactionsRoot", "logsBloom", "gasUsed", "gasLimit", "baseFeePerGas",
    }
    if not fields <= set(value):
        raise DistributionError("public RPC block header fields are incomplete")
    return {
        "number": _hex_quantity(value["number"], "block.number"),
        "hash": _hash(value["hash"], "block.hash"),
        "parentHash": _hash(value["parentHash"], "block.parentHash"),
        "timestamp": _hex_quantity(value["timestamp"], "block.timestamp"),
        "stateRoot": _hash(value["stateRoot"], "block.stateRoot"),
        "receiptsRoot": _hash(value["receiptsRoot"], "block.receiptsRoot"),
        "transactionsRoot": _hash(value["transactionsRoot"], "block.transactionsRoot"),
        "logsBloom": _hex_data(value["logsBloom"], "block.logsBloom"),
        "gasUsed": _hex_quantity(value["gasUsed"], "block.gasUsed"),
        "gasLimit": _hex_quantity(value["gasLimit"], "block.gasLimit"),
        "baseFeePerGas": _hex_quantity(value["baseFeePerGas"], "block.baseFeePerGas"),
    }


def _chain_evidence_core(
    transaction: dict[str, Any], receipt: dict[str, Any], block: dict[str, Any]
) -> dict[str, Any]:
    transaction_fields = (
        "blockHash", "blockNumber", "from", "gas", "gasPrice", "hash", "input",
        "nonce", "to", "transactionIndex", "value", "type", "chainId", "r", "s", "v",
    )
    if any(field not in transaction for field in transaction_fields):
        raise DistributionError("public RPC transaction fields are incomplete")
    transaction_core = {field: transaction[field] for field in transaction_fields}
    for field in ("blockHash", "hash", "r", "s"):
        _hash(transaction_core[field], f"transaction.{field}")
    for field in ("blockNumber", "gas", "gasPrice", "nonce", "transactionIndex", "value", "type", "chainId", "v"):
        _hex_quantity(transaction_core[field], f"transaction.{field}")
    _address(transaction_core["from"], "transaction.from")
    _address(transaction_core["to"], "transaction.to")
    _hex_data(transaction_core["input"], "transaction.input")
    return {
        "transaction": transaction_core,
        "receipt": receipt,
        "blockHeader": block,
    }


def _safe_configuration_at(rpc: str, safe: str, block_number: int, block_hash: str) -> dict[str, Any]:
    owners_result = rc3.run_json(
        ["cast", "call", "--json", safe, "getOwners()(address[])", "--block", str(block_number), "--rpc-url", rpc],
        "historical Safe owners",
    )
    if (
        not isinstance(owners_result, list)
        or len(owners_result) != 1
        or not isinstance(owners_result[0], list)
    ):
        raise DistributionError("unable to decode historical Safe owners")
    owners = [_address(item, "historical Safe owner") for item in owners_result[0]]
    threshold_result = rc3.run_json(
        ["cast", "call", "--json", safe, "getThreshold()(uint256)", "--block", str(block_number), "--rpc-url", rpc],
        "historical Safe threshold",
    )
    if not isinstance(threshold_result, list) or len(threshold_result) != 1:
        raise DistributionError("unable to decode historical Safe threshold")
    threshold = _int(threshold_result[0], "historical Safe threshold")
    if threshold < 1 or threshold > len(owners):
        raise DistributionError("historical Safe threshold/owner set is invalid")
    return {
        "blockNumber": block_number,
        "blockHash": block_hash,
        "owners": owners,
        "threshold": threshold,
    }


def _normalize_safe_service_record(value: dict[str, Any]) -> dict[str, Any]:
    confirmations = value.get("confirmations")
    if not isinstance(confirmations, list) or not confirmations:
        raise DistributionError("Safe Transaction Service confirmations are missing")
    normalized_confirmations = []
    for index, confirmation in enumerate(confirmations):
        if not isinstance(confirmation, dict):
            raise DistributionError(f"Safe confirmation {index} is not an object")
        signature = _hex_data(confirmation.get("signature"), f"Safe confirmation {index} signature")
        if len(signature) != 132:
            raise DistributionError(f"Safe confirmation {index} signature is not 65 bytes")
        signature_type = confirmation.get("signatureType")
        submitted = confirmation.get("submissionDate")
        if not isinstance(signature_type, str) or not signature_type:
            raise DistributionError(f"Safe confirmation {index} signatureType is missing")
        if not isinstance(submitted, str) or not submitted:
            raise DistributionError(f"Safe confirmation {index} submissionDate is missing")
        normalized_confirmations.append(
            {
                "owner": _address(confirmation.get("owner"), f"Safe confirmation {index} owner"),
                "signature": signature,
                "signatureType": signature_type,
                "submissionDate": submitted,
            }
        )
    normalized_confirmations.sort(key=lambda item: item["owner"].lower())
    combined_signatures = _hex_data(value.get("signatures"), "Safe combined signatures")
    if len(combined_signatures) <= 2:
        raise DistributionError("Safe combined signatures are empty")
    origin = value.get("origin")
    if origin is not None and not isinstance(origin, str):
        raise DistributionError("Safe transaction origin must be a string or null")
    execution_date = value.get("executionDate")
    submission_date = value.get("submissionDate")
    if not isinstance(execution_date, str) or not isinstance(submission_date, str):
        raise DistributionError("Safe transaction service dates are missing")
    result = {
        "safe": _address(value.get("safe"), "Safe service safe"),
        "nonce": _int(value.get("nonce"), "Safe service nonce"),
        "safeTxHash": _hash(value.get("safeTxHash"), "Safe service safeTxHash"),
        "to": _address(value.get("to"), "Safe service target"),
        "value": str(_int(value.get("value"), "Safe service value")),
        "data": _hex_data(value.get("data"), "Safe service calldata"),
        "operation": _int(value.get("operation"), "Safe service operation"),
        "safeTxGas": _int(value.get("safeTxGas"), "Safe service safeTxGas"),
        "baseGas": _int(value.get("baseGas"), "Safe service baseGas"),
        "gasPrice": str(_int(value.get("gasPrice"), "Safe service gasPrice")),
        "gasToken": _zero_address_allowed(value.get("gasToken"), "Safe service gasToken"),
        "refundReceiver": _zero_address_allowed(value.get("refundReceiver"), "Safe service refundReceiver"),
        "confirmationsRequired": _int(value.get("confirmationsRequired"), "Safe confirmationsRequired"),
        "confirmations": normalized_confirmations,
        "signatures": combined_signatures,
        "executor": _address(value.get("executor"), "Safe service executor"),
        "isExecuted": value.get("isExecuted"),
        "isSuccessful": value.get("isSuccessful"),
        "transactionHash": _hash(value.get("transactionHash"), "Safe service transactionHash"),
        "blockNumber": _int(value.get("blockNumber"), "Safe service blockNumber"),
        "gasUsed": _int(value.get("gasUsed"), "Safe service gasUsed"),
        "fee": str(_int(value.get("fee"), "Safe service fee")),
        "payment": str(_int(value.get("payment"), "Safe service payment")),
        "submissionDate": submission_date,
        "executionDate": execution_date,
        "origin": origin,
    }
    if result["isExecuted"] is not True or result["isSuccessful"] is not True:
        raise DistributionError("Safe Transaction Service does not report successful execution")
    if result["operation"] not in {0, 1}:
        raise DistributionError("Safe service operation is unsupported")
    return result


def _public_evidence_digests(value: dict[str, Any]) -> dict[str, str]:
    payload = {key: item for key, item in value.items() if key != "canonicalDigests"}
    chain_evidence = _chain_evidence_core(
        value["rawTransaction"], value["rawReceipt"], value["blockHeader"]
    )
    return {
        "safeTransactionServiceCanonicalJsonSha256": canonical_json_sha256(value["safeTransactionService"]),
        "safeExecutionCanonicalJsonSha256": canonical_json_sha256(value["safeExecution"]),
        "safeConfigurationCanonicalJsonSha256": canonical_json_sha256(value["safeConfiguration"]),
        "rawTransactionCanonicalJsonSha256": canonical_json_sha256(value["rawTransaction"]),
        "rawReceiptCanonicalJsonSha256": canonical_json_sha256(value["rawReceipt"]),
        "blockHeaderCanonicalJsonSha256": canonical_json_sha256(value["blockHeader"]),
        "chainEvidenceCanonicalJsonSha256": canonical_json_sha256(chain_evidence),
        "evidencePayloadCanonicalJsonSha256": canonical_json_sha256(payload),
    }


def validate_public_execution_evidence(value: dict[str, Any]) -> dict[str, Any]:
    fields = {
        "schemaVersion", "evidenceType", "network", "chainId", "observedAt", "sources",
        "safeTransactionService", "safeExecution", "safeConfiguration", "rawTransaction",
        "rawReceipt", "blockHeader", "canonicalDigests",
    }
    if set(value) != fields or value.get("schemaVersion") != "1.0":
        raise DistributionError("public Safe execution evidence fields/schema mismatch")
    if value.get("evidenceType") != "SAFE_EXECUTION_PUBLIC_EVIDENCE":
        raise DistributionError("public Safe execution evidence type mismatch")
    if value.get("network") != "mainnet" or _int(value.get("chainId"), "evidence chainId") != 1:
        raise DistributionError("public Safe execution evidence must be Ethereum mainnet")
    if not isinstance(value.get("observedAt"), str) or not value["observedAt"].strip():
        raise DistributionError("public Safe execution evidence observedAt is missing")
    sources = value["sources"]
    if not isinstance(sources, dict) or set(sources) != {"safeTransactionServiceUrl", "rpcSources"}:
        raise DistributionError("public Safe execution evidence sources mismatch")
    service = value["safeTransactionService"]
    normalized_service = _normalize_safe_service_record(service)
    if normalized_service != service:
        raise DistributionError("Safe Transaction Service evidence is not canonical")
    expected_service_url = (
        f"{SAFE_TRANSACTION_SERVICE_ROOT}/multisig-transactions/{service['safeTxHash'].lower()}/"
    )
    if sources["safeTransactionServiceUrl"] != expected_service_url:
        raise DistributionError("Safe Transaction Service evidence URL mismatch")
    rpc_sources = sources["rpcSources"]
    if not isinstance(rpc_sources, list) or len(rpc_sources) < 2:
        raise DistributionError("at least two independent public RPC sources are required")
    urls = [_validate_public_rpc_url(item.get("url", "")) for item in rpc_sources if isinstance(item, dict)]
    if len(urls) != len(rpc_sources) or urls != sorted(set(urls)):
        raise DistributionError("public RPC sources must be distinct and sorted")

    safe_execution = value["safeExecution"]
    safe_execution_fields = {"safe", "safeTxHash", "nonce", "transaction", "signers", "threshold"}
    if not isinstance(safe_execution, dict) or set(safe_execution) != safe_execution_fields:
        raise DistributionError("safeExecution fields mismatch")
    safe = _address(safe_execution["safe"], "safeExecution.safe")
    safe_tx_hash = _hash(safe_execution["safeTxHash"], "safeExecution.safeTxHash")
    nonce = _int(safe_execution["nonce"], "safeExecution.nonce")
    transaction = safe_execution["transaction"]
    rc3.validate_normalized_safe_transaction(transaction)
    signers = safe_execution["signers"]
    if not isinstance(signers, list) or not signers:
        raise DistributionError("safeExecution.signers are missing")
    normalized_signers = [_address(item, "safeExecution signer") for item in signers]
    if [item.lower() for item in normalized_signers] != sorted({item.lower() for item in normalized_signers}):
        raise DistributionError("safeExecution.signers must be distinct and owner-sorted")
    threshold = _int(safe_execution["threshold"], "safeExecution.threshold")
    if len(signers) < threshold:
        raise DistributionError("safeExecution signer count is below threshold")
    service_transaction = {
        "to": service["to"], "value": service["value"], "data": service["data"],
        "operation": service["operation"], "safeTxGas": str(service["safeTxGas"]),
        "baseGas": str(service["baseGas"]), "gasPrice": service["gasPrice"],
        "gasToken": service["gasToken"], "refundReceiver": service["refundReceiver"],
        "nonce": str(service["nonce"]),
    }
    if transaction != service_transaction:
        raise DistributionError("Safe transaction envelope differs from Safe Transaction Service")
    if (
        safe.lower() != service["safe"].lower()
        or safe_tx_hash.lower() != service["safeTxHash"].lower()
        or nonce != service["nonce"]
        or threshold != service["confirmationsRequired"]
    ):
        raise DistributionError("Safe execution identity/threshold differs from service evidence")
    service_signers = sorted(item["owner"].lower() for item in service["confirmations"])
    if [item.lower() for item in signers] != service_signers:
        raise DistributionError("Safe execution signers differ from service confirmations")

    configuration = value["safeConfiguration"]
    if not isinstance(configuration, dict) or set(configuration) != {"blockNumber", "blockHash", "owners", "threshold"}:
        raise DistributionError("safeConfiguration fields mismatch")
    configuration_block = _int(configuration["blockNumber"], "safeConfiguration.blockNumber")
    configuration_hash = _hash(configuration["blockHash"], "safeConfiguration.blockHash")
    owners = configuration["owners"]
    if not isinstance(owners, list) or not owners:
        raise DistributionError("safeConfiguration owners are missing")
    normalized_owners = [_address(item, "safeConfiguration owner") for item in owners]
    if len({item.lower() for item in normalized_owners}) != len(normalized_owners):
        raise DistributionError("safeConfiguration owners are duplicated")
    if _int(configuration["threshold"], "safeConfiguration.threshold") != threshold:
        raise DistributionError("Safe service and historical threshold differ")
    if any(item.lower() not in {owner.lower() for owner in owners} for item in signers):
        raise DistributionError("Safe signer was not an owner at the execution block")

    raw_transaction = value["rawTransaction"]
    raw_receipt = _normalize_rpc_receipt(value["rawReceipt"])
    if raw_receipt != value["rawReceipt"]:
        raise DistributionError("raw receipt is not canonical")
    block_header = _normalize_block_header(value["blockHeader"])
    if block_header != value["blockHeader"]:
        raise DistributionError("block header is not canonical")
    chain_core = _chain_evidence_core(raw_transaction, raw_receipt, block_header)
    chain_digest = canonical_json_sha256(chain_core)
    for source in rpc_sources:
        if set(source) != {"url", "chainEvidenceCanonicalJsonSha256"}:
            raise DistributionError("public RPC source fields mismatch")
        if source["chainEvidenceCanonicalJsonSha256"] != chain_digest:
            raise DistributionError("public RPC source does not attest the canonical chain evidence")
    transaction_hash = _hash(raw_transaction.get("hash"), "raw transaction hash")
    if (
        transaction_hash.lower() != service["transactionHash"].lower()
        or raw_receipt["transactionHash"].lower() != transaction_hash.lower()
        or raw_transaction.get("to", "").lower() != safe.lower()
        or raw_receipt["to"].lower() != safe.lower()
        or raw_transaction.get("from", "").lower() != service["executor"].lower()
        or raw_receipt["from"].lower() != service["executor"].lower()
    ):
        raise DistributionError("chain transaction/receipt identity differs from Safe service")
    if not str(raw_transaction.get("input", "")).lower().startswith("0x6a761202"):
        raise DistributionError("chain transaction is not a Safe execTransaction call")
    block_number = int(raw_receipt["blockNumber"], 16)
    if (
        block_number != service["blockNumber"]
        or configuration_block != block_number
        or int(block_header["number"], 16) != block_number
        or raw_transaction.get("blockHash", "").lower() != raw_receipt["blockHash"].lower()
        or block_header["hash"].lower() != raw_receipt["blockHash"].lower()
        or configuration_hash.lower() != raw_receipt["blockHash"].lower()
        or int(raw_receipt["gasUsed"], 16) != service["gasUsed"]
    ):
        raise DistributionError("Safe execution block/hash/gas evidence mismatch")
    execution_success = any(
        log["address"].lower() == safe.lower()
        and len(log["topics"]) >= 2
        and log["topics"][0].lower() == EXECUTION_SUCCESS_TOPIC
        and log["topics"][1].lower() == safe_tx_hash.lower()
        for log in raw_receipt["logs"]
    )
    if not execution_success:
        raise DistributionError("public receipt lacks the exact Safe ExecutionSuccess event")
    expected_digests = _public_evidence_digests(value)
    if value["canonicalDigests"] != expected_digests:
        raise DistributionError("public Safe execution evidence canonical digest mismatch")
    return value


def load_public_execution_evidence(path: Path) -> dict[str, Any]:
    value = _load_json_file(path, "public Safe execution evidence")
    return validate_public_execution_evidence(value)


def public_evidence_as_safe_receipt(value: dict[str, Any]) -> dict[str, Any]:
    validate_public_execution_evidence(value)
    service = value["safeTransactionService"]
    execution = value["safeExecution"]
    return {
        "schemaVersion": "1.0",
        "network": value["network"],
        "chainId": value["chainId"],
        "safe": execution["safe"],
        "safeTxHash": execution["safeTxHash"],
        "nonce": execution["nonce"],
        "transactionHash": service["transactionHash"],
        "blockNumber": service["blockNumber"],
        "status": "EXECUTED",
        "signers": execution["signers"],
        "transaction": execution["transaction"],
        "rawReceipt": value["rawReceipt"],
        "verifiedAt": value["observedAt"],
    }


def capture_public_execution_evidence(
    *,
    safe_tx_hash: str,
    expected_transaction_hash: str,
    expected_block: int,
    observed_at: str,
    rpc_urls: list[str],
) -> dict[str, Any]:
    safe_tx_hash = _hash(safe_tx_hash, "expected safeTxHash").lower()
    expected_transaction_hash = _hash(
        expected_transaction_hash, "expected transactionHash"
    ).lower()
    if expected_block < 1:
        raise DistributionError("expected block must be positive")
    if not isinstance(observed_at, str) or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", observed_at
    ):
        raise DistributionError("observedAt must be an explicit UTC second")
    rpc_urls = sorted({_validate_public_rpc_url(item) for item in rpc_urls})
    if len(rpc_urls) < 2:
        raise DistributionError("receipt capture requires at least two distinct public RPCs")
    service_url = f"{SAFE_TRANSACTION_SERVICE_ROOT}/multisig-transactions/{safe_tx_hash}/"
    service = _normalize_safe_service_record(_read_public_json(service_url))
    if (
        service["safeTxHash"].lower() != safe_tx_hash
        or service["transactionHash"].lower() != expected_transaction_hash
        or service["blockNumber"] != expected_block
    ):
        raise DistributionError("Safe service response differs from the pinned execution identity")
    transaction_envelope = {
        "to": service["to"],
        "value": service["value"],
        "data": service["data"],
        "operation": service["operation"],
        "safeTxGas": str(service["safeTxGas"]),
        "baseGas": str(service["baseGas"]),
        "gasPrice": service["gasPrice"],
        "gasToken": service["gasToken"],
        "refundReceiver": service["refundReceiver"],
        "nonce": str(service["nonce"]),
    }
    signers = sorted(
        (confirmation["owner"] for confirmation in service["confirmations"]),
        key=str.lower,
    )
    safe_execution = {
        "safe": service["safe"],
        "safeTxHash": service["safeTxHash"],
        "nonce": service["nonce"],
        "transaction": transaction_envelope,
        "signers": signers,
        "threshold": service["confirmationsRequired"],
    }

    primary_transaction: dict[str, Any] | None = None
    primary_receipt: dict[str, Any] | None = None
    primary_block: dict[str, Any] | None = None
    primary_configuration: dict[str, Any] | None = None
    canonical_chain: dict[str, Any] | None = None
    rpc_sources = []
    for rpc in rpc_urls:
        if _int(rc3.run(["cast", "chain-id", "--rpc-url", rpc]), "public RPC chain ID") != 1:
            raise DistributionError("public receipt RPC is not Ethereum mainnet")
        transaction = _rpc_object(rpc, "eth_getTransactionByHash", expected_transaction_hash)
        receipt = _normalize_rpc_receipt(
            _rpc_object(rpc, "eth_getTransactionReceipt", expected_transaction_hash)
        )
        block = _normalize_block_header(
            _rpc_object(rpc, "eth_getBlockByHash", receipt["blockHash"], "false")
        )
        configuration = _safe_configuration_at(
            rpc, service["safe"], expected_block, receipt["blockHash"]
        )
        chain = _chain_evidence_core(transaction, receipt, block)
        if canonical_chain is None:
            canonical_chain = chain
            primary_transaction = transaction
            primary_receipt = receipt
            primary_block = block
            primary_configuration = configuration
        else:
            if chain != canonical_chain:
                raise DistributionError("independent public RPCs disagree on chain execution evidence")
            comparable_configuration = {
                **configuration,
                "owners": [owner.lower() for owner in configuration["owners"]],
            }
            expected_configuration = {
                **primary_configuration,
                "owners": [owner.lower() for owner in primary_configuration["owners"]],
            }
            if comparable_configuration != expected_configuration:
                raise DistributionError("independent public RPCs disagree on historical Safe configuration")
        if rc3.safe_tx_hash(rpc, service["safe"], transaction_envelope).lower() != safe_tx_hash:
            raise DistributionError("Safe transaction envelope does not reproduce safeTxHash")
        rpc_sources.append(
            {
                "url": rpc,
                "chainEvidenceCanonicalJsonSha256": canonical_json_sha256(chain),
            }
        )
    assert primary_transaction is not None
    assert primary_receipt is not None
    assert primary_block is not None
    assert primary_configuration is not None
    evidence = {
        "schemaVersion": "1.0",
        "evidenceType": "SAFE_EXECUTION_PUBLIC_EVIDENCE",
        "network": "mainnet",
        "chainId": 1,
        "observedAt": observed_at,
        "sources": {
            "safeTransactionServiceUrl": service_url,
            "rpcSources": rpc_sources,
        },
        "safeTransactionService": service,
        "safeExecution": safe_execution,
        "safeConfiguration": primary_configuration,
        "rawTransaction": primary_transaction,
        "rawReceipt": primary_receipt,
        "blockHeader": primary_block,
    }
    evidence["canonicalDigests"] = _public_evidence_digests(evidence)
    validate_public_execution_evidence(evidence)
    receipt = public_evidence_as_safe_receipt(evidence)
    rc3.validate_safe_execution_receipt(receipt, "mainnet", rpc_urls[0])
    return evidence


def _artifact_path(value: Any, field: str) -> Path:
    if not isinstance(value, str) or not value or Path(value).is_absolute():
        raise DistributionError(f"{field} must be a repository-relative path")
    root = ROOT.resolve()
    candidate = ROOT / value
    _reject_symlink_components(candidate, field)
    path = candidate.resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise DistributionError(f"{field} escapes the repository") from exc
    if not path.is_file():
        raise DistributionError(f"{field} must identify a regular frozen artifact")
    return path


def _load_json_file(path: Path, field: str) -> dict[str, Any]:
    _reject_symlink_components(path, field)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DistributionError(f"cannot read {field} {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise DistributionError(f"{field} must be a JSON object")
    return value


def load_manifest(path: str | Path) -> dict[str, Any]:
    resolved = Path(path)
    if not resolved.is_absolute():
        resolved = ROOT / resolved
    _reject_symlink_components(resolved, "distribution manifest")
    try:
        value = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DistributionError(f"cannot read distribution manifest {resolved}: {exc}") from exc
    if not isinstance(value, dict):
        raise DistributionError("distribution manifest must be a JSON object")
    return value


def _validate_outer_executor(
    value: Any,
    field: str,
    *,
    safes: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != EXECUTOR_FIELDS:
        raise DistributionError(f"{field} fields mismatch")
    if value["kind"] not in {"DIRECT_CALL", "MULTISEND", "MULTISEND_CALL_ONLY"}:
        raise DistributionError(f"{field}.kind is not an allowed holder-distribution executor")
    _address(value["address"], f"{field}.address")
    operation = _int(value["operation"], f"{field}.operation")
    if value["kind"] == "DIRECT_CALL":
        if value["runtimeCodeHash"] is not None or operation != 0:
            raise DistributionError(f"{field} direct call must use operation 0 and no executor runtime hash")
        return value
    _hash(value["runtimeCodeHash"], f"{field}.runtimeCodeHash")
    if operation != 1:
        raise DistributionError(f"{field}.operation must be Safe DELEGATECALL (1)")
    if value["kind"] == "MULTISEND":
        if safes is not None:
            configured_address = _address(
                safes.get("multiSend"), "configured Safe MultiSend address"
            )
            configured_runtime_hash = _hash(
                safes.get("multiSendRuntimeCodeHash"),
                "configured Safe MultiSend runtime hash",
            )
            if (
                value["address"].lower() != configured_address.lower()
                or value["runtimeCodeHash"].lower() != configured_runtime_hash.lower()
            ):
                raise DistributionError(
                    f"{field} MultiSend address/runtime hash differs from configured Safe topology"
                )
    elif value["kind"] == "MULTISEND_CALL_ONLY":
        if value["address"].lower() != MULTISEND_CALL_ONLY.lower():
            raise DistributionError(f"{field} MultiSendCallOnly address is not the pinned Safe v1.4.1 deployment")
        if value["runtimeCodeHash"].lower() != MULTISEND_CALL_ONLY_RUNTIME_CODE_HASH.lower():
            raise DistributionError(f"{field} MultiSendCallOnly runtime hash is not pinned")
    return value


def _validate_receipt_evidence_binding(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != RECEIPT_EVIDENCE_BINDING_FIELDS:
        raise DistributionError(f"{field} fields mismatch")
    if not isinstance(value["path"], str) or not value["path"]:
        raise DistributionError(f"{field}.path is required")
    for key in ("fileSha256", "canonicalJsonSha256"):
        digest = _hash(value[key], f"{field}.{key}")
        if not digest.lower().startswith("sha256:"):
            raise DistributionError(f"{field}.{key} must use SHA-256")
    _hash(value["safeTxHash"], f"{field}.safeTxHash")
    _hash(value["transactionHash"], f"{field}.transactionHash")
    if _int(value["blockNumber"], f"{field}.blockNumber") < 1:
        raise DistributionError(f"{field}.blockNumber must be positive")
    block_hash = _hash(value["blockHash"], f"{field}.blockHash")
    if not block_hash.lower().startswith("0x"):
        raise DistributionError(f"{field}.blockHash must be an Ethereum hash")
    return value


def _validate_package_binding(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != PACKAGE_BINDING_FIELDS:
        raise DistributionError(f"{field} fields mismatch")
    if _int(value["batchNumber"], f"{field}.batchNumber") < 1:
        raise DistributionError(f"{field}.batchNumber must be positive")
    _int(value["expectedSafeNonce"], f"{field}.expectedSafeNonce")
    if not isinstance(value["path"], str) or not value["path"]:
        raise DistributionError(f"{field}.path is required")
    _hash(value["fileSha256"], f"{field}.fileSha256")
    _hash(value["canonicalJsonSha256"], f"{field}.canonicalJsonSha256")
    _validate_outer_executor(value["plannedOuterExecutor"], f"{field}.plannedOuterExecutor")
    executed = value["executedOuterExecutor"]
    execution = value["execution"]
    receipt_evidence = value["receiptEvidence"]
    if not ((executed is None) == (execution is None) == (receipt_evidence is None)):
        raise DistributionError(
            f"{field} execution, executor and receipt evidence must all be present or null"
        )
    if executed is not None:
        _validate_outer_executor(executed, f"{field}.executedOuterExecutor")
        if not isinstance(execution, dict) or set(execution) != {
            "safeTxHash", "transactionHash", "blockNumber", "blockHash"
        }:
            raise DistributionError(f"{field}.execution fields mismatch")
        _hash(execution["safeTxHash"], f"{field}.execution.safeTxHash")
        _hash(execution["transactionHash"], f"{field}.execution.transactionHash")
        _int(execution["blockNumber"], f"{field}.execution.blockNumber")
        _hash(execution["blockHash"], f"{field}.execution.blockHash")
        _validate_receipt_evidence_binding(receipt_evidence, f"{field}.receiptEvidence")
        for key in ("safeTxHash", "transactionHash", "blockNumber", "blockHash"):
            if str(receipt_evidence[key]).lower() != str(execution[key]).lower():
                raise DistributionError(f"{field} receipt evidence differs from execution.{key}")
    return value


def _validate_source_outflow(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != SOURCE_OUTFLOW_FIELDS:
        raise DistributionError(f"{field} fields mismatch")
    if not isinstance(value["outflowId"], str) or not value["outflowId"].strip():
        raise DistributionError(f"{field}.outflowId is required")
    if value["classification"] != "SEPARATE_RECEIPTED_SOURCE_OUTFLOW":
        raise DistributionError(f"{field}.classification mismatch")
    if value["relationshipToManifest"] != "OUTSIDE_CURRENT_HOLDER_MANIFEST":
        raise DistributionError(f"{field}.relationshipToManifest mismatch")
    if value["sourceAllocationId"] not in ALLOCATION_TO_SAFE_PURPOSE:
        raise DistributionError(f"{field}.sourceAllocationId is invalid")
    _address(value["sourceSafe"], f"{field}.sourceSafe")
    _address(value["tokenProxy"], f"{field}.tokenProxy")
    _address(value["recipient"], f"{field}.recipient")
    if _int(value["amountRaw"], f"{field}.amountRaw") < 1:
        raise DistributionError(f"{field}.amountRaw must be positive")
    _int(value["safeNonce"], f"{field}.safeNonce")
    if not isinstance(value["reason"], str) or not value["reason"].strip():
        raise DistributionError(f"{field}.reason is required")
    receipt = _validate_receipt_evidence_binding(
        value["receiptEvidence"], f"{field}.receiptEvidence"
    )
    if int(receipt["blockNumber"]) < 1:
        raise DistributionError(f"{field} receipt block must be positive")
    return value


def _resolve_execution_state_path(network: str, path: str | Path | None = None) -> Path:
    resolved = Path(path) if path is not None else ROOT / "artifacts" / network / "holder-distribution" / EXECUTION_STATE_FILENAME
    if not resolved.is_absolute():
        resolved = ROOT / resolved
    return resolved


def load_execution_state(network: str, path: str | Path | None = None) -> dict[str, Any] | None:
    resolved = _resolve_execution_state_path(network, path)
    _reject_symlink_components(resolved, "holder-distribution execution state")
    if not resolved.exists():
        return None
    if resolved.is_symlink() or not resolved.is_file():
        raise DistributionError("holder-distribution execution state must be a regular file")
    value = _load_json_file(resolved, "holder-distribution execution state")
    fields = {
        "schemaVersion", "network", "chainId", "currentManifestHash",
        "observedAt", "manifests", "sourceOutflows",
    }
    if set(value) != fields or value["schemaVersion"] != "1.0":
        raise DistributionError("holder-distribution execution state fields/schema mismatch")
    if value["network"] != network:
        raise DistributionError("holder-distribution execution state network mismatch")
    expected_chain = 11_155_111 if network == "sepolia" else 1
    if _int(value["chainId"], "execution state chainId") != expected_chain:
        raise DistributionError("holder-distribution execution state chain mismatch")
    _hash(value["currentManifestHash"], "execution state currentManifestHash")
    if not isinstance(value["observedAt"], str) or not value["observedAt"].strip():
        raise DistributionError("execution state observedAt is required")
    entries = value["manifests"]
    if not isinstance(entries, list) or not entries:
        raise DistributionError("execution state manifests must be a non-empty array")
    entry_fields = {
        "manifestHash", "distributionPayloadSha256", "economicReplayFingerprint",
        "manifestPath", "manifestFileSha256", "sourceCommit", "state", "supersededBy",
        "reason", "timelock", "preflight", "packages",
    }
    seen: set[str] = set()
    seen_payloads: set[str] = set()
    seen_replay_fingerprints: set[str] = set()
    seen_safe_tx_hashes: set[str] = set()
    seen_transaction_hashes: set[str] = set()
    seen_safe_nonces: set[tuple[str, int]] = set()
    current_found = False
    for index, entry in enumerate(entries):
        field = f"execution state manifest {index}"
        if not isinstance(entry, dict) or set(entry) != entry_fields:
            raise DistributionError(f"{field} fields mismatch")
        manifest_digest = _hash(entry["manifestHash"], f"{field}.manifestHash").lower()
        payload_digest = _hash(entry["distributionPayloadSha256"], f"{field}.distributionPayloadSha256").lower()
        if manifest_digest in seen:
            raise DistributionError("execution state contains duplicate manifest hashes")
        seen.add(manifest_digest)
        if payload_digest in seen_payloads:
            raise DistributionError("execution state contains duplicate economic payload hashes")
        seen_payloads.add(payload_digest)
        replay_fingerprint = entry["economicReplayFingerprint"]
        if (
            not isinstance(replay_fingerprint, dict)
            or set(replay_fingerprint) != {"version", "sha256"}
            or replay_fingerprint["version"] != ECONOMIC_REPLAY_FINGERPRINT_VERSION
        ):
            raise DistributionError(f"{field}.economicReplayFingerprint fields/version mismatch")
        replay_digest = _hash(
            replay_fingerprint["sha256"], f"{field}.economicReplayFingerprint.sha256"
        ).lower()
        if not replay_digest.startswith("sha256:"):
            raise DistributionError(f"{field}.economicReplayFingerprint.sha256 must use SHA-256")
        if replay_digest in seen_replay_fingerprints:
            raise DistributionError("execution state contains duplicate economic replay fingerprints")
        seen_replay_fingerprints.add(replay_digest)
        if not isinstance(entry["manifestPath"], str) or not entry["manifestPath"]:
            raise DistributionError(f"{field}.manifestPath is required")
        _hash(entry["manifestFileSha256"], f"{field}.manifestFileSha256")
        manifest_path = _artifact_path(entry["manifestPath"], f"{field}.manifestPath")
        if file_sha256(manifest_path).lower() != entry["manifestFileSha256"].lower():
            raise DistributionError(f"{field} manifest file SHA-256 mismatch")
        registered_manifest = _load_json_file(manifest_path, f"{field} manifest")
        if manifest_hash(registered_manifest).lower() != manifest_digest:
            raise DistributionError(f"{field} manifest canonical digest mismatch")
        if distribution_payload_sha256(registered_manifest).lower() != payload_digest:
            raise DistributionError(f"{field} manifest economic payload digest mismatch")
        if economic_replay_sha256(registered_manifest).lower() != replay_digest:
            raise DistributionError(f"{field} manifest economic replay fingerprint mismatch")
        if not isinstance(entry["sourceCommit"], str) or not re.fullmatch(r"[0-9a-f]{40}", entry["sourceCommit"]):
            raise DistributionError(f"{field}.sourceCommit must be a full lowercase Git commit")
        if entry["state"] not in {"ACTIVE", "EXECUTED", "SUPERSEDED"}:
            raise DistributionError(f"{field}.state is invalid")
        if not isinstance(entry["reason"], str) or not entry["reason"].strip():
            raise DistributionError(f"{field}.reason is required")
        _address(entry["timelock"], f"{field}.timelock")
        superseded_by = entry["supersededBy"]
        if entry["state"] == "SUPERSEDED":
            _hash(superseded_by, f"{field}.supersededBy")
        elif superseded_by is not None:
            raise DistributionError(f"{field}.supersededBy must be null unless superseded")
        preflight = entry["preflight"]
        preflight_fields = {"path", "fileSha256", "canonicalJsonSha256", "startingSafeNonce"}
        if not isinstance(preflight, dict) or set(preflight) != preflight_fields:
            raise DistributionError(f"{field}.preflight fields mismatch")
        if not isinstance(preflight["path"], str) or not preflight["path"]:
            raise DistributionError(f"{field}.preflight.path is required")
        _hash(preflight["fileSha256"], f"{field}.preflight.fileSha256")
        _hash(preflight["canonicalJsonSha256"], f"{field}.preflight.canonicalJsonSha256")
        starting_nonce = _int(preflight["startingSafeNonce"], f"{field}.preflight.startingSafeNonce")
        packages = entry["packages"]
        if not isinstance(packages, list) or not packages:
            raise DistributionError(f"{field}.packages must be a non-empty array")
        for batch_index, package in enumerate(packages, 1):
            _validate_package_binding(package, f"{field}.packages[{batch_index - 1}]")
            if int(package["batchNumber"]) != batch_index:
                raise DistributionError(f"{field} package batches must be contiguous from 1")
            if int(package["expectedSafeNonce"]) != starting_nonce + batch_index - 1:
                raise DistributionError(f"{field} package nonce is not bound to startingSafeNonce")
            if entry["state"] == "EXECUTED" and package["execution"] is None:
                raise DistributionError(f"{field} executed package is missing immutable execution evidence")
            if package["receiptEvidence"] is not None:
                receipt_binding = package["receiptEvidence"]
                receipt_path = _artifact_path(
                    receipt_binding["path"], f"{field}.packages[{batch_index - 1}].receiptEvidence.path"
                )
                if file_sha256(receipt_path).lower() != receipt_binding["fileSha256"].lower():
                    raise DistributionError(f"{field} public receipt file SHA-256 mismatch")
                receipt_evidence = load_public_execution_evidence(receipt_path)
                if canonical_json_sha256(receipt_evidence).lower() != receipt_binding["canonicalJsonSha256"].lower():
                    raise DistributionError(f"{field} public receipt canonical digest mismatch")
                public_receipt = public_evidence_as_safe_receipt(receipt_evidence)
                if public_receipt["safe"].lower() != registered_manifest["sourceSafe"].lower():
                    raise DistributionError(f"{field} public receipt Safe differs from manifest")
                if int(public_receipt["nonce"]) != int(package["expectedSafeNonce"]):
                    raise DistributionError(f"{field} public receipt nonce differs from package binding")
                for key in ("safeTxHash", "transactionHash", "blockNumber"):
                    if str(public_receipt[key]).lower() != str(receipt_binding[key]).lower():
                        raise DistributionError(f"{field} public receipt differs from binding.{key}")
                if receipt_evidence["rawReceipt"]["blockHash"].lower() != receipt_binding["blockHash"].lower():
                    raise DistributionError(f"{field} public receipt blockHash differs from binding")
                safe_tx_key = public_receipt["safeTxHash"].lower()
                transaction_key = public_receipt["transactionHash"].lower()
                nonce_key = (public_receipt["safe"].lower(), int(public_receipt["nonce"]))
                if safe_tx_key in seen_safe_tx_hashes or transaction_key in seen_transaction_hashes or nonce_key in seen_safe_nonces:
                    raise DistributionError("execution state reuses SafeTxHash, chain transaction, or Safe nonce")
                seen_safe_tx_hashes.add(safe_tx_key)
                seen_transaction_hashes.add(transaction_key)
                seen_safe_nonces.add(nonce_key)
        if manifest_digest == str(value["currentManifestHash"]).lower():
            if entry["state"] == "SUPERSEDED":
                raise DistributionError("current manifest cannot be superseded")
            current_found = True
    if not current_found:
        raise DistributionError("execution state currentManifestHash has no active/current entry")
    for entry in entries:
        if entry["state"] == "SUPERSEDED" and entry["supersededBy"].lower() not in seen:
            raise DistributionError("execution state supersededBy does not reference a registered manifest")
        if (
            entry["manifestHash"].lower() != str(value["currentManifestHash"]).lower()
            and entry["state"] == "ACTIVE"
        ):
            raise DistributionError(
                "every ACTIVE holder-distribution manifest must be current"
            )
    source_outflows = value["sourceOutflows"]
    if not isinstance(source_outflows, list):
        raise DistributionError("execution state sourceOutflows must be an array")
    seen_outflow_ids: set[str] = set()
    current_entry = next(
        entry for entry in entries
        if entry["manifestHash"].lower() == str(value["currentManifestHash"]).lower()
    )
    current_manifest = _load_json_file(
        _artifact_path(current_entry["manifestPath"], "current manifest path"),
        "current execution-state manifest",
    )
    for index, outflow in enumerate(source_outflows):
        field = f"execution state sourceOutflows[{index}]"
        _validate_source_outflow(outflow, field)
        if outflow["outflowId"] in seen_outflow_ids:
            raise DistributionError("execution state contains duplicate source outflow IDs")
        seen_outflow_ids.add(outflow["outflowId"])
        for key in ("sourceSafe", "tokenProxy", "sourceAllocationId"):
            if str(outflow[key]).lower() != str(current_manifest[key]).lower():
                raise DistributionError(f"{field}.{key} differs from the current manifest source scope")
        binding = outflow["receiptEvidence"]
        receipt_path = _artifact_path(binding["path"], f"{field}.receiptEvidence.path")
        if file_sha256(receipt_path).lower() != binding["fileSha256"].lower():
            raise DistributionError(f"{field} public receipt file SHA-256 mismatch")
        receipt_evidence = load_public_execution_evidence(receipt_path)
        if canonical_json_sha256(receipt_evidence).lower() != binding["canonicalJsonSha256"].lower():
            raise DistributionError(f"{field} public receipt canonical digest mismatch")
        public_receipt = public_evidence_as_safe_receipt(receipt_evidence)
        expected_transaction = {
            "to": outflow["tokenProxy"],
            "value": "0",
            "data": transfer_data(outflow["recipient"], int(outflow["amountRaw"])),
            "operation": 0,
            "safeTxGas": "0",
            "baseGas": "0",
            "gasPrice": "0",
            "gasToken": ZERO_ADDRESS,
            "refundReceiver": ZERO_ADDRESS,
            "nonce": str(outflow["safeNonce"]),
        }
        if (
            public_receipt["safe"].lower() != outflow["sourceSafe"].lower()
            or int(public_receipt["nonce"]) != int(outflow["safeNonce"])
            or _canonical_safe_transaction(public_receipt["transaction"])
            != _canonical_safe_transaction(expected_transaction)
        ):
            raise DistributionError(f"{field} Safe/source/calldata differs from the declared separate outflow")
        for key in ("safeTxHash", "transactionHash", "blockNumber"):
            if str(public_receipt[key]).lower() != str(binding[key]).lower():
                raise DistributionError(f"{field} public receipt differs from binding.{key}")
        if receipt_evidence["rawReceipt"]["blockHash"].lower() != binding["blockHash"].lower():
            raise DistributionError(f"{field} public receipt blockHash differs from binding")
        expected_events = [
            (
                outflow["sourceSafe"].lower(),
                outflow["recipient"].lower(),
                int(outflow["amountRaw"]),
            )
        ]
        actual_events = [
            (source.lower(), destination.lower(), amount)
            for source, destination, amount in _decode_transfer_logs(
                public_receipt, outflow["tokenProxy"]
            )
        ]
        if actual_events != expected_events:
            raise DistributionError(f"{field} exact Transfer event mismatch")
        safe_tx_key = public_receipt["safeTxHash"].lower()
        transaction_key = public_receipt["transactionHash"].lower()
        nonce_key = (public_receipt["safe"].lower(), int(public_receipt["nonce"]))
        if safe_tx_key in seen_safe_tx_hashes or transaction_key in seen_transaction_hashes or nonce_key in seen_safe_nonces:
            raise DistributionError("source outflow reuses SafeTxHash, chain transaction, or Safe nonce")
        seen_safe_tx_hashes.add(safe_tx_key)
        seen_transaction_hashes.add(transaction_key)
        seen_safe_nonces.add(nonce_key)
    return value


def _manifest_state_entry(document: dict[str, Any], network: str, state_path: str | Path | None = None) -> dict[str, Any] | None:
    state = load_execution_state(network, state_path)
    if state is None:
        return None
    matches = [entry for entry in state["manifests"] if entry["manifestHash"].lower() == str(document.get("manifestHash", "")).lower()]
    if matches:
        return matches[0]
    payload_digest = distribution_payload_sha256(document).lower()
    payload_matches = [
        entry for entry in state["manifests"]
        if entry["distributionPayloadSha256"].lower() == payload_digest
    ]
    if payload_matches:
        return payload_matches[0]
    replay_digest = economic_replay_sha256(document).lower()
    replay_matches = [
        entry for entry in state["manifests"]
        if entry["economicReplayFingerprint"]["sha256"].lower() == replay_digest
    ]
    return replay_matches[0] if replay_matches else None


def _economic_scope(document: dict[str, Any]) -> tuple[str, str, str, str]:
    """Return the allocation identity that must be registered before any execution tooling runs."""
    return (
        str(document.get("network", "")),
        str(_int(document.get("chainId"), "chainId")),
        str(document.get("sourceSafe", "")).lower(),
        str(document.get("tokenProxy", "")).lower(),
    )


def _manifest_scope_collision(
    document: dict[str, Any],
    network: str,
    state_path: str | Path | None = None,
) -> dict[str, Any] | None:
    """Find a registered manifest for the same allocation, including partial/divergent payloads.

    Whole-manifest fingerprints alone cannot detect replaying only a subset of an
    executed distribution (or changing an amount by one unit).  The execution
    state is therefore the allowlist: a new payload in an already registered
    allocation scope must first be added to that immutable lifecycle document.
    """
    state = load_execution_state(network, state_path)
    if state is None:
        return None
    scope = _economic_scope(document)
    for entry in state["manifests"]:
        registered_path = _artifact_path(
            entry["manifestPath"], "execution state registered manifest path"
        )
        registered_manifest = _load_json_file(
            registered_path, "execution state registered manifest"
        )
        if _economic_scope(registered_manifest) == scope:
            return entry
    return None


def _require_manifest_lifecycle(
    document: dict[str, Any],
    network: str,
    *,
    action: str,
    state_path: str | Path | None = None,
) -> dict[str, Any] | None:
    entry = _manifest_state_entry(document, network, state_path)
    if entry is not None and entry["manifestHash"].lower() != str(document.get("manifestHash", "")).lower():
        raise DistributionError(
            f"holder-distribution economic payload is already registered as {entry['state']} "
            f"under {entry['manifestHash']}; metadata refreeze/replay is forbidden"
        )
    if entry is None:
        scope_entry = _manifest_scope_collision(document, network, state_path)
        if scope_entry is not None:
            raise DistributionError(
                "holder-distribution allocation scope is already registered as "
                f"{scope_entry['state']} under {scope_entry['manifestHash']}; "
                "unregistered divergent or partial economic replay is forbidden"
            )
    if entry is not None and entry["state"] == "SUPERSEDED":
        raise DistributionError(
            f"holder-distribution manifest is SUPERSEDED by {entry['supersededBy']}; {action} is forbidden"
        )
    if action == "package regeneration" and entry is not None and entry["state"] == "EXECUTED":
        raise DistributionError("holder-distribution manifest is already EXECUTED; package regeneration is forbidden")
    if action == "receipt verification" and entry is None:
        raise DistributionError("receipt verification requires a frozen execution-state entry")
    return entry


def manifest_hash(document: dict[str, Any]) -> str:
    frozen = {key: value for key, value in document.items() if key != "manifestHash"}
    encoded = json.dumps(frozen, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def distribution_payload_sha256(document: dict[str, Any]) -> str:
    """Hash only execution-relevant economics so metadata refreezes cannot replay a lifecycle entry."""
    payload = {
        "network": document.get("network"),
        "chainId": str(_int(document.get("chainId"), "chainId")),
        "sourceAllocationId": document.get("sourceAllocationId"),
        "sourceSafe": str(document.get("sourceSafe", "")).lower(),
        "tokenProxy": str(document.get("tokenProxy", "")).lower(),
        "records": [
            {
                "destinationAddress": str(record.get("destinationAddress", "")).lower(),
                "v2RawAmount": str(_int(record.get("v2RawAmount"), "record v2RawAmount")),
                "batch": str(_int(record.get("batch"), "record batch")),
                "indexInBatch": str(_int(record.get("indexInBatch"), "record indexInBatch")),
            }
            for record in document.get("records", []) if isinstance(record, dict)
        ],
    }
    return canonical_json_sha256(payload)


def economic_replay_sha256(document: dict[str, Any]) -> str:
    """Hash normalized transfer economics independently of record order and batch layout."""
    transfers = [
        {
            "destinationAddress": str(record.get("destinationAddress", "")).lower(),
            "v2RawAmount": str(_int(record.get("v2RawAmount"), "record v2RawAmount")),
        }
        for record in document.get("records", [])
        if isinstance(record, dict)
    ]
    transfers.sort(key=lambda item: (item["destinationAddress"], int(item["v2RawAmount"])))
    payload = {
        "version": ECONOMIC_REPLAY_FINGERPRINT_VERSION,
        "network": document.get("network"),
        "chainId": str(_int(document.get("chainId"), "chainId")),
        "sourceAllocationId": document.get("sourceAllocationId"),
        "sourceSafe": str(document.get("sourceSafe", "")).lower(),
        "tokenProxy": str(document.get("tokenProxy", "")).lower(),
        "transfers": transfers,
    }
    return canonical_json_sha256(payload)


def economic_replay_fingerprint(document: dict[str, Any]) -> dict[str, str]:
    return {
        "version": ECONOMIC_REPLAY_FINGERPRINT_VERSION,
        "sha256": economic_replay_sha256(document),
    }


def _forbidden_for_network(network: str) -> set[str]:
    forbidden: set[str] = set()
    paths = [
        ROOT / "artifacts" / "deployments" / network / "deployment.json",
        ROOT / "artifacts" / network / "infrastructure" / "timelock.json",
        ROOT / "artifacts" / network / "migration" / "vault.json",
    ]
    for path in paths:
        if path.is_file():
            value = json.loads(path.read_text(encoding="utf-8"))
            for key in ("proxy", "token", "timelock", "address"):
                candidate = value.get(key)
                if isinstance(candidate, str) and ADDRESS_RE.fullmatch(candidate):
                    forbidden.add(candidate.lower())
    policies = [
        ROOT / "config" / f"{network}.dex-policy.json",
        ROOT / "artifacts" / network / "rc3b" / "pre-market" / "dex-policy.runtime.json",
    ]
    for policy in policies:
        if policy.is_file():
            value = json.loads(policy.read_text(encoding="utf-8"))
            for group in ("factories", "infrastructure", "pools", "routers"):
                for item in value.get(group, []):
                    candidate = item.get("address") if isinstance(item, dict) else None
                    if isinstance(candidate, str) and ADDRESS_RE.fullmatch(candidate):
                        forbidden.add(candidate.lower())
    return forbidden


def validate_manifest(document: dict[str, Any], *, forbidden: set[str] | None = None) -> list[dict[str, Any]]:
    if set(document) != TOP_FIELDS:
        raise DistributionError(f"manifest fields mismatch; missing={sorted(TOP_FIELDS-set(document))}, extra={sorted(set(document)-TOP_FIELDS)}")
    if not isinstance(document["manifestHash"], str) or document["manifestHash"].lower() != manifest_hash(document).lower():
        raise DistributionError("manifestHash mismatch (manifest was changed after freeze)")
    if not isinstance(document["manifestVersion"], str) or not document["manifestVersion"].strip():
        raise DistributionError("manifestVersion is required")
    if document["network"] not in {"sepolia", "mainnet"}:
        raise DistributionError("network must be sepolia or mainnet")
    expected_chain = 11_155_111 if document["network"] == "sepolia" else 1
    if _int(document["chainId"], "chainId") != expected_chain:
        raise DistributionError("network/chainId mismatch")
    _int(document["snapshotBlock"], "snapshotBlock")
    _hash(document["snapshotBlockHash"], "snapshotBlockHash")
    source = _address(document["sourceSafe"], "sourceSafe")
    token = _address(document["tokenProxy"], "tokenProxy")
    if document["sourceAllocationId"] not in ALLOCATION_TO_SAFE_PURPOSE:
        raise DistributionError("sourceAllocationId is not one of the nine canonical allocations")
    if document["conversionRule"] != "v2RawAmount = v1RawAmount * 1000000 (12->18 decimals)":
        raise DistributionError("conversionRule is not the canonical exact 12->18 rule")
    limit = _int(document["batchSizeLimit"], "batchSizeLimit")
    if limit < 1 or limit > MAX_RECIPIENTS_PER_BATCH:
        raise DistributionError("batchSizeLimit must be between 1 and 20")
    records = document["records"]
    if not isinstance(records, list) or not records:
        raise DistributionError("records must be a non-empty array")
    if _int(document["recipientCount"], "recipientCount") != len(records):
        raise DistributionError("recipientCount does not equal records length")
    forbidden_addresses = {value.lower() for value in (forbidden or set())} | {source.lower(), token.lower()}
    seen_holders: set[str] = set()
    seen_legacy: set[str] = set()
    seen_destinations: set[str] = set()
    batches: dict[int, list[int]] = {}
    total = 0
    for position, record in enumerate(records):
        if not isinstance(record, dict) or set(record) != RECORD_FIELDS:
            raise DistributionError(f"record {position} fields mismatch")
        holder = record["holderId"]
        if not isinstance(holder, str) or not holder.strip() or holder in seen_holders:
            raise DistributionError(f"record {position} holderId is empty or duplicate")
        legacy = _address(record["legacyV1Address"], f"record {position} legacyV1Address")
        destination = _address(record["destinationAddress"], f"record {position} destinationAddress")
        if legacy.lower() in seen_legacy:
            raise DistributionError("duplicate legacyV1Address; pre-aggregate only with explicit owner review")
        if destination.lower() in seen_destinations:
            raise DistributionError("duplicate destinationAddress; pre-aggregate only with explicit owner review")
        if destination.lower() in forbidden_addresses:
            raise DistributionError(f"record {position} destinationAddress is forbidden")
        if record["sourceAllocationId"] != document["sourceAllocationId"] or str(record["sourceSafe"]).lower() != source.lower():
            raise DistributionError(f"record {position} source binding differs from manifest")
        v1 = _int(record["v1RawAmount"], f"record {position} v1RawAmount")
        v2 = _int(record["v2RawAmount"], f"record {position} v2RawAmount")
        if v1 <= 0 or v2 != v1 * 1_000_000:
            raise DistributionError(f"record {position} violates exact conversion")
        override = record["addressOverride"]
        if not isinstance(override, bool):
            raise DistributionError(f"record {position} addressOverride must be boolean")
        proof = _hash(record["addressOverrideProofHash"], f"record {position} addressOverrideProofHash")
        if override:
            if destination.lower() == legacy.lower() or proof.lower() in {ZERO_HASH, "sha256:" + "0" * 64}:
                raise DistributionError(f"record {position} override requires alternate address and signed proof hash")
        elif destination.lower() != legacy.lower() or proof.lower() not in {ZERO_HASH, "sha256:" + "0" * 64}:
            raise DistributionError(f"record {position} default destination/proof mismatch")
        if not isinstance(record["proofType"], str) or not record["proofType"].strip():
            raise DistributionError(f"record {position} proofType is required")
        if record["status"] != "PLANNED":
            raise DistributionError(f"record {position} status must be PLANNED before execution")
        batch = _int(record["batch"], f"record {position} batch")
        index = _int(record["indexInBatch"], f"record {position} indexInBatch")
        if batch < 1 or index < 1:
            raise DistributionError("batch and indexInBatch are one-based")
        batches.setdefault(batch, []).append(index)
        seen_holders.add(holder)
        seen_legacy.add(legacy.lower())
        seen_destinations.add(destination.lower())
        total += v2
    expected_batches = list(range(1, len(batches) + 1))
    if sorted(batches) != expected_batches:
        raise DistributionError("batch numbers must be contiguous from 1")
    for batch, indexes in batches.items():
        if len(indexes) > limit or indexes != list(range(1, len(indexes) + 1)):
            raise DistributionError(f"batch {batch} order/size is invalid")
    if _int(document["totalAmountRaw"], "totalAmountRaw") != total:
        raise DistributionError("totalAmountRaw does not equal record sum")
    if not isinstance(document["ownerApprovalReference"], str) or not document["ownerApprovalReference"].strip():
        raise DistributionError("ownerApprovalReference is required")
    return records


def grouped_records(document: dict[str, Any]) -> list[list[dict[str, Any]]]:
    records = validate_manifest(document, forbidden=_forbidden_for_network(document["network"]))
    batches: dict[int, list[dict[str, Any]]] = {}
    for record in records:
        batches.setdefault(int(record["batch"]), []).append(record)
    return [batches[index] for index in sorted(batches)]


def transfer_data(destination: str, amount: int) -> str:
    return TRANSFER_SELECTOR + destination[2:].lower().rjust(64, "0") + hex(amount)[2:].rjust(64, "0")


def _operational_preflight(
    document: dict[str, Any],
    network: str,
    *,
    require_unspent_balance: bool = True,
) -> tuple[str, int, dict[str, Any], dict[str, Any]]:
    validate_manifest(document, forbidden=_forbidden_for_network(network))
    if document["network"] != network:
        raise DistributionError("CLI network differs from manifest")
    if any(word in document["ownerApprovalReference"].upper() for word in ("EXAMPLE", "PLACEHOLDER", "TBD", "UNAPPROVED")):
        raise DistributionError("ownerApprovalReference is not production/testnet execution approval")
    deployment = rc3.default_deployment(network)
    safes = rc3.default_safes(network)
    token = rc3.token_address(deployment)
    if token.lower() != document["tokenProxy"].lower():
        raise DistributionError("manifest tokenProxy differs from canonical deployment")
    expected_safe = rc3.safe_by_purpose(safes, ALLOCATION_TO_SAFE_PURPOSE[document["sourceAllocationId"]])
    if expected_safe.lower() != document["sourceSafe"].lower():
        raise DistributionError("sourceAllocationId/sourceSafe does not match canonical Safe topology")
    rpc = rc3.rpc_url(network)
    chain = _int(rc3.run(["cast", "chain-id", "--rpc-url", rpc]), "RPC chain ID")
    if chain != int(document["chainId"]):
        raise DistributionError("RPC chain differs from manifest")
    balance = _int(rc3.cast_call(rpc, token, "balanceOf(address)(uint256)", document["sourceSafe"]), "source balance")
    if require_unspent_balance and balance < int(document["totalAmountRaw"]):
        raise DistributionError("source Safe has insufficient BINI balance")
    return rpc, balance, deployment, safes


def build_plan(document: dict[str, Any]) -> dict[str, Any]:
    batches = grouped_records(document)
    return {
        "schemaVersion": "1.0", "mode": "PLAN", "network": document["network"],
        "chainId": document["chainId"], "manifestHash": document["manifestHash"],
        "sourceAllocationId": document["sourceAllocationId"], "sourceSafe": document["sourceSafe"],
        "tokenProxy": document["tokenProxy"], "recipientCount": len(document["records"]),
        "totalAmountRaw": document["totalAmountRaw"],
        "batches": [
            {"batchNumber": index, "recordRange": [batch[0]["holderId"], batch[-1]["holderId"]],
             "recipientCount": len(batch), "amountRaw": str(sum(int(r["v2RawAmount"]) for r in batch)),
             "calls": [{"to": document["tokenProxy"], "value": "0", "operation": "CALL",
                        "function": "transfer(address,uint256)", "destination": r["destinationAddress"],
                        "amountRaw": r["v2RawAmount"], "data": transfer_data(r["destinationAddress"], int(r["v2RawAmount"]))}
                       for r in batch]}
            for index, batch in enumerate(batches, 1)
        ],
        "broadcast": "DISABLED_SEPARATE_SAFE_REVIEW_REQUIRED",
    }


def command_validate(args: argparse.Namespace) -> None:
    document = load_manifest(args.manifest)
    validate_manifest(document, forbidden=_forbidden_for_network(document["network"]))
    _require_manifest_lifecycle(document, document["network"], action="validation for execution")
    print(json.dumps({"status": "VALID", "manifestHash": document["manifestHash"], "recipientCount": len(document["records"]), "totalAmountRaw": document["totalAmountRaw"]}, indent=2))


def command_plan(args: argparse.Namespace) -> None:
    if args.mode != "PLAN":
        raise DistributionError("holder-distribution plan supports only --mode PLAN")
    document = load_manifest(args.manifest)
    if document.get("network") != args.network:
        raise DistributionError("CLI network differs from manifest")
    _require_manifest_lifecycle(document, args.network, action="execution planning")
    print(json.dumps(build_plan(document), indent=2, sort_keys=True))


def command_simulate(args: argparse.Namespace) -> None:
    if args.network != "sepolia":
        raise DistributionError("holder distribution simulation is Sepolia-only")
    document = load_manifest(args.manifest)
    _require_manifest_lifecycle(document, args.network, action="simulation")
    rpc, balance, _, _ = _operational_preflight(document, args.network)
    plan = build_plan(document)
    estimates = []
    for batch in plan["batches"]:
        gas = 0
        for call in batch["calls"]:
            estimate = rc3.run(["cast", "estimate", document["tokenProxy"], call["data"], "--from", document["sourceSafe"], "--rpc-url", rpc])
            gas += _int(estimate, "gas estimate")
        estimates.append({"batchNumber": batch["batchNumber"], "directCallGasEstimate": gas, "safeTransactionBytes": sum((len(c["data"])-2)//2 + 85 for c in batch["calls"])})
    print(json.dumps({"status": "SIMULATED", "manifestHash": document["manifestHash"], "sourceBalanceRaw": str(balance), "estimates": estimates, "warning": "Each Safe batch still requires separate eth_estimateGas after signatures."}, indent=2))


def _packages(document: dict[str, Any], safes: dict[str, Any]) -> list[dict[str, Any]]:
    multisend = {"address": safes["multiSend"], "runtimeCodeHash": safes["multiSendRuntimeCodeHash"]}
    packages = []
    for batch_number, records in enumerate(grouped_records(document), 1):
        calls = [rc3.safe_call(document["tokenProxy"], transfer_data(r["destinationAddress"], int(r["v2RawAmount"])), method={"name": "transfer", "payable": False, "inputs": [{"name": "to", "type": "address", "internalType": "address"}, {"name": "amount", "type": "uint256", "internalType": "uint256"}]}, inputs={"to": r["destinationAddress"], "amount": r["v2RawAmount"]}) for r in records]
        packages.append(rc3.safe_builder(int(document["chainId"]), document["sourceSafe"], f"BINI V2 direct holder distribution {document['manifestVersion']} batch {batch_number}", calls, multisend=multisend if len(calls) > 1 else None))
    return packages


def _outer_executor_from_package(package: dict[str, Any], safes: dict[str, Any]) -> dict[str, Any]:
    transactions = package.get("transactions", [])
    if len(transactions) == 1:
        return {"kind": "DIRECT_CALL", "address": transactions[0]["to"], "runtimeCodeHash": None, "operation": 0}
    if len(transactions) < 1:
        raise DistributionError("holder-distribution package contains no transactions")
    policy = package.get("rc3")
    if not isinstance(policy, dict):
        raise DistributionError("holder-distribution package is missing explicit outer executor policy")
    address = _address(policy.get("multiSend"), "package outer executor")
    runtime_hash = _hash(policy.get("multiSendRuntimeCodeHash"), "package outer executor runtime hash")
    if address.lower() == str(safes.get("multiSend", "")).lower():
        kind = "MULTISEND"
        if runtime_hash.lower() != str(safes.get("multiSendRuntimeCodeHash", "")).lower():
            raise DistributionError("package MultiSend runtime hash differs from Safe topology")
    elif address.lower() == MULTISEND_CALL_ONLY.lower():
        kind = "MULTISEND_CALL_ONLY"
        if runtime_hash.lower() != MULTISEND_CALL_ONLY_RUNTIME_CODE_HASH.lower():
            raise DistributionError("package MultiSendCallOnly runtime hash differs from the pinned Safe v1.4.1 hash")
    else:
        raise DistributionError("package outer executor is neither canonical MultiSend nor pinned MultiSendCallOnly")
    return {"kind": kind, "address": address, "runtimeCodeHash": runtime_hash, "operation": 1}


def _normalize_with_outer_executor(package: dict[str, Any], nonce: int, executor: dict[str, Any]) -> dict[str, Any]:
    _validate_outer_executor(executor, "executed outer executor")
    frozen = copy.deepcopy(package)
    if executor["kind"] == "DIRECT_CALL":
        if len(frozen.get("transactions", [])) != 1 or frozen["transactions"][0]["to"].lower() != executor["address"].lower():
            raise DistributionError("frozen direct-call package differs from outer executor policy")
        return rc3.normalize_safe_transaction(frozen, nonce)
    if len(frozen.get("transactions", [])) < 2:
        raise DistributionError("frozen holder-distribution batch is not a multi-transaction package")
    policy = frozen.get("rc3")
    if not isinstance(policy, dict):
        raise DistributionError("frozen holder-distribution package has no rc3 outer executor policy")
    policy["multiSend"] = executor["address"]
    policy["multiSendRuntimeCodeHash"] = executor["runtimeCodeHash"]
    normalized = rc3.normalize_safe_transaction(frozen, nonce)
    if int(normalized["operation"]) != int(executor["operation"]):
        raise DistributionError("normalized Safe operation differs from frozen outer executor policy")
    return normalized


def _verify_frozen_file(path_value: str, file_digest: str, canonical_digest: str, field: str) -> tuple[Path, dict[str, Any]]:
    path = _artifact_path(path_value, field)
    if file_sha256(path).lower() != _hash(file_digest, f"{field}.fileSha256").lower():
        raise DistributionError(f"{field} file SHA-256 mismatch")
    value = _load_json_file(path, field)
    if canonical_json_sha256(value).lower() != _hash(canonical_digest, f"{field}.canonicalJsonSha256").lower():
        raise DistributionError(f"{field} canonical JSON digest mismatch")
    return path, value


def load_frozen_execution(
    document: dict[str, Any],
    network: str,
    safes: dict[str, Any],
    *,
    state_path: str | Path | None = None,
) -> dict[str, Any]:
    entry = _require_manifest_lifecycle(
        document, network, action="receipt verification", state_path=state_path
    )
    assert entry is not None
    manifest_path = _artifact_path(entry["manifestPath"], "frozen manifest path")
    if file_sha256(manifest_path).lower() != entry["manifestFileSha256"].lower():
        raise DistributionError("frozen manifest file SHA-256 mismatch")
    frozen_manifest = _load_json_file(manifest_path, "frozen manifest")
    if frozen_manifest != document:
        raise DistributionError("requested manifest differs from the frozen execution-state manifest")
    if manifest_hash(frozen_manifest).lower() != entry["manifestHash"].lower():
        raise DistributionError("frozen manifest canonical digest mismatch")
    if distribution_payload_sha256(frozen_manifest).lower() != entry["distributionPayloadSha256"].lower():
        raise DistributionError("frozen manifest economic payload digest mismatch")
    if economic_replay_fingerprint(frozen_manifest) != entry["economicReplayFingerprint"]:
        raise DistributionError("frozen manifest economic replay fingerprint mismatch")

    state = load_execution_state(network, state_path)
    assert state is not None
    resolved_state_path = _resolve_execution_state_path(network, state_path).resolve()
    try:
        state_relative_path = str(resolved_state_path.relative_to(ROOT.resolve()))
    except ValueError as exc:
        raise DistributionError("holder-distribution execution state must be inside the repository") from exc

    _, preflight = _verify_frozen_file(
        entry["preflight"]["path"],
        entry["preflight"]["fileSha256"],
        entry["preflight"]["canonicalJsonSha256"],
        "frozen preflight",
    )
    if str(preflight.get("manifestHash", "")).lower() != entry["manifestHash"].lower():
        raise DistributionError("preflight manifestHash differs from frozen execution state")
    if preflight.get("sourceCommit") != entry["sourceCommit"]:
        raise DistributionError("preflight sourceCommit differs from frozen execution state")
    starting_nonce = _int(preflight.get("startingSafeNonce"), "preflight startingSafeNonce")
    if starting_nonce != int(entry["preflight"]["startingSafeNonce"]):
        raise DistributionError("preflight startingSafeNonce differs from frozen execution state")
    if str(preflight.get("sourceSafe", "")).lower() != document["sourceSafe"].lower():
        raise DistributionError("preflight sourceSafe differs from manifest")
    if str(preflight.get("tokenProxy", "")).lower() != document["tokenProxy"].lower():
        raise DistributionError("preflight tokenProxy differs from manifest")

    expected_packages = _packages(document, safes)
    preflight_packages = preflight.get("packages")
    if not isinstance(preflight_packages, list) or len(preflight_packages) != len(entry["packages"]):
        raise DistributionError("preflight package count differs from frozen execution state")
    if len(expected_packages) != len(entry["packages"]):
        raise DistributionError("frozen package count differs from manifest batches")
    packages: list[dict[str, Any]] = []
    receipt_evidence_documents: list[dict[str, Any] | None] = []
    for index, (binding, preflight_binding, expected_package) in enumerate(
        zip(entry["packages"], preflight_packages, expected_packages), 1
    ):
        _validate_outer_executor(
            binding["plannedOuterExecutor"],
            f"batch {index} planned outer executor",
            safes=safes,
        )
        if binding["executedOuterExecutor"] is not None:
            _validate_outer_executor(
                binding["executedOuterExecutor"],
                f"batch {index} executed outer executor",
                safes=safes,
            )
        if not isinstance(preflight_binding, dict) or any(
            preflight_binding.get(key) != expected
            for key, expected in {
                "batchNumber": index,
                "expectedSafeNonce": starting_nonce + index - 1,
                "package": binding["path"],
            }.items()
        ):
            raise DistributionError(f"batch {index} preflight package/nonce binding mismatch")
        optional_bindings = {
            "packageFileSha256": binding["fileSha256"],
            "packageCanonicalJsonSha256": binding["canonicalJsonSha256"],
            "plannedOuterExecutor": binding["plannedOuterExecutor"],
        }
        if any(key in preflight_binding and preflight_binding[key] != expected for key, expected in optional_bindings.items()):
            raise DistributionError(f"batch {index} preflight package digest/executor binding mismatch")
        _, package = _verify_frozen_file(
            binding["path"], binding["fileSha256"], binding["canonicalJsonSha256"], f"batch {index} package"
        )
        if package.get("transactions") != expected_package.get("transactions"):
            raise DistributionError(f"batch {index} frozen package inner transactions differ from manifest")
        planned_executor = _outer_executor_from_package(package, safes)
        if planned_executor != binding["plannedOuterExecutor"]:
            raise DistributionError(f"batch {index} planned outer executor differs from frozen package")
        packages.append(package)
        receipt_binding = binding["receiptEvidence"]
        if receipt_binding is None:
            receipt_evidence_documents.append(None)
        else:
            receipt_path = _artifact_path(
                receipt_binding["path"], f"batch {index} public receipt evidence"
            )
            receipt_evidence_documents.append(load_public_execution_evidence(receipt_path))
    source_outflows = []
    for index, outflow in enumerate(state["sourceOutflows"]):
        receipt_path = _artifact_path(
            outflow["receiptEvidence"]["path"],
            f"source outflow {index + 1} public receipt evidence",
        )
        source_outflows.append(
            {"binding": outflow, "evidence": load_public_execution_evidence(receipt_path)}
        )
    return {
        "entry": entry,
        "preflight": preflight,
        "packages": packages,
        "receiptEvidenceDocuments": receipt_evidence_documents,
        "sourceOutflows": source_outflows,
        "stateFileSha256": file_sha256(resolved_state_path),
        "stateObservedAt": state["observedAt"],
        "statePath": state_relative_path,
    }


def command_safe_proposals(args: argparse.Namespace) -> None:
    manifest_path = Path(args.manifest)
    if not manifest_path.is_absolute():
        manifest_path = ROOT / manifest_path
    _reject_symlink_components(manifest_path, "distribution manifest")
    manifest_path = manifest_path.resolve()
    _reject_private_artifact_path(manifest_path, "distribution manifest")
    try:
        manifest_relative = str(manifest_path.relative_to(ROOT.resolve()))
    except ValueError as exc:
        raise DistributionError("distribution manifest must be inside the repository before package generation") from exc
    rc3.run(["git", "ls-files", "--error-unmatch", "--", manifest_relative])
    document = load_manifest(args.manifest)
    _require_manifest_lifecycle(document, args.network, action="package regeneration")
    rpc, balance, deployment, safes = _operational_preflight(document, args.network)
    source_commit = rc3.run(["git", "rev-parse", "HEAD"])
    protected_commit = os.environ.get("BINI_DIRECT_DISTRIBUTION_PROTECTED_COMMIT", "")
    if protected_commit != source_commit:
        raise DistributionError("BINI_DIRECT_DISTRIBUTION_PROTECTED_COMMIT must equal the reviewed HEAD")
    if rc3.run(["git", "status", "--porcelain", "--untracked-files=no"]):
        raise DistributionError("source tree must be clean before Safe package generation")
    nonce = _int(rc3.cast_call(rpc, document["sourceSafe"], "nonce()(uint256)"), "Safe nonce")
    packages = _packages(document, safes)
    short = document["manifestHash"].split(":", 1)[1][:12]
    directory = ROOT / "artifacts" / args.network / "holder-distribution" / short
    directory.mkdir(parents=True, exist_ok=True)
    receipts_directory = directory / "receipts"
    if receipts_directory.exists() and any(receipts_directory.glob("*.json")):
        raise DistributionError("one or more manifest batches are already receipted; verify/recover instead of regenerating")
    outputs = []
    for index, package in enumerate(packages, 1):
        path = directory / f"batch-{index:03d}-safe-package.json"
        if path.exists():
            if json.loads(path.read_text()) != package:
                raise DistributionError(f"refusing to overwrite existing batch package: {path}")
        else:
            path.write_text(json.dumps(package, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        outputs.append({
            "batchNumber": index,
            "expectedSafeNonce": nonce + index - 1,
            "package": str(path.relative_to(ROOT)),
            "packageFileSha256": file_sha256(path),
            "packageCanonicalJsonSha256": canonical_json_sha256(package),
            "plannedOuterExecutor": _outer_executor_from_package(package, safes),
        })
    recipient_balances = [{"holderId": record["holderId"], "destinationAddress": record["destinationAddress"], "balanceRaw": rc3.cast_call(rpc, document["tokenProxy"], "balanceOf(address)(uint256)", record["destinationAddress"])} for record in document["records"]]
    preflight = {
        "schemaVersion": "2.0", "network": args.network, "manifestHash": document["manifestHash"],
        "manifestPath": manifest_relative, "manifestFileSha256": file_sha256(manifest_path),
        "sourceCommit": source_commit, "sourceTreeClean": True, "sourceSafe": document["sourceSafe"],
        "sourceBalanceRaw": str(balance), "startingSafeNonce": nonce, "tokenProxy": document["tokenProxy"],
        "implementation": deployment["implementation"],
        "totalSupplyRaw": rc3.cast_call(rpc, document["tokenProxy"], "totalSupply()(uint256)"),
        "marketOpen": rc3.cast_call(rpc, document["tokenProxy"], "marketOpen()(bool)"),
        "paused": rc3.cast_call(rpc, document["tokenProxy"], "paused()(bool)"),
        "recipientBalances": recipient_balances, "packages": outputs,
        "packageSetCanonicalJsonSha256": canonical_json_sha256(outputs),
        "mainnetExecution": "DISABLED_UNTIL_ALL_RELEASE_GATES_AND_EXPLICIT_OWNER_AUTHORIZATION",
    }
    path = directory / "preflight.json"
    if path.exists() and json.loads(path.read_text()) != preflight:
        raise DistributionError("Safe nonce/source state drifted; review existing proposal set before regeneration")
    if not path.exists():
        path.write_text(json.dumps(preflight, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(path)


def _decode_transfer_logs(receipt: dict[str, Any], token: str) -> list[tuple[str, str, int]]:
    transfers = []
    for log in receipt.get("rawReceipt", {}).get("logs", []):
        topics = log.get("topics", []) if isinstance(log, dict) else []
        if str(log.get("address", "")).lower() == token.lower() and len(topics) == 3 and str(topics[0]).lower() == TRANSFER_TOPIC:
            transfers.append(("0x" + str(topics[1])[-40:], "0x" + str(topics[2])[-40:], int(str(log.get("data", "0x0")), 16)))
    return transfers


def _call_at(rpc: str, token: str, signature: str, args: list[str], block: int) -> str:
    output = rc3.run(["cast", "call", "--json", token, signature, *args, "--block", str(block), "--rpc-url", rpc])
    try:
        value = json.loads(output)
    except json.JSONDecodeError:
        return output.strip()
    if isinstance(value, list) and len(value) == 1:
        return str(value[0]).lower() if isinstance(value[0], bool) else str(value[0])
    raise DistributionError(f"unexpected historical call result for {signature}")


def _balance_at(rpc: str, token: str, account: str, block: int) -> int:
    return _int(_call_at(rpc, token, "balanceOf(address)(uint256)", [account], block), "historical balance")


def _distribution_invariants(
    rpc: str,
    document: dict[str, Any],
    safes: dict[str, Any],
    block: int,
    *,
    timelock: str | None = None,
) -> dict[str, Any]:
    token = document["tokenProxy"]
    timelock = timelock or rc3.default_timelock(document["network"])["address"]
    security = rc3.safe_by_purpose(safes, "SECURITY_SAFE")
    roles = {
        "DEFAULT_ADMIN_ROLE": (ZERO_HASH, timelock),
        "UPGRADER_ROLE": (rc3.run(["cast", "keccak", "UPGRADER_ROLE"]), timelock),
        "UNPAUSER_ROLE": (rc3.run(["cast", "keccak", "UNPAUSER_ROLE"]), timelock),
        "MARKET_MANAGER_ROLE": (rc3.run(["cast", "keccak", "MARKET_MANAGER_ROLE"]), timelock),
        "PAUSER_ROLE": (rc3.run(["cast", "keccak", "PAUSER_ROLE"]), security),
    }
    implementation = rc3.run(["cast", "storage", token, "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc", "--block", str(block), "--rpc-url", rpc])
    return {
        "totalSupplyRaw": _call_at(rpc, token, "totalSupply()(uint256)", [], block),
        "marketOpen": _call_at(rpc, token, "marketOpen()(bool)", [], block),
        "paused": _call_at(rpc, token, "paused()(bool)", [], block),
        "implementationSlot": implementation,
        "roleBindings": {
            name: {
                "role": role,
                "account": account,
                "hasRole": _call_at(
                    rpc, token, "hasRole(bytes32,address)(bool)", [role, account], block
                ),
            }
            for name, (role, account) in roles.items()
        },
    }


def verify_receipts(
    document: dict[str, Any],
    receipts: list[dict[str, Any]],
    network: str,
    rpc: str,
    safes: dict[str, Any],
    frozen: dict[str, Any],
) -> dict[str, Any]:
    entry = frozen["entry"]
    packages = frozen["packages"]
    if len(receipts) != len(packages):
        raise DistributionError("partial execution: exactly one receipt per manifest batch is required")
    frozen_public_evidence = frozen.get(
        "receiptEvidenceDocuments", [None] * len(packages)
    )
    if len(frozen_public_evidence) != len(packages):
        raise DistributionError("frozen public receipt evidence count differs from packages")
    normalized_receipts: list[dict[str, Any]] = []
    public_evidence_documents: list[dict[str, Any] | None] = []
    for index, (receipt_input, expected_public_evidence) in enumerate(
        zip(receipts, frozen_public_evidence), 1
    ):
        if receipt_input.get("evidenceType") == "SAFE_EXECUTION_PUBLIC_EVIDENCE":
            public_evidence = validate_public_execution_evidence(receipt_input)
            if expected_public_evidence is None or public_evidence != expected_public_evidence:
                raise DistributionError(
                    f"batch {index} receipt input differs from frozen public evidence"
                )
            normalized_receipts.append(public_evidence_as_safe_receipt(public_evidence))
            public_evidence_documents.append(public_evidence)
        else:
            if expected_public_evidence is not None:
                raise DistributionError(
                    f"batch {index} requires the frozen public receipt evidence wrapper"
                )
            normalized_receipts.append(receipt_input)
            public_evidence_documents.append(None)
    receipts = normalized_receipts
    receipt_hashes = [str(receipt.get("transactionHash", "")).lower() for receipt in receipts]
    if len(set(receipt_hashes)) != len(receipt_hashes):
        raise DistributionError("execution receipt reused")
    receipt_nonces = [_int(receipt.get("nonce"), f"receipt {index} nonce") for index, receipt in enumerate(receipts, 1)]
    expected_nonces = [int(binding["expectedSafeNonce"]) for binding in entry["packages"]]
    if receipt_nonces != expected_nonces:
        raise DistributionError("Safe nonce differs from frozen preflight starting/expected nonce")
    all_expected = grouped_records(document)
    seen_txs: set[str] = set()
    executed = 0
    total = 0
    prior_nonce = None
    batch_reconciliation = []
    first_block = None
    last_block = None
    verified_executors: set[tuple[str, str]] = set()
    movements = []
    for index, (receipt, package, binding, records, public_evidence) in enumerate(
        zip(
            receipts,
            packages,
            entry["packages"],
            all_expected,
            public_evidence_documents,
        ),
        1,
    ):
        rc3.validate_safe_execution_receipt(receipt, network, rpc)
        if receipt["safe"].lower() != document["sourceSafe"].lower():
            raise DistributionError(f"batch {index} executed from unexpected Safe")
        tx_hash = receipt["transactionHash"].lower()
        if tx_hash in seen_txs:
            raise DistributionError("execution receipt reused")
        nonce = int(receipt["nonce"])
        if prior_nonce is not None and nonce != prior_nonce + 1:
            raise DistributionError("Safe nonce drift or missing batch receipt")
        executor = binding["executedOuterExecutor"] or binding["plannedOuterExecutor"]
        _validate_outer_executor(
            executor, f"batch {index} executed outer executor", safes=safes
        )
        executor_key = (executor["address"].lower(), str(executor["runtimeCodeHash"] or "DIRECT_CALL").lower())
        if executor["kind"] != "DIRECT_CALL" and executor_key not in verified_executors:
            actual_runtime_hash = rc3.code_hash(executor["address"], rpc)
            if actual_runtime_hash.lower() != executor["runtimeCodeHash"].lower():
                raise DistributionError(f"batch {index} outer executor runtime code hash mismatch")
            verified_executors.add(executor_key)
        expected_tx = _normalize_with_outer_executor(package, nonce, executor)
        if receipt["transaction"] != expected_tx:
            raise DistributionError(f"batch {index} outer target/calldata/operation differs from frozen execution contract")
        execution = binding["execution"]
        if execution is not None:
            if str(receipt.get("safeTxHash", "")).lower() != execution["safeTxHash"].lower():
                raise DistributionError(f"batch {index} safeTxHash differs from immutable execution evidence")
            if str(receipt.get("transactionHash", "")).lower() != execution["transactionHash"].lower():
                raise DistributionError(f"batch {index} transactionHash differs from immutable execution evidence")
            if _int(receipt.get("blockNumber"), f"batch {index} blockNumber") != int(execution["blockNumber"]):
                raise DistributionError(f"batch {index} blockNumber differs from immutable execution evidence")
        expected_events = [(document["sourceSafe"].lower(), r["destinationAddress"].lower(), int(r["v2RawAmount"])) for r in records]
        actual_events = [(a.lower(), b.lower(), c) for a, b, c in _decode_transfer_logs(receipt, document["tokenProxy"])]
        if actual_events != expected_events:
            raise DistributionError(f"batch {index} transfer-event reconciliation failed")
        block = int(receipt["blockNumber"])
        first_block = block if first_block is None else min(first_block, block)
        last_block = block if last_block is None else max(last_block, block)
        batch_amount = sum(int(r["v2RawAmount"]) for r in records)
        source_before = _balance_at(rpc, document["tokenProxy"], document["sourceSafe"], block - 1)
        source_after = _balance_at(rpc, document["tokenProxy"], document["sourceSafe"], block)
        if source_before - source_after != batch_amount:
            raise DistributionError(f"batch {index} source Safe balance delta mismatch")
        recipient_balances = []
        for record in records:
            before = _balance_at(rpc, document["tokenProxy"], record["destinationAddress"], block - 1)
            after = _balance_at(rpc, document["tokenProxy"], record["destinationAddress"], block)
            if after - before != int(record["v2RawAmount"]):
                raise DistributionError(f"batch {index} recipient balance delta mismatch: {record['holderId']}")
            recipient_balances.append({"holderId": record["holderId"], "destinationAddress": record["destinationAddress"], "beforeRaw": str(before), "afterRaw": str(after)})
        raw = receipt.get("rawReceipt", {})
        block_hash = _hash(raw.get("blockHash"), f"batch {index} receipt blockHash")
        if not block_hash.lower().startswith("0x"):
            raise DistributionError(f"batch {index} receipt blockHash must be an Ethereum hash")
        threshold = (
            int(public_evidence["safeConfiguration"]["threshold"])
            if public_evidence is not None
            else len(receipt["signers"])
        )
        receipt_binding = binding.get("receiptEvidence")
        public_binding = None
        if receipt_binding is not None:
            assert public_evidence is not None
            public_binding = {
                **receipt_binding,
                "safeTransactionCanonicalJsonSha256": public_evidence["canonicalDigests"]["safeExecutionCanonicalJsonSha256"],
                "rawTransactionCanonicalJsonSha256": public_evidence["canonicalDigests"]["rawTransactionCanonicalJsonSha256"],
                "rawReceiptCanonicalJsonSha256": public_evidence["canonicalDigests"]["rawReceiptCanonicalJsonSha256"],
                "blockHeaderCanonicalJsonSha256": public_evidence["canonicalDigests"]["blockHeaderCanonicalJsonSha256"],
            }
        batch_reconciliation.append({
            "manifestHash": document["manifestHash"], "batchNumber": index,
            "recordRange": [records[0]["holderId"], records[-1]["holderId"]],
            "safe": receipt["safe"], "safeNonce": nonce, "safeTxHash": receipt["safeTxHash"],
            "signers": receipt["signers"], "threshold": threshold,
            "executionTransactionHash": receipt["transactionHash"],
            "blockNumber": block, "blockHash": block_hash,
            "gasUsed": str(int(str(raw.get("gasUsed", "0")), 0)),
            "transferEventCount": len(actual_events), "batchAmountRaw": str(batch_amount),
            "sourceBalanceBeforeRaw": str(source_before), "sourceBalanceAfterRaw": str(source_after),
            "packageFileSha256": binding["fileSha256"],
            "packageCanonicalJsonSha256": binding["canonicalJsonSha256"],
            "plannedOuterExecutor": binding["plannedOuterExecutor"],
            "executedOuterExecutor": executor,
            "receiptEvidence": public_binding,
            "recipientBalances": recipient_balances,
        })
        movements.append(
            {
                "safeNonce": nonce,
                "blockNumber": block,
                "blockHash": block_hash,
                "amountRaw": batch_amount,
                "sourceBalanceBeforeRaw": source_before,
                "sourceBalanceAfterRaw": source_after,
                "kind": "MANIFEST_BATCH",
            }
        )
        seen_txs.add(tx_hash)
        prior_nonce = nonce
        executed += len(records)
        total += sum(int(r["v2RawAmount"]) for r in records)
    if executed != int(document["recipientCount"]) or total != int(document["totalAmountRaw"]):
        raise DistributionError("executed count/total differs from manifest")

    separate_outflows = []
    for index, item in enumerate(frozen.get("sourceOutflows", []), 1):
        outflow = item["binding"]
        public_evidence = item["evidence"]
        receipt = public_evidence_as_safe_receipt(public_evidence)
        rc3.validate_safe_execution_receipt(receipt, network, rpc)
        if receipt["safe"].lower() != outflow["sourceSafe"].lower():
            raise DistributionError(f"source outflow {index} executed from unexpected Safe")
        if int(receipt["nonce"]) != int(outflow["safeNonce"]):
            raise DistributionError(f"source outflow {index} Safe nonce mismatch")
        transaction_hash = receipt["transactionHash"].lower()
        if transaction_hash in seen_txs:
            raise DistributionError("source outflow chain transaction was already used")
        expected_transaction = {
            "to": outflow["tokenProxy"],
            "value": "0",
            "data": transfer_data(outflow["recipient"], int(outflow["amountRaw"])),
            "operation": 0,
            "safeTxGas": "0",
            "baseGas": "0",
            "gasPrice": "0",
            "gasToken": ZERO_ADDRESS,
            "refundReceiver": ZERO_ADDRESS,
            "nonce": str(outflow["safeNonce"]),
        }
        if _canonical_safe_transaction(receipt["transaction"]) != _canonical_safe_transaction(expected_transaction):
            raise DistributionError(f"source outflow {index} target/calldata/operation mismatch")
        expected_events = [
            (
                outflow["sourceSafe"].lower(),
                outflow["recipient"].lower(),
                int(outflow["amountRaw"]),
            )
        ]
        actual_events = [
            (source.lower(), destination.lower(), amount)
            for source, destination, amount in _decode_transfer_logs(
                receipt, outflow["tokenProxy"]
            )
        ]
        if actual_events != expected_events:
            raise DistributionError(f"source outflow {index} exact Transfer event mismatch")
        block = int(receipt["blockNumber"])
        block_hash = _hash(
            receipt["rawReceipt"].get("blockHash"),
            f"source outflow {index} blockHash",
        )
        source_before = _balance_at(
            rpc, outflow["tokenProxy"], outflow["sourceSafe"], block - 1
        )
        source_after = _balance_at(
            rpc, outflow["tokenProxy"], outflow["sourceSafe"], block
        )
        amount = int(outflow["amountRaw"])
        if source_before - source_after != amount:
            raise DistributionError(f"source outflow {index} source balance delta mismatch")
        recipient_before = _balance_at(
            rpc, outflow["tokenProxy"], outflow["recipient"], block - 1
        )
        recipient_after = _balance_at(
            rpc, outflow["tokenProxy"], outflow["recipient"], block
        )
        if recipient_after - recipient_before != amount:
            raise DistributionError(f"source outflow {index} recipient balance delta mismatch")
        raw = receipt["rawReceipt"]
        receipt_binding = outflow["receiptEvidence"]
        separate_outflows.append(
            {
                "outflowId": outflow["outflowId"],
                "classification": outflow["classification"],
                "relationshipToManifest": outflow["relationshipToManifest"],
                "sourceAllocationId": outflow["sourceAllocationId"],
                "sourceSafe": outflow["sourceSafe"],
                "tokenProxy": outflow["tokenProxy"],
                "recipient": outflow["recipient"],
                "amountRaw": outflow["amountRaw"],
                "safeNonce": int(outflow["safeNonce"]),
                "safeTxHash": receipt["safeTxHash"],
                "signers": receipt["signers"],
                "threshold": int(public_evidence["safeConfiguration"]["threshold"]),
                "executionTransactionHash": receipt["transactionHash"],
                "blockNumber": block,
                "blockHash": block_hash,
                "gasUsed": str(int(str(raw["gasUsed"]), 0)),
                "sourceBalanceBeforeRaw": str(source_before),
                "sourceBalanceAfterRaw": str(source_after),
                "recipientBalanceBeforeRaw": str(recipient_before),
                "recipientBalanceAfterRaw": str(recipient_after),
                "receiptEvidence": {
                    **receipt_binding,
                    "safeTransactionCanonicalJsonSha256": public_evidence["canonicalDigests"]["safeExecutionCanonicalJsonSha256"],
                    "rawTransactionCanonicalJsonSha256": public_evidence["canonicalDigests"]["rawTransactionCanonicalJsonSha256"],
                    "rawReceiptCanonicalJsonSha256": public_evidence["canonicalDigests"]["rawReceiptCanonicalJsonSha256"],
                    "blockHeaderCanonicalJsonSha256": public_evidence["canonicalDigests"]["blockHeaderCanonicalJsonSha256"],
                },
                "reason": outflow["reason"],
            }
        )
        movements.append(
            {
                "safeNonce": int(outflow["safeNonce"]),
                "blockNumber": block,
                "blockHash": block_hash,
                "amountRaw": amount,
                "sourceBalanceBeforeRaw": source_before,
                "sourceBalanceAfterRaw": source_after,
                "kind": "SEPARATE_SOURCE_OUTFLOW",
            }
        )
        seen_txs.add(transaction_hash)
        first_block = block if first_block is None else min(first_block, block)
        last_block = block if last_block is None else max(last_block, block)

    movements.sort(key=lambda item: item["safeNonce"])
    expected_movement_nonces = list(
        range(
            int(entry["preflight"]["startingSafeNonce"]),
            int(entry["preflight"]["startingSafeNonce"]) + len(movements),
        )
    )
    if [item["safeNonce"] for item in movements] != expected_movement_nonces:
        raise DistributionError("manifest batches and separate source outflows have a nonce gap")
    for previous, current in zip(movements, movements[1:]):
        if current["blockNumber"] <= previous["blockNumber"]:
            raise DistributionError("source movements are not in strictly increasing block order")
        if previous["sourceBalanceAfterRaw"] != current["sourceBalanceBeforeRaw"]:
            raise DistributionError("unreceipted source balance movement exists between recorded outflows")
    if not movements:
        raise DistributionError("receipt verification produced no source movement")
    opening_balance = movements[0]["sourceBalanceBeforeRaw"]
    closing_balance = movements[-1]["sourceBalanceAfterRaw"]
    preflight_source_balance = _int(
        frozen["preflight"].get("sourceBalanceRaw", opening_balance),
        "preflight sourceBalanceRaw",
    )
    if opening_balance != preflight_source_balance:
        raise DistributionError("opening source balance differs from frozen preflight")
    separate_total = sum(int(item["amountRaw"]) for item in separate_outflows)
    receipted_total = total + separate_total
    if opening_balance - closing_balance != receipted_total:
        raise DistributionError("source allocation accounting equation does not reconcile")
    source_accounting = {
        "openingBalanceBlockNumber": movements[0]["blockNumber"] - 1,
        "openingBalanceRaw": str(opening_balance),
        "preflightSourceBalanceRaw": str(preflight_source_balance),
        "manifestOutflowRaw": str(total),
        "separateReceiptedOutflowRaw": str(separate_total),
        "totalReceiptedOutflowRaw": str(receipted_total),
        "closingBalanceBlockNumber": movements[-1]["blockNumber"],
        "closingBalanceBlockHash": movements[-1]["blockHash"],
        "closingBalanceRaw": str(closing_balance),
        "movementCount": len(movements),
        "equation": "openingBalanceRaw - totalReceiptedOutflowRaw = closingBalanceRaw",
        "verified": True,
    }
    assert first_block is not None and last_block is not None
    invariants_before = _distribution_invariants(
        rpc, document, safes, first_block - 1, timelock=entry["timelock"]
    )
    invariants_after = _distribution_invariants(
        rpc, document, safes, last_block, timelock=entry["timelock"]
    )
    if invariants_before != invariants_after:
        raise DistributionError("supply, market/pause state, roles, or implementation changed during distribution")
    return {
        "status": "VERIFIED_IDEMPOTENT", "manifestHash": document["manifestHash"],
        "manifestFileSha256": entry["manifestFileSha256"], "sourceCommit": entry["sourceCommit"],
        "preflightFileSha256": entry["preflight"]["fileSha256"],
        "startingSafeNonce": entry["preflight"]["startingSafeNonce"],
        "executionStateFileSha256": frozen["stateFileSha256"],
        "executedRecipientCount": executed, "executedTotalRaw": str(total),
        "executionTransactions": sorted(seen_txs), "invariantsBefore": invariants_before,
        "invariantsAfter": invariants_after, "batches": batch_reconciliation,
        "separateSourceOutflows": separate_outflows,
        "sourceAccounting": source_accounting,
    }


def build_reconciliation_document(
    document: dict[str, Any],
    network: str,
    frozen: dict[str, Any],
    verification: dict[str, Any],
) -> dict[str, Any]:
    if verification.get("status") != "VERIFIED_IDEMPOTENT":
        raise DistributionError("reconciliation envelope requires successful receipt verification")
    if verification.get("manifestHash") != document.get("manifestHash"):
        raise DistributionError("reconciliation result manifestHash differs from requested manifest")
    if document.get("network") != network:
        raise DistributionError("reconciliation network differs from requested manifest")
    entry = frozen["entry"]
    if entry.get("economicReplayFingerprint") != economic_replay_fingerprint(document):
        raise DistributionError("reconciliation economic replay fingerprint differs from manifest")
    batches = [
        {
            "batchNumber": int(batch["batchNumber"]),
            "recordRange": batch["recordRange"],
            "safe": batch["safe"],
            "safeNonce": int(batch["safeNonce"]),
            "safeTxHash": batch["safeTxHash"],
            "signers": batch["signers"],
            "threshold": int(batch["threshold"]),
            "executionTransactionHash": batch["executionTransactionHash"],
            "blockNumber": int(batch["blockNumber"]),
            "blockHash": batch["blockHash"],
            "gasUsed": str(batch["gasUsed"]),
            "recipientCount": int(batch["transferEventCount"]),
            "batchAmountRaw": str(batch["batchAmountRaw"]),
            "sourceBalanceBeforeRaw": str(batch["sourceBalanceBeforeRaw"]),
            "sourceBalanceAfterRaw": str(batch["sourceBalanceAfterRaw"]),
            "packageFileSha256": batch["packageFileSha256"],
            "packageCanonicalJsonSha256": batch["packageCanonicalJsonSha256"],
            "plannedOuterExecutor": batch["plannedOuterExecutor"],
            "executedOuterExecutor": batch["executedOuterExecutor"],
            "receiptEvidence": batch["receiptEvidence"],
            "recipientBalances": batch["recipientBalances"],
        }
        for batch in verification["batches"]
    ]
    if not batches:
        raise DistributionError("reconciliation envelope requires at least one verified batch")
    verification_modes = {
        "mainnet": "READ_ONLY_ETHEREUM_MAINNET_ARCHIVE_RPC",
        "sepolia": "READ_ONLY_ETHEREUM_SEPOLIA_ARCHIVE_RPC",
    }
    try:
        verification_mode = verification_modes[network]
    except KeyError as exc:
        raise DistributionError("reconciliation network is unsupported") from exc
    return {
        "schemaVersion": "1.0",
        "network": network,
        "chainId": _int(document.get("chainId"), "chainId"),
        "status": "VERIFIED_IDEMPOTENT",
        "verificationMode": verification_mode,
        "verifiedAt": frozen["stateObservedAt"],
        "manifestHash": document["manifestHash"],
        "sourceAllocationId": document["sourceAllocationId"],
        "sourceSafe": document["sourceSafe"],
        "tokenProxy": document["tokenProxy"],
        "distributionPayloadSha256": entry["distributionPayloadSha256"],
        "economicReplayFingerprint": entry["economicReplayFingerprint"],
        "manifestPath": entry["manifestPath"],
        "manifestFileSha256": entry["manifestFileSha256"],
        "executionStatePath": frozen["statePath"],
        "executionStateFileSha256": frozen["stateFileSha256"],
        "preflightFileSha256": entry["preflight"]["fileSha256"],
        "sourceCommit": entry["sourceCommit"],
        "startingSafeNonce": int(entry["preflight"]["startingSafeNonce"]),
        "executedRecipientCount": int(verification["executedRecipientCount"]),
        "executedTotalRaw": str(verification["executedTotalRaw"]),
        "executionTransactions": verification["executionTransactions"],
        "firstBlock": min(
            [batch["blockNumber"] for batch in batches]
            + [item["blockNumber"] for item in verification["separateSourceOutflows"]]
        ),
        "lastBlock": max(
            [batch["blockNumber"] for batch in batches]
            + [item["blockNumber"] for item in verification["separateSourceOutflows"]]
        ),
        "checks": list(RECONCILIATION_CHECKS),
        "invariantsBefore": verification["invariantsBefore"],
        "invariantsAfter": verification["invariantsAfter"],
        "batches": batches,
        "separateSourceOutflows": verification["separateSourceOutflows"],
        "sourceAccounting": verification["sourceAccounting"],
    }


def command_verify(args: argparse.Namespace) -> None:
    directory = Path(args.receipts)
    if not directory.is_absolute():
        directory = ROOT / directory
    _reject_symlink_components(directory, "holder-distribution receipt directory")
    document = load_manifest(args.manifest)
    rpc, _, _, safes = _operational_preflight(document, args.network, require_unspent_balance=False)
    frozen = load_frozen_execution(document, args.network, safes)
    receipt_files = sorted(directory.glob("*.json"))
    if not receipt_files:
        raise DistributionError("receipt directory contains no JSON receipts")
    receipts = [
        _load_json_file(path, "holder-distribution receipt") for path in receipt_files
    ]
    verification = verify_receipts(document, receipts, args.network, rpc, safes, frozen)
    reconciliation = build_reconciliation_document(document, args.network, frozen, verification)
    if args.output:
        output = Path(args.output)
        if not output.is_absolute():
            output = ROOT / output
        _reject_symlink_components(output, "holder-distribution reconciliation output")
        path = rc3.immutable_write(output, reconciliation)
        print(path)
    else:
        print(json.dumps(reconciliation, indent=2, sort_keys=True))


def command_capture_public_evidence(args: argparse.Namespace) -> None:
    if args.network != "mainnet":
        raise DistributionError("public historical receipt capture is Ethereum-mainnet-only")
    output = Path(args.output)
    if not output.is_absolute():
        output = ROOT / output
    _reject_symlink_components(output, "public receipt evidence output")
    try:
        output.resolve().relative_to(ROOT.resolve())
    except ValueError as exc:
        raise DistributionError("public receipt evidence output must be inside the repository") from exc
    evidence = capture_public_execution_evidence(
        safe_tx_hash=args.safe_tx_hash,
        expected_transaction_hash=args.transaction_hash,
        expected_block=_int(args.block, "expected block"),
        observed_at=args.observed_at,
        rpc_urls=args.rpc_url,
    )
    path = rc3.immutable_write(output, evidence)
    print(path)


def command_verify_public_evidence(args: argparse.Namespace) -> None:
    evidence_path = Path(args.evidence)
    if not evidence_path.is_absolute():
        evidence_path = ROOT / evidence_path
    evidence = load_public_execution_evidence(evidence_path)
    result = {
        "status": "VERIFIED_OFFLINE_PUBLIC_EVIDENCE",
        "safeTxHash": evidence["safeExecution"]["safeTxHash"],
        "transactionHash": evidence["safeTransactionService"]["transactionHash"],
        "blockNumber": evidence["safeTransactionService"]["blockNumber"],
        "blockHash": evidence["rawReceipt"]["blockHash"],
        "evidencePayloadCanonicalJsonSha256": evidence["canonicalDigests"]["evidencePayloadCanonicalJsonSha256"],
    }
    print(json.dumps(result, indent=2, sort_keys=True))


def add_subcommands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    root = commands.add_parser("holder-distribution")
    sub = root.add_subparsers(dest="holder_distribution_command", required=True)
    validate = sub.add_parser("validate")
    validate.add_argument("--manifest", required=True)
    validate.set_defaults(handler=command_validate)
    plan = sub.add_parser("plan")
    plan.add_argument("--network", choices=("sepolia", "mainnet"), required=True)
    plan.add_argument("--manifest", required=True)
    plan.add_argument("--mode", required=True)
    plan.set_defaults(handler=command_plan)
    simulate = sub.add_parser("simulate")
    simulate.add_argument("--network", choices=("sepolia",), required=True)
    simulate.add_argument("--manifest", required=True)
    simulate.set_defaults(handler=command_simulate)
    proposals = sub.add_parser("safe-proposals")
    proposals.add_argument("--network", choices=("sepolia", "mainnet"), required=True)
    proposals.add_argument("--manifest", required=True)
    proposals.set_defaults(handler=command_safe_proposals)
    verify = sub.add_parser("verify")
    verify.add_argument("--network", choices=("sepolia", "mainnet"), required=True)
    verify.add_argument("--manifest", required=True)
    verify.add_argument("--receipts", required=True)
    verify.add_argument("--output")
    verify.set_defaults(handler=command_verify)
    capture = sub.add_parser("capture-public-evidence")
    capture.add_argument("--network", choices=("mainnet",), required=True)
    capture.add_argument("--safe-tx-hash", required=True)
    capture.add_argument("--transaction-hash", required=True)
    capture.add_argument("--block", required=True)
    capture.add_argument("--observed-at", required=True)
    capture.add_argument("--rpc-url", action="append", required=True)
    capture.add_argument("--output", required=True)
    capture.set_defaults(handler=command_capture_public_evidence)
    verify_public = sub.add_parser("verify-public-evidence")
    verify_public.add_argument("--evidence", required=True)
    verify_public.set_defaults(handler=command_verify_public_evidence)

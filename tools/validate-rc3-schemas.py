#!/usr/bin/env python3
"""Validate RC3 schemas themselves and every recognized generated receipt."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import sys
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker


ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DIR = ROOT / "config"
FORBIDDEN_PRIVATE_ROOT = ROOT / "artifacts/mainnet/market-making-wallets-1000"
HISTORICAL_DRAFT_EVIDENCE_PATH = (
    ROOT / "artifacts/anvil-rc3a/rc3/evidence/RC3_EVIDENCE_MANIFEST.json"
)
HISTORICAL_DRAFT_EVIDENCE_CANONICAL_SHA256 = (
    "6bdbef6cc3a0510a5bdc1e71a758995778dfe472079738dc52c1080cb07c9fec"
)


def normalized_path(path: Path) -> Path:
    return Path(os.path.abspath(path))


def canonical_object_sha256(value: dict[str, Any]) -> str:
    payload = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def is_exact_historical_draft_evidence(path: Path, value: dict[str, Any]) -> bool:
    """Allow only the one archived pre-seal local artifact, never a class of dirty evidence."""
    return (
        normalized_path(path) == normalized_path(HISTORICAL_DRAFT_EVIDENCE_PATH)
        and value.get("sourceCommit") == "e67e18ab09820bf5f9feaceee69419f85ef7b909"
        and value.get("createdAt") == "2026-08-03T20:29:22+00:00"
        and value.get("workingTreeClean") is False
        and "artifactSourceCommits" not in value
        and canonical_object_sha256(value)
        == HISTORICAL_DRAFT_EVIDENCE_CANONICAL_SHA256
    )


def reject_private_path(path: Path, *, allow_ancestor: bool = False) -> None:
    candidate = normalized_path(path)
    forbidden = normalized_path(FORBIDDEN_PRIVATE_ROOT)
    if candidate == forbidden or forbidden in candidate.parents:
        raise ValueError(f"path is inside the forbidden private wallet artifact prefix: {path}")
    if not allow_ancestor and (candidate == forbidden or candidate in forbidden.parents):
        raise ValueError(
            f"validation root is too broad and contains the forbidden private wallet artifact prefix: {path}"
        )


def reject_symlink_components(path: Path, *, allow_ancestor: bool = False) -> None:
    """Inspect every parent before its child so aliases cannot hide private data."""
    reject_private_path(path, allow_ancestor=allow_ancestor)
    candidate = normalized_path(path)
    repository = normalized_path(ROOT)
    try:
        relative = candidate.relative_to(repository)
    except ValueError:
        cursor = Path(candidate.anchor)
        pending = list(candidate.parts[1:])
        reject_symlinks = False
    else:
        cursor = repository
        pending = list(relative.parts)
        reject_symlinks = True

    followed_links = 0
    while pending:
        component = pending.pop(0)
        next_path = cursor / component
        reject_private_path(next_path, allow_ancestor=True)
        try:
            mode = os.lstat(next_path).st_mode
        except FileNotFoundError:
            return
        if not stat.S_ISLNK(mode):
            cursor = next_path
            continue
        if reject_symlinks:
            raise ValueError(f"schema validation path must not traverse a symlink: {path}")
        followed_links += 1
        if followed_links > 40:
            raise ValueError(f"schema validation path contains too many symlink indirections: {path}")
        target_value = os.readlink(next_path)
        target = Path(target_value)
        if not target.is_absolute():
            target = cursor / target
        target = normalized_path(target)
        reject_private_path(target, allow_ancestor=True)
        cursor = Path(target.anchor)
        pending = list(target.parts[1:]) + pending
    reject_private_path(cursor, allow_ancestor=allow_ancestor)


def load_object(path: Path) -> dict[str, Any]:
    reject_symlink_components(path, allow_ancestor=True)
    if not path.is_file():
        raise ValueError(f"JSON input must be a regular non-symlink file: {path}")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"JSON input must be an object: {path}")
    return value


def schema_for(path: Path, value: dict[str, Any]) -> str | None:
    name = path.name
    keys = set(value)
    if "holder-distribution" in path.parts and name == "execution-state.json":
        return "holder-distribution-execution-state.schema.json"
    if "holder-distribution" in path.parts and name == "reconciliation.json" and value.get("status") == "VERIFIED_IDEMPOTENT":
        return "holder-distribution-reconciliation.schema.json"
    if value.get("evidenceType") == "SAFE_EXECUTION_PUBLIC_EVIDENCE":
        return "holder-distribution-public-receipt.schema.json"
    if name == "test-accounts.public.json":
        return "test-accounts.public.schema.json"
    if name == "safes.json" and {"safeVersion", "safes", "singleton"} <= keys:
        return "safe-topology.schema.json"
    if name == "timelock.json" and {"minimumDelaySeconds", "proposer", "canceller"} <= keys:
        return "timelock-deployment-receipt.schema.json"
    if name == "fixture.json" and value.get("fixture") is True:
        return "migration-fixture-receipt.schema.json"
    if name == "behavior.json" and "cases" in value:
        return "pre-market-behavior-receipt.schema.json"
    if name == "RC3_EVIDENCE_MANIFEST.json":
        if is_exact_historical_draft_evidence(path, value):
            return "rc3-evidence-manifest-draft.schema.json"
        return "rc3-evidence-manifest.schema.json"
    if {"safeTxHash", "signatures", "transaction"} <= keys:
        return "safe-signature-bundle.schema.json"
    if value.get("status") == "EXECUTED" and {"safeTxHash", "rawReceipt", "signers"} <= keys:
        return "safe-execution-receipt.schema.json"
    if {"operationId", "timelock", "target", "predecessor", "salt", "delaySeconds"} <= keys:
        return "timelock-operation.schema.json"
    if {"fundingSources", "totalRaw", "vault"} <= keys:
        return "migration-funding-verification-receipt.schema.json" if "verifiedAt" in value else "migration-funding-receipt.schema.json"
    if {"marketState", "irreversible", "replayRejected", "operationId"} <= keys:
        return "open-market-verification-receipt.schema.json"
    if value.get("network") == "sepolia" and {"deployment", "results", "verifiedAt"} <= keys:
        return "source-verification-receipt.schema.json"
    if {"manifestVersion", "manifestHash", "sourceAllocationId", "sourceSafe", "records"} <= keys:
        return "direct-holder-distribution.schema.json"
    return None


def validate(paths: list[Path]) -> tuple[int, int]:
    schemas: dict[str, dict[str, Any]] = {}
    for schema_path in sorted(SCHEMA_DIR.glob("*.schema.json")):
        schema = load_object(schema_path)
        Draft202012Validator.check_schema(schema)
        schemas[schema_path.name] = schema
    checked = 0
    recognized = 0
    for root in paths:
        reject_symlink_components(root)
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.json")):
            value = load_object(path)
            checked += 1
            schema_name = schema_for(path, value)
            if schema_name is None:
                continue
            schema = schemas[schema_name]
            Draft202012Validator(schema, format_checker=FormatChecker()).validate(value)
            recognized += 1
    return checked, recognized


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "paths",
        nargs="+",
        type=Path,
        help="one or more explicit public artifact roots; broad artifacts/ traversal is forbidden",
    )
    args = parser.parse_args()
    paths = args.paths
    try:
        checked, recognized = validate(paths)
    except Exception as exc:
        print(f"RC3 schema validation failed: {exc}", file=sys.stderr)
        return 1
    print(f"RC3 schema validation green: schemas={len(list(SCHEMA_DIR.glob('*.schema.json')))} json={checked} recognized={recognized}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

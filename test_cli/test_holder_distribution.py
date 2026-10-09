import copy
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from jsonschema import Draft202012Validator, FormatChecker


MODULE_PATH = Path(__file__).resolve().parents[1] / "tools" / "holder_distribution.py"
sys.path.insert(0, str(MODULE_PATH.parent))
SPEC = importlib.util.spec_from_file_location("holder_distribution", MODULE_PATH)
hd = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules[SPEC.name] = hd
SPEC.loader.exec_module(hd)

SOURCE = "0x2000000000000000000000000000000000000001"
TOKEN = "0x2000000000000000000000000000000000000002"
MULTISEND = "0x2000000000000000000000000000000000000003"
MULTISEND_HASH = "0x" + "2" * 64


def manifest(count=50):
    records = []
    for offset in range(count):
        address = "0x" + f"{offset + 1000:040x}"
        records.append(
            {
                "holderId": f"holder-{offset + 1:03d}",
                "legacyV1Address": address,
                "destinationAddress": address,
                "v1RawAmount": str(offset + 1),
                "v2RawAmount": str((offset + 1) * 1_000_000),
                "sourceAllocationId": "rewards-year-1",
                "sourceSafe": SOURCE,
                "proofType": "SNAPSHOT_BALANCE",
                "addressOverride": False,
                "addressOverrideProofHash": hd.ZERO_HASH,
                "batch": str(offset // 20 + 1),
                "indexInBatch": str(offset % 20 + 1),
                "status": "PLANNED",
            }
        )
    value = {
        "manifestVersion": "test-v1",
        "network": "sepolia",
        "chainId": "11155111",
        "snapshotBlock": "123",
        "snapshotBlockHash": "0x" + "1" * 64,
        "sourceAllocationId": "rewards-year-1",
        "sourceSafe": SOURCE,
        "tokenProxy": TOKEN,
        "conversionRule": "v2RawAmount = v1RawAmount * 1000000 (12->18 decimals)",
        "recipientCount": str(count),
        "totalAmountRaw": str(sum((i + 1) * 1_000_000 for i in range(count))),
        "batchSizeLimit": "20",
        "manifestHash": "",
        "ownerApprovalReference": "OWNER-TEST-APPROVAL-1",
        "records": records,
    }
    value["manifestHash"] = hd.manifest_hash(value)
    return value


def refreeze(value):
    value["manifestHash"] = hd.manifest_hash(value)
    return value


def safes_manifest():
    return {"multiSend": MULTISEND, "multiSendRuntimeCodeHash": MULTISEND_HASH}


def frozen_context(
    value,
    packages,
    safes,
    starting_nonce=0,
    executed_executors=None,
    executions=None,
    source_balance=2_000_000,
):
    executed_executors = executed_executors or [None] * len(packages)
    executions = executions or [None] * len(packages)
    bindings = []
    for index, (package, executed_executor, execution) in enumerate(
        zip(packages, executed_executors, executions), 1
    ):
        bindings.append(
            {
                "batchNumber": index,
                "expectedSafeNonce": starting_nonce + index - 1,
                "path": f"batch-{index:03d}.json",
                "fileSha256": "sha256:" + f"{index:064x}",
                "canonicalJsonSha256": hd.canonical_json_sha256(package),
                "plannedOuterExecutor": hd._outer_executor_from_package(package, safes),
                "executedOuterExecutor": executed_executor,
                "execution": execution,
                "receiptEvidence": None,
            }
        )
    return {
        "entry": {
            "manifestHash": value["manifestHash"],
            "distributionPayloadSha256": hd.distribution_payload_sha256(value),
            "economicReplayFingerprint": hd.economic_replay_fingerprint(value),
            "manifestPath": "manifest.json",
            "manifestFileSha256": "sha256:" + "a" * 64,
            "sourceCommit": "b" * 40,
            "state": "ACTIVE",
            "timelock": "0x2000000000000000000000000000000000000004",
            "preflight": {
                "fileSha256": "sha256:" + "c" * 64,
                "startingSafeNonce": starting_nonce,
            },
            "packages": bindings,
        },
        "preflight": {
            "startingSafeNonce": starting_nonce,
            "sourceBalanceRaw": str(source_balance),
        },
        "packages": packages,
        "sourceOutflows": [],
        "stateFileSha256": "sha256:" + "d" * 64,
        "stateObservedAt": "2026-10-08T00:00:00Z",
        "statePath": "artifacts/sepolia/holder-distribution/execution-state.json",
    }


class HolderDistributionTest(unittest.TestCase):
    def test_private_legacy_wallet_artifact_prefix_is_never_read(self):
        forbidden = (
            hd.ROOT
            / "artifacts/mainnet/market-making-wallets-1000/never-read.json"
        )
        with self.assertRaisesRegex(hd.DistributionError, "forbidden private wallet"):
            hd.load_manifest(forbidden)
        with self.assertRaisesRegex(hd.DistributionError, "forbidden private wallet"):
            hd.file_sha256(forbidden)
        with self.assertRaisesRegex(hd.DistributionError, "forbidden private wallet"):
            hd.load_execution_state("mainnet", forbidden)
        with self.assertRaisesRegex(hd.DistributionError, "forbidden private wallet"):
            hd.command_safe_proposals(
                SimpleNamespace(manifest=str(forbidden), network="mainnet")
            )
        with self.assertRaisesRegex(hd.DistributionError, "forbidden private wallet"):
            hd.command_verify(
                SimpleNamespace(
                    manifest="unused.json",
                    network="mainnet",
                    receipts=str(forbidden.parent),
                )
            )

    def test_symlink_parent_is_rejected_before_child_is_inspected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            target = root / "target"
            target.mkdir()
            (target / "never-read.json").write_text("{}\n", encoding="utf-8")
            alias = root / "alias"
            alias.symlink_to(target, target_is_directory=True)
            child = alias / "never-read.json"
            inspected = []
            real_lstat = hd.os.lstat

            def tracked_lstat(path):
                inspected.append(Path(path))
                return real_lstat(path)

            with (
                mock.patch.object(hd, "ROOT", root),
                mock.patch.object(hd.os, "lstat", side_effect=tracked_lstat),
                self.assertRaisesRegex(hd.DistributionError, "must not traverse a symlink"),
            ):
                hd.load_manifest(child)
            self.assertIn(alias, inspected)
            self.assertNotIn(child, inspected)

    def test_valid_50_records_and_20_20_10_batches(self):
        value = manifest()
        self.assertEqual(len(hd.validate_manifest(value)), 50)
        self.assertEqual([len(batch) for batch in hd.grouped_records(value)], [20, 20, 10])

    def test_duplicate_holder_legacy_and_destination_rejected(self):
        for field in ("holderId", "legacyV1Address", "destinationAddress"):
            value = manifest(2)
            value["records"][1][field] = value["records"][0][field]
            refreeze(value)
            with self.subTest(field=field), self.assertRaises(hd.DistributionError):
                hd.validate_manifest(value)

    def test_zero_and_forbidden_destination_rejected(self):
        value = manifest(1)
        value["records"][0]["destinationAddress"] = hd.ZERO_ADDRESS
        refreeze(value)
        with self.assertRaises(hd.DistributionError):
            hd.validate_manifest(value)
        value = manifest(1)
        value["records"][0]["destinationAddress"] = MULTISEND
        value["records"][0]["legacyV1Address"] = MULTISEND
        refreeze(value)
        with self.assertRaises(hd.DistributionError):
            hd.validate_manifest(value, forbidden={MULTISEND})

    def test_wrong_conversion_and_total_rejected(self):
        value = manifest(1)
        value["records"][0]["v2RawAmount"] = "999"
        value["totalAmountRaw"] = "999"
        refreeze(value)
        with self.assertRaises(hd.DistributionError):
            hd.validate_manifest(value)
        value = manifest(1)
        value["totalAmountRaw"] = "1"
        refreeze(value)
        with self.assertRaises(hd.DistributionError):
            hd.validate_manifest(value)

    def test_manifest_tampering_rejected(self):
        value = manifest(1)
        value["records"][0]["v1RawAmount"] = "2"
        with self.assertRaisesRegex(hd.DistributionError, "manifestHash"):
            hd.validate_manifest(value)

    def test_batch_order_and_move_tampering_rejected(self):
        value = manifest(21)
        value["records"][1]["indexInBatch"] = "3"
        refreeze(value)
        with self.assertRaises(hd.DistributionError):
            hd.validate_manifest(value)
        value = manifest(21)
        value["records"][19]["batch"] = "2"
        refreeze(value)
        with self.assertRaises(hd.DistributionError):
            hd.validate_manifest(value)

    def test_source_safe_insufficient_balance_rejected(self):
        value = manifest(1)
        with (
            mock.patch.object(hd.rc3, "default_deployment", return_value={"proxy": TOKEN}),
            mock.patch.object(hd.rc3, "default_safes", return_value={"safes": [{"purpose": "REWARDS_Y1_SAFE", "address": SOURCE}]}),
            mock.patch.object(hd.rc3, "token_address", return_value=TOKEN),
            mock.patch.object(hd.rc3, "safe_by_purpose", return_value=SOURCE),
            mock.patch.object(hd.rc3, "rpc_url", return_value="rpc"),
            mock.patch.object(hd.rc3, "run", return_value="11155111"),
            mock.patch.object(hd.rc3, "cast_call", return_value="0"),
        ):
            with self.assertRaisesRegex(hd.DistributionError, "insufficient"):
                hd._operational_preflight(value, "sepolia")

    def test_simulation_checks_lifecycle_before_rpc(self):
        value = manifest(1)
        args = SimpleNamespace(network="sepolia", manifest="manifest.json")
        with (
            mock.patch.object(hd, "load_manifest", return_value=value),
            mock.patch.object(
                hd,
                "_require_manifest_lifecycle",
                side_effect=hd.DistributionError("lifecycle blocked"),
            ) as lifecycle,
            mock.patch.object(hd, "_operational_preflight") as preflight,
            self.assertRaisesRegex(hd.DistributionError, "lifecycle blocked"),
        ):
            hd.command_simulate(args)
        lifecycle.assert_called_once_with(value, "sepolia", action="simulation")
        preflight.assert_not_called()

    def test_safe_nonce_drift_partial_and_already_executed_rejected(self):
        value = manifest(21)
        safes = safes_manifest()
        packages = hd._packages(value, safes)
        frozen = frozen_context(value, packages, safes, starting_nonce=5)
        receipts = []
        for nonce, package in ((5, packages[0]), (7, packages[1])):
            executor = hd._outer_executor_from_package(package, safes)
            receipts.append({"safe": SOURCE, "nonce": nonce, "transactionHash": "0x" + f"{nonce:064x}", "transaction": hd._normalize_with_outer_executor(package, nonce, executor), "rawReceipt": {"logs": []}})
        with (
            mock.patch.object(hd.rc3, "validate_safe_execution_receipt"),
            mock.patch.object(hd, "_decode_transfer_logs", side_effect=[[(SOURCE, r["destinationAddress"], int(r["v2RawAmount"])) for r in batch] for batch in hd.grouped_records(value)]),
        ):
            with self.assertRaisesRegex(hd.DistributionError, "nonce"):
                hd.verify_receipts(value, receipts, "sepolia", "rpc", safes, frozen)
            with self.assertRaisesRegex(hd.DistributionError, "partial"):
                hd.verify_receipts(value, receipts[:1], "sepolia", "rpc", safes, frozen)
        receipts[1]["nonce"] = 6
        receipts[1]["transaction"] = hd._normalize_with_outer_executor(packages[1], 6, hd._outer_executor_from_package(packages[1], safes))
        receipts[1]["transactionHash"] = receipts[0]["transactionHash"]
        with mock.patch.object(hd.rc3, "validate_safe_execution_receipt"), mock.patch.object(hd, "_decode_transfer_logs", return_value=[]):
            with self.assertRaises(hd.DistributionError):
                hd.verify_receipts(value, receipts, "sepolia", "rpc", safes, frozen)

    def test_modified_calldata_delegatecall_and_event_mismatch_rejected(self):
        value = manifest(1)
        safes = safes_manifest()
        package = hd._packages(value, safes)[0]
        frozen = frozen_context(value, [package], safes, starting_nonce=1)
        receipt = {"safe": SOURCE, "nonce": 1, "transactionHash": "0x" + "3" * 64, "transaction": hd.rc3.normalize_safe_transaction(package, 1), "rawReceipt": {"logs": []}}
        receipt["transaction"]["data"] = hd.transfer_data(value["records"][0]["destinationAddress"], 2)
        with mock.patch.object(hd.rc3, "validate_safe_execution_receipt"):
            with self.assertRaisesRegex(hd.DistributionError, "calldata"):
                hd.verify_receipts(value, [receipt], "sepolia", "rpc", safes, frozen)
        receipt["transaction"] = hd.rc3.normalize_safe_transaction(package, 1)
        receipt["transaction"]["operation"] = 1
        with mock.patch.object(hd.rc3, "validate_safe_execution_receipt"):
            with self.assertRaisesRegex(hd.DistributionError, "calldata"):
                hd.verify_receipts(value, [receipt], "sepolia", "rpc", safes, frozen)
        receipt["transaction"] = hd.rc3.normalize_safe_transaction(package, 1)
        with mock.patch.object(hd.rc3, "validate_safe_execution_receipt"), mock.patch.object(hd, "_decode_transfer_logs", return_value=[]):
            with self.assertRaisesRegex(hd.DistributionError, "transfer-event"):
                hd.verify_receipts(value, [receipt], "sepolia", "rpc", safes, frozen)

    def test_exact_event_reconciliation_and_idempotent_verification(self):
        value = manifest(1)
        safes = safes_manifest()
        package = hd._packages(value, safes)[0]
        frozen = frozen_context(value, [package], safes, starting_nonce=1)
        receipt = {"safe": SOURCE, "nonce": 1, "safeTxHash": "0x" + "5" * 64, "signers": ["0x" + "6" * 40, "0x" + "7" * 40], "blockNumber": 100, "transactionHash": "0x" + "4" * 64, "transaction": hd.rc3.normalize_safe_transaction(package, 1), "rawReceipt": {"logs": [], "gasUsed": "0x5208", "blockHash": "0x" + "8" * 64}}
        events = [(SOURCE, value["records"][0]["destinationAddress"], int(value["records"][0]["v2RawAmount"]))]
        invariant = {
            "totalSupplyRaw": "1000",
            "marketOpen": "true",
            "paused": "false",
            "implementationSlot": "0x" + "0" * 63 + "1",
            "roleBindings": {
                name: {
                    "role": "0x" + f"{index:064x}",
                    "account": SOURCE,
                    "hasRole": "true",
                }
                for index, name in enumerate(
                    (
                        "DEFAULT_ADMIN_ROLE",
                        "UPGRADER_ROLE",
                        "UNPAUSER_ROLE",
                        "MARKET_MANAGER_ROLE",
                        "PAUSER_ROLE",
                    )
                )
            },
        }
        with mock.patch.object(hd.rc3, "validate_safe_execution_receipt"), mock.patch.object(hd, "_decode_transfer_logs", return_value=events), mock.patch.object(hd, "_balance_at", side_effect=[2_000_000, 1_000_000, 0, 1_000_000, 2_000_000, 1_000_000, 0, 1_000_000]), mock.patch.object(hd, "_distribution_invariants", side_effect=[invariant, invariant, invariant, invariant]):
            first = hd.verify_receipts(value, [copy.deepcopy(receipt)], "sepolia", "rpc", safes, frozen)
            second = hd.verify_receipts(value, [copy.deepcopy(receipt)], "sepolia", "rpc", safes, frozen)
        self.assertEqual(first, second)
        self.assertEqual(first["status"], "VERIFIED_IDEMPOTENT")
        reconciliation = hd.build_reconciliation_document(
            value, "sepolia", frozen, first
        )
        schema = json.loads(
            (hd.ROOT / "config/holder-distribution-reconciliation.schema.json").read_text()
        )
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(
            reconciliation
        )

    def test_call_only_execution_is_valid_but_outer_target_and_later_nonce_fail(self):
        value = manifest(2)
        safes = safes_manifest()
        package = hd._packages(value, safes)[0]
        call_only = {
            "kind": "MULTISEND_CALL_ONLY",
            "address": hd.MULTISEND_CALL_ONLY,
            "runtimeCodeHash": hd.MULTISEND_CALL_ONLY_RUNTIME_CODE_HASH,
            "operation": 1,
        }
        execution = {
            "safeTxHash": "0x" + "5" * 64,
            "transactionHash": "0x" + "4" * 64,
            "blockNumber": 100,
            "blockHash": "0x" + "8" * 64,
        }
        frozen = frozen_context(
            value, [package], safes, starting_nonce=9,
            executed_executors=[call_only], executions=[execution],
            source_balance=10_000_000,
        )
        receipt = {
            "safe": SOURCE,
            "nonce": 9,
            "safeTxHash": execution["safeTxHash"],
            "signers": ["0x" + "6" * 40, "0x" + "7" * 40],
            "blockNumber": 100,
            "transactionHash": execution["transactionHash"],
            "transaction": hd._normalize_with_outer_executor(package, 9, call_only),
            "rawReceipt": {
                "logs": [],
                "gasUsed": "0x5208",
                "blockHash": execution["blockHash"],
            },
        }
        events = [
            (SOURCE, record["destinationAddress"], int(record["v2RawAmount"]))
            for record in value["records"]
        ]
        invariant = {
            "totalSupplyRaw": "1000", "marketOpen": "false", "paused": "false",
            "implementationSlot": "0x01", "roleBindings": {},
        }
        with (
            mock.patch.object(hd.rc3, "validate_safe_execution_receipt"),
            mock.patch.object(hd.rc3, "code_hash", return_value=hd.MULTISEND_CALL_ONLY_RUNTIME_CODE_HASH),
            mock.patch.object(hd, "_decode_transfer_logs", return_value=events),
            mock.patch.object(hd, "_balance_at", side_effect=[10_000_000, 7_000_000, 0, 1_000_000, 0, 2_000_000]),
            mock.patch.object(hd, "_distribution_invariants", side_effect=[invariant, invariant]),
        ):
            result = hd.verify_receipts(value, [copy.deepcopy(receipt)], "sepolia", "rpc", safes, frozen)
        self.assertEqual(result["batches"][0]["executedOuterExecutor"]["kind"], "MULTISEND_CALL_ONLY")

        wrong_outer = copy.deepcopy(receipt)
        wrong_outer["transaction"] = hd._normalize_with_outer_executor(
            package, 9, hd._outer_executor_from_package(package, safes)
        )
        with (
            mock.patch.object(hd.rc3, "validate_safe_execution_receipt"),
            mock.patch.object(hd.rc3, "code_hash", return_value=hd.MULTISEND_CALL_ONLY_RUNTIME_CODE_HASH),
        ):
            with self.assertRaisesRegex(hd.DistributionError, "outer target"):
                hd.verify_receipts(value, [wrong_outer], "sepolia", "rpc", safes, frozen)

        replay = copy.deepcopy(receipt)
        replay["nonce"] = 10
        replay["transaction"] = hd._normalize_with_outer_executor(package, 10, call_only)
        with self.assertRaisesRegex(hd.DistributionError, "frozen preflight"):
            hd.verify_receipts(value, [replay], "sepolia", "rpc", safes, frozen)

    def test_noncanonical_multisend_executor_is_rejected_before_code_lookup(self):
        value = manifest(2)
        safes = safes_manifest()
        package = hd._packages(value, safes)[0]
        rogue_executor = {
            "kind": "MULTISEND",
            "address": "0x2000000000000000000000000000000000000004",
            "runtimeCodeHash": "0x" + "3" * 64,
            "operation": 1,
        }
        execution = {
            "safeTxHash": "0x" + "5" * 64,
            "transactionHash": "0x" + "4" * 64,
            "blockNumber": 100,
            "blockHash": "0x" + "8" * 64,
        }
        frozen = frozen_context(
            value, [package], safes, starting_nonce=9,
            executed_executors=[rogue_executor], executions=[execution],
        )
        receipt = {
            "safe": SOURCE,
            "nonce": 9,
            "safeTxHash": execution["safeTxHash"],
            "blockNumber": 100,
            "transactionHash": execution["transactionHash"],
            "transaction": hd._normalize_with_outer_executor(package, 9, rogue_executor),
        }
        with (
            mock.patch.object(hd.rc3, "validate_safe_execution_receipt"),
            mock.patch.object(hd.rc3, "code_hash") as code_hash,
        ):
            with self.assertRaisesRegex(hd.DistributionError, "configured Safe topology"):
                hd.verify_receipts(value, [receipt], "sepolia", "rpc", safes, frozen)
        code_hash.assert_not_called()

    def test_committed_public_evidence_and_separate_outflow_are_tamper_evident(self):
        root = hd.ROOT / "artifacts/mainnet/holder-distribution"
        evidence_paths = [
            root / "bbe11886c86d/receipts/batch-001-public-evidence.json",
            root / "bbe11886c86d/receipts/batch-002-public-evidence.json",
            root
            / "source-outflows/rewards-y1-safe-nonce-002-direct-100000-bini-public-evidence.json",
        ]
        evidence = [hd.load_public_execution_evidence(path) for path in evidence_paths]
        self.assertEqual(
            [item["safeExecution"]["nonce"] for item in evidence], [0, 1, 2]
        )
        self.assertEqual(
            [item["safeConfiguration"]["threshold"] for item in evidence],
            [2, 2, 2],
        )
        self.assertEqual(
            evidence[2]["safeExecution"]["safeTxHash"].lower(),
            "0xfdaecc9e82539aaac0732e2be409a46ee53fc79b346a4defbcd8dd531062a416",
        )
        self.assertEqual(
            evidence[2]["safeTransactionService"]["transactionHash"].lower(),
            "0xd8ce48fc4a29aae47c5bb0e23d7a8b4ea4850bb66dc93b49b205ff1ff924c924",
        )
        self.assertEqual(evidence[2]["safeTransactionService"]["blockNumber"], 25696283)

        tampered = copy.deepcopy(evidence[0])
        tampered["rawReceipt"]["gasUsed"] = "0x1"
        with self.assertRaisesRegex(
            hd.DistributionError, "does not attest the canonical chain evidence"
        ):
            hd.validate_public_execution_evidence(tampered)

        manifest_document = hd.load_manifest(
            root / "rewards-y1-direct-holder-distribution-25690239.json"
        )
        reconciliation = json.loads(
            (root / "bbe11886c86d/reconciliation.json").read_text(encoding="utf-8")
        )
        self.assertEqual(reconciliation["executedRecipientCount"], 28)
        self.assertEqual(
            reconciliation["executedTotalRaw"], manifest_document["totalAmountRaw"]
        )
        self.assertEqual(len(reconciliation["separateSourceOutflows"]), 1)
        outflow = reconciliation["separateSourceOutflows"][0]
        self.assertEqual(outflow["safeNonce"], 2)
        self.assertEqual(outflow["amountRaw"], "100000000000000000000000")
        self.assertEqual(
            outflow["recipient"].lower(),
            "0x2ee853b1cfdfb79c8cb2502a404ddda8b733c401",
        )
        self.assertNotIn(
            outflow["recipient"].lower(),
            {
                record["destinationAddress"].lower()
                for record in manifest_document["records"]
            },
        )
        accounting = reconciliation["sourceAccounting"]
        self.assertEqual(
            int(accounting["openingBalanceRaw"])
            - int(accounting["totalReceiptedOutflowRaw"]),
            int(accounting["closingBalanceRaw"]),
        )
        self.assertEqual(accounting["separateReceiptedOutflowRaw"], outflow["amountRaw"])

    def test_mainnet_supersession_and_call_only_execution_state_are_frozen(self):
        current = hd.load_manifest(
            hd.ROOT / "artifacts/mainnet/holder-distribution/rewards-y1-direct-holder-distribution-25690239.json"
        )
        frozen = hd.load_frozen_execution(current, "mainnet", hd.rc3.default_safes("mainnet"))
        self.assertEqual(frozen["entry"]["state"], "EXECUTED")
        self.assertEqual(
            [item["expectedSafeNonce"] for item in frozen["entry"]["packages"]], [0, 1]
        )
        self.assertEqual(
            {item["executedOuterExecutor"]["kind"] for item in frozen["entry"]["packages"]},
            {"MULTISEND_CALL_ONLY"},
        )
        reconciliation_path = hd.ROOT / "artifacts/mainnet/holder-distribution/bbe11886c86d/reconciliation.json"
        reconciliation = json.loads(reconciliation_path.read_text())
        self.assertEqual(reconciliation["manifestHash"], current["manifestHash"])
        self.assertEqual(reconciliation["distributionPayloadSha256"], hd.distribution_payload_sha256(current))
        self.assertEqual(
            reconciliation["economicReplayFingerprint"],
            hd.economic_replay_fingerprint(current),
        )
        self.assertEqual(reconciliation["executionStateFileSha256"], frozen["stateFileSha256"])
        self.assertEqual(
            [item["safeNonce"] for item in reconciliation["batches"]], [0, 1]
        )
        self.assertEqual(
            sum(int(item["batchAmountRaw"]) for item in reconciliation["batches"]),
            int(current["totalAmountRaw"]),
        )

        old = hd.load_manifest(
            hd.ROOT / "artifacts/mainnet/holder-distribution/rewards-y1-direct-holder-distribution-25680981.json"
        )
        with self.assertRaisesRegex(hd.DistributionError, "SUPERSEDED"):
            hd._require_manifest_lifecycle(old, "mainnet", action="package regeneration")
        with self.assertRaisesRegex(hd.DistributionError, "SUPERSEDED"):
            hd._require_manifest_lifecycle(old, "mainnet", action="receipt verification")
        refrozen_old = copy.deepcopy(old)
        refrozen_old["ownerApprovalReference"] = "DIFFERENT-METADATA-SAME-ECONOMIC-PAYLOAD"
        refreeze(refrozen_old)
        with self.assertRaisesRegex(hd.DistributionError, "metadata refreeze/replay"):
            hd._require_manifest_lifecycle(refrozen_old, "mainnet", action="package regeneration")

        numerically_refrozen = copy.deepcopy(current)
        numerically_refrozen["chainId"] = int(numerically_refrozen["chainId"])
        numerically_refrozen["records"][0]["v2RawAmount"] = (
            "0" + str(numerically_refrozen["records"][0]["v2RawAmount"])
        )
        numerically_refrozen["records"][0]["batch"] = int(
            numerically_refrozen["records"][0]["batch"]
        )
        numerically_refrozen["records"][0]["indexInBatch"] = (
            "0" + str(numerically_refrozen["records"][0]["indexInBatch"])
        )
        refreeze(numerically_refrozen)
        hd.validate_manifest(numerically_refrozen)
        self.assertEqual(
            hd.distribution_payload_sha256(numerically_refrozen),
            hd.distribution_payload_sha256(current),
        )
        with self.assertRaisesRegex(hd.DistributionError, "metadata refreeze/replay"):
            hd._require_manifest_lifecycle(
                numerically_refrozen, "mainnet", action="package regeneration"
            )

        rebatched = copy.deepcopy(current)
        rebatched["batchSizeLimit"] = "14"
        for position, record in enumerate(rebatched["records"]):
            record["batch"] = str(position // 14 + 1)
            record["indexInBatch"] = str(position % 14 + 1)
        refreeze(rebatched)
        hd.validate_manifest(rebatched)
        self.assertNotEqual(
            hd.distribution_payload_sha256(rebatched),
            hd.distribution_payload_sha256(current),
        )
        self.assertEqual(
            hd.economic_replay_fingerprint(rebatched),
            hd.economic_replay_fingerprint(current),
        )
        with self.assertRaisesRegex(hd.DistributionError, "metadata refreeze/replay"):
            hd._require_manifest_lifecycle(
                rebatched, "mainnet", action="package regeneration"
            )

        partial_replay = copy.deepcopy(current)
        partial_replay["records"] = [copy.deepcopy(current["records"][0])]
        partial_replay["records"][0]["batch"] = "1"
        partial_replay["records"][0]["indexInBatch"] = "1"
        partial_replay["recipientCount"] = "1"
        partial_replay["totalAmountRaw"] = partial_replay["records"][0]["v2RawAmount"]
        partial_replay["ownerApprovalReference"] = "UNREGISTERED-PARTIAL-REPLAY-TEST"
        refreeze(partial_replay)
        hd.validate_manifest(partial_replay)
        self.assertNotEqual(
            hd.economic_replay_fingerprint(partial_replay),
            hd.economic_replay_fingerprint(current),
        )
        with self.assertRaisesRegex(hd.DistributionError, "partial economic replay"):
            hd._require_manifest_lifecycle(
                partial_replay, "mainnet", action="package regeneration"
            )

        relabeled_partial = copy.deepcopy(partial_replay)
        relabeled_partial["sourceAllocationId"] = "rewards-year-2-reserve"
        for record in relabeled_partial["records"]:
            record["sourceAllocationId"] = "rewards-year-2-reserve"
        refreeze(relabeled_partial)
        hd.validate_manifest(relabeled_partial)
        with self.assertRaisesRegex(hd.DistributionError, "partial economic replay"):
            hd._require_manifest_lifecycle(
                relabeled_partial, "mainnet", action="package regeneration"
            )

        state_path = hd.ROOT / "artifacts/mainnet/holder-distribution/execution-state.json"
        invalid_state = json.loads(state_path.read_text(encoding="utf-8"))
        non_current = next(
            entry
            for entry in invalid_state["manifests"]
            if entry["manifestHash"].lower()
            != invalid_state["currentManifestHash"].lower()
        )
        non_current["state"] = "ACTIVE"
        non_current["supersededBy"] = None
        with tempfile.TemporaryDirectory() as temporary:
            invalid_state_path = Path(temporary) / "execution-state.json"
            invalid_state_path.write_text(
                json.dumps(invalid_state, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(hd.DistributionError, "ACTIVE.*current"):
                hd.load_execution_state("mainnet", invalid_state_path)

        historical_state = json.loads(state_path.read_text(encoding="utf-8"))
        future_current = next(
            entry
            for entry in historical_state["manifests"]
            if entry["manifestHash"].lower()
            != historical_state["currentManifestHash"].lower()
        )
        future_current["state"] = "ACTIVE"
        future_current["supersededBy"] = None
        future_current["reason"] = "test future current manifest"
        historical_state["currentManifestHash"] = future_current["manifestHash"]
        with tempfile.TemporaryDirectory() as temporary:
            historical_state_path = Path(temporary) / "execution-state.json"
            historical_state_path.write_text(
                json.dumps(historical_state, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            loaded = hd.load_execution_state("mainnet", historical_state_path)
        self.assertEqual(
            [entry["state"] for entry in loaded["manifests"]],
            ["ACTIVE", "EXECUTED"],
        )

    def test_frozen_package_substitution_is_rejected(self):
        value = manifest(2)
        safes = safes_manifest()
        package = hd._packages(value, safes)[0]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            artifact_root = root / "artifacts/sepolia/holder-distribution"
            package_root = artifact_root / value["manifestHash"].split(":", 1)[1][:12]
            package_root.mkdir(parents=True)
            manifest_path = artifact_root / "manifest.json"
            package_path = package_root / "batch-001-safe-package.json"
            preflight_path = package_root / "preflight.json"
            manifest_path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")
            package_path.write_text(json.dumps(package, indent=2, sort_keys=True) + "\n")
            preflight = {
                "schemaVersion": "1.0", "network": "sepolia", "manifestHash": value["manifestHash"],
                "sourceCommit": "1" * 40, "sourceSafe": SOURCE, "tokenProxy": TOKEN,
                "startingSafeNonce": 3,
                "packages": [{
                    "batchNumber": 1, "expectedSafeNonce": 3,
                    "package": str(package_path.relative_to(root)),
                }],
            }
            preflight_path.write_text(json.dumps(preflight, indent=2, sort_keys=True) + "\n")
            state = {
                "schemaVersion": "1.0", "network": "sepolia", "chainId": 11155111,
                "currentManifestHash": value["manifestHash"], "observedAt": "2026-10-08T00:00:00Z",
                "sourceOutflows": [],
                "manifests": [{
                    "manifestHash": value["manifestHash"],
                    "distributionPayloadSha256": hd.distribution_payload_sha256(value),
                    "economicReplayFingerprint": hd.economic_replay_fingerprint(value),
                    "manifestPath": str(manifest_path.relative_to(root)),
                    "manifestFileSha256": hd.file_sha256(manifest_path), "sourceCommit": "1" * 40,
                    "state": "ACTIVE", "supersededBy": None, "reason": "test active package",
                    "timelock": "0x2000000000000000000000000000000000000004",
                    "preflight": {
                        "path": str(preflight_path.relative_to(root)),
                        "fileSha256": hd.file_sha256(preflight_path),
                        "canonicalJsonSha256": hd.canonical_json_sha256(preflight),
                        "startingSafeNonce": 3,
                    },
                    "packages": [{
                        "batchNumber": 1, "expectedSafeNonce": 3,
                        "path": str(package_path.relative_to(root)),
                        "fileSha256": hd.file_sha256(package_path),
                        "canonicalJsonSha256": hd.canonical_json_sha256(package),
                        "plannedOuterExecutor": hd._outer_executor_from_package(package, safes),
                        "executedOuterExecutor": None, "execution": None,
                        "receiptEvidence": None,
                    }],
                }],
            }
            state_path = artifact_root / hd.EXECUTION_STATE_FILENAME
            state_path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")
            with mock.patch.object(hd, "ROOT", root):
                loaded = hd.load_frozen_execution(value, "sepolia", safes)
                self.assertEqual(len(loaded["packages"]), 1)
                substituted = copy.deepcopy(package)
                substituted["meta"]["name"] = "substituted"
                package_path.write_text(json.dumps(substituted, indent=2, sort_keys=True) + "\n")
                with self.assertRaisesRegex(hd.DistributionError, "file SHA-256"):
                    hd.load_frozen_execution(value, "sepolia", safes)

                package_path.write_text(json.dumps(package, indent=2, sort_keys=True) + "\n")
                changed_preflight = copy.deepcopy(preflight)
                changed_preflight["sourceCommit"] = "2" * 40
                preflight_path.write_text(json.dumps(changed_preflight, indent=2, sort_keys=True) + "\n")
                state["manifests"][0]["preflight"]["fileSha256"] = hd.file_sha256(preflight_path)
                state["manifests"][0]["preflight"]["canonicalJsonSha256"] = hd.canonical_json_sha256(changed_preflight)
                state_path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")
                with self.assertRaisesRegex(hd.DistributionError, "sourceCommit"):
                    hd.load_frozen_execution(value, "sepolia", safes)


if __name__ == "__main__":
    unittest.main()

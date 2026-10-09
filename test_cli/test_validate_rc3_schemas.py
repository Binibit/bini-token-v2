import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jsonschema import Draft202012Validator, FormatChecker


MODULE_PATH = Path(__file__).resolve().parents[1] / "tools" / "validate-rc3-schemas.py"
SPEC = importlib.util.spec_from_file_location("validate_rc3_schemas", MODULE_PATH)
validator = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules[SPEC.name] = validator
SPEC.loader.exec_module(validator)


class ValidateRC3SchemasTest(unittest.TestCase):
    def test_broad_or_private_artifact_roots_are_rejected_before_traversal(self):
        repository = MODULE_PATH.parents[1]
        with self.assertRaisesRegex(ValueError, "too broad"):
            validator.validate([repository / "artifacts"])
        with self.assertRaisesRegex(ValueError, "forbidden private wallet"):
            validator.load_object(
                repository
                / "artifacts/mainnet/market-making-wallets-1000/never-read.json"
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
            real_lstat = validator.os.lstat

            def tracked_lstat(path):
                inspected.append(Path(path))
                return real_lstat(path)

            with (
                mock.patch.object(validator, "ROOT", root),
                mock.patch.object(
                    validator,
                    "FORBIDDEN_PRIVATE_ROOT",
                    root / "artifacts/mainnet/market-making-wallets-1000",
                ),
                mock.patch.object(
                    validator.os, "lstat", side_effect=tracked_lstat
                ),
                self.assertRaisesRegex(ValueError, "must not traverse a symlink"),
            ):
                validator.load_object(child)
            self.assertIn(alias, inspected)
            self.assertNotIn(child, inspected)

    def test_historical_unsealed_evidence_uses_the_draft_schema(self):
        path = Path("artifacts/anvil-rc3a/rc3/evidence/RC3_EVIDENCE_MANIFEST.json")
        evidence = {
            "schemaVersion": "1.0",
            "network": "anvil-rc3a",
            "chainId": 31337,
            "sourceCommit": "e67e18ab09820bf5f9feaceee69419f85ef7b909",
            "workingTreeClean": False,
            "files": [
                {
                    "path": "test-logs/release.log",
                    "sha256": "1" * 64,
                    "size": 1,
                }
            ],
            "requiredCategories": ["tests"],
            "presentCategories": ["tests"],
            "createdAt": "2026-08-03T20:29:22+00:00",
        }
        self.assertFalse(evidence["workingTreeClean"])
        self.assertNotIn("artifactSourceCommits", evidence)
        with (
            mock.patch.object(
                validator, "HISTORICAL_DRAFT_EVIDENCE_PATH", path
            ),
            mock.patch.object(
                validator,
                "HISTORICAL_DRAFT_EVIDENCE_CANONICAL_SHA256",
                validator.canonical_object_sha256(evidence),
            ),
        ):
            self.assertEqual(
                validator.schema_for(path, evidence),
                "rc3-evidence-manifest-draft.schema.json",
            )
            self.assertEqual(
                validator.schema_for(
                    Path("other/RC3_EVIDENCE_MANIFEST.json"), evidence
                ),
                "rc3-evidence-manifest.schema.json",
            )
            tampered = dict(evidence, createdAt="2026-08-03T20:29:23+00:00")
            self.assertEqual(
                validator.schema_for(path, tampered),
                "rc3-evidence-manifest.schema.json",
            )
        self.assertEqual(
            validator.schema_for(
                path,
                {"workingTreeClean": True, "artifactSourceCommits": {}},
            ),
            "rc3-evidence-manifest.schema.json",
        )
        schema = validator.load_object(
            validator.SCHEMA_DIR / "rc3-evidence-manifest-draft.schema.json"
        )
        Draft202012Validator.check_schema(schema)
        Draft202012Validator(
            schema, format_checker=FormatChecker()
        ).validate(evidence)

    def test_holder_distribution_state_and_reconciliation_are_recognized(self):
        root = MODULE_PATH.parents[1] / "artifacts/mainnet/holder-distribution"
        state_path = root / "execution-state.json"
        reconciliation_path = root / "bbe11886c86d/reconciliation.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        reconciliation = json.loads(reconciliation_path.read_text(encoding="utf-8"))
        self.assertEqual(
            validator.schema_for(state_path, state),
            "holder-distribution-execution-state.schema.json",
        )
        self.assertEqual(
            validator.schema_for(reconciliation_path, reconciliation),
            "holder-distribution-reconciliation.schema.json",
        )

    def test_canonical_holder_distribution_tree_passes_schema_gate(self):
        root = MODULE_PATH.parents[1] / "artifacts/mainnet/holder-distribution"
        checked, recognized = validator.validate([root])
        self.assertGreaterEqual(checked, 10)
        self.assertEqual(recognized, 7)


if __name__ == "__main__":
    unittest.main()

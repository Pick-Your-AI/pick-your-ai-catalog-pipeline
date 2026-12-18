"""Synthetic tests for contract version dispatch and migration (CP-02.03)."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from jsonschema.exceptions import SchemaError

from src.contracts import migration as mig


def manifest():
    return {
        "schema_version": "catalog-pipeline-contract-manifest-draft-0.1.0",
        "synthetic": True,
        "manifest_id": "urn:pya:synthetic:manifest:one",
        "contract_id": "synthetic-contract",
        "versions": [
            {"version": "1.0.0", "status": "retired", "frozen": True},
            {"version": "2.0.0", "status": "deprecated", "frozen": False},
            {"version": "2.1.0", "status": "supported", "frozen": False},
            {"version": "3.0.0", "status": "supported", "frozen": False},
        ],
        "changes": [
            {"id": "c1", "from_version": "2.0.0", "to_version": "2.1.0",
             "compatibility_class": "additive_pipeline", "migration_id": None},
            {"id": "c2", "from_version": "2.1.0", "to_version": "3.0.0",
             "compatibility_class": "breaking_shared_wire", "migration_id": "m1"},
        ],
        "migrations": [{
            "id": "m1", "from_version": "2.1.0", "to_version": "3.0.0",
            "transform_version": "1.0.0", "reversible": True,
            "steps": [{"op": "rename", "field": "name", "to": "display_name"}],
            "consumer_acceptance": {"status": "accepted", "ref": "urn:pya:synthetic:receipt:one",
                                    "synthetic": True},
        }],
    }


RECORD = (b'{"id":"urn:pya:synthetic:rec:1","name":"Alpha","count":12345678901234567890123,'
          b'"price":"0.10","note":null,"source_id":"urn:pya:synthetic:source:a"}')


class DispatchTest(unittest.TestCase):
    def test_known_versions(self):
        m = manifest()
        self.assertEqual(mig.dispatch(m, "2.1.0"), "read")
        self.assertEqual(mig.dispatch(m, "2.0.0"), "read_deprecated")
        self.assertEqual(mig.dispatch(m, "1.0.0"), "reject_retired_version")

    def test_unknown_and_odd_versions_rejected(self):
        m = manifest()
        for v in ("9.9.9", "", "2.1", None, 2, "2.1.0 "):
            self.assertEqual(mig.dispatch(m, v), "reject_unknown_version")

    def test_invalid_manifest_rejects_everything(self):
        m = manifest()
        m["changes"][1]["migration_id"] = None
        self.assertIn("breaking_change_without_migration", mig.manifest_errors(m))
        self.assertEqual(mig.dispatch(m, "2.1.0"), "reject_manifest_invalid")

    def test_manifest_rules(self):
        cases = {
            "migration_targets_frozen_version": lambda m: m["migrations"][0].update(to_version="1.0.0"),
            "additive_change_with_migration": lambda m: m["changes"][0].update(migration_id="m1"),
            "acceptance_ref_mismatch": lambda m: m["migrations"][0]["consumer_acceptance"].update(ref=None),
            "duplicate_version": lambda m: m["versions"].append(dict(m["versions"][0])),
            "reversible_migration_drops_field":
                lambda m: m["migrations"][0]["steps"].append({"op": "drop", "field": "x"}),
        }
        for code, edit in cases.items():
            m = manifest()
            edit(m)
            self.assertIn(code, mig.manifest_errors(m), code)

    def test_unknown_manifest_property_rejected(self):
        m = manifest()
        m["extra"] = 1
        self.assertEqual(mig.manifest_errors(m), ["manifest_schema_invalid"])

    def test_rename_onto_a_step_field_rejected(self):
        m = manifest()
        m["migrations"][0].update(reversible=False, steps=[
            {"op": "drop", "field": "note"}, {"op": "rename", "field": "name", "to": "note"}])
        self.assertIn("rename_target_is_step_field", mig.manifest_errors(m))
        with self.assertRaises(mig.MigrationError) as ctx:
            mig.migrate(m, mig.initial_state(manifest(), "2.1.0", RECORD), "3.0.0")
        self.assertEqual(str(ctx.exception), "manifest_invalid")

    def test_malformed_schema_is_refused(self):
        original = mig.SCHEMA_PATH
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.schema.json"
            bad.write_text('{"type": "object", "title": 5}', encoding="utf-8")
            mig.SCHEMA_PATH = bad
            try:
                with self.assertRaises(SchemaError):
                    mig.manifest_errors(manifest())
            finally:
                mig.SCHEMA_PATH = original

    def test_non_synthetic_manifest_rejected(self):
        m = manifest()
        m["synthetic"] = False
        self.assertEqual(mig.manifest_errors(m), ["manifest_schema_invalid"])


class MigrationTest(unittest.TestCase):
    def state(self):
        return mig.initial_state(manifest(), "2.1.0", RECORD)

    def test_migrate_keeps_original_bytes_ids_and_numbers(self):
        s = self.state()
        out = mig.migrate(manifest(), s, "3.0.0")
        data = json.loads(out.raw)
        self.assertEqual(data["display_name"], "Alpha")
        self.assertNotIn("name", data)
        self.assertEqual(data["count"], 12345678901234567890123)
        self.assertEqual(data["price"], "0.10")
        self.assertIsNone(data["note"])
        self.assertEqual(data["id"], "urn:pya:synthetic:rec:1")
        self.assertEqual(out.packet["original_bytes"], RECORD)
        self.assertEqual(out.packet["original_sha256"], hashlib.sha256(RECORD).hexdigest())
        self.assertEqual(out.packet["transform_version"], "1.0.0")
        self.assertEqual(s.raw, RECORD)

    def test_no_default_injection(self):
        out = mig.migrate(manifest(), self.state(), "3.0.0")
        self.assertEqual(set(json.loads(out.raw)),
                         {"id", "display_name", "count", "price", "note", "source_id"})

    def test_rollback_returns_exact_original(self):
        back = mig.rollback(mig.migrate(manifest(), self.state(), "3.0.0"))
        self.assertEqual((back.version, back.raw), ("2.1.0", RECORD))

    def test_rollback_detects_corrupt_original(self):
        out = mig.migrate(manifest(), self.state(), "3.0.0")
        bad = mig.State(out.version, out.raw, dict(out.packet, original_bytes=RECORD + b" "))
        with self.assertRaises(mig.MigrationError):
            mig.rollback(bad)

    def test_unreversible_or_unmigrated_rollback_refused(self):
        with self.assertRaises(mig.MigrationError):
            mig.rollback(self.state())
        m = manifest()
        m["migrations"][0]["reversible"] = False
        out = mig.migrate(m, mig.initial_state(m, "2.1.0", RECORD), "3.0.0")
        with self.assertRaises(mig.MigrationError):
            mig.rollback(out)

    def test_drop_is_recorded_not_lost(self):
        m = manifest()
        m["migrations"][0].update(reversible=False, steps=[{"op": "drop", "field": "note"}])
        out = mig.migrate(m, mig.initial_state(m, "2.1.0", RECORD), "3.0.0")
        self.assertEqual(out.packet["dropped_fields"], {"note": None})
        self.assertNotIn("note", json.loads(out.raw))

    def test_failures_keep_old_state(self):
        s = self.state()
        m = manifest()
        failing = {
            "no_unique_migration": (manifest(), "2.1.0"),
            "target_version_not_supported": (manifest(), "9.0.0"),
        }
        for code, (mf, target) in failing.items():
            with self.assertRaises(mig.MigrationError) as ctx:
                mig.migrate(mf, s, target)
            self.assertEqual(str(ctx.exception), code)
        m["migrations"][0]["steps"] = [{"op": "rename", "field": "missing", "to": "x"}]
        with self.assertRaises(mig.MigrationError):
            mig.migrate(m, s, "3.0.0")
        m["migrations"][0]["steps"] = [{"op": "rename", "field": "name", "to": "count"}]
        with self.assertRaises(mig.MigrationError):
            mig.migrate(m, s, "3.0.0")
        self.assertEqual((s.version, s.raw), ("2.1.0", RECORD))

    def test_renaming_an_id_key_is_refused(self):
        m = manifest()
        m["migrations"][0]["steps"] = [{"op": "rename", "field": "source_id", "to": "origin"}]
        with self.assertRaises(mig.MigrationError) as ctx:
            mig.migrate(m, self.state(), "3.0.0")
        self.assertEqual(str(ctx.exception), "id_changed")

    def test_renaming_id_to_another_id_or_onto_id_is_refused(self):
        s = self.state()
        for steps in (
            [{"op": "rename", "field": "source_id", "to": "material_id"}],
            [{"op": "rename", "field": "name", "to": "material_id"}],
        ):
            m = manifest()
            m["migrations"][0]["steps"] = steps
            with self.subTest(steps=steps), self.assertRaises(mig.MigrationError) as ctx:
                mig.migrate(m, s, "3.0.0")
            self.assertEqual(str(ctx.exception), "id_changed")
            self.assertEqual((s.version, s.raw), ("2.1.0", RECORD))

    def test_dropping_id_or_nested_provenance_container_is_refused(self):
        record_with_claims = (
            b'{"id":"urn:pya:synthetic:rec:1","name":"Alpha",'
            b'"claims":[{"claim_id":"urn:pya:synthetic:claim:1"}],'
            b'"source_id":"urn:pya:synthetic:source:a"}'
        )
        for field in ("id", "source_id", "claims"):
            m = manifest()
            m["migrations"][0].update(reversible=False, steps=[{"op": "drop", "field": field}])
            s = mig.initial_state(m, "2.1.0", record_with_claims)
            with self.subTest(field=field), self.assertRaises(mig.MigrationError) as ctx:
                mig.migrate(m, s, "3.0.0")
            self.assertEqual(str(ctx.exception), "id_changed")
            self.assertEqual((s.version, s.raw), ("2.1.0", record_with_claims))

    def test_state_and_packet_bind_contract_manifest_and_acceptance_ref(self):
        m = manifest()
        s = mig.initial_state(m, "2.1.0", RECORD)
        self.assertEqual((s.contract_id, s.manifest_id),
                         ("synthetic-contract", "urn:pya:synthetic:manifest:one"))
        out = mig.migrate(m, s, "3.0.0")
        self.assertEqual((out.contract_id, out.manifest_id),
                         ("synthetic-contract", "urn:pya:synthetic:manifest:one"))
        self.assertEqual(out.packet["contract_id"], "synthetic-contract")
        self.assertEqual(out.packet["manifest_id"], "urn:pya:synthetic:manifest:one")
        self.assertEqual(out.packet["consumer_acceptance_ref"], "urn:pya:synthetic:receipt:one")
        back = mig.rollback(out)
        self.assertEqual((back.contract_id, back.manifest_id),
                         ("synthetic-contract", "urn:pya:synthetic:manifest:one"))

        other_contract = manifest()
        other_contract["contract_id"] = "other-contract"
        with self.assertRaises(mig.MigrationError) as ctx:
            mig.migrate(other_contract, s, "3.0.0")
        self.assertEqual(str(ctx.exception), "contract_mismatch")

        other_manifest = manifest()
        other_manifest["manifest_id"] = "urn:pya:synthetic:manifest:two"
        with self.assertRaises(mig.MigrationError) as ctx:
            mig.migrate(other_manifest, s, "3.0.0")
        self.assertEqual(str(ctx.exception), "manifest_mismatch")

        with self.assertRaises(mig.MigrationError):
            mig.migrate(m, mig.State("2.1.0", RECORD), "3.0.0")

    def test_missing_consumer_acceptance_refused(self):
        m = manifest()
        m["migrations"][0]["consumer_acceptance"] = {"status": "not_accepted", "ref": None, "synthetic": True}
        with self.assertRaises(mig.MigrationError) as ctx:
            mig.migrate(m, mig.initial_state(m, "2.1.0", RECORD), "3.0.0")
        self.assertEqual(str(ctx.exception), "consumer_acceptance_missing")

    def test_synthetic_manifest_never_serves_production(self):
        with self.assertRaises(mig.MigrationError) as ctx:
            mig.migrate(manifest(), self.state(), "3.0.0", production=True)
        self.assertEqual(str(ctx.exception), "synthetic_manifest_in_production")

    def test_retired_or_unknown_source_refused(self):
        with self.assertRaises(mig.MigrationError):
            mig.initial_state(manifest(), "1.0.0", RECORD)
        with self.assertRaises(mig.MigrationError):
            mig.initial_state(manifest(), "7.0.0", RECORD)

    def test_bad_record_bytes_refused(self):
        for raw in (b"[]", b"not json", b'{"a":1.5}', b'{"a":NaN}', b'{"a":1,"a":2}', b"\xff"):
            with self.assertRaises(mig.MigrationError, msg=raw):
                mig.initial_state(manifest(), "2.1.0", raw)

    def test_deprecated_source_can_migrate_only_with_declared_path(self):
        s = mig.initial_state(manifest(), "2.0.0", RECORD)
        with self.assertRaises(mig.MigrationError):
            mig.migrate(manifest(), s, "3.0.0")

    def test_errors_do_not_echo_input(self):
        secret = b'{"token":"SECRET-VALUE","a":1.5}'
        with self.assertRaises(mig.MigrationError) as ctx:
            mig.initial_state(manifest(), "2.1.0", secret)
        self.assertNotIn("SECRET", str(ctx.exception))

    def test_huge_integer_refused_with_fixed_code(self):
        raw = b'{"id":"urn:pya:synthetic:rec:1","n":' + b"9" * 5000 + b"}"
        with self.assertRaises(mig.MigrationError) as ctx:
            mig.initial_state(manifest(), "2.1.0", raw)
        self.assertEqual(str(ctx.exception), "not_json")

    def test_float_refused_as_not_exact(self):
        with self.assertRaises(mig.MigrationError) as ctx:
            mig.initial_state(manifest(), "2.1.0", b'{"a":[{"b":1.5}]}')
        self.assertEqual(str(ctx.exception), "float_not_exact")

    def test_deep_nesting_refused(self):
        raw = b'{"a":' + b"[" * 100 + b"]" * 100 + b"}"
        with self.assertRaises(mig.MigrationError) as ctx:
            mig.initial_state(manifest(), "2.1.0", raw)
        self.assertEqual(str(ctx.exception), "not_json")

    def test_rollback_refuses_edited_or_missing_packet_binding(self):
        out = mig.migrate(manifest(), self.state(), "3.0.0")
        edits = (
            {"contract_id": "other-contract"},
            {"manifest_id": "urn:pya:synthetic:manifest:two"},
        )
        for edit in edits:
            bad = mig.State(out.version, out.raw, dict(out.packet, **edit),
                            contract_id=out.contract_id, manifest_id=out.manifest_id)
            with self.assertRaises(mig.MigrationError) as ctx:
                mig.rollback(bad)
            self.assertEqual(str(ctx.exception), "binding_mismatch")
        for key in ("contract_id", "manifest_id"):
            packet = {k: v for k, v in out.packet.items() if k != key}
            bad = mig.State(out.version, out.raw, packet,
                            contract_id=out.contract_id, manifest_id=out.manifest_id)
            with self.assertRaises(mig.MigrationError) as ctx:
                mig.rollback(bad)
            self.assertEqual(str(ctx.exception), "binding_mismatch")

    def test_manifest_not_mutated(self):
        m = manifest()
        before = copy.deepcopy(m)
        mig.migrate(m, mig.initial_state(m, "2.1.0", RECORD), "3.0.0")
        self.assertEqual(m, before)


if __name__ == "__main__":
    unittest.main()

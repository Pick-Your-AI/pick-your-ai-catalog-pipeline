"""Synthetic-only CP-05.01 identity tests (no network, no real entities)."""
import copy
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unicodedata
import unittest

from jsonschema import Draft202012Validator

from src.identity import (
    IDENTITY_KINDS,
    IdentityError,
    candidates_for_label,
    canonical_key,
    check_registry,
    relabel,
    resolve,
    validate_identity,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "examples/synthetic/identity-cases.json"
SCHEMA = json.loads((ROOT / "schemas/entity-identity.schema.json").read_text(encoding="utf-8"))
U = "urn:pya:synthetic:"
FAMILY = U + "model_family:alpha-orbit"
SENTINEL = "PRIVATE_SENTINEL_3749"


def load():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def registry():
    return load()["identities"]


def by_id(records, stable_id):
    return next(r for r in records if r["id"] == stable_id)


def release(version, local="alpha-orbit-new", **labels):
    return {"schema_version": "entity-identity-draft-0.1.0", "synthetic": True,
            "id": U + "model_release:" + local, "entity_kind": "model_release",
            "identity_key": {"family_id": FAMILY, "version": version},
            "labels": {"display_name": labels.get("name", "Orbit new"),
                       "slugs": labels.get("slugs", []), "aliases": labels.get("aliases", [])},
            "lifecycle": {"state": "active"}}


def codes(records):
    return {code for _, code in check_registry(records)}


class FixtureTests(unittest.TestCase):
    def test_fixture_registry_is_valid_and_schema_valid(self):
        records = registry()
        self.assertEqual(check_registry(records), [])
        validator = Draft202012Validator(SCHEMA)
        for record in records:
            with self.subTest(record=record["id"]):
                self.assertEqual(list(validator.iter_errors(record)), [])

    def test_fixture_covers_every_identity_kind(self):
        self.assertEqual({r["entity_kind"] for r in registry()}, set(IDENTITY_KINDS))

    def test_each_rejected_case_fails_with_only_its_code(self):
        data = load()
        for case in data["rejected_cases"]:
            with self.subTest(case=case["case_id"]):
                self.assertEqual(codes(data["identities"] + [case["record"]]), {case["expected_code"]})

    def test_fixture_stays_synthetic(self):
        data = load()
        self.assertIs(data["synthetic"], True)
        for record in data["identities"]:
            self.assertIs(record["synthetic"], True)
            self.assertTrue(record["id"].startswith(U))


class NoCollapseTests(unittest.TestCase):
    """Acceptance: family, release, checkpoint and offering never share one identity."""

    def test_kind_is_part_of_the_key(self):
        org = U + "org:alpha"
        tool = canonical_key("tool", {"publisher_id": org, "product_ref": "orbit"})
        app = canonical_key("application", {"publisher_id": org, "product_ref": "orbit"})
        self.assertNotEqual(tool, app)

    def test_family_release_checkpoint_and_offering_keys_differ(self):
        records = registry()
        chain = ["model_family:alpha-orbit", "model_release:alpha-orbit-2",
                 "model_artifact:alpha-orbit-2-weights", "provider_offering:cloud-orbit-2-eu"]
        keys = {canonical_key(r["entity_kind"], r["identity_key"])
                for r in (by_id(records, U + local) for local in chain)}
        self.assertEqual(len(keys), 4)

    def test_one_stable_id_cannot_name_two_kinds(self):
        records = registry()
        clash = copy.deepcopy(by_id(records, U + "model_artifact:alpha-orbit-2-weights"))
        clash["id"] = U + "model_release:alpha-orbit-2"
        clash["identity_key"]["sha256"] = "1" * 64
        self.assertEqual(codes(records + [clash]), {"duplicate_id"})

    def test_release_cannot_reference_itself(self):
        record = release("9.0.0")
        record["identity_key"]["family_id"] = record["id"]
        self.assertIn("self_reference", validate_identity(record))

    def test_non_reference_component_matching_id_is_not_self_reference(self):
        org_id = U + "organization:self-named"
        org = {
            "schema_version": "entity-identity-draft-0.1.0",
            "synthetic": True,
            "id": org_id,
            "entity_kind": "organization",
            "identity_key": {"org_ref": org_id},
            "labels": {"display_name": "Self Named Org", "slugs": [], "aliases": []},
            "lifecycle": {"state": "active"},
        }
        self.assertEqual(validate_identity(org), [])
        self.assertEqual(check_registry([org]), [])

    def test_release_must_point_to_a_family_not_a_release(self):
        record = release("9.0.0")
        record["identity_key"]["family_id"] = U + "model_release:alpha-orbit-2"
        self.assertEqual(codes(registry() + [record]), {"wrong_kind_reference"})


class PinnedReleaseTests(unittest.TestCase):
    def test_floating_and_range_versions_are_rejected(self):
        for version in ["latest", "LATEST", "Stable", "current", "main", "head", "nightly", "*",
                        "^1", "~1.2", ">=1.0", "1.x", "1.*", "1.0||2.0", "1.0,2.0", "=1.0",
                        "1.0-stable", "v2-current", "2026-default", "v2-nightly",
                        "1.x.0", "1.0.x-beta", "1.+", "1.0.+"]:
            with self.subTest(version=version):
                self.assertEqual(validate_identity(release(version)), ["unpinned_version"])

    def test_malformed_versions_are_rejected_without_cleanup(self):
        for version in ["", " 1.0", "1.0 ", "1.0\n", "1. 0", 1, None, "\ud800"]:
            with self.subTest(version=version):
                self.assertEqual(validate_identity(release(version)), ["component_type"])

    def test_unhashable_lifecycle_state_and_non_str_id_return_codes_without_crashing(self):
        for bad_state in ([], {}, None, 1):
            with self.subTest(bad_state=bad_state):
                record = release("1.0.0")
                record["lifecycle"] = {"state": bad_state}
                self.assertEqual(validate_identity(record), ["lifecycle"])
                self.assertEqual(check_registry([record]), [(0, "lifecycle")])
        bad_id = release("1.0.0")
        bad_id["id"] = None
        bad_id["identity_key"] = {"family_id": None, "version": "1.0.0"}
        self.assertNotIn("self_reference", validate_identity(bad_id))

    def test_exact_versions_are_accepted(self):
        for version in ["1.0.0", "2026-06-01", "v2", "1.0.0-rc.1", "20260601T000000Z",
                        "1.0.0+20130313", "1.0.0-next.5"]:
            with self.subTest(version=version):
                self.assertEqual(validate_identity(release(version)), [])

    def test_floating_provider_route_is_rejected(self):
        records = registry()
        offering = copy.deepcopy(by_id(records, U + "provider_offering:cloud-orbit-2-eu"))
        for route in ["orbit-latest", "orbit:latest", "orbit@latest", "latest",
                      "orbit-stable", "orbit-current", "orbit-default", "orbit-nightly",
                      "orbit:stable", "orbit@nightly", "orbit/current"]:
            with self.subTest(route=route):
                offering["identity_key"]["route"] = route
                self.assertEqual(validate_identity(offering), ["floating_route"])
        for pinned_route in ["orbit-2-0-0", "orbit-v2-2026-06-01", "us-east-pinned-r1"]:
            with self.subTest(pinned_route=pinned_route):
                offering["identity_key"]["route"] = pinned_route
                self.assertEqual(validate_identity(offering), [])


class LabelAndHistoryTests(unittest.TestCase):
    """Acceptance: rename, retirement and regional routes keep IDs and references."""

    def test_identical_labels_from_different_vendors_stay_distinct(self):
        records = registry()
        self.assertEqual(candidates_for_label(records, "AX-100"),
                         [U + "hardware:alpha-ax-100", U + "hardware:beta-ax-100"])
        self.assertEqual(len(candidates_for_label(records, "Orbit")), 2)

    def test_identical_offering_labels_in_two_regions_stay_distinct(self):
        records = registry()
        eu = by_id(records, U + "provider_offering:cloud-orbit-2-eu")
        us = by_id(records, U + "provider_offering:cloud-orbit-2-us")
        self.assertEqual(eu["labels"]["display_name"], us["labels"]["display_name"])
        self.assertNotEqual(canonical_key(eu["entity_kind"], eu["identity_key"]),
                            canonical_key(us["entity_kind"], us["identity_key"]))

    def test_rename_keeps_id_key_and_old_name(self):
        records = registry()
        before = by_id(records, U + "model_release:alpha-orbit-2")
        snapshot = copy.deepcopy(before)
        after = relabel(before, "Orbit Two", slugs=["orbit-two"])
        self.assertEqual(before, snapshot, "relabel must not modify its input")
        self.assertEqual(after["id"], before["id"])
        self.assertEqual(after["identity_key"], before["identity_key"])
        self.assertIn("Orbit 2", after["labels"]["aliases"])
        renamed = [after if r["id"] == after["id"] else r for r in records]
        self.assertEqual(check_registry(renamed), [])

        round_trip = relabel(after, "Orbit 2")
        self.assertEqual(round_trip["labels"]["display_name"], "Orbit 2")
        self.assertNotIn("Orbit 2", round_trip["labels"]["aliases"])
        self.assertIn("Orbit Two", round_trip["labels"]["aliases"])

    def test_alias_change_does_not_rewrite_historical_reference(self):
        data = load()
        reference = data["historical_references"][0]
        renamed = [relabel(r, "Orbit 1 legacy") if r["id"] == reference["target_id"] else r
                   for r in data["identities"]]
        target = resolve(renamed, reference["target_id"])
        self.assertEqual(target["id"], reference["target_id"])
        self.assertEqual(target["lifecycle"]["state"], "retired")
        self.assertNotEqual(target["labels"]["display_name"], reference["label_at_recording"])

    def test_alias_change_does_not_rewrite_historical_artifact_reference(self):
        data = load()
        artifact_ref = next(
            ref for ref in data["historical_references"]
            if ref["target_id"].startswith(U + "model_artifact:")
        )
        before_artifact = resolve(data["identities"], artifact_ref["target_id"])
        before_key = canonical_key(before_artifact["entity_kind"], before_artifact["identity_key"])
        renames = {
            U + "model_family:alpha-orbit": "Orbit Family Renamed",
            U + "model_release:alpha-orbit-2": "Orbit Two Renamed",
            artifact_ref["target_id"]: "Orbit 2 renamed checkpoint",
        }
        renamed = [relabel(r, renames[r["id"]]) if r["id"] in renames else r
                   for r in data["identities"]]
        self.assertEqual(check_registry(renamed), [])
        resolved = resolve(renamed, artifact_ref["target_id"])
        self.assertEqual(resolved["id"], artifact_ref["target_id"])
        self.assertEqual(resolved["identity_key"], before_artifact["identity_key"])
        self.assertEqual(canonical_key(resolved["entity_kind"], resolved["identity_key"]), before_key)
        self.assertNotEqual(resolved["labels"]["display_name"], artifact_ref["label_at_recording"])
        self.assertIn(artifact_ref["label_at_recording"], resolved["labels"]["aliases"])
        self.assertEqual(
            candidates_for_label(renamed, artifact_ref["label_at_recording"]),
            [artifact_ref["target_id"]],
        )

    def test_relabel_rejects_malformed_record_or_slugs_with_identity_error(self):
        valid = by_id(registry(), U + "model_release:alpha-orbit-2")
        with self.assertRaises(IdentityError):
            relabel({}, "Orbit Two")
        with self.assertRaises(IdentityError):
            relabel("x", "Orbit Two")
        with self.assertRaises(IdentityError):
            relabel(valid, "Orbit Two", slugs=5)

    def test_labels_never_resolve_as_ids(self):
        with self.assertRaises(IdentityError):
            resolve(registry(), "Orbit 2")

    def test_lookups_refuse_a_broken_registry(self):
        records = registry()
        for broken in ([{}], "bad", records + [records[0]]):
            for lookup in (resolve, candidates_for_label):
                with self.subTest(lookup=lookup.__name__), self.assertRaises(IdentityError):
                    lookup(broken, records[0]["id"])

    def test_label_cannot_be_a_stable_id(self):
        for labels in [{"aliases": [U + "model_release:alpha-orbit-2"]}, {"name": U + "x"}]:
            with self.subTest(labels=labels):
                self.assertEqual(validate_identity(release("9.0.0", **labels)), ["label_is_identity"])


class ValueFidelityTests(unittest.TestCase):
    def test_case_and_unicode_are_not_folded(self):
        org = U + "org:alpha"
        lower = canonical_key("hardware", {"vendor_id": org, "sku": "ax-100"})
        upper = canonical_key("hardware", {"vendor_id": org, "sku": "AX-100"})
        self.assertNotEqual(lower, upper)
        nfd = unicodedata.normalize("NFD", "Café")
        with self.assertRaises(IdentityError):
            canonical_key("hardware", {"vendor_id": org, "sku": nfd})

    def test_canonical_key_ignores_component_order(self):
        org = U + "org:alpha"
        self.assertEqual(canonical_key("dataset", {"publisher_id": org, "dataset_ref": "q"}),
                         canonical_key("dataset", {"dataset_ref": "q", "publisher_id": org}))

    def test_unknown_or_extra_components_are_rejected(self):
        with self.assertRaises(IdentityError):
            canonical_key("model_release", {"family_id": FAMILY, "version": "1", "region": "eu"})
        with self.assertRaises(IdentityError):
            canonical_key("model_line", {"family_id": FAMILY})

    def test_errors_do_not_echo_caller_values(self):
        record = release(SENTINEL + "-latest")
        record["identity_key"]["family_id"] = SENTINEL
        try:
            canonical_key(record["entity_kind"], record["identity_key"])
        except IdentityError as exc:
            self.assertNotIn(SENTINEL, str(exc))
        else:
            self.fail("expected rejection")
        self.assertNotIn(SENTINEL, json.dumps(check_registry(registry() + [record])))

    def test_collection_bound(self):
        self.assertEqual(check_registry([{}] * 5000), [(-1, "collection_format")])


class SchemaBoundaryTests(unittest.TestCase):
    def schema_errors(self, record):
        return list(Draft202012Validator(SCHEMA).iter_errors(record))

    def test_schema_rejects_missing_region_and_extra_components(self):
        offering = copy.deepcopy(by_id(registry(), U + "provider_offering:cloud-orbit-2-eu"))
        del offering["identity_key"]["region"]
        self.assertTrue(self.schema_errors(offering))
        record = release("1.0.0")
        record["identity_key"]["display_name"] = "Orbit"
        self.assertTrue(self.schema_errors(record))

    def test_schema_rejects_range_characters_but_module_owns_floating_tags(self):
        self.assertTrue(self.schema_errors(release("^1")))
        # A word tag passes the schema; the module rule is the authority.
        self.assertEqual(self.schema_errors(release("latest")), [])
        self.assertEqual(validate_identity(release("latest")), ["unpinned_version"])


class ExampleValidatorTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("example_validation_identity",
                                                      ROOT / "scripts/validate_examples.py")
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)

    def run_with(self, mutate):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(ROOT / "examples", root / "examples")
            path = root / "examples/synthetic/identity-cases.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            mutate(data)
            path.write_text(json.dumps(data), encoding="utf-8")
            return self.module.identity_case_errors(root)

    def test_unmodified_fixture_passes(self):
        self.assertEqual(self.module.identity_case_errors(ROOT), [])

    def test_wrong_expected_code_fails(self):
        def mutate(data):
            data["rejected_cases"][0]["expected_code"] = "duplicate_key"
        self.assertEqual(len(self.run_with(mutate)), 1)

    def test_dangling_historical_reference_fails(self):
        def mutate(data):
            data["historical_references"][0]["target_id"] = U + "model_release:missing"
        self.assertTrue(self.run_with(mutate))

    def test_each_historical_reference_needs_its_own_synthetic_id(self):
        for bad in (None, "https://example.com/1", U + "reference:saved-artifact-pin-1"):
            def mutate(data):
                data["historical_references"][0]["reference_id"] = bad
            with self.subTest(bad=bad):
                self.assertEqual(len(self.run_with(mutate)), 1)

    def test_synthetic_marker_is_required(self):
        def mutate(data):
            data["synthetic"] = False
        self.assertTrue(self.run_with(mutate))

    def test_each_historical_reference_needs_its_own_synthetic_id(self):
        for bad in (None, "https://example.com/1", U + "reference:saved-artifact-pin-1"):
            def mutate(data):
                data["historical_references"][0]["reference_id"] = bad
            with self.subTest(bad=bad):
                self.assertEqual(len(self.run_with(mutate)), 1)

    def test_duplicate_key_in_accepted_identities_fails(self):
        def mutate(data):
            copy_record = copy.deepcopy(data["identities"][-1])
            copy_record["id"] = U + "application:beta-chat-copy"
            data["identities"].append(copy_record)
        self.assertTrue(any("duplicate_key" in e for e in self.run_with(mutate)))


if __name__ == "__main__":
    unittest.main()

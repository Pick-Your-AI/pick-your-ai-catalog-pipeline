"""CP-10.01 reproducibility and rejection tests. All inputs are synthetic."""
from copy import deepcopy
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from jsonschema import Draft202012Validator

from src.publication.build import (BUILD_VERSION, SnapshotError, build_snapshot,
                                   canonical_bytes, deterministic_gzip, verify_snapshot)

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "synthetic-source-set.json"
SCHEMA = json.loads((ROOT / "schemas/release-manifest.schema.json").read_text(encoding="utf-8"))
SENTINEL = "urn:pya:synthetic:private-sentinel-3749"


def source():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def encode(value, **options):
    return json.dumps(value, **options).encode("utf-8")


def manifest_of(outputs):
    return json.loads(outputs["manifest.json"].decode("utf-8"))


class ReproducibleBuildTests(unittest.TestCase):
    def test_same_inputs_give_byte_identical_outputs_and_hashes(self):
        first = build_snapshot(FIXTURE.read_bytes())
        second = build_snapshot(FIXTURE.read_bytes())
        self.assertEqual(first, second)
        self.assertEqual(sorted(first), ["catalog.json", "catalog.json.gz",
                                         "index.json", "manifest.json"])

    def test_input_order_and_whitespace_do_not_change_outputs(self):
        baseline = build_snapshot(FIXTURE.read_bytes())
        shuffled = source()
        shuffled["records"].reverse()
        shuffled["decisions"].reverse()
        shuffled["records"][0]["provenance"].reverse()
        shuffled = dict(reversed(list(shuffled.items())))
        for options in ({}, {"indent": 4}, {"ensure_ascii": True},
                        {"separators": (",", ":")}):
            with self.subTest(options=options):
                self.assertEqual(build_snapshot(encode(shuffled, **options)), baseline)

    def test_clean_builds_in_distinct_process_environments_match(self):
        # Approximates distinct environments: new interpreters, other hash
        # seeds, time zones, locales and working directories. It is not a
        # cross-platform or cross-zlib-implementation receipt.
        script = ("import hashlib,sys;from pathlib import Path;"
                  "from src.publication.build import build_snapshot;"
                  "o=build_snapshot(Path(sys.argv[1]).read_bytes());"
                  "print(*(n+'='+hashlib.sha256(o[n]).hexdigest() for n in sorted(o)))")
        results = set()
        for seed, zone, locale in (("0", "UTC", "C"), ("12345", "Asia/Tokyo", "C.UTF-8"),
                                   ("random", "America/Lima", "POSIX")):
            with tempfile.TemporaryDirectory() as cwd:
                # Merge into the parent environment instead of replacing
                # it: a replaced environment drops variables the child
                # interpreter needs to start on some platforms (SystemRoot
                # on Windows) (#188). No -I: isolated mode also drops the
                # user site-packages, where a developer machine may have
                # installed the validation dependencies (jsonschema), and
                # it ignores the PYTHONHASHSEED set below, so the child
                # died with ModuleNotFoundError before building (#188).
                # The per-run seed, time zone and locale are still set
                # explicitly, and the repository is still put first on
                # sys.path by the child's own insert.
                env = {**os.environ, "PYTHONHASHSEED": seed,
                       "TZ": zone, "LC_ALL": locale, "PYTHONPATH": str(ROOT)}
                run = subprocess.run([sys.executable, "-c",
                                      "import sys;sys.path.insert(0,%r);" % str(ROOT) + script,
                                      str(FIXTURE)], cwd=cwd, env=env, check=True,
                                     capture_output=True, text=True, timeout=60)
                results.add(run.stdout.strip())
        self.assertEqual(len(results), 1, results)
        expected = build_snapshot(FIXTURE.read_bytes())
        self.assertEqual(results.pop(), " ".join(
            n + "=" + hashlib.sha256(expected[n]).hexdigest() for n in sorted(expected)))

    def test_gzip_header_is_fixed_and_round_trips(self):
        # Python 3.12 and 3.13 gzip.compress() write different OS header bytes.
        data = FIXTURE.read_bytes()
        packed = deterministic_gzip(data)
        self.assertEqual(packed[:10], bytes.fromhex("1f8b08000000000002ff"))
        self.assertEqual(gzip.decompress(packed), data)
        self.assertEqual(packed, deterministic_gzip(data))

    def test_significant_values_are_preserved_exactly(self):
        outputs = build_snapshot(FIXTURE.read_bytes())
        catalog = json.loads(outputs["catalog.json"].decode("utf-8"))
        model = next(r for r in catalog["records"] if "model" in r["id"])
        self.assertEqual(model["payload"]["price_per_million_tokens"], "0.1000")
        self.assertEqual(model["payload"]["label"], "Fictional café model")
        self.assertIn("café".encode("utf-8"), outputs["catalog.json"])
        changed = source()
        changed["records"][0]["payload"]["price_per_million_tokens"] = "0.1"
        other = build_snapshot(encode(changed))
        self.assertNotEqual(other["catalog.json"], outputs["catalog.json"])
        self.assertNotEqual(other["manifest.json"], outputs["manifest.json"])

    def test_unicode_is_not_normalized(self):
        composed, decomposed = source(), source()
        composed["records"][0]["payload"]["label"] = "café"
        decomposed["records"][0]["payload"]["label"] = "café"
        self.assertNotEqual(build_snapshot(encode(composed))["catalog.json"],
                            build_snapshot(encode(decomposed))["catalog.json"])

    def test_projections_come_from_one_source_set(self):
        outputs = build_snapshot(FIXTURE.read_bytes())
        self.assertEqual(gzip.decompress(outputs["catalog.json.gz"]), outputs["catalog.json"])
        catalog = json.loads(outputs["catalog.json"])
        index = json.loads(outputs["index.json"])
        self.assertEqual([e["id"] for e in index["entries"]],
                         sorted(r["id"] for r in catalog["records"]))
        for entry, record in zip(index["entries"], catalog["records"]):
            self.assertEqual(entry["sha256"],
                             hashlib.sha256(canonical_bytes(record)).hexdigest())


class ManifestBindingTests(unittest.TestCase):
    def setUp(self):
        self.outputs = build_snapshot(FIXTURE.read_bytes())
        self.manifest = manifest_of(self.outputs)

    def test_manifest_matches_schema_and_stays_synthetic_unsigned(self):
        self.assertEqual(list(Draft202012Validator(SCHEMA).iter_errors(self.manifest)), [])
        self.assertIs(self.manifest["synthetic"], True)
        self.assertIs(self.manifest["publication_eligible"], False)
        self.assertIsNone(self.manifest["signature"])
        for field, value in (("signature", "c2lnbmF0dXJl"), ("publication_eligible", True),
                             ("synthetic", False)):
            with self.subTest(field=field):
                changed = deepcopy(self.manifest)
                changed[field] = value
                self.assertFalse(Draft202012Validator(SCHEMA).is_valid(changed))

    def test_manifest_binds_versions_revisions_rights_notices_and_build(self):
        m = self.manifest
        self.assertEqual(m["build"]["version"], BUILD_VERSION)
        self.assertEqual(m["schema_versions"], {"catalog_record": "catalog-pipeline-draft-0.1.0"})
        self.assertEqual(set(m["component_revisions"]),
                         {"catalog_snapshot", "pricebook", "ruleset", "dependency_graph"})
        self.assertEqual(m["parent_release"], "urn:pya:synthetic:release:offline-1")
        self.assertEqual(m["included_decision_ids"], ["urn:pya:synthetic:decision:hardware-1",
                                                      "urn:pya:synthetic:decision:model-1"])
        self.assertEqual(m["excluded_candidate_count"], 2)
        for record in m["records"]:
            self.assertTrue(record["provenance"])
            self.assertTrue(record["rights_projection_ref"].startswith("urn:pya:synthetic:rights:"))
        self.assertEqual(m["records"][1]["notices"],
                         ["Synthetic attribution: Fictional Lab (not a real source)."])
        self.assertEqual(m["source_set"]["id"], source()["source_set_id"])
        for entry in m["outputs"]:
            body = self.outputs[entry["name"]]
            self.assertEqual((entry["bytes"], entry["sha256"]),
                             (len(body), hashlib.sha256(body).hexdigest()))

    def test_component_revision_change_changes_manifest_only_where_bound(self):
        changed = source()
        changed["component_revisions"]["pricebook"]["revision"] = 2
        other = build_snapshot(encode(changed))
        self.assertEqual(other["catalog.json"], self.outputs["catalog.json"])
        self.assertNotEqual(other["manifest.json"], self.outputs["manifest.json"])

    def test_verify_accepts_exact_outputs_and_rejects_tampering(self):
        trusted = hashlib.sha256(self.outputs["manifest.json"]).hexdigest()
        self.assertEqual(verify_snapshot(self.outputs, expected_manifest_sha256=trusted),
                         self.manifest)
        for name in ("catalog.json", "catalog.json.gz", "index.json", "manifest.json"):
            with self.subTest(name=name):
                tampered = dict(self.outputs)
                tampered[name] = tampered[name][:-1] + bytes([tampered[name][-1] ^ 1])
                with self.assertRaises(SnapshotError):
                    verify_snapshot(tampered, expected_manifest_sha256=trusted)
        missing = {k: v for k, v in self.outputs.items() if k != "index.json"}
        with self.assertRaises(SnapshotError):
            verify_snapshot(missing, expected_manifest_sha256=trusted)

    def rebind(self, outputs, manifest):
        """Refresh output hashes and the manifest so only the target mismatch stays."""
        outputs = dict(outputs)
        outputs["catalog.json.gz"] = deterministic_gzip(outputs["catalog.json"])
        manifest = deepcopy(manifest)
        manifest["outputs"] = [
            {"name": name, "bytes": len(outputs[name]),
             "sha256": hashlib.sha256(outputs[name]).hexdigest()}
            for name in ("catalog.json", "catalog.json.gz", "index.json")]
        outputs["manifest.json"] = canonical_bytes(manifest)
        return outputs, hashlib.sha256(outputs["manifest.json"]).hexdigest()

    def test_verify_rejects_invalid_catalog_records_even_with_matching_hashes(self):
        for change in ("boolean revision", "missing payload object", "unsorted provenance"):
            with self.subTest(change=change):
                catalog = json.loads(self.outputs["catalog.json"])
                index = json.loads(self.outputs["index.json"])
                manifest = deepcopy(self.manifest)
                record = catalog["records"][0]
                if change == "boolean revision":
                    # Python compares True equal to the manifest's integer revision 1.
                    record["revision"] = index["entries"][0]["revision"] = True
                elif change == "missing payload object":
                    record["payload"] = None
                else:
                    record["provenance"].reverse()
                    manifest["records"][0]["provenance"] = record["provenance"]
                digest = hashlib.sha256(canonical_bytes(record)).hexdigest()
                index["entries"][0]["sha256"] = manifest["records"][0]["sha256"] = digest
                changed = {"catalog.json": canonical_bytes(catalog), "index.json": canonical_bytes(index)}
                outputs, trusted = self.rebind(changed, manifest)
                with self.assertRaises(SnapshotError):
                    verify_snapshot(outputs, expected_manifest_sha256=trusted)

    def test_verify_rejects_manifest_records_that_differ_from_the_catalog(self):
        catalog = json.loads(self.outputs["catalog.json"])
        catalog["records"][0]["payload"]["sentinel"] = "changed"
        changed = dict(self.outputs, **{"catalog.json": canonical_bytes(catalog)})
        tampered, trusted = self.rebind(changed, self.manifest)
        with self.assertRaises(SnapshotError):
            verify_snapshot(tampered, expected_manifest_sha256=trusted)
        for field, value in (("revision", 7), ("notices", ["Synthetic notice that the catalog lacks."]),
                             ("rights_projection_ref", "urn:pya:synthetic:rights:other")):
            with self.subTest(field=field):
                manifest = deepcopy(self.manifest)
                manifest["records"][0][field] = value
                tampered, trusted = self.rebind(self.outputs, manifest)
                with self.assertRaises(SnapshotError):
                    verify_snapshot(tampered, expected_manifest_sha256=trusted)
        manifest = deepcopy(self.manifest)
        manifest["records"].pop()
        tampered, trusted = self.rebind(self.outputs, manifest)
        with self.assertRaises(SnapshotError):
            verify_snapshot(tampered, expected_manifest_sha256=trusted)

    def test_verify_rejects_an_index_that_differs_from_the_catalog(self):
        index = json.loads(self.outputs["index.json"])
        for change in ("sha256", "revision", "drop"):
            with self.subTest(change=change):
                entries = deepcopy(index)
                if change == "sha256":
                    entries["entries"][0]["sha256"] = "0" * 64
                elif change == "revision":
                    entries["entries"][0]["revision"] += 1
                else:
                    entries["entries"].pop()
                changed = dict(self.outputs, **{"index.json": canonical_bytes(entries)})
                tampered, trusted = self.rebind(changed, self.manifest)
                with self.assertRaises(SnapshotError):
                    verify_snapshot(tampered, expected_manifest_sha256=trusted)
        # The rebind helper alone must not break verification.
        same, trusted = self.rebind(self.outputs, self.manifest)
        self.assertEqual(verify_snapshot(same, expected_manifest_sha256=trusted),
                         self.manifest)


class RejectionTests(unittest.TestCase):
    def assert_rejected(self, value):
        payload = value if type(value) is bytes else encode(value)
        with self.assertRaises(SnapshotError) as ctx:
            build_snapshot(payload)
        self.assertNotIn(SENTINEL, str(ctx.exception))
        self.assertIsNone(ctx.exception.__cause__)

    def test_missing_provenance_is_rejected(self):
        for provenance in ([], None):
            with self.subTest(provenance=provenance):
                value = source()
                value["records"][0]["provenance"] = provenance
                self.assert_rejected(value)
        value = source()
        del value["records"][0]["provenance"]
        self.assert_rejected(value)

    def test_record_without_accepted_decision_is_rejected(self):
        for outcome in ("rejected", "deferred"):
            with self.subTest(outcome=outcome):
                value = source()
                value["decisions"][0]["outcome"] = outcome
                self.assert_rejected(value)

    def test_mixed_or_inconsistent_revisions_are_rejected(self):
        value = source()
        value["records"][0]["revision"] = 2  # accepted decision covers revision 1 only
        self.assert_rejected(value)
        value = source()
        duplicate = deepcopy(value["records"][0])
        duplicate["revision"] = 2
        value["records"].append(duplicate)
        value["decisions"].append({"id": "urn:pya:synthetic:decision:model-2",
                                   "record_id": duplicate["id"], "revision": 2,
                                   "outcome": "accepted"})
        self.assert_rejected(value)
        value = source()
        value["decisions"].append(dict(value["decisions"][0], id=SENTINEL, outcome="rejected"))
        self.assert_rejected(value)

    def test_inconsistent_identities_are_rejected(self):
        value = source()
        value["decisions"][1]["id"] = value["decisions"][0]["id"]
        self.assert_rejected(value)
        value = source()
        value["records"].pop()  # accepted decision without a record
        self.assert_rejected(value)
        value = source()
        value["records"][0]["id"] = "urn:pya:real:model:" + SENTINEL[-4:]
        self.assert_rejected(value)
        value = source()
        value["component_revisions"]["pricebook"]["id"] = (
            value["component_revisions"]["catalog_snapshot"]["id"])
        self.assert_rejected(value)
        value = source()
        del value["component_revisions"]["ruleset"]
        self.assert_rejected(value)

    def test_non_synthetic_or_unknown_inputs_fail_closed(self):
        for field, change in (("synthetic", False), ("synthetic", None),
                              ("schema_version", "catalog-pipeline-draft-0.1.0"),
                              ("parent_release", SENTINEL.replace("synthetic", "real"))):
            with self.subTest(field=field):
                value = source()
                value[field] = change
                self.assert_rejected(value)
        value = source()
        value["signature"] = "c2lnbmF0dXJl"
        self.assert_rejected(value)
        value = source()
        value["decisions"][0]["outcome"] = "approved_for_production"
        self.assert_rejected(value)

    def test_inexact_numbers_and_malformed_bytes_are_rejected(self):
        value = source()
        value["records"][0]["payload"]["price_per_million_tokens"] = 0.1
        self.assert_rejected(value)
        value = source()
        value["records"][0]["revision"] = True
        self.assert_rejected(value)
        self.assert_rejected(b'{"secret":"' + SENTINEL.encode() + b'", }')
        self.assert_rejected(b'{"a":1,"a":2}')
        self.assert_rejected(b"\xff")
        with self.assertRaises(SnapshotError):
            build_snapshot(FIXTURE.read_text(encoding="utf-8"))

    def test_canonical_bytes_rejects_floats(self):
        with self.assertRaises(SnapshotError):
            canonical_bytes({"value": 1.5})
        self.assertEqual(canonical_bytes({"b": "1.50", "a": [2, None, True]}),
                         b'{"a":[2,null,true],"b":"1.50"}\n')


    def test_canonical_bytes_rejects_cyclic_values(self):
        # A timeout guards the old behavior, which looped forever.
        script = ("import sys;sys.path.insert(0,sys.argv[1]);"
                  "from src.publication.build import SnapshotError,canonical_bytes\n"
                  "a={};a['self']=a;b=[];b.append(b);c={'k':[1]};c['k'].append(c)\n"
                  "for v in (a,b,c):\n"
                  " try:\n  canonical_bytes(v)\n except SnapshotError as e:\n"
                  "  assert e.__cause__ is None and str(e)=='Value has no canonical JSON form'\n"
                  " else:\n  raise SystemExit(2)\n")
        # No -I here: isolated mode also drops the user site-packages,
        # where a developer machine may have installed the validation
        # dependencies (jsonschema), so the child died with
        # ModuleNotFoundError before reaching canonical_bytes (#188).
        # The script imports only stdlib plus this repository (inserted
        # explicitly above), so it needs no isolation from the parent
        # environment.
        subprocess.run([sys.executable, "-c", script, str(ROOT)], check=True,
                       capture_output=True, text=True, timeout=30)
        shared = [1]
        self.assertEqual(canonical_bytes({"a": shared, "b": shared}),
                         b'{"a":[1],"b":[1]}\n')


if __name__ == "__main__":
    unittest.main()

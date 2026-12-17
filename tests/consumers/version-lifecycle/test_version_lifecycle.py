"""Synthetic CP-12.04 mixed-client and fail-closed compatibility tests.

The fixture is synthetic. A pass here is not receiving acceptance, client
execution, rights clearance or a support claim for any real release.
"""
import copy
import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from src.consumer_compatibility import (
    SCHEMA_PATH,
    INCOMPATIBLE,
    REHEARSAL,
    UNVERIFIED,
    CompatibilityError,
    all_client_support_claim,
    assess_cell,
    compatibility_table,
    load_matrix,
)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "synthetic-compatibility-matrix.json"
R1 = "urn:pya:synthetic:release:r1"
R2 = "urn:pya:synthetic:release:r2"
R3 = "urn:pya:synthetic:release:r3"


def fixture_bytes() -> bytes:
    return FIXTURE.read_bytes()


def fixture() -> dict:
    return json.loads(fixture_bytes())


def encode(matrix: dict) -> bytes:
    return json.dumps(matrix).encode("utf-8")


class DraftSchemaTests(unittest.TestCase):
    def test_matrix_resolves_offline_at_the_planned_schema_uri(self):
        root = Path(__file__).resolve().parents[3]
        relative = "schemas/consumer-compatibility.schema.json"
        self.assertEqual(SCHEMA_PATH, root / relative)
        schema = json.loads(SCHEMA_PATH.read_bytes())
        resource = Resource.from_contents(schema)
        registry = Registry().with_resource(resource.id(), resource)
        validator = Draft202012Validator(
            {"$ref": "https://example.invalid/pick-your-ai/" + relative}, registry=registry)

        sample = fixture()
        validator.validate(sample)
        for change in ({"schema_version": "unknown"}, {"synthetic": False},
                       {"id": "urn:pya:synthetic:matrix" + "\n"}):
            with self.subTest(change=change):
                invalid = {**sample, **change}
                self.assertFalse(validator.is_valid(invalid))
                with self.assertRaises(CompatibilityError):
                    load_matrix(encode(invalid))


class MixedClientTests(unittest.TestCase):
    def setUp(self):
        self.matrix = load_matrix(fixture_bytes())

    def outcome(self, release, consumer, version):
        return assess_cell(self.matrix, release, consumer, version)

    def test_staggered_releases_produce_per_version_outcomes(self):
        table = {(c["release_id"], c["consumer"], c["consumer_version"]): c["outcome"]
                 for c in compatibility_table(self.matrix)}
        self.assertEqual(table, {
            (R1, "website", "1.0.0"): REHEARSAL,
            (R1, "website", "2.0.0"): UNVERIFIED,
            (R1, "apple", "1.0.0"): UNVERIFIED,
            (R1, "android", "1.0.0"): UNVERIFIED,
            (R2, "website", "1.0.0"): INCOMPATIBLE,
            (R2, "website", "2.0.0"): UNVERIFIED,
            (R2, "apple", "1.0.0"): INCOMPATIBLE,
            (R2, "android", "1.0.0"): UNVERIFIED,
            (R3, "website", "1.0.0"): INCOMPATIBLE,
            (R3, "website", "2.0.0"): UNVERIFIED,
            (R3, "apple", "1.0.0"): INCOMPATIBLE,
            (R3, "android", "1.0.0"): INCOMPATIBLE,
        })

    def test_old_consumer_does_not_silently_accept_new_enum_value(self):
        cell = self.outcome(R2, "website", "1.0.0")
        self.assertEqual(cell["outcome"], INCOMPATIBLE)
        self.assertIn("unknown_enum_value", cell["reasons"])

    def test_new_enum_alone_is_incompatible(self):
        matrix = fixture()
        matrix["releases"][1]["mandatory_fields"].remove("notice.ref")
        cell = assess_cell(load_matrix(encode(matrix)), R2, "website", "1.0.0")
        self.assertEqual(cell["reasons"], ["unknown_enum_value"])

    def test_new_mandatory_field_alone_is_incompatible(self):
        matrix = fixture()
        matrix["releases"][1]["enum_values"]["record.availability"].remove("restricted")
        cell = assess_cell(load_matrix(encode(matrix)), R2, "website", "1.0.0")
        self.assertEqual(cell["reasons"], ["unreadable_mandatory_field"])

    def test_release_missing_consumer_required_field_is_incompatible(self):
        cell = self.outcome(R3, "android", "1.0.0")
        self.assertEqual(cell["reasons"], ["missing_required_field"])

    def test_unaccepted_contract_version_is_incompatible(self):
        self.assertIn("unaccepted_contract_version", self.outcome(R3, "website", "1.0.0")["reasons"])

    def test_unread_optional_enum_field_is_ignored(self):
        matrix = fixture()
        matrix["releases"][0]["enum_values"]["price.currency"] = ["usd", "eur"]
        cell = assess_cell(load_matrix(encode(matrix)), R1, "apple", "1.0.0")
        self.assertEqual(cell["outcome"], UNVERIFIED)

    def test_rehearsal_evidence_never_becomes_acceptance(self):
        cell = self.outcome(R1, "website", "1.0.0")
        self.assertEqual(cell["outcome"], REHEARSAL)
        self.assertEqual(cell["receiving_acceptance"], "unknown")
        self.assertTrue(cell["synthetic"])

    def test_rehearsal_evidence_does_not_hide_incompatibility(self):
        matrix = fixture()
        matrix["consumers"][0]["receiving_evidence"].append(
            {"release_id": R2, "kind": "synthetic_rehearsal",
             "receipt_ref": "urn:pya:synthetic:receipt:website-1-r2"})
        cell = assess_cell(load_matrix(encode(matrix)), R2, "website", "1.0.0")
        self.assertEqual(cell["outcome"], INCOMPATIBLE)

    def test_unknown_cell_is_rejected(self):
        with self.assertRaises(CompatibilityError):
            self.outcome(R1, "website", "9.9.9")
        with self.assertRaises(CompatibilityError):
            self.outcome("urn:pya:synthetic:release:r9", "website", "1.0.0")


class AllClientClaimTests(unittest.TestCase):
    def setUp(self):
        self.matrix = load_matrix(fixture_bytes())

    def test_claim_denied_even_when_every_client_is_declared_compatible(self):
        claim = all_client_support_claim(self.matrix, R1)
        self.assertFalse(claim["claim_permitted"])
        for platform in ("website", "apple", "android"):
            self.assertIn(platform + ": no accepted receiving receipt", claim["reasons"])

    def test_claim_names_platforms_without_compatible_version(self):
        claim = all_client_support_claim(self.matrix, R3)
        self.assertIn("apple: no declared compatible consumer version", claim["reasons"])
        self.assertIn("android: no declared compatible consumer version", claim["reasons"])
        self.assertNotIn("website: no declared compatible consumer version", claim["reasons"])

    def test_claim_names_missing_platform_row(self):
        matrix = fixture()
        matrix["consumers"] = [c for c in matrix["consumers"] if c["consumer"] != "android"]
        matrix["unsupported_paths"] = []
        claim = all_client_support_claim(load_matrix(encode(matrix)), R1)
        self.assertFalse(claim["claim_permitted"])
        self.assertIn("android: no consumer version row", claim["reasons"])


class FailClosedInputTests(unittest.TestCase):
    def rejects(self, matrix_or_bytes):
        raw = matrix_or_bytes if type(matrix_or_bytes) is bytes else encode(matrix_or_bytes)
        with self.assertRaises(CompatibilityError) as caught:
            load_matrix(raw)
        self.assertNotIn("SECRET-MARKER", str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)

    def test_acceptance_cannot_be_asserted(self):
        matrix = fixture()
        matrix["consumers"][0]["receiving_acceptance"] = "accepted"
        self.rejects(matrix)

    def test_owner_receipt_kind_is_not_supported(self):
        matrix = fixture()
        matrix["consumers"][0]["receiving_evidence"][0]["kind"] = "owner_receipt"
        self.rejects(matrix)

    def test_publication_channel_decision_stays_open(self):
        for status in ("accepted", "public_mirror", "authenticated_v1"):
            matrix = fixture()
            matrix["publication_channel"]["status"] = status
            self.rejects(matrix)

    def test_support_claim_field_is_not_supported(self):
        matrix = fixture()
        matrix["all_clients_supported"] = True
        self.rejects(matrix)

    def test_non_synthetic_identity_rejected(self):
        for key, value in (("id", "urn:pya:catalog:real"), ("synthetic", False)):
            matrix = fixture()
            matrix[key] = value
            self.rejects(matrix)

    def test_identifier_needs_actual_end(self):
        matrix = fixture()
        matrix["id"] += "\n"
        self.rejects(matrix)

    def test_semantic_inconsistencies_rejected(self):
        cases = []
        m = fixture(); m["releases"][0]["mandatory_fields"].append("unknown.field"); cases.append(m)
        m = fixture(); m["releases"][0]["enum_values"]["unknown.field"] = ["a"]; cases.append(m)
        m = fixture(); m["releases"].append(copy.deepcopy(m["releases"][0])); cases.append(m)
        m = fixture(); m["consumers"].append(copy.deepcopy(m["consumers"][0])); cases.append(m)
        m = fixture(); m["consumers"][2]["required_fields"].append("notice.ref"); cases.append(m)
        m = fixture(); m["consumers"][2]["known_enum_values"]["notice.ref"] = ["a"]; cases.append(m)
        m = fixture(); m["consumers"][0]["receiving_evidence"][0]["release_id"] = "urn:pya:synthetic:release:r9"; cases.append(m)
        m = fixture(); m["consumers"][0]["receiving_evidence"].append(copy.deepcopy(m["consumers"][0]["receiving_evidence"][0])); cases.append(m)
        m = fixture(); m["unsupported_paths"].append(copy.deepcopy(m["unsupported_paths"][0])); cases.append(m)
        for case in cases:
            with self.subTest(case=cases.index(case)):
                self.rejects(case)

    @staticmethod
    def malformed_cases(raw):
        # Drop the last non-whitespace byte, not a fixed-width tail slice:
        # raw[:-2] assumed LF and removed only the line terminator of a
        # CRLF checkout, leaving well-formed JSON that load_matrix
        # correctly accepts (#188).
        truncated = raw.rstrip()[:-1]
        return (
            ("truncated", truncated),
            ("invalid-utf8", b"\xff" + raw),
            ("utf8-bom", b"\xef\xbb\xbf" + raw),
            ("duplicate-key",
             raw.replace(b'"synthetic": true', b'"synthetic": true, "synthetic": true', 1)),
            ("float", raw.replace(b'"releases"', b'"score": 1.5, "releases"', 1)),
            ("nan", raw.replace(b'"releases"', b'"score": NaN, "releases"', 1)),
            ("trailing-data", raw + b"{}"),
            ("bare-string", b'"SECRET-MARKER"'),
            ("deep-nesting", b"[" * 40 + b"]" * 40),
            ("oversized", b" " * 131_073),
        )

    def test_malformed_bytes_rejected(self):
        for name, bad in self.malformed_cases(fixture_bytes()):
            with self.subTest(case=name):
                self.rejects(bad)

    def test_malformed_bytes_rejected_on_crlf_bytes(self):
        # #188: a core.autocrlf=true checkout turned the fixture into CRLF
        # and hid the truncation case. Exercise the CRLF form on every
        # platform so the boundary cannot regress silently on Linux CI.
        raw = fixture_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        self.assertIn(b"\r\n", raw)
        # CRLF is JSON whitespace, so the well-formed fixture still loads.
        load_matrix(raw)
        for name, bad in self.malformed_cases(raw):
            with self.subTest(case=name):
                self.rejects(bad)

    def test_fixture_is_checked_out_with_lf(self):
        # .gitattributes pins this fixture to LF; byte-offset tests rely on it.
        self.assertNotIn(b"\r", fixture_bytes())

    def test_non_bytes_input_rejected(self):
        with self.assertRaises(CompatibilityError):
            load_matrix(fixture_bytes().decode("utf-8"))


if __name__ == "__main__":
    unittest.main()

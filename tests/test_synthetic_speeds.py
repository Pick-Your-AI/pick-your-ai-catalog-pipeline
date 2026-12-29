"""Offline speed intake tests using explicitly invented results and permissions."""

from copy import deepcopy
from decimal import Decimal
import json
import unittest

from src.synthetic_speeds import SpeedIntakeError, check_speed_fixture


SOURCE = "urn:pya:synthetic:source:paper-kite-clock"
MATERIAL = "urn:pya:synthetic:material:paper-kite-speed-log"
CHECKED_ON = "2026-12-29"
OPTIONAL_USES = ("display", "redistribute", "commercial_use", "derive")
FIELDS = (
    "source_id",
    "material_id",
    "record_id",
    "model",
    "device",
    "compression",
    "software",
    "settings",
    "settings.batch_size",
    "settings.decode_mode",
    "unit",
    "measured_on",
    "source_as_of",
    "state",
    "value",
    "reason",
)


def measured(name="base", **overrides):
    return {
        "record_id": f"urn:pya:synthetic:speed:{name}",
        "model": "Paper Kite",
        "device": "Balsa Board",
        "compression": "folded",
        "software": "Wind Clock v1",
        "settings": {"batch_size": 2, "decode_mode": "glide"},
        "unit": "tokens/s",
        "measured_on": "2026-12-03",
        "source_as_of": "2026-12-05",
        "state": "measured",
        "value": 12,
        **overrides,
    }


def absent():
    row = measured("absent", state="absent", reason="Fictional run was cancelled")
    del row["value"]
    return row


def fixture(*rows):
    return {
        "synthetic": True,
        "source_id": SOURCE,
        "material_id": MATERIAL,
        "results": list(rows),
    }


def encode(data, **options):
    return json.dumps(data, **options).encode("utf-8")


def grants(*, manual_only=False, optional_uses=()):
    return {
        "synthetic": True,
        "source_id": SOURCE,
        "material_id": MATERIAL,
        "manual_only": manual_only,
        "fields": {
            field: dict.fromkeys(("retrieve", "retain", *optional_uses), "permit")
            for field in FIELDS
        },
    }


class SyntheticSpeedIntakeTests(unittest.TestCase):
    def check(self, payload, **options):
        kwargs = {
            "previous": None,
            "checked_on": CHECKED_ON,
            "permission": grants(),
            "route": "fixture",
        }
        kwargs.update(options)
        return check_speed_fixture(payload, **kwargs)

    def assert_proposal(self, result, expected):
        self.assertEqual(result, {
            "status": "review_proposal",
            "checked_on": CHECKED_ON,
            "synthetic": True,
            "publication_eligible": False,
            "proposal": expected,
        })

    def assert_unchanged(self, result):
        self.assertEqual(result, {
            "status": "unchanged",
            "checked_on": CHECKED_ON,
            "synthetic": True,
            "publication_eligible": False,
        })

    def test_preserves_distinct_configurations_without_summarizing_them(self):
        data = fixture(
            measured(),
            measured("model", model="Folded Gull", value=19),
            measured("device", device="Cork Board", value=25),
            measured("compression", compression="rolled", value=31),
            measured("software", software="Wind Clock v2", value=17),
            measured("settings", settings={"batch_size": 8, "decode_mode": "glide"}, value=48),
            measured("unit", unit="items/min", value=540,
                     measured_on="2026-12-04", source_as_of="2026-12-06"),
        )
        self.assert_proposal(self.check(encode(data)), data)

    def test_preserves_exact_decimal_speed(self):
        speed = "0.123456789012345678901234567890"
        data = fixture(measured(value="EXACT_SPEED"))
        payload = encode(data).replace(b'"EXACT_SPEED"', speed.encode("ascii"))
        data["results"][0]["value"] = Decimal(speed)
        self.assert_proposal(self.check(payload), data)

    def test_explicit_absence_and_measured_zero_stay_distinct(self):
        data = fixture(absent(), measured("zero", value=0))
        result = self.check(encode(data))
        self.assert_proposal(result, data)
        unknown, zero = result["proposal"]["results"]
        self.assertNotIn("value", unknown)
        self.assertEqual(zero["value"], 0)
        self.assertEqual(zero["state"], "measured")

    def test_every_field_requires_an_explicit_permit_for_each_use(self):
        payload = encode(fixture(measured(), absent()))
        all_uses = ("retrieve", "retain", *OPTIONAL_USES)
        complete = grants(optional_uses=OPTIONAL_USES)
        self.assertEqual(
            self.check(payload, permission=complete, requested_uses=OPTIONAL_USES)["status"],
            "review_proposal",
        )
        for field in FIELDS:
            for use in all_uses:
                for verdict in (None, "deny"):
                    with self.subTest(field=field, use=use, verdict=verdict):
                        permission = deepcopy(complete)
                        if verdict is None:
                            del permission["fields"][field][use]
                        else:
                            permission["fields"][field][use] = verdict
                        with self.assertRaises(SpeedIntakeError):
                            self.check(payload, permission=permission,
                                       requested_uses=OPTIONAL_USES)

    def test_wildcards_and_non_permit_decisions_do_not_cover_a_setting(self):
        payload = encode(fixture(measured()))
        permission = grants()
        removed = permission["fields"].pop("settings.batch_size")
        permission["fields"]["settings.*"] = removed
        with self.assertRaises(SpeedIntakeError):
            self.check(payload, permission=permission)

        for verdict in ("unknown", "conditional", "revoked", True):
            with self.subTest(verdict=verdict):
                permission = grants()
                permission["fields"]["settings.batch_size"]["retain"] = verdict
                with self.assertRaises(SpeedIntakeError):
                    self.check(payload, permission=permission)

    def test_permissions_must_come_from_separate_matching_synthetic_fixture(self):
        data = fixture(measured())
        payload = encode(data)
        for permission in (
            None,
            {**grants(), "synthetic": False},
            {**grants(), "synthetic": 1},
            {**grants(), "source_id": "urn:pya:synthetic:source:other"},
            {**grants(), "material_id": "urn:pya:synthetic:material:other"},
            {**grants(), "fields": {}},
        ):
            with self.subTest(permission=permission), self.assertRaises(SpeedIntakeError):
                self.check(payload, permission=permission)

        with self.assertRaises(SpeedIntakeError):
            self.check(encode({**data, "permission": grants()}), permission=None)

    def test_manual_only_requires_the_manual_route_and_field_permission(self):
        data = fixture(measured())
        payload = encode(data)
        permission = grants(manual_only=True)
        with self.assertRaises(SpeedIntakeError):
            self.check(payload, permission=permission)
        self.assert_proposal(self.check(payload, permission=permission, route="manual"), data)

        del permission["fields"]["device"]["retrieve"]
        with self.assertRaises(SpeedIntakeError):
            self.check(payload, permission=permission, route="manual")

        with self.assertRaises(SpeedIntakeError):
            self.check(payload, route="unknown")

    def test_unchanged_records_only_the_check_date_and_keeps_prior_dates(self):
        approved = fixture(measured(), absent())
        previous = encode(approved)
        reordered = {**approved, "results": [absent(), measured()]}
        current = encode(reordered, indent=2, sort_keys=True)
        self.assert_unchanged(self.check(current, previous=previous))
        self.assertEqual(json.loads(previous), approved)
        self.assertEqual(json.loads(previous)["results"][0]["measured_on"], "2026-12-03")
        self.assertEqual(json.loads(previous)["results"][0]["source_as_of"], "2026-12-05")

    def test_configuration_speed_and_source_date_changes_propose_review(self):
        approved = fixture(measured())
        previous = encode(approved)
        changes = (
            {"value": 22},
            {"model": "Folded Gull"},
            {"device": "Cork Board"},
            {"compression": "rolled"},
            {"software": "Wind Clock v2"},
            {"settings": {"batch_size": 3, "decode_mode": "glide"}},
            {"unit": "items/min"},
            {"measured_on": "2026-12-04"},
            {"source_as_of": "2026-12-06"},
        )
        for change in changes:
            with self.subTest(change=change):
                current = fixture(measured(**change))
                self.assert_proposal(self.check(encode(current), previous=previous), current)
        self.assert_unchanged(self.check(previous, previous=previous))

    def test_denied_refresh_does_not_mutate_permission_or_approved_fixture(self):
        approved = fixture(measured())
        previous = encode(approved)
        data = fixture(measured(value=20))
        current = encode(data)
        permission = grants()
        permission["fields"]["unit"]["retain"] = "deny"
        original_permission = deepcopy(permission)
        for payload in (previous, current):
            with self.assertRaises(SpeedIntakeError):
                self.check(payload, previous=previous, permission=permission)
        self.assertEqual(permission, original_permission)
        self.assertEqual(json.loads(previous), approved)
        self.assert_proposal(self.check(current, previous=previous), data)
        self.assert_unchanged(self.check(previous, previous=previous))

    def test_removing_a_setting_still_requires_permission_for_its_prior_value(self):
        previous = encode(fixture(measured()))
        current = fixture(measured(settings={"batch_size": 2}))
        payload = encode(current)
        permission = grants()
        removed = permission["fields"].pop("settings.decode_mode")
        with self.assertRaises(SpeedIntakeError):
            self.check(payload, previous=previous, permission=permission)

        permission["fields"]["settings.decode_mode"] = removed
        self.assert_proposal(self.check(payload, previous=previous, permission=permission), current)

    def test_setting_boolean_and_numeric_one_are_distinct(self):
        previous = encode(fixture(measured(settings={"batch_size": True, "decode_mode": "glide"})))
        current = fixture(measured(settings={"batch_size": 1, "decode_mode": "glide"}))
        self.assert_proposal(self.check(encode(current), previous=previous), current)

    def test_zero_replacing_an_absent_result_proposes_review(self):
        previous = encode(fixture(absent()))
        current = fixture(measured("absent", value=0))
        self.assert_proposal(self.check(encode(current), previous=previous), current)

    def test_unrelated_or_unmarked_prior_fixture_cannot_be_compared(self):
        data = fixture(measured())
        for override in (
            {"synthetic": False},
            {"source_id": "urn:pya:synthetic:source:other"},
            {"material_id": "urn:pya:synthetic:material:other"},
        ):
            prior = {**data, **override}
            with self.subTest(override=override), self.assertRaises(SpeedIntakeError):
                self.check(encode(data), previous=encode(prior))

    def test_rejects_unmarked_nonfixture_and_malformed_inputs(self):
        data = fixture(measured())
        invalid = (
            b"not JSON",
            b'{"synthetic": false, "synthetic": true}',
            encode({**data, "synthetic": 1}),
            encode({**data, "synthetic": False}),
            encode({**data, "source_id": "urn:pya:source:unmarked"}),
            encode(fixture(measured(record_id="urn:pya:speed:unmarked"))),
            encode(fixture(measured(), measured())),
            encode(fixture(measured(value=-1))),
            encode(fixture(measured(value=True))),
            encode(fixture(measured(value=float("nan")))),
            encode(fixture({**absent(), "value": 0})),
            encode(fixture(measured(measured_on="2026-02-30"))),
        )
        for payload in invalid:
            with self.subTest(payload=payload), self.assertRaises(SpeedIntakeError):
                self.check(payload)

        with self.assertRaises(SpeedIntakeError):
            self.check(encode(data), checked_on="2026-02-30")

        with self.assertRaises(SpeedIntakeError):
            self.check(encode(data), requested_uses=("unexpected-use",))

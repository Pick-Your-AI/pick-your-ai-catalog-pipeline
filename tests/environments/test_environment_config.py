"""Offline negative tests for the synthetic environment-configuration contract.

All configurations here are synthetic. A passing check is not a deployment,
an environment receipt or an operating decision.
"""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import sys
import traceback
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from src.environments import (  # noqa: E402
    EnvironmentConfigError,
    ProductionNotAuthorized,
    check_isolation,
    load_environment_config,
    validate_environment_config,
)

SENTINEL = "PRIVATE_SENTINEL_5521"


def config(env: str = "staging") -> dict:
    return {
        "schema_version": "environment-config-draft-0.1.0",
        "synthetic": True,
        "environment": env,
        "endpoints": {
            "planner_api": f"https://planner.{env}.invalid/v1",
            "artifact_staging": f"https://artifacts.{env}.invalid/",
        },
        "identities": {
            role: {
                "identity_ref": f"urn:pya:synthetic:identity:{env}:{role}",
                "secret_ref": f"urn:pya:synthetic:secret:{env}:{role}",
            }
            for role in ("acquisition", "review", "release_promotion", "consumer_delivery")
        },
        "quotas": {
            "source_requests": {"status": "proposed", "limit": 100, "unit": "requests/hour"},
            "monthly_spend": {"status": "unknown", "reason": "No accepted budget (D-015 open)."},
        },
        "data_classes": ["synthetic"],
    }


class ValidConfigTests(unittest.TestCase):
    def test_each_non_production_environment_passes(self):
        for env in ("development", "test", "staging"):
            with self.subTest(env=env):
                summary = validate_environment_config(config(env))
                self.assertEqual(summary["environment"], env)
                self.assertEqual(summary["production"], "refused")
                self.assertEqual(summary["open_decisions"], ["D-010", "D-015"])
                self.assertEqual(summary["quotas_unknown"], ["monthly_spend"])

    def test_bytes_round_trip_through_bounded_parser(self):
        payload = json.dumps(config("test")).encode("utf-8")
        self.assertEqual(load_environment_config(payload)["environment"], "test")

    def test_input_is_not_mutated(self):
        item = config()
        before = deepcopy(item)
        validate_environment_config(item)
        self.assertEqual(item, before)


class ExplicitEnvironmentTests(unittest.TestCase):
    def test_missing_or_implicit_environment_is_refused(self):
        item = config()
        del item["environment"]
        with self.assertRaises(EnvironmentConfigError):
            validate_environment_config(item)
        for value in (None, "", "prod", "Production", "default", "local", 1, True):
            with self.subTest(value=value):
                item = config()
                item["environment"] = value
                with self.assertRaises(EnvironmentConfigError):
                    validate_environment_config(item)

    def test_production_is_always_refused(self):
        item = config("production")
        with self.assertRaises(ProductionNotAuthorized) as ctx:
            validate_environment_config(item)
        self.assertIn("D-010", str(ctx.exception))
        self.assertIn("D-015", str(ctx.exception))

    def test_production_refused_even_with_production_data_classes(self):
        item = config("production")
        item["synthetic"] = True
        item["data_classes"] = ["public_artifact", "restricted_observation"]
        with self.assertRaises(ProductionNotAuthorized):
            validate_environment_config(item)

    def test_incomplete_or_non_synthetic_production_raises_production_not_authorized(self):
        for bad in (
            {"environment": "production"},
            {**config("production"), "synthetic": False},
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ProductionNotAuthorized) as ctx:
                    validate_environment_config(bad)
                self.assertNotIn("deployment record", str(ctx.exception))

    def test_non_synthetic_or_wrong_version_is_refused(self):
        for key, value in (("synthetic", False), ("synthetic", "true"),
                           ("schema_version", "environment-config-1.0.0")):
            with self.subTest(key=key, value=value):
                item = config()
                item[key] = value
                with self.assertRaises(EnvironmentConfigError):
                    validate_environment_config(item)

    def test_extra_keys_are_refused(self):
        for key in ("default_environment", "allow_production", "secrets"):
            with self.subTest(key=key):
                item = config()
                item[key] = "x"
                with self.assertRaises(EnvironmentConfigError):
                    validate_environment_config(item)


class DataClassTests(unittest.TestCase):
    def test_restricted_or_public_data_refused_outside_production(self):
        for env in ("development", "test", "staging"):
            for classes in (["restricted_observation"], ["synthetic", "public_artifact"],
                            ["synthetic", "restricted_observation"]):
                with self.subTest(env=env, classes=classes):
                    item = config(env)
                    item["data_classes"] = classes
                    with self.assertRaises(EnvironmentConfigError):
                        validate_environment_config(item)

    def test_empty_unknown_or_duplicate_classes_refused(self):
        for classes in ([], ["synthetic", "synthetic"], ["customer"], "synthetic", [None]):
            with self.subTest(classes=classes):
                item = config()
                item["data_classes"] = classes
                with self.assertRaises(EnvironmentConfigError):
                    validate_environment_config(item)


class EndpointTests(unittest.TestCase):
    def test_unsafe_or_unscoped_locators_refused(self):
        bad = (
            "http://planner.staging.invalid/v1",
            f"https://user:{SENTINEL}@planner.staging.invalid/v1",
            "https://planner.staging.invalid:8443/v1",
            f"https://planner.staging.invalid/v1?token={SENTINEL}",
            "https://planner.staging.invalid/v1#x",
            "https://planner.production.invalid/v1",
            "https://planner.development.invalid/v1",
            "https://planner.example.com/v1",
            "https://staging.invalid/v1",
            "https://Planner.staging.invalid/v1",
            "https://planner.staging.invalid/v1/../admin",
            "https://planner_x.staging.invalid/",
            "\thttps://planner.staging.invalid/v1",
            "https://planner.staging.invalid/v1\n",
            "",
            None,
        )
        for value in bad:
            with self.subTest(value=value):
                item = config()
                item["endpoints"]["planner_api"] = value
                with self.assertRaises(EnvironmentConfigError) as ctx:
                    validate_environment_config(item)
                self.assertNotIn(SENTINEL, str(ctx.exception))

    def test_shared_locator_between_names_refused(self):
        item = config()
        item["endpoints"]["artifact_staging"] = item["endpoints"]["planner_api"]
        with self.assertRaises(EnvironmentConfigError):
            validate_environment_config(item)

        for a, b in (
            ("https://planner.staging.invalid", "https://planner.staging.invalid/"),
            ("HTTPS://planner.staging.invalid/v1", "https://planner.staging.invalid/v1"),
        ):
            with self.subTest(a=a, b=b):
                item = config()
                item["endpoints"]["planner_api"] = a
                item["endpoints"]["artifact_staging"] = b
                with self.assertRaises(EnvironmentConfigError):
                    validate_environment_config(item)

    def test_empty_endpoints_or_bad_name_refused(self):
        for endpoints in ({}, {"Planner": "https://planner.staging.invalid/"},
                          {1: "https://planner.staging.invalid/"}, []):
            with self.subTest(endpoints=endpoints):
                item = config()
                item["endpoints"] = endpoints
                with self.assertRaises(EnvironmentConfigError):
                    validate_environment_config(item)


class IdentityTests(unittest.TestCase):
    def test_missing_role_refused(self):
        item = config()
        del item["identities"]["review"]
        with self.assertRaises(EnvironmentConfigError):
            validate_environment_config(item)

    def test_shared_identity_or_secret_between_roles_refused(self):
        for field in ("identity_ref", "secret_ref"):
            with self.subTest(field=field):
                item = config()
                item["identities"]["review"][field] = item["identities"]["acquisition"][field]
                with self.assertRaises(EnvironmentConfigError):
                    validate_environment_config(item)

    def test_reference_from_another_environment_refused(self):
        for field, value in (("identity_ref", "urn:pya:synthetic:identity:development:review"),
                             ("secret_ref", "urn:pya:synthetic:secret:production:review"),
                             ("identity_ref", "urn:pya:real:identity:staging:review")):
            with self.subTest(field=field, value=value):
                item = config()
                item["identities"]["review"][field] = value
                with self.assertRaises(EnvironmentConfigError):
                    validate_environment_config(item)

    def test_inline_secret_value_refused_without_echo(self):
        item = config()
        item["identities"]["review"]["secret_ref"] = SENTINEL
        with self.assertRaises(EnvironmentConfigError) as ctx:
            validate_environment_config(item)
        self.assertNotIn(SENTINEL, str(ctx.exception))
        self.assertNotIn(SENTINEL, "".join(traceback.format_exception(ctx.exception)))
        item = config()
        item["identities"]["review"]["secret_value"] = SENTINEL
        with self.assertRaises(EnvironmentConfigError) as ctx:
            validate_environment_config(item)
        self.assertNotIn(SENTINEL, str(ctx.exception))


class QuotaTests(unittest.TestCase):
    def test_zero_null_approved_or_bool_quota_refused(self):
        bad = (
            {"status": "proposed", "limit": 0, "unit": "requests/hour"},
            {"status": "proposed", "limit": -1, "unit": "requests/hour"},
            {"status": "proposed", "limit": True, "unit": "requests/hour"},
            {"status": "proposed", "limit": 1.5, "unit": "requests/hour"},
            {"status": "proposed", "limit": None, "unit": "requests/hour"},
            {"status": "proposed", "limit": 10},
            {"status": "approved", "limit": 10, "unit": "requests/hour"},
            {"status": "unknown"},
            {"status": "unknown", "reason": "   "},
            {"status": "unknown", "reason": "x" * 201},
            {"status": "unknown", "reason": "n/a", "limit": 0},
            None,
            0,
        )
        for value in bad:
            with self.subTest(value=value):
                item = config()
                item["quotas"]["source_requests"] = value
                with self.assertRaises(EnvironmentConfigError):
                    validate_environment_config(item)

    def test_empty_quotas_refused(self):
        item = config()
        item["quotas"] = {}
        with self.assertRaises(EnvironmentConfigError):
            validate_environment_config(item)
        item = config()
        item["quotas"] = {1: {"status": "unknown", "reason": "numeric key"}}
        with self.assertRaises(EnvironmentConfigError):
            validate_environment_config(item)


class ParserTests(unittest.TestCase):
    def test_duplicate_keys_and_malformed_json_refused_without_echo(self):
        for payload in ('{"environment":"staging","environment":"production"}',
                        f'{{"secret":"{SENTINEL}", }}',
                        b'\xff', "[NaN]"):
            with self.subTest(payload=payload):
                with self.assertRaises(EnvironmentConfigError) as ctx:
                    load_environment_config(payload)
                self.assertNotIn(SENTINEL, str(ctx.exception))
                self.assertIsNone(ctx.exception.__cause__)


class IsolationTests(unittest.TestCase):
    def test_three_separate_environments_pass(self):
        summary = check_isolation([config("development"), config("test"), config("staging")])
        self.assertEqual(summary["environments"], ["development", "staging", "test"])
        self.assertEqual(summary["production"], "refused")

    def test_duplicate_environment_refused(self):
        with self.assertRaises(EnvironmentConfigError):
            check_isolation([config("staging"), config("staging")])

    def test_production_in_a_set_is_refused(self):
        with self.assertRaises(ProductionNotAuthorized):
            check_isolation([config("staging"), config("production")])

    def test_empty_or_oversized_set_refused(self):
        for items in ([], [config("test")] * 5):
            with self.subTest(n=len(items)):
                with self.assertRaises(EnvironmentConfigError):
                    check_isolation(items)

    def test_unbounded_generator_stops_after_limit_plus_one(self):
        consumed = 0

        def stream():
            nonlocal consumed
            while True:
                consumed += 1
                yield config("test")

        with self.assertRaises(EnvironmentConfigError):
            check_isolation(stream())
        self.assertEqual(consumed, 5)


class DecisionGateTests(unittest.TestCase):
    """Tripwire: if D-010 or D-015 changes, the production refusal needs review."""

    def test_production_decisions_remain_awaiting(self):
        register = json.loads((ROOT / "planning/decision-register.json").read_text(encoding="utf-8"))
        records = register if isinstance(register, list) else register.get("decisions", register)
        by_id = {record["id"]: record for record in records}
        for decision in ("D-010", "D-015"):
            with self.subTest(decision=decision):
                self.assertEqual(by_id[decision]["status"], "Awaiting decision")
                self.assertEqual(by_id[decision]["accepted_by"], [])
                self.assertEqual(by_id[decision]["actual_approvers"], [])


if __name__ == "__main__":
    unittest.main()

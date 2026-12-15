"""CP-09.01 synthetic price-fact normalization: positive and failure cases.

Every provider, route, rate and decision here is fictional and synthetic. No
value is a vendor price. Nothing is fetched.
"""
import copy
from enum import Enum
import unittest

from src.pricing.normalization import (
    PriceFactError, canonical_unit_price, load_price_facts, quote, select_rate,
)

ROUTE = "urn:pya:synthetic:route:model-a-api"
OTHER_ROUTE = "urn:pya:synthetic:route:model-a-batch"
PROVIDER = "urn:pya:synthetic:provider:alpha"
NOT_EVIDENCED = {"state": "not_evidenced"}
EXACT_RULES = {
    "rounding": {"state": "evidenced", "increment": "1", "direction": "up"},
    "minimum_billable_quantity": {"state": "evidenced", "quantity": "1"},
    "included_allowance": {"state": "evidenced_none"},
}


def fact(suffix, **overrides):
    value = {
        "schema_version": "price-fact-draft-0.1.0",
        "synthetic": True,
        "publication_eligible": False,
        "price_fact_id": f"urn:pya:synthetic:price:{suffix}",
        "provider_id": PROVIDER,
        "route_id": ROUTE,
        "region": "region-a",
        "currency": "USD",
        "meter": {"meter_id": "input_tokens", "billable_class": "input_tokens",
                  "builder_v1_meter": "input_tokens_1m"},
        "published": {"price_text": "$2.00", "unit_text": "per 1M tokens"},
        "unit_price": "2.00",
        "unit_quantity": "1000000",
        "interval": "per_use",
        "price_type": "list",
        "conditions": {},
        "billing_rules": copy.deepcopy(EXACT_RULES),
        "valid_from": "2026-01-01T00:00:00Z",
        "valid_until": None,
        "accessed_at": "2026-11-01T12:00:00Z",
        "evidence": {"claim_id": f"urn:pya:synthetic:claim:{suffix}",
                     "evidence_class": "Primary documentation"},
        "source_use_decision_ref": "urn:pya:synthetic:source-use:alpha-pricing",
    }
    value.update(overrides)
    return value


def request(**overrides):
    value = {"route_id": ROUTE, "region": "region-a", "currency": "USD",
             "at": "2026-11-15T10:00:00Z", "meter_id": "input_tokens"}
    value.update(overrides)
    return value


def output_fact(suffix="out", **overrides):
    meter = {"meter_id": "output_tokens", "billable_class": "output_tokens",
             "builder_v1_meter": "output_tokens_1m"}
    return fact(suffix, meter=meter, unit_price="10", published={
        "price_text": "$10", "unit_text": "per 1M tokens"}, **overrides)


def storage_fact(suffix="storage", **overrides):
    meter = {"meter_id": "storage_gib_month", "billable_class": "storage",
             "builder_v1_meter": "unmapped"}
    return fact(suffix, meter=meter, unit_price="0.10", unit_quantity="1",
                interval="per_month_30_day",
                published={"price_text": "$0.10", "unit_text": "per GiB-month"}, **overrides)


class LoadTests(unittest.TestCase):
    def test_valid_fact_set_loads(self):
        self.assertEqual(len(load_price_facts([fact("a"), output_fact()])), 2)

    def test_float_or_unsafe_money_is_rejected(self):
        for bad in (2.0, "2e0", "-1", "1,000", "0x10", " 2", "2.", "NaN"):
            with self.subTest(value=bad), self.assertRaises(PriceFactError) as caught:
                load_price_facts([fact("a", unit_price=bad)])
            self.assertEqual(str(caught.exception), "invalid synthetic price fact")

    def test_zero_unit_quantity_is_rejected(self):
        with self.assertRaises(PriceFactError):
            load_price_facts([fact("a", unit_quantity="0")])

    def test_required_identity_fields_cannot_be_dropped(self):
        for key in ("provider_id", "route_id", "region", "currency", "meter", "interval",
                    "evidence", "source_use_decision_ref", "accessed_at", "valid_until"):
            value = fact("a")
            del value[key]
            with self.subTest(missing=key), self.assertRaises(PriceFactError):
                load_price_facts([value])

    def test_non_synthetic_identity_and_publication_are_rejected(self):
        for override in ({"price_fact_id": "price-1"}, {"synthetic": False},
                         {"publication_eligible": True},
                         {"source_use_decision_ref": "https://example.invalid/grant"}):
            with self.subTest(override=override), self.assertRaises(PriceFactError):
                load_price_facts([fact("a", **override)])

    def test_evidence_class_is_a_research_grade_not_confidence(self):
        bad = fact("a", evidence={"claim_id": "urn:pya:synthetic:claim:a",
                                  "evidence_class": "Primary documentation",
                                  "confidence": "high"})
        with self.assertRaises(PriceFactError):
            load_price_facts([bad])
        with self.assertRaises(PriceFactError):
            load_price_facts([fact("a", evidence={"claim_id": "urn:pya:synthetic:claim:a",
                                                  "evidence_class": "Verified"})])

    def test_positive_decimals_below_one_may_keep_trailing_zeros(self):
        for value in ("0.50", "0.10", "0.000000000000000010", "1.50"):
            with self.subTest(value=value):
                self.assertEqual(len(load_price_facts([fact("a", unit_quantity=value)])), 1)
        for value in ("0", "0.0", "0.00", "0.000000000000000000", "0.50\n"):
            with self.subTest(value=value), self.assertRaises(PriceFactError):
                load_price_facts([fact("a", unit_quantity=value)])

    def test_loaded_facts_are_independent_of_the_input(self):
        source = fact("a")
        loaded = load_price_facts([source])
        source["unit_price"] = "999"
        source["conditions"]["unparsed"] = True
        self.assertEqual(loaded[0]["unit_price"], "2.00")
        self.assertEqual(loaded[0]["conditions"], {})

    def test_duplicate_identity_is_rejected(self):
        with self.assertRaises(PriceFactError) as caught:
            load_price_facts([fact("a"), fact("a")])
        self.assertEqual(str(caught.exception), "duplicate price fact identity")

    def test_empty_intervals_are_rejected(self):
        cases = (
            {"valid_until": "2026-01-01T00:00:00Z"},
            {"conditions": {"time_window": {"from_utc_hour": 8, "until_utc_hour": 8}}},
            {"conditions": {"volume_tier": {"min_quantity": "5", "max_quantity": "5",
                                            "tier_basis": "all_units"}}},
            {"conditions": {"prompt_length_tokens": {"min_tokens": 10, "max_tokens": 10}}},
            {"valid_from": "2026-02-30T00:00:00Z"},
        )
        for override in cases:
            with self.subTest(override=override), self.assertRaises(PriceFactError):
                load_price_facts([fact("a", **override)])

    def test_discount_needs_matching_list_base(self):
        discount = fact("d", price_type="discounted", unit_price="1.00",
                        base_price_fact_ref="urn:pya:synthetic:price:a")
        self.assertEqual(len(load_price_facts([fact("a"), discount])), 2)
        with self.assertRaises(PriceFactError):
            load_price_facts([fact("d", price_type="discounted", unit_price="1.00")])
        with self.assertRaises(PriceFactError):
            load_price_facts([discount])
        with self.assertRaises(PriceFactError):
            load_price_facts([output_fact("a"), discount])
        for key, value in (
            ("provider_id", "urn:pya:synthetic:provider:beta"),
            ("region", "region-b"),
            ("interval", "per_month_730_hour"),
            ("meter", {**discount["meter"], "billable_class": "cached_input_tokens"}),
        ):
            with self.subTest(key=key), self.assertRaisesRegex(PriceFactError, "matching list rate"):
                load_price_facts([fact("a", **{key: value}), discount])
        with self.assertRaises(PriceFactError):
            load_price_facts([fact("a", base_price_fact_ref="urn:pya:synthetic:price:x")])

    def test_unicode_digits_strenum_huge_int_and_whole_float_rejected(self):
        class RegionEnum(str, Enum):
            A = "region-a"

        unicode_utc = "٢٠٢٦-١١-١٥T١٠:٠٠:٠٠Z"
        for bad in (
            fact("a", valid_from=unicode_utc),
            fact("a", accessed_at=unicode_utc),
            fact("a", region=RegionEnum.A),
            fact("a", conditions={"prompt_length_tokens": {"min_tokens": 10 ** 5000, "max_tokens": None}}),
            fact("a", conditions={"prompt_length_tokens": {"min_tokens": 0, "max_tokens": 1e300}}),
        ):
            with self.subTest(bad=bad), self.assertRaises(PriceFactError) as caught:
                load_price_facts([bad])
            self.assertIsNone(caught.exception.__context__)
        with self.assertRaises(PriceFactError) as caught:
            select_rate(load_price_facts([fact("a")]), request(at=unicode_utc))
        self.assertIsNone(caught.exception.__context__)

    def test_error_text_does_not_echo_input(self):
        marker = "urn:pya:synthetic:price:SECRET"
        with self.assertRaises(PriceFactError) as caught:
            load_price_facts([fact("a", price_fact_id=marker)])
        self.assertNotIn("SECRET", str(caught.exception))


class CanonicalPriceTests(unittest.TestCase):
    def test_published_text_kept_and_factor_recorded(self):
        result = canonical_unit_price(fact("a"))
        self.assertEqual(result["amount_per_meter_unit"], "0.000002")
        self.assertEqual(result["divided_by_unit_quantity"], "1000000")
        self.assertEqual(result["published"]["unit_text"], "per 1M tokens")

    def test_per_1k_and_per_1m_rows_do_not_collide(self):
        per_k = fact("k", unit_price="0.002", unit_quantity="1000",
                     published={"price_text": "$0.002", "unit_text": "1K tokens"})
        self.assertEqual(canonical_unit_price(per_k)["amount_per_meter_unit"], "0.000002")

    def test_inexact_conversion_is_unknown_not_rounded(self):
        result = canonical_unit_price(fact("a", unit_price="1", unit_quantity="3"))
        self.assertEqual(result, {"state": "unknown", "reason": "inexact_conversion"})

    def test_invalid_or_non_synthetic_fact_is_rejected(self):
        for bad in (
            fact("a", synthetic=False),
            fact("a", publication_eligible=True),
            fact("a", price_fact_id="real-price"),
            fact("a", unit_quantity="0"),
            "not-a-dict",
        ):
            with self.subTest(bad=bad), self.assertRaises(PriceFactError):
                canonical_unit_price(bad)


class SelectRateTests(unittest.TestCase):
    def test_exact_region_route_currency_match(self):
        facts = load_price_facts([fact("a"), fact("b", region="region-b", unit_price="2.20")])
        self.assertEqual(select_rate(facts, request())["price_fact_id"], "urn:pya:synthetic:price:a")
        self.assertEqual(select_rate(facts, request(region="region-b"))["unit_price"], "2.20")

    def test_no_region_or_currency_fallback(self):
        facts = load_price_facts([fact("a", region="global")])
        self.assertEqual(select_rate(facts, request())["reason"], "no_matching_rate")
        self.assertEqual(select_rate(facts, request(region="global", currency="EUR"))["state"],
                         "unknown")

    def test_unknown_region_never_matches(self):
        facts = load_price_facts([fact("a", region={"state": "unknown",
                                                    "reason": "source states no region"})])
        result = select_rate(facts, request())
        self.assertEqual(result["state"], "unknown")
        self.assertEqual(result["reason"], "region_unknown")

    def test_route_is_not_inferred_from_provider(self):
        facts = load_price_facts([fact("a", route_id=OTHER_ROUTE)])
        self.assertEqual(select_rate(facts, request())["state"], "unknown")

    def test_dated_price_step(self):
        facts = load_price_facts([
            fact("old", valid_until="2026-12-01T00:00:00Z"),
            fact("new", unit_price="4.00", valid_from="2026-12-01T00:00:00Z"),
        ])
        self.assertEqual(select_rate(facts, request())["unit_price"], "2.00")
        self.assertEqual(select_rate(facts, request(at="2026-12-01T00:00:00Z"))["unit_price"],
                         "4.00")
        self.assertEqual(select_rate(facts, request(at="2025-06-01T00:00:00Z"))["state"],
                         "unknown")

    def test_time_of_day_window(self):
        facts = load_price_facts([
            fact("peak", conditions={"time_window": {"from_utc_hour": 8, "until_utc_hour": 20}}),
            fact("off1", unit_price="1.00",
                 conditions={"time_window": {"from_utc_hour": 0, "until_utc_hour": 8}}),
            fact("off2", unit_price="1.00",
                 conditions={"time_window": {"from_utc_hour": 20, "until_utc_hour": 24}}),
        ])
        self.assertEqual(select_rate(facts, request())["price_fact_id"],
                         "urn:pya:synthetic:price:peak")
        self.assertEqual(select_rate(facts, request(at="2026-11-15T21:30:00Z"))["price_fact_id"],
                         "urn:pya:synthetic:price:off2")

    def test_volume_tier_needs_quantity_and_applies_to_all_units(self):
        facts = load_price_facts([
            fact("t1", conditions={"volume_tier": {"min_quantity": "0", "max_quantity": "1000",
                                                   "tier_basis": "all_units"}}),
            fact("t2", unit_price="1.50", conditions={"volume_tier": {
                "min_quantity": "1000", "max_quantity": None, "tier_basis": "all_units"}}),
        ])
        self.assertEqual(select_rate(facts, request())["reason"], "quantity_needed_for_tier")
        self.assertEqual(select_rate(facts, request(quantity="999"))["price_fact_id"],
                         "urn:pya:synthetic:price:t1")
        self.assertEqual(select_rate(facts, request(quantity="1000"))["price_fact_id"],
                         "urn:pya:synthetic:price:t2")

    def test_marginal_tier_is_recorded_but_not_priced(self):
        facts = load_price_facts([fact("m", conditions={"volume_tier": {
            "min_quantity": "0", "max_quantity": None, "tier_basis": "marginal"}})])
        self.assertEqual(select_rate(facts, request(quantity="5"))["reason"],
                         "marginal_tier_not_priced")

    def test_prompt_length_step(self):
        facts = load_price_facts([
            fact("short", conditions={"prompt_length_tokens": {"min_tokens": 0,
                                                               "max_tokens": 200000}}),
            fact("long", unit_price="4.00", conditions={"prompt_length_tokens": {
                "min_tokens": 200000, "max_tokens": None}}),
        ])
        self.assertEqual(select_rate(facts, request())["reason"], "prompt_length_needed")
        self.assertEqual(select_rate(facts, request(prompt_tokens=250000))["unit_price"], "4.00")

    def test_unparsed_condition_blocks_selection(self):
        facts = load_price_facts([
            fact("a"),
            fact("b", unit_price="1.00", conditions={"unparsed": ["first 3 months only"]}),
        ])
        result = select_rate(facts, request())
        self.assertEqual(result["reason"], "unparsed_condition")
        self.assertEqual(len(result["candidates"]), 2)

    def test_expired_unparsed_rate_does_not_block_current_rate(self):
        facts = load_price_facts([
            fact("a", valid_from="2026-06-01T00:00:00Z"),
            fact("old", unit_price="1.00", valid_until="2026-06-01T00:00:00Z",
                 conditions={"unparsed": ["launch offer"]}),
        ])
        self.assertEqual(select_rate(facts, request())["price_fact_id"],
                         "urn:pya:synthetic:price:a")

    def test_overlapping_rates_are_ambiguous(self):
        facts = load_price_facts([fact("a"), fact("b", unit_price="2.50")])
        self.assertEqual(select_rate(facts, request())["reason"], "ambiguous_rate")

    def test_discount_is_separate_from_list_rate(self):
        facts = load_price_facts([fact("a"), fact(
            "d", price_type="discounted", unit_price="1.00",
            base_price_fact_ref="urn:pya:synthetic:price:a")])
        self.assertEqual(select_rate(facts, request())["price_fact_id"],
                         "urn:pya:synthetic:price:a")
        self.assertEqual(select_rate(facts, request(price_types=["discounted"]))["unit_price"],
                         "1.00")

    def test_expired_unknown_region_does_not_shadow_no_matching_rate(self):
        facts = load_price_facts([
            fact("old", valid_until="2026-06-01T00:00:00Z",
                 region={"state": "unknown", "reason": "legacy rate"}),
        ])
        self.assertEqual(select_rate(facts, request())["reason"], "no_matching_rate")

    def test_select_rate_billing_rules_cannot_mutate_loaded_facts(self):
        facts = load_price_facts([fact("a")])
        selected = select_rate(facts, request())
        selected["billing_rules"]["rounding"]["state"] = "not_evidenced"
        self.assertEqual(facts[0]["billing_rules"]["rounding"]["state"], "evidenced")

    def test_rate_carries_evidence_and_separate_source_use(self):
        facts = load_price_facts([fact("a", source_use_decision_ref=None)])
        result = select_rate(facts, request())
        self.assertEqual(result["evidence"]["claim_id"], "urn:pya:synthetic:claim:a")
        self.assertIsNone(result["source_use_decision_ref"])

    def test_bad_requests_fail_closed(self):
        facts = load_price_facts([fact("a")])
        for bad in ({"at": "2026-11-15T10:00:00+01:00"}, {"region": None},
                    {"meter_id": "Input Tokens"}, {"price_types": ["free"]},
                    {"price_types": [["list"]]}, {"price_types": [{"a": 1}]},
                    {"price_types": [123]}, {"price_types": None},
                    {"quantity": 5}, {"prompt_tokens": -1}, {"currency": "usd"}):
            with self.subTest(bad=bad), self.assertRaises(PriceFactError):
                select_rate(facts, request(**bad))

    def test_post_load_mutation_and_unvalidated_facts_are_rejected(self):
        facts = load_price_facts([fact("a")])
        facts[0]["synthetic"] = False
        facts[0]["price_fact_id"] = "real-price"
        with self.assertRaises(PriceFactError):
            select_rate(facts, request())
        for unvalidated in (
            [fact("a", synthetic=False)],
            [fact("a", publication_eligible=True)],
            [fact("a", price_fact_id="real-price")],
            [fact("a", unit_quantity="0")],
            (fact("a"),),
        ):
            with self.subTest(unvalidated=unvalidated), self.assertRaises(PriceFactError):
                select_rate(unvalidated, request())


class QuoteTests(unittest.TestCase):
    def setUp(self):
        self.facts = load_price_facts([fact("in"), output_fact(), storage_fact()])

    def quote_request(self, **overrides):
        value = {"route_id": ROUTE, "region": "region-a", "currency": "USD",
                 "at": "2026-11-15T10:00:00Z",
                 "required_meters": ["input_tokens", "output_tokens", "storage_gib_month"],
                 "usage": {"input_tokens": "1500000", "output_tokens": "200000",
                           "storage_gib_month": "12"}}
        value.update(overrides)
        return value

    def test_complete_exact_quote(self):
        result = quote(self.facts, self.quote_request())
        self.assertTrue(result["complete_cost_claim"])
        self.assertEqual(result["total"], "6.2")  # 3 + 2 + 1.2
        self.assertEqual([ln["amount"] for ln in result["lines"]], ["3", "2", "1.2"])
        self.assertEqual(result["rights_status"], "synthetic_decision_referenced")
        self.assertFalse(result["publication_eligible"])
        self.assertFalse(result["rights_cleared"])

    def test_known_line_carries_selected_rate_lineage(self):
        result = quote(self.facts, self.quote_request())
        input_line, _, storage_line = result["lines"]
        self.assertEqual(input_line["unit_price"], "2.00")
        self.assertEqual(input_line["unit_quantity"], "1000000")
        self.assertEqual(input_line["interval"], "per_use")
        self.assertEqual(input_line["billable_class"], "input_tokens")
        self.assertEqual(storage_line["unit_price"], "0.10")
        self.assertEqual(storage_line["unit_quantity"], "1")
        self.assertEqual(storage_line["interval"], "per_month_30_day")
        self.assertEqual(storage_line["billable_class"], "storage")

    def test_missing_price_is_unknown_never_zero(self):
        request_value = self.quote_request(
            required_meters=["input_tokens", "output_tokens", "storage_gib_month", "egress_gb"],
            usage={"input_tokens": "1500000", "output_tokens": "200000",
                   "storage_gib_month": "12", "egress_gb": "40"})
        result = quote(self.facts, request_value)
        self.assertFalse(result["complete_cost_claim"])
        self.assertIsNone(result["total"])
        self.assertEqual(result["unknown_meters"], ["egress_gb"])
        egress = result["lines"][-1]
        self.assertIsNone(egress["amount"])
        self.assertEqual(egress["reason"], "no_matching_rate")
        self.assertEqual(result["known_subtotal"], {"amount": "6.2", "partial": True})
        self.assertEqual(result["rights_status"], "unknown")

    def test_unknown_billing_interval_blocks_complete_claim(self):
        storage = storage_fact()
        storage["interval"] = "unknown"
        facts = load_price_facts([*self.facts[:2], storage])
        result = quote(facts, self.quote_request())
        self.assertFalse(result["complete_cost_claim"])
        self.assertIsNone(result["total"])
        self.assertEqual(result["unknown_meters"], ["storage_gib_month"])
        self.assertEqual(result["lines"][-1]["reason"], "interval_unknown")
        self.assertIsNone(result["lines"][-1]["amount"])
        self.assertEqual(result["known_subtotal"], {"amount": "5", "partial": True})

    def test_unknown_retry_quantity_blocks_complete_claim(self):
        facts = load_price_facts([fact("in"), fact(
            "retry", meter={"meter_id": "retry_requests", "billable_class": "requests",
                            "builder_v1_meter": "request"},
            unit_price="0.01", unit_quantity="1",
            published={"price_text": "$0.01", "unit_text": "per request"})])
        result = quote(facts, self.quote_request(
            required_meters=["input_tokens", "retry_requests"],
            usage={"input_tokens": "1000000"}))
        self.assertFalse(result["complete_cost_claim"])
        self.assertEqual(result["lines"][1]["reason"], "quantity_unknown")

    def test_no_known_line_has_no_subtotal(self):
        result = quote([], self.quote_request())
        self.assertIsNone(result["known_subtotal"])
        self.assertIsNone(result["total"])
        self.assertTrue(all(ln["amount"] is None for ln in result["lines"]))

    def test_rounding_and_minimum_turn_requested_into_billable(self):
        rules = {"rounding": {"state": "evidenced", "increment": "1000", "direction": "up"},
                 "minimum_billable_quantity": {"state": "evidenced", "quantity": "5000"},
                 "included_allowance": {"state": "evidenced_none"}}
        facts = load_price_facts([fact("in", billing_rules=rules)])
        result = quote(facts, self.quote_request(required_meters=["input_tokens"],
                                                 usage={"input_tokens": "1"}))
        line = result["lines"][0]
        self.assertEqual(line["requested_quantity"], "1")
        self.assertEqual(line["billable_quantity"], "5000")
        self.assertEqual(line["amount"], "0.01")
        result = quote(facts, self.quote_request(required_meters=["input_tokens"],
                                                 usage={"input_tokens": "7001"}))
        self.assertEqual(result["lines"][0]["billable_quantity"], "8000")

        rules["minimum_billable_quantity"]["quantity"] = "1500"
        facts = load_price_facts([fact("in", billing_rules=rules)])
        result = quote(facts, self.quote_request(required_meters=["input_tokens"],
                                                 usage={"input_tokens": "1"}))
        self.assertEqual(result["lines"][0]["billable_quantity"], "1500")

    def test_unevidenced_billing_rules_qualify_the_quote(self):
        rules = {"rounding": NOT_EVIDENCED, "minimum_billable_quantity": NOT_EVIDENCED,
                 "included_allowance": {"state": "evidenced", "quantity": "1000",
                                        "scope": "account"}}
        facts = load_price_facts([fact("in", billing_rules=rules)])
        result = quote(facts, self.quote_request(required_meters=["input_tokens"],
                                                 usage={"input_tokens": "1000000"}))
        self.assertFalse(result["complete_cost_claim"])
        self.assertIsNone(result["total"])
        self.assertEqual(result["qualified_meters"], ["input_tokens"])
        self.assertEqual(result["lines"][0]["qualifications"],
                         ["rounding_not_evidenced", "minimum_not_evidenced",
                          "allowance_not_applied"])

    def test_unknown_allowance_qualifies_an_otherwise_exact_quote(self):
        value = fact("in")
        value["billing_rules"]["included_allowance"] = NOT_EVIDENCED
        facts = load_price_facts([value])
        result = quote(facts, self.quote_request(required_meters=["input_tokens"],
                                                 usage={"input_tokens": "1000000"}))
        self.assertFalse(result["complete_cost_claim"])
        self.assertIsNone(result["total"])
        self.assertEqual(result["qualified_meters"], ["input_tokens"])
        self.assertEqual(result["lines"][0]["qualifications"], ["allowance_not_evidenced"])
        self.assertEqual(result["known_subtotal"], {"amount": "2", "partial": True})

    def test_inexact_amount_is_unknown(self):
        facts = load_price_facts([fact("in", unit_price="1", unit_quantity="3")])
        result = quote(facts, self.quote_request(required_meters=["input_tokens"],
                                                 usage={"input_tokens": "1"}))
        self.assertEqual(result["lines"][0]["reason"], "inexact_amount")
        self.assertIsNone(result["total"])

    def test_large_exact_amounts_do_not_drift(self):
        facts = load_price_facts([fact("in", unit_price="0.000000000000000001",
                                       unit_quantity="1")])
        result = quote(facts, self.quote_request(
            required_meters=["input_tokens"], usage={"input_tokens": "999999999999999999"}))
        self.assertEqual(result["total"], "0.999999999999999999")

    def test_inexact_subtotal_fails_closed_with_fixed_text(self):
        facts = load_price_facts([
            fact("in", unit_price="100000000000000000", unit_quantity="1"),
            fact("out", meter={"meter_id": "output_tokens", "billable_class": "output_tokens",
                               "builder_v1_meter": "output_tokens_1m"},
                 unit_price="0.000000000000000001", unit_quantity=str(2 ** 59))])
        with self.assertRaises(PriceFactError) as caught:
            quote(facts, self.quote_request(
                required_meters=["input_tokens", "output_tokens"],
                usage={"input_tokens": "100000000000000000", "output_tokens": "1"}))
        self.assertEqual(str(caught.exception), "quote subtotal is not exact")

    def test_usage_for_unrequired_meter_is_rejected(self):
        with self.assertRaises(PriceFactError):
            quote(self.facts, self.quote_request(required_meters=["input_tokens"]))

    def test_duplicate_or_empty_required_meters_rejected(self):
        for meters in ([], ["input_tokens", "input_tokens"], ["bad meter"]):
            with self.subTest(meters=meters), self.assertRaises(PriceFactError):
                quote(self.facts, self.quote_request(required_meters=meters, usage={}))

    def test_quote_does_not_mutate_facts(self):
        before = copy.deepcopy(self.facts)
        quote(self.facts, self.quote_request())
        self.assertEqual(self.facts, before)

    def test_quote_rejects_post_load_mutation_unvalidated_facts_and_bad_price_types(self):
        facts = load_price_facts([fact("a")])
        facts[0]["synthetic"] = False
        facts[0]["price_fact_id"] = "real-price"
        with self.assertRaises(PriceFactError):
            quote(facts, self.quote_request(required_meters=["input_tokens"],
                                            usage={"input_tokens": "1000000"}))
        for unvalidated in (
            [fact("a", synthetic=False)],
            [fact("a", unit_quantity="0")],
            [fact("a", price_fact_id="real-price")],
        ):
            with self.subTest(unvalidated=unvalidated), self.assertRaises(PriceFactError):
                quote(unvalidated, self.quote_request(required_meters=["input_tokens"],
                                                      usage={"input_tokens": "1000000"}))
        with self.assertRaises(PriceFactError) as caught:
            quote(self.facts, self.quote_request(price_types=[["list"]]))
        self.assertEqual(str(caught.exception), "price types are invalid")


if __name__ == "__main__":
    unittest.main()

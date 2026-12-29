"""Offline synthetic manual shop intake behavior."""
from copy import deepcopy
import unittest

from src.synthetic_shops import IntakeError, Permission, compare_observation, normalize_offer


class SyntheticShopTests(unittest.TestCase):
    def setUp(self):
        self.use = 'internal_catalog_review'
        self.permissions = [Permission(field, self.use, True, True)
                            for field in ('merchant_id', 'offer_id', 'currency', 'amount',
                                          'tax_treatment', 'stock_state', 'source_date',
                                          'effective_date')]
        self.offer = {'merchant_id': 'invented-shop-a', 'offer_id': 'invented-offer-1',
                      'currency': 'USD', 'amount': '19.9900',
                      'tax_treatment': 'inclusive', 'stock_state': 'in_stock',
                      'source_date': '2026-12-28', 'effective_date': '2026-12-29'}

    def normalize(self, offer=None, permissions=None, intended_use=None):
        return normalize_offer(offer or self.offer,
                               self.permissions if permissions is None else permissions,
                               self.use if intended_use is None else intended_use)

    def test_exact_price_dates_and_separate_merchant_offer_identity(self):
        first = self.normalize()
        second = self.normalize({**self.offer, 'merchant_id': 'invented-shop-b',
                                 'offer_id': 'invented-offer-1'})
        self.assertEqual(first['amount'].as_tuple().exponent, -4)
        self.assertEqual(str(first['amount']), '19.9900')
        self.assertEqual(first['currency'], 'USD')
        self.assertNotEqual(first['merchant_id'], second['merchant_id'])
        self.assertEqual(first['offer_id'], second['offer_id'])
        self.assertEqual((first['source_date'], first['effective_date']),
                         ('2026-12-28', '2026-12-29'))

    def test_tax_and_stock_states_are_preserved(self):
        inclusive = self.normalize()
        exclusive = self.normalize({**self.offer, 'tax_treatment': 'exclusive',
                                    'stock_state': 'out_of_stock'})
        unknown = self.normalize({**self.offer, 'tax_treatment': 'unknown', 'stock_state': 'unknown'})
        self.assertEqual((inclusive['tax_treatment'], inclusive['stock_state']),
                         ('inclusive', 'in_stock'))
        self.assertEqual((exclusive['tax_treatment'], exclusive['stock_state']),
                         ('exclusive', 'out_of_stock'))
        self.assertEqual((unknown['tax_treatment'], unknown['stock_state']),
                         ('unknown', 'unknown'))

    def test_missing_facts_remain_unknown_with_reason(self):
        result = self.normalize({'tax_treatment': 'unknown', 'stock_state': 'unknown'})
        self.assertEqual(result['merchant_id'], {'status': 'unknown', 'reason': 'not_supplied'})
        self.assertEqual(result['amount'], {'status': 'unknown', 'reason': 'not_supplied'})
        self.assertEqual(result['source_date'], {'status': 'unknown', 'reason': 'not_supplied'})

    def test_missing_denied_or_wrong_use_permission_stops_processing(self):
        before = deepcopy(self.offer)
        for permissions in (self.permissions[:-1],
                            [Permission(p.field, p.intended_use, False, True) if p.field == 'amount' else p
                             for p in self.permissions],
                            [Permission(p.field, 'display', True, True) if p.field == 'amount' else p
                             for p in self.permissions]):
            with self.assertRaises(IntakeError):
                self.normalize(permissions=permissions)
        self.assertEqual(self.offer, before)

    def test_unchanged_only_records_check_date(self):
        current = self.normalize()
        approved = {'amount': 'old approved value'}
        result = compare_observation(current, deepcopy(current), '2026-12-30', approved)
        self.assertEqual(result, {'status': 'unchanged', 'checked_on': '2026-12-30',
                                  'approved': approved})

    def test_change_proposes_review_without_mutating_approved(self):
        current = self.normalize()
        changed = self.normalize({**self.offer, 'amount': '20.0000'})
        approved = {'amount': '19.9900', 'effective_date': '2026-12-29'}
        before = deepcopy(approved)
        result = compare_observation(changed, current, '2026-12-30', approved)
        self.assertEqual(result['status'], 'review_proposal')
        self.assertEqual(result['proposed'], changed)
        self.assertEqual(result['approved'], approved)
        self.assertEqual(approved, before)


if __name__ == '__main__':
    unittest.main()

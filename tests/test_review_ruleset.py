"""The restoration import must enforce the review policy on its own."""
import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ReviewRulesetTest(unittest.TestCase):
    def test_default_branch_requires_two_independent_approvals(self):
        ruleset = json.loads((ROOT / '.github/rulesets/04-review-required-default-branch.json').read_text())
        self.assertEqual(ruleset['enforcement'], 'active')
        self.assertEqual(ruleset['conditions']['ref_name']['include'], ['~DEFAULT_BRANCH'])
        self.assertEqual(ruleset['bypass_actors'], [])
        params = next(rule['parameters'] for rule in ruleset['rules'] if rule['type'] == 'pull_request')
        self.assertEqual(params['required_approving_review_count'], 2)
        self.assertTrue(params['require_last_push_approval'])

    def test_active_setup_instructs_two_reviewers(self):
        setup = (ROOT / 'docs/PROJECT_SETUP.md').read_text()
        self.assertIn('approvals from two different reviewers other than its author', setup)
        self.assertNotIn('Require a PR, one approval', setup)


if __name__ == '__main__':
    unittest.main()

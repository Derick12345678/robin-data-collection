"""Synthetic category/relevance cases; no network or exposed records."""
from datetime import datetime, timezone
import unittest

from robin_collect.observations import classify, observation, validate_observation
from robin_collect.taxonomy import (
    INFORMATION_CATEGORIES, mentioned_categories, validate_categories,
)


KEY = 'synthetic-taxonomy-private-key-0123456789'
URL = 'http://' + 'a' * 56 + '.onion/thread/1'


class TaxonomyTests(unittest.TestCase):
    def test_each_information_family_has_description_evidence(self):
        descriptions = {
            'emails': 'Email addresses',
            'passwords': 'Login credentials and passwords',
            'payment_cards': 'Credit card numbers',
            'banking': 'Bank account records',
            'government_ids': 'Passport and national ID details',
            'health_records': 'Patient records',
            'contact_details': 'Phone numbers and home addresses',
            'corporate_documents': 'Internal documents',
            'source_code': 'Proprietary source code',
            'api_secrets': 'API keys and access tokens',
            'browsing_activity': 'Browser history',
            'location_data': 'Geolocation data',
        }
        self.assertEqual(set(descriptions), set(INFORMATION_CATEGORIES))
        for category, text in descriptions.items():
            with self.subTest(category=category):
                self.assertEqual(mentioned_categories(text), [category])

    def test_multiple_mentions_are_not_collapsed_into_one_category(self):
        self.assertEqual(
            mentioned_categories('Customer database contains emails, passwords, passports and medical records'),
            ['emails', 'government_ids', 'health_records', 'passwords'],
        )
        self.assertEqual(mentioned_categories('emails and emails and e-mail'), ['emails'])

    def test_unknown_content_and_word_substrings_do_not_create_labels(self):
        for text in ['A company reports an incident', 'tokenization and postcard designs', 'A database for sale']:
            with self.subTest(text=text):
                self.assertEqual(mentioned_categories(text), [])

    def test_category_validation_rejects_arbitrary_text(self):
        self.assertEqual(validate_categories(['passwords', 'emails', 'emails']), ['emails', 'passwords'])
        for value in ['emails', None, ['unregistered_category'], [['emails']], [True]]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_categories(value)


class RelevanceTests(unittest.TestCase):
    def decision(self, title):
        return classify(title, None, datetime.now(timezone.utc), 90)

    def test_personal_information_ads_can_be_candidates(self):
        for title in ['Credit card data sale', 'Advertising medical records for sale',
                      'Leaked email addresses and passwords', 'API key exposure announcement']:
            with self.subTest(title=title):
                self.assertEqual(self.decision(title)[0], 'candidate')

    def test_denial_or_uncertainty_stays_under_review(self):
        for title in ['Company database breach denied; no data stolen',
                      'Hospital denies patient records leak',
                      'Unconfirmed passport leak rumors',
                      'No email addresses were exposed']:
            with self.subTest(title=title):
                self.assertEqual(self.decision(title)[:2], ('needs_review', 'claim_denied_or_uncertain'))

    def test_unrelated_advertising_and_unsupported_mentions_are_not_candidates(self):
        self.assertEqual(self.decision('Welcome to our advertising directory')[0], 'rejected')
        self.assertEqual(self.decision('Email security advice')[0], 'needs_review')
        self.assertEqual(self.decision('Leaked unspecified information')[0], 'needs_review')

    def test_explicit_credential_sample_still_fails_content_policy(self):
        self.assertEqual(self.decision('Company database leak password=synthetic-value')[:2],
                         ('rejected', 'disallowed_content'))


class ObservationCategoryTests(unittest.TestCase):
    def row(self, title='Email addresses and passwords leaked', query='q001'):
        now = datetime.now(timezone.utc)
        return observation({'title': title, 'link': URL}, query, KEY, now.isoformat(), now)

    def test_categories_do_not_depend_on_query_family_or_expose_source_text(self):
        one = self.row(query='q001')
        two = self.row(query='q049')
        self.assertEqual(one['observation_id'], two['observation_id'])
        self.assertEqual(one['information_categories'], ['emails', 'passwords'])
        self.assertEqual(one['information_categories'], two['information_categories'])
        self.assertEqual(one['classification_basis'], 'contextual_mentions')
        self.assertEqual(one['source_type'], 'unknown')
        self.assertNotIn('Email addresses', one['title_sanitized'])
        validate_observation(one, 'q001')

    def test_no_category_evidence_remains_explicit(self):
        row = self.row('Company database breach')
        self.assertEqual(row['information_categories'], [])
        self.assertEqual(row['classification_basis'], 'no_category_evidence')
        validate_observation(row, 'q001')

    def test_missing_hint_fields_do_not_invent_categories(self):
        row = self.row()
        row.pop('information_categories')
        row.pop('classification_basis')
        restored = validate_observation(row, 'q001')
        self.assertEqual(restored['information_categories'], [])
        self.assertEqual(restored['classification_basis'], 'no_category_evidence')

    def test_malformed_hints_fail_validation(self):
        for field, value in [('information_categories', ['raw source text']),
                             ('information_categories', 'emails'),
                             ('classification_basis', 'verified_breach')]:
            row = self.row()
            row[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_observation(row, 'q001')

    def test_v4_snapshot_preserves_legacy_labels_without_contextual_relabeling(self):
        row = self.row()
        row['policy_version'] = 'sensitive-information-4-private-evidence'
        row['classification_basis'] = 'keyword_mentions'
        for field in ['mentioned_information_categories', 'claim_context',
                      'category_evidence_basis', 'fetch_priority_reason',
                      'page_fetch_rank', 'classification_explanation']:
            row.pop(field)
        restored = validate_observation(row, 'q001')
        self.assertEqual(restored['information_categories'], ['emails', 'passwords'])
        self.assertEqual(restored['classification_basis'], 'keyword_mentions')
        self.assertEqual(restored['claim_context'], 'legacy_unassessed')
        self.assertEqual(restored['category_evidence_basis'], 'legacy_unassessed')


if __name__ == '__main__':
    unittest.main()

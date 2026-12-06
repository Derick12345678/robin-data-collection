"""Paraphrased research examples, never copied source pages or source links."""
import unittest

from robin_collect.relevance import assess_relevance, CONTEXTS, REASONS


class ContextualRelevanceTests(unittest.TestCase):
    def test_support_contacts_and_key_setup_are_not_exposure_labels(self):
        result = assess_relevance('Onion hosting', 'Contact support by email. Paste your private key into the hosting setup. Both keys are encrypted before storage.')
        self.assertEqual(result['information_categories'], [])
        self.assertEqual(result['context'], 'support_or_setup')
        self.assertEqual(result['decision'], 'rejected')

    def test_services_and_spyware_capabilities_are_not_advertised_records(self):
        cases = [
            ('Account hacking service', 'Send us an email with a target phone number. We offer account access.'),
            ('Spyware tool', 'Features include password stealing, GPS tracking and reading phone numbers.'),
            ('Hackers for hire', 'Password recovery and email account hacking are offered. Contact us by email.'),
            ('Password leak checker service', 'Check whether passwords were leaked.'),
            ('Selling password manager software', 'Store your passwords securely.'),
        ]
        for title, description in cases:
            with self.subTest(title=title):
                result = assess_relevance(title, description)
                self.assertEqual(result['information_categories'], [])
                self.assertNotEqual(result['decision'], 'candidate')

    def test_real_category_claims_survive(self):
        cases = [
            ('Leaked email addresses and passwords', ['emails', 'passwords']),
            ('Credit card data sale', ['payment_cards']),
            ('Advertising medical records for sale', ['health_records']),
            ('API key exposure announcement', ['api_secrets']),
            ('Selling emails and passwords.', ['emails', 'passwords']),
            ('Email addresses and passwords advertised.', ['emails', 'passwords']),
        ]
        for title, categories in cases:
            with self.subTest(title=title):
                result = assess_relevance(title)
                self.assertEqual(result['decision'], 'candidate')
                self.assertEqual(result['information_categories'], categories)

    def test_claim_does_not_borrow_support_footer_categories(self):
        result = assess_relevance('Selling stolen customer email addresses.',
                                  'For support call phone numbers listed here. Paste your private key into the setup.')
        self.assertEqual(result['information_categories'], ['emails'])
        self.assertEqual(result['decision'], 'candidate')
        self.assertTrue(all('support' not in sentence.lower() for sentence in result['evidence_sentences']))
        result = assess_relevance('Company database breach', 'You can email us. Our support phone numbers are listed below.')
        self.assertEqual(result['information_categories'], [])

    def test_same_sentence_contact_tail_does_not_add_labels(self):
        result = assess_relevance('Listing', 'Selling stolen passwords, contact us by email or phone numbers shown here.')
        self.assertEqual(result['information_categories'], ['passwords'])

    def test_schema_can_follow_specific_data_claim(self):
        for title, description in [
            ('Stolen customer database for sale', 'It includes email addresses and phone numbers.'),
            ('Incident announcement', 'A customer database was leaked. It includes email addresses and phone numbers.'),
        ]:
            with self.subTest(title=title):
                result = assess_relevance(title, description)
                self.assertEqual(result['information_categories'], ['contact_details', 'emails'])
                self.assertEqual(result['decision'], 'candidate')

    def test_service_brand_can_have_an_explicit_separate_data_sale(self):
        result = assess_relevance('Hacking services', 'We also sell a stolen customer database containing email addresses and passwords.')
        self.assertEqual(result['decision'], 'candidate')
        self.assertEqual(result['information_categories'], ['emails', 'passwords'])

    def test_denied_or_uncertain_claims_remain_under_review_with_qualifier(self):
        for text in ['No passwords were leaked.', 'We do not sell passwords.',
                     'Unconfirmed passport leak rumors.', 'Hospital denies patient records leak.',
                     'Researchers report passwords may have leaked.']:
            with self.subTest(text=text):
                result = assess_relevance(text)
                self.assertEqual(result['decision'], 'needs_review')
                self.assertEqual(result['reason'], 'claim_denied_or_uncertain')
                self.assertIn(text, result['evidence_sentences'])

    def test_advice_and_generic_directories_are_not_incident_evidence(self):
        result = assess_relevance('How to prevent password leaks')
        self.assertEqual(result['information_categories'], [])
        self.assertNotEqual(result['decision'], 'candidate')
        result = assess_relevance('Darknet directory', 'Welcome to our link index. Email support is available.')
        self.assertEqual(result['information_categories'], [])
        self.assertNotEqual(result['decision'], 'candidate')

    def test_related_discussion_preserves_supported_mentions(self):
        result = assess_relevance('Researchers report stolen source code and API keys')
        self.assertEqual(result['context'], 'related_discussion')
        self.assertEqual(result['information_categories'], ['api_secrets', 'source_code'])

    def test_bare_keywords_do_not_invent_exposure(self):
        for text in ['Email addresses and passwords', 'Leaked unspecified information', 'A useful source code tutorial']:
            result = assess_relevance(text)
            self.assertEqual(result['information_categories'], [])
            self.assertNotEqual(result['decision'], 'candidate')
            self.assertIn(result['context'], CONTEXTS)
            self.assertIn(result['reason'], REASONS)

    def test_audit_false_positives_and_genuine_incidents(self):
        cases = [
            ('Customer database leak', 'The incident is under investigation. Support contacts include email addresses and phone numbers.', []),
            ('Developer platform', 'We are offering API keys for developers.', []),
            ('Password leak monitoring service', 'Subscribe to alerts for your accounts.', []),
            ('Hacking team announcement', 'A stolen customer database contains email addresses and passwords.', ['emails', 'passwords']),
            ('Company suffered a breach.', 'Affected data includes email addresses and passwords.', ['emails', 'passwords']),
            ('Incident announcement', 'A web hosting service leaked customer email addresses.', ['emails']),
            ('Password manager company breach', 'A customer database leaked email addresses.', ['emails']),
        ]
        for title, description, categories in cases:
            with self.subTest(title=title):
                result = assess_relevance(title, description)
                self.assertEqual(result['information_categories'], categories)
                if categories:
                    self.assertEqual(result['decision'], 'candidate')
        self.assertEqual(assess_relevance('Hacking team announcement')['decision'], 'needs_review')

    def test_category_evidence_records_title_and_description_attribution(self):
        title_only = assess_relevance('Leaked emails for sale', 'Welcome to this page. General navigation is here.')
        self.assertEqual(title_only['category_evidence_sources'], ['title'])
        schema = assess_relevance('Stolen database for sale', 'It contains email addresses and passwords.')
        self.assertEqual(schema['category_evidence_sources'], ['description', 'title'])
        body_only = assess_relevance('Announcement', 'A customer database leaked email addresses.')
        self.assertEqual(body_only['category_evidence_sources'], ['description'])
        contact = assess_relevance('Database leak', 'Contact us by email with your phone number.')
        self.assertEqual(contact['category_evidence_sources'], [])
        separate_body_claim = assess_relevance('Database leak', 'A different customer database was exposed. It contains passwords.')
        self.assertEqual(separate_body_claim['category_evidence_sources'], ['description'])


if __name__ == '__main__':
    unittest.main()

"""Regression fixtures for realistic text crossing capture -> validation -> CSV."""
from datetime import datetime, timezone
import json
import time
import unittest

from robin_collect.evidence import capture_with_evidence, redact_excerpt
from robin_collect.observations import capture_observations, observation, validate_observation, validate_outcome


KEY = 'synthetic-evidence-roundtrip-key-123456789'
URL = 'http://' + 'a' * 56 + '.onion/post/'
LIMITS = {'page_characters': 10000, 'page_text_bytes': 100000}


class EvidenceRoundtripTests(unittest.TestCase):
    def record(self, **fields):
        now = datetime.now(timezone.utc)
        row = {'title': 'Emails for sale', 'snippet': '', 'link': URL + '1', 'evidence_enabled': True, **fields}
        return observation(row, 'q001', KEY, now.isoformat(), now)

    def test_truncated_title_and_excerpt_are_canonical(self):
        # Both clipping boundaries land on spaces; this used to raise
        # ValueError('Unredacted private evidence') for valid generated records.
        record = self.record(title='Data ' * 60, snippet='Email ' * 250)
        self.assertEqual(len(record['private_evidence']['title']), 199)
        self.assertEqual(len(record['private_evidence']['excerpt']), 1199)
        restored = json.loads(json.dumps(record))
        self.assertEqual(validate_observation(restored, 'q001'), record)

    def test_long_realistic_titles_survive_as_a_complete_batch(self):
        now = datetime.now(timezone.utc)
        rows = [
            {'title': 'Email addresses and passwords advertised. ' * 8 + str(index),
             'snippet': 'The seller claims customer email addresses are included. ' * 30,
             'link': URL + str(index), 'evidence_enabled': True}
            for index in range(20)
        ]
        records, invalid = capture_observations(rows, 'q001', KEY, now.isoformat(), {}, 90)
        self.assertEqual(invalid, 0)
        self.assertEqual(len(records), 20)
        for record in records:
            self.assertTrue(record['private_evidence']['title'])
            self.assertTrue(record['private_evidence']['excerpt'])
            self.assertEqual(record['information_categories'], ['emails', 'passwords'])
            validate_observation(record, 'q001')

    def test_literal_entities_are_not_reinterpreted_during_validation(self):
        record = self.record(
            title='Emails &amp;amp;amp;amp; passwords for sale',
            snippet='The label &lt;category&gt; refers to email addresses. A literal &amp;amp; is shown.',
        )
        self.assertIn('&amp;amp;amp;', record['private_evidence']['title'])
        self.assertIn('<category>', record['private_evidence']['excerpt'])
        for _ in range(3):
            before = json.dumps(record, sort_keys=True)
            validate_observation(record, 'q001')
            self.assertEqual(json.dumps(record, sort_keys=True), before)

    def test_actual_html_and_sensitive_values_are_still_removed(self):
        record = self.record(
            title='<script>hidden script content</script><b>Emails for sale</b>',
            snippet='Contact alice@example.invalid; password=synthetic-secret; 123 Main Street; +1 555 123 4567.',
        )
        private = json.dumps(record['private_evidence'])
        for sensitive in ['hidden script content', '<b>', 'alice@example.invalid',
                          'synthetic-secret', '123 Main Street', '555 123']:
            self.assertNotIn(sensitive, private)
        validate_observation(record, 'q001')

    def test_extracted_page_prose_is_not_parsed_as_html_again(self):
        record = self.record(page_text='Selling email addresses under the literal <customer> label &amp; notice.',
                             page_fetch_status='fetched')
        self.assertIn('<customer>', record['private_evidence']['excerpt'])
        self.assertIn('&amp;', record['private_evidence']['excerpt'])
        self.assertEqual(record['evidence_basis'], 'page_description')
        validate_observation(record, 'q001')

    def test_plaintext_redaction_stays_stable_at_every_truncation_boundary(self):
        text = ('Emails &amp; passwords described in <literal> text. '
                'Contact alice@example.invalid; token=secret-value; 123 Main Street. ') * 15
        for limit in range(1, 250):
            with self.subTest(limit=limit):
                safe = redact_excerpt(text, limit=limit)
                self.assertLessEqual(len(safe), limit)
                self.assertEqual(redact_excerpt(safe, limit=limit), safe)

    def test_malformed_sources_do_not_erase_good_results_or_fetch_pages(self):
        rows = [None, {'title': None, 'link': URL+'bad'},
                {'title': 'Bad URL', 'link': 'javascript:alert(1)'},
                {'title': 'Valid result', 'link': URL+'good'}]
        snapshots, calls = [], []

        def fetcher(url, limits, deadline):
            calls.append(url)
            return {'status': 'fetched', 'text': 'Selling email addresses and passwords.', 'truncated': False}

        capture_with_evidence(rows, 'q001', KEY, datetime.now(timezone.utc).isoformat(),
                              {}, 90, LIMITS, 10, time.monotonic()+30,
                              snapshots.append, fetcher=fetcher)
        latest = snapshots[-1]
        self.assertEqual(latest['invalid_locator_count'], 3)
        self.assertEqual(latest['page_fetch_attempts'], 1)
        self.assertEqual(calls, [URL+'good'])
        self.assertEqual(len(latest['observations']), 1)
        self.assertEqual(latest['observations'][0]['information_categories'], ['emails', 'passwords'])
        validate_observation(latest['observations'][0], 'q001')

    def test_source_contract_failure_is_isolated_before_transport_validation(self):
        rows = [{'title': 'Good emails listing', 'link': URL+'good', 'evidence_enabled': True},
                {'title': 'Broken result', 'link': URL+'bad', 'page_fetch_status': 'not-a-status'}]
        records, invalid = capture_observations(rows, 'q001', KEY, datetime.now(timezone.utc).isoformat(), {}, 90)
        self.assertEqual(len(records), 1)
        self.assertEqual(invalid, 1)
        # Transport corruption is still rejected rather than silently accepted.
        records[0]['private_evidence']['title'] = 'alice@example.invalid'
        with self.assertRaises(ValueError):
            validate_outcome({'status': 'completed', 'observations': records,
                              'returned_count': 1, 'cleanup_confirmed': True}, 20, 'q001')


if __name__ == '__main__':
    unittest.main()

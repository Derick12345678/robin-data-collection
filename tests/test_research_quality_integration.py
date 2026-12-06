"""Collection-quality regressions with synthetic sources, never live queries."""
import csv
from datetime import datetime, timezone
import os
from pathlib import Path
import time
import unittest
from unittest.mock import patch

from robin_collect.collection import collect
from robin_collect.evidence import capture_with_evidence
from robin_collect.observations import validate_outcome
import test_collection as storage_fixtures
import test_mcp_integration as mcp_fixtures


URL = 'http://' + 'a' * 56 + '.onion/'
DESCRIPTION = (
    'Selling stolen customer email addresses and passwords. '
    'Support team: contact us by phone numbers or email. '
    'For hosting setup, upload your public and private keys.'
)


class ResearchQualityCSVTests(unittest.TestCase):
    setUp = storage_fixtures.CollectionTests.setUp
    tearDown = storage_fixtures.CollectionTests.tearDown
    write_config = storage_fixtures.CollectionTests.write_config
    store = storage_fixtures.CollectionTests.store

    def test_late_relevant_page_wins_budget_and_exports_only_supported_labels(self):
        fetched = []
        source_rows = [
            {'title': 'General onion directory', 'link': URL + 'directory'},
            {'title': 'Web hosting and support', 'link': URL + 'hosting'},
            {'title': 'Customer database leak announcement', 'link': URL + 'listing'},
        ]

        class Collector(storage_fixtures.FakeCollector):
            def collect(self, query, context):
                snapshots = []

                def fetcher(url, limits, deadline):
                    fetched.append(url)
                    return {'status': 'fetched', 'text': DESCRIPTION, 'truncated': False}

                capture_with_evidence(source_rows, query['id'], context['key'],
                    context['config']['scope']['collection_dates']['start_date_utc'], {}, 90,
                    context['config']['limits'], 1, time.monotonic()+30, snapshots.append,
                    fetcher=fetcher)
                return {**snapshots[-1], 'status': 'completed', 'returned_count': 3,
                        'coverage': storage_fixtures.coverage(results=3), 'cleanup_confirmed': True}

        report = collect(self.root, 'quality-fixture', collector=Collector())
        self.assertEqual(fetched, [URL + 'listing'])
        self.assertEqual(report['csv_rows'], 3)
        self.assertEqual(report['rows_with_excerpts'], 1)
        with Path(report['csv_file']).open(newline='') as stream:
            rows = {row['source_url']: row for row in csv.DictReader(stream)}
        finding = rows[URL + 'listing']
        self.assertEqual(finding['information_categories'], 'emails;passwords')
        self.assertEqual(finding['relevance_decision'], 'candidate')
        self.assertEqual(finding['category_label_origin'], 'automatic_hint')
        self.assertEqual(finding['category_evidence_basis'], 'description')
        self.assertEqual(finding['included_in_metrics'], 'false')
        self.assertEqual(finding['page_fetch_rank'], '1')
        self.assertEqual(finding['fetch_priority_reason'], 'exposure_claim')
        self.assertIn('Selling stolen customer email addresses', finding['evidence_excerpt'])
        self.assertNotIn('Support team', finding['evidence_excerpt'])
        self.assertIn('contact_details', finding['mentioned_information_categories'])
        self.assertIn('api_secrets', finding['mentioned_information_categories'])
        for source in ('directory', 'hosting'):
            self.assertEqual(rows[URL + source]['page_fetch_status'], 'budget_exhausted')
            self.assertEqual(rows[URL + source]['information_categories'], '')

    def test_support_and_service_pages_remain_rows_without_exposure_labels(self):
        bodies = {
            URL + 'hosting': 'Email our support team. Generate your public and private keys for hosting.',
            URL + 'service': 'We offer account hacking services. Send the target phone number to our email.',
            URL + 'spyware': 'Our spyware can steal passwords, record calls, and track GPS location data.',
        }
        rows = [{'title': name, 'link': URL + name} for name in ('hosting', 'service', 'spyware')]
        snapshots = []
        now = datetime.now(timezone.utc).isoformat()
        capture_with_evidence(rows, 'q001', storage_fixtures.KEY, now, {}, 90,
            self.config['limits'], 3, time.monotonic()+30, snapshots.append,
            fetcher=lambda url, *_: {'status': 'fetched', 'text': bodies[url], 'truncated': False})
        outcome = validate_outcome({**snapshots[-1], 'status': 'completed',
            'returned_count': 3, 'coverage': storage_fixtures.coverage(results=3),
            'cleanup_confirmed': True}, 20, 'q001')
        self.assertEqual(len(outcome['observations']), 3)
        for record in outcome['observations']:
            self.assertEqual(record['information_categories'], [])
            self.assertNotEqual(record['relevance_decision'], 'candidate')
            self.assertTrue(record['private_evidence']['excerpt'])

    def test_title_only_claim_does_not_make_unrelated_page_prose_relevant(self):
        class Collector(storage_fixtures.FakeCollector):
            def collect(self, query, context):
                snapshots = []
                capture_with_evidence(
                    [{'title': 'Customer emails and passwords leaked', 'link': URL + 'title-only'}],
                    query['id'], context['key'],
                    context['config']['scope']['collection_dates']['start_date_utc'], {}, 90,
                    context['config']['limits'], 1, time.monotonic()+30, snapshots.append,
                    fetcher=lambda *_: {'status': 'fetched',
                        'text': 'Email our support team for hosting setup. Upload your private key.',
                        'truncated': False})
                return {**snapshots[-1], 'status': 'completed', 'returned_count': 1,
                        'coverage': storage_fixtures.coverage(), 'cleanup_confirmed': True}

        report = collect(self.root, 'title-only-fixture', collector=Collector())
        self.assertEqual(report['csv_rows'], 1)
        self.assertEqual(report['rows_with_excerpts'], 1)
        self.assertEqual(report['rows_with_relevant_evidence'], 0)
        self.assertEqual(report['data_readiness'], 'insufficient_relevant_evidence')
        with Path(report['csv_file']).open(newline='') as stream:
            row = next(csv.DictReader(stream))
        self.assertEqual(row['category_evidence_basis'], 'search_title')
        self.assertEqual(row['information_categories'], 'emails;passwords')
        self.assertEqual(row['included_in_metrics'], 'false')


@unittest.skipUnless(mcp_fixtures.HAS_MCP and os.name == 'posix', 'Requires optional MCP runtime')
class RealMCPResearchQualityTests(unittest.TestCase):
    setUp = mcp_fixtures.RealMCPIntegrationTests.setUp
    run_capture = mcp_fixtures.RealMCPIntegrationTests.run_capture

    def source_with_description(self, text):
        original = "yield b'<article><p>Selling email addresses and passwords.</p><p>Contact alice@example.invalid.</p></article>'"
        replacement = 'yield ' + repr(('<article><p>' + text + '</p></article>').encode())
        self.assertIn(original, mcp_fixtures.SERVER_SOURCE)
        return mcp_fixtures.SERVER_SOURCE.replace(original, replacement)

    def test_real_protocol_does_not_label_hosting_support_as_exposed_records(self):
        body = 'Email our support team any time. Upload your public and private keys to configure hosting.'
        with patch.object(mcp_fixtures, 'SERVER_SOURCE', self.source_with_description(body)):
            result = self.run_capture(['Hosting plans'])
        self.assertEqual(len(result['observations']), 1)
        record = result['observations'][0]
        self.assertEqual(record['information_categories'], [])
        self.assertNotEqual(record['relevance_decision'], 'candidate')
        self.assertEqual(record['page_fetch_status'], 'fetched')

    def test_real_protocol_keeps_claim_labels_without_footer_categories(self):
        with patch.object(mcp_fixtures, 'SERVER_SOURCE', self.source_with_description(DESCRIPTION)):
            result = self.run_capture(['Customer database listing'])
        record = result['observations'][0]
        self.assertEqual(record['information_categories'], ['emails', 'passwords'])
        self.assertEqual(record['relevance_decision'], 'candidate')
        self.assertNotIn('Support team', record['private_evidence']['excerpt'])

    def test_real_protocol_preserves_inline_claim_and_denial_context(self):
        bodies = [
            ('Customer <a href="/info">email addresses</a> and '
             '<strong>passwords</strong> were leaked.', 'candidate'),
            ('Customer email addresses and <strong>passwords</strong> '
             'were <em>not</em> leaked.', 'needs_review'),
        ]
        for body, decision in bodies:
            with self.subTest(decision=decision), patch.object(
                    mcp_fixtures, 'SERVER_SOURCE', self.source_with_description(body)):
                result = self.run_capture(['Incident announcement'])
            record = result['observations'][0]
            self.assertEqual(record['information_categories'], ['emails', 'passwords'])
            self.assertEqual(record['category_evidence_basis'], 'description')
            self.assertEqual(record['relevance_decision'], decision)
            self.assertIn('were', record['private_evidence']['excerpt'])
            if decision == 'needs_review':
                self.assertIn('not', record['private_evidence']['excerpt'])

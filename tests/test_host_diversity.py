"""Synthetic source-selection regressions; no live requests or source data."""
from datetime import datetime, timezone
import time
import unittest

from robin_collect.evidence import capture_with_evidence


KEY = 'synthetic-host-diversity-key-for-offline-tests'
LIMITS = {'page_text_bytes': 100000, 'page_characters': 10000}


def row(host, path, title='Unclassified page', scheme='http'):
    return {'title': title, 'link': f'{scheme}://{host * 56}.onion/{path}'}


class HostDiversityTests(unittest.TestCase):
    def capture(self, rows, budget=20, status='fetched'):
        snapshots, fetched = [], []

        def fetcher(url, limits, deadline):
            fetched.append(url)
            return {'status': status, 'text': 'A general page.' if status == 'fetched' else '',
                    'truncated': False}

        capture_with_evidence(rows, 'q001', KEY, datetime.now(timezone.utc).isoformat(),
                              {}, 90, LIMITS, budget, time.monotonic() + 30,
                              snapshots.append, fetcher=fetcher)
        return snapshots, fetched

    def test_equal_priority_rounds_visit_new_hosts_before_repeated_paths(self):
        rows = [row('a', 'one'), row('a', 'two'), row('b', 'one'),
                row('a', 'three'), row('c', 'one'), row('b', 'two')]
        snapshots, fetched = self.capture(rows)
        order = [0, 2, 4, 1, 5, 3]
        self.assertEqual(fetched, [rows[i]['link'] for i in order])
        self.assertEqual([r['page_fetch_rank'] for r in snapshots[-1]['observations']],
                         [1, 4, 2, 6, 3, 5])
        for snapshot in snapshots:
            self.assertEqual([r['source_url'] for r in snapshot['observations']],
                             [r['link'] for r in rows])
        self.assertEqual(snapshots[-1]['page_fetch_attempts'], 6)

    def test_http_and_https_share_a_host_round(self):
        rows = [row('a', 'one'), row('a', 'two', scheme='https'), row('b', 'one')]
        _, fetched = self.capture(rows)
        self.assertEqual(fetched, [rows[i]['link'] for i in [0, 2, 1]])

    def test_stronger_claims_precede_unique_hosts_in_weaker_tiers(self):
        claim = 'Customer emails and passwords leaked'
        rows = [row('b', 'unknown'), row('a', 'one', claim),
                row('a', 'two', claim), row('c', 'one', claim)]
        snapshots, fetched = self.capture(rows)
        self.assertEqual(fetched, [rows[i]['link'] for i in [1, 3, 2, 0]])
        self.assertEqual([r['fetch_priority_reason'] for r in snapshots[-1]['observations']],
                         ['unknown_context', 'exposure_claim', 'exposure_claim', 'exposure_claim'])

    def test_host_counts_restart_in_each_priority_tier(self):
        rows = [row('a', 'claim', 'Leaked customer passwords'),
                row('a', 'unknown'), row('b', 'unknown')]
        _, fetched = self.capture(rows)
        self.assertEqual(fetched, [r['link'] for r in rows])

    def test_same_host_ties_keep_original_path_order(self):
        rows = [row('a', 'three'), row('a', 'one'), row('a', 'two')]
        _, fetched = self.capture(rows)
        self.assertEqual(fetched, [r['link'] for r in rows])

    def test_missing_link_is_excluded_before_host_ranking(self):
        rows = [row('a', 'one'), row('a', 'two'), row('b', 'one')]
        rows[1]['url'] = rows[1].pop('link')
        snapshots, fetched = self.capture(rows)
        self.assertEqual(fetched, [rows[0]['link'], rows[2]['link']])
        self.assertEqual(len(snapshots[-1]['observations']), 2)
        self.assertEqual(snapshots[-1]['invalid_locator_count'], 1)

    def test_failed_attempts_charge_budget_and_unfetched_rows_are_retained(self):
        rows = [row('a', 'one'), row('a', 'two'), row('b', 'one'), row('c', 'one')]
        snapshots, fetched = self.capture(rows, budget=2, status='fetch_failed')
        self.assertEqual(fetched, [rows[i]['link'] for i in [0, 2]])
        latest = snapshots[-1]
        self.assertEqual(latest['page_fetch_attempts'], 2)
        self.assertEqual(len(latest['observations']), 4)
        self.assertEqual([r['page_fetch_status'] for r in latest['observations']],
                         ['fetch_failed', 'budget_exhausted', 'fetch_failed', 'budget_exhausted'])


if __name__ == '__main__':
    unittest.main()

"""Selection regressions using invented landing pages and descriptions only."""
from datetime import datetime, timezone
import time
import unittest

from robin_collect.evidence import capture_with_evidence, excerpt, page_priority


KEY = 'synthetic-page-selection-key-for-offline-tests'
BASE = 'http://' + 'a' * 56 + '.onion/posts/'
LIMITS = {'page_text_bytes': 100000, 'page_characters': 10000}


class PagePriorityTests(unittest.TestCase):
    def capture(self, rows, budget=1, response='A page with no supported exposure claim.'):
        snapshots, fetched = [], []
        def fetcher(url, limits, deadline):
            fetched.append(url)
            return {'status':'fetched', 'text':response, 'truncated':False}
        capture_with_evidence(rows, 'q001', KEY, datetime.now(timezone.utc).isoformat(),
                              {}, 90, LIMITS, budget, time.monotonic()+30,
                              snapshots.append, fetcher=fetcher)
        return snapshots, fetched

    def test_late_explicit_claim_gets_budget_before_directories_and_services(self):
        rows = [
            {'title':'Network directory', 'link':BASE+'directory'},
            {'title':'Account hacking services', 'link':BASE+'service'},
            {'title':'Customer database leaked; emails and passwords exposed', 'link':BASE+'claim'},
        ]
        snapshots, fetched = self.capture(rows, response='Leaked customer database includes emails and passwords.')
        latest = snapshots[-1]
        self.assertEqual(fetched, [BASE+'claim'])
        self.assertEqual(latest['page_fetch_attempts'], 1)
        self.assertEqual(len(latest['observations']), 3)
        self.assertEqual([r['source_url'] for r in latest['observations']], [r['link'] for r in rows])
        claim = latest['observations'][2]
        self.assertEqual(claim['page_fetch_rank'], 1)
        self.assertEqual(claim['fetch_priority_reason'], 'exposure_claim')
        self.assertEqual(claim['page_fetch_status'], 'fetched')
        self.assertTrue(all(r['page_fetch_status']=='budget_exhausted' for r in latest['observations'][:2]))

    def test_datastore_name_earns_inspection_without_assigning_categories(self):
        rows = [
            {'title':'Open catalog directory', 'link':BASE+'directory'},
            {'title':'Database store', 'link':BASE+'shop'},
        ]
        snapshots, fetched = self.capture(rows)
        self.assertEqual(fetched,[BASE+'shop'])
        shop = snapshots[-1]['observations'][1]
        self.assertEqual(shop['fetch_priority_reason'],'data_listing')
        self.assertEqual(shop['information_categories'],[])
        self.assertEqual(page_priority({'title':'LeakedDatabases shop'}),(1,'data_listing'))

    def test_equal_priority_preserves_original_result_order(self):
        rows = [{'title':name,'link':BASE+str(i)} for i,name in enumerate(['First page','Second page','Third page'])]
        snapshots, fetched = self.capture(rows,budget=2)
        self.assertEqual(fetched,[BASE+'0',BASE+'1'])
        records = snapshots[-1]['observations']
        self.assertEqual([r['page_fetch_rank'] for r in records],[1,2,3])
        self.assertEqual([r['fetch_priority_reason'] for r in records],['unknown_context']*3)
        self.assertEqual(records[-1]['page_fetch_status'],'budget_exhausted')

    def test_support_snippet_does_not_suppress_needed_page_read(self):
        rows = [{'title':'Hosting assistance','snippet':'Email our support team. Paste your private key in the hosting setup form.',
                 'link':BASE+'support'}]
        snapshots, fetched = self.capture(rows)
        self.assertEqual(fetched,[BASE+'support'])
        self.assertEqual(snapshots[-1]['observations'][0]['page_fetch_status'],'fetched')

    def test_sufficient_claim_snippet_avoids_unneeded_page_read(self):
        rows = [{'title':'Database listing','snippet':'Selling leaked customer email addresses and passwords.',
                 'link':BASE+'listing'}]
        snapshots, fetched = self.capture(rows)
        self.assertEqual(fetched,[])
        self.assertEqual(snapshots[-1]['page_fetch_attempts'],0)
        self.assertEqual(snapshots[-1]['observations'][0]['evidence_basis'],'search_snippet')

    def test_title_claim_with_unrelated_snippet_still_reads_page(self):
        rows = [{'title':'Leaked customer emails and passwords for sale',
                 'snippet':'Welcome to our site. Contact support for assistance.',
                 'link':BASE+'title-only'}]
        snapshots, fetched = self.capture(rows)
        self.assertEqual(fetched, [BASE+'title-only'])
        self.assertEqual(snapshots[-1]['page_fetch_attempts'], 1)

    def test_real_claim_wins_over_service_branding(self):
        priority, reason = page_priority({'title':'Hosting company breach announcement',
                                          'snippet':'Customer email addresses and passwords were leaked.'})
        self.assertEqual((priority,reason),(0,'exposure_claim'))

    def test_claim_excerpt_wins_over_support_footer(self):
        text = ('For support, email our team. Paste your private key into the setup screen. '
                'The leaked customer database contains email addresses and passwords.')
        saved = excerpt(text)
        self.assertIn('leaked customer database',saved)
        self.assertNotIn('For support',saved)
        self.assertNotIn('setup screen',saved)

    def test_uncertain_excerpt_keeps_denial_context(self):
        text = 'The company denies that customer email addresses and passwords were leaked.'
        self.assertIn('denies',excerpt(text))

    def test_title_only_claim_does_not_fabricate_a_description_excerpt(self):
        self.assertEqual(excerpt('',title='Leaked customer emails and passwords for sale'),'')

    def test_title_only_claim_does_not_replace_available_description(self):
        self.assertEqual(excerpt('A literal <category> marker is visible.',title='Passwords for sale'),
                         'A literal <category> marker is visible.')


if __name__ == '__main__':
    unittest.main()

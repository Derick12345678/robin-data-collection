"""Keep existing study databases usable across additive feature-branch schemas."""
import json
from pathlib import Path
import unittest

from robin_collect.collection import collect, load_key
import test_collection as fixtures


class EvidenceCollector(fixtures.FakeCollector):
    def collect(self, query, context):
        result = super().collect(query, context)
        result['observations'][0]['private_evidence'] = {
            'title': 'Synthetic listing', 'excerpt': 'Selling emails.'}
        return result


class StorageCompatibilityTests(unittest.TestCase):
    setUp = fixtures.CollectionTests.setUp
    tearDown = fixtures.CollectionTests.tearDown
    write_config = fixtures.CollectionTests.write_config
    store = fixtures.CollectionTests.store

    def test_legacy_options_column_preserves_existing_run_and_key(self):
        collect(self.root, 'original', collector=fixtures.FakeCollector())
        store = self.store()
        try:
            before = store.observations('original')
            with store.db:
                store.db.execute("ALTER TABLE collection_runs ADD COLUMN options_json TEXT NOT NULL DEFAULT '{}'")
                store.db.execute("UPDATE collection_runs SET options_json=? WHERE run_id='original'",
                                 (json.dumps({'legacy_option': True}),))
            fingerprint = store.db.execute("SELECT value FROM collection_meta WHERE key='key_fingerprint'").fetchone()[0]
        finally:
            store.close()

        result = collect(self.root, 'after-upgrade', collector=fixtures.FakeCollector())
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['csv_rows'], 1)
        self.assertEqual(load_key(self.root), fixtures.KEY)
        store = self.store()
        try:
            self.assertEqual(store.run('after-upgrade')['options_json'], '{}')
            self.assertEqual(json.loads(store.run('original')['options_json']), {'legacy_option': True})
            original = store.observations('original')
            self.assertEqual(original[0]['observation_id'], before[0]['observation_id'])
            self.assertEqual(original[0]['collected_at_utc'], before[0]['collected_at_utc'])
            self.assertEqual(store.db.execute("SELECT value FROM collection_meta WHERE key='key_fingerprint'").fetchone()[0], fingerprint)
            self.assertEqual(store.db.execute('SELECT COUNT(*) FROM collection_runs').fetchone()[0], 2)
        finally:
            store.close()

    def test_additional_default_columns_do_not_break_capture_or_reset_updates(self):
        tables = ('collection_meta', 'collection_runs', 'collection_queries',
                  'collection_attempts', 'source_locations', 'source_observations',
                  'private_evidence', 'observation_matches', 'collection_health',
                  'collection_reviews', 'collection_review_events')
        store = self.store()
        try:
            with store.db:
                for table in tables:
                    store.db.execute(f"ALTER TABLE {table} ADD COLUMN legacy_note TEXT NOT NULL DEFAULT 'default'")
                store.db.execute("UPDATE collection_meta SET legacy_note='preserve-key-note'")
        finally:
            store.close()

        result = collect(self.root, 'compatible', collector=EvidenceCollector())
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['rows_with_excerpts'], 1)
        self.assertIn('Selling emails.', Path(result['csv_file']).read_text())
        store = self.store()
        try:
            identity = store.observations('compatible')[0]['observation_id']
            store.review(identity, 'candidate', 'consistent_with_scope', 'reviewer1', 'compatible', information_categories=['emails'])
            with store.db:
                store.db.execute("UPDATE collection_health SET legacy_note='preserve-health-note'")
                store.db.execute("UPDATE collection_reviews SET legacy_note='preserve-review-note'")
            store.record_health('compatible', {'status':'ready', 'code':'all_checks_passed', 'exit_code':0})
            store.review(identity, 'needs_review', 'requires_source_review', 'reviewer2', 'compatible')
            self.assertEqual(store.db.execute('SELECT legacy_note FROM collection_meta').fetchone()[0], 'preserve-key-note')
            self.assertEqual(store.db.execute('SELECT legacy_note FROM collection_health').fetchone()[0], 'preserve-health-note')
            self.assertEqual(store.db.execute('SELECT legacy_note FROM collection_reviews').fetchone()[0], 'preserve-review-note')
            self.assertEqual(len(store.observations('compatible')[0]['review_history']), 2)
            for table in tables:
                self.assertIn('legacy_note', {row[1] for row in store.db.execute(f'PRAGMA table_info({table})')})
        finally:
            store.close()

    def test_same_run_evidence_update_preserves_extra_column(self):
        store = self.store()
        try:
            start = self.config['scope']['collection_dates']['start_date_utc']
            end = self.config['scope']['collection_dates']['end_date_utc']
            queries = [{'id':'q001','text':'data leak'}, {'id':'q002','text':'emails leak'}]
            store.create_run('two-queries', 'config', 'entities', start, end, queries, self.config['limits'], 'synthetic-image')
            with store.db:
                store.db.execute("ALTER TABLE private_evidence ADD COLUMN legacy_note TEXT NOT NULL DEFAULT 'default'")
            for index, query in enumerate(queries):
                number = store.reserve('two-queries', query['id'], 1, end, 'synthetic-container-' + str(index))
                outcome = EvidenceCollector().collect(query, {'operation_deadline_utc':end, 'key':fixtures.KEY,
                                                              'config':self.config, 'entities':{}})
                outcome['observations'][0]['private_evidence']['title'] = 'Updated listing' if index else 'Original listing'
                store.complete('two-queries', query['id'], number, outcome)
                if index == 0:
                    with store.db:
                        store.db.execute("UPDATE private_evidence SET legacy_note='preserve-evidence-note'")
            evidence = store.db.execute('SELECT evidence_json,legacy_note FROM private_evidence').fetchone()
            self.assertEqual(json.loads(evidence['evidence_json'])['title'], 'Updated listing')
            self.assertEqual(evidence['legacy_note'], 'preserve-evidence-note')
            self.assertEqual(store.db.execute('SELECT COUNT(*) FROM private_evidence').fetchone()[0], 1)
        finally:
            store.close()


if __name__ == '__main__':
    unittest.main()

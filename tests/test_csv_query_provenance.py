"""Frozen search context in private CSV exports; all query text is synthetic."""
import csv
import json
from pathlib import Path
import unittest

from robin_collect.collection import collect, write_artifacts
import test_collection as fixtures


class CSVQueryProvenanceTests(unittest.TestCase):
    setUp = fixtures.CollectionTests.setUp
    tearDown = fixtures.CollectionTests.tearDown
    write_config = fixtures.CollectionTests.write_config
    store = fixtures.CollectionTests.store

    def rows(self, report):
        with Path(report['csv_file']).open(newline='') as stream:
            return list(csv.DictReader(stream))

    def test_multiple_query_matches_keep_exact_text_and_sorted_alignment(self):
        base = self.config['queries'][0]
        self.config['queries'] = [
            {**base, 'id': 'q002', 'text': 'Synthetic "emails"; résumé listing', 'family': 'emails'},
            {**base, 'id': 'q001', 'text': 'Synthetic password listing', 'family': 'passwords'},
        ]
        self.write_config()
        report = collect(self.root, 'query-context', collector=fixtures.FakeCollector())
        rows = self.rows(report)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['query_ids'], 'q001;q002')
        self.assertEqual(json.loads(rows[0]['query_context']), [
            {'query_id': 'q001', 'text': 'Synthetic password listing', 'family': 'passwords'},
            {'query_id': 'q002', 'text': 'Synthetic "emails"; résumé listing', 'family': 'emails'},
        ])
        # The query family must not become a research label on an unrelated page.
        self.assertEqual(rows[0]['information_categories'], '')
        audit = Path(report['output_directory']) / 'manifest.json'
        self.assertNotIn('Synthetic password listing', audit.read_text())
        self.assertNotIn('query_context', audit.read_text())

    def test_reexport_uses_frozen_queries_after_registry_change_or_removal(self):
        report = collect(self.root, 'frozen', collector=fixtures.FakeCollector())
        original = self.rows(report)[0]['query_context']
        self.config['queries'][0].update(text='Different later query', family='passwords')
        self.write_config()
        store = self.store()
        try:
            updated = write_artifacts(self.root, store, 'frozen')
            self.assertEqual(self.rows(updated)[0]['query_context'], original)
            (self.root / 'config/queries.json').unlink()
            updated = write_artifacts(self.root, store, 'frozen')
            self.assertEqual(self.rows(updated)[0]['query_context'], original)
        finally:
            store.close()

    def test_old_runs_without_snapshot_export_null_without_backfill(self):
        collect(self.root, 'legacy', collector=fixtures.FakeCollector())
        store = self.store()
        try:
            store.db.execute('DROP TABLE private_query_provenance')
            store.db.commit()
        finally:
            store.close()
        # Opening an old schema adds the new table without rewriting old runs.
        store = self.store()
        try:
            report = write_artifacts(self.root, store, 'legacy')
            row = self.rows(report)[0]
            self.assertEqual(row['query_ids'], 'q001')
            self.assertEqual(json.loads(row['query_context']), [
                {'query_id': 'q001', 'text': None, 'family': None},
            ])
            self.assertEqual(store.query_provenance('legacy'), {})
        finally:
            store.close()

    def test_missing_family_and_completed_resume_preserve_snapshot(self):
        self.config['queries'][0].pop('family')
        self.write_config()
        collector = fixtures.FakeCollector()
        report = collect(self.root, 'no-family', collector=collector)
        original = self.rows(report)[0]['query_context']
        self.assertEqual(json.loads(original)[0]['family'], None)
        resumed = collect(self.root, 'no-family', resume=True, collector=collector)
        self.assertEqual(self.rows(resumed)[0]['query_context'], original)
        self.assertEqual(len(collector.calls), 1)


if __name__ == '__main__':
    unittest.main()

from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from robin_collect.configuration import configure, query_catalog, config_diagnostics
from robin_collect.errors import CollectionError
from robin_collect.limits import load_policy

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('collect_cli', ROOT / 'scripts/collect.py')
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / 'config').mkdir()
        self.path = self.root / 'config/queries.json'
        self.path.write_text((ROOT / 'config/queries.json').read_text())

    def tearDown(self):
        self.temp.cleanup()

    def command(self, *args):
        output = io.StringIO()
        with patch.object(cli, 'ROOT', self.root), redirect_stdout(output):
            code = cli.main(list(args))
        return code, json.loads(output.getvalue())

    def test_select_family_and_query_creates_exact_bounded_window(self):
        now = datetime(2026, 12, 6, tzinfo=timezone.utc)
        selected = configure(self.root, ['emails'], ['q001'], 2, now=now)
        self.assertEqual(len(selected['query_ids']), 4)
        self.assertIn('q001', selected['query_ids'])
        policy = load_policy(self.path)
        self.assertEqual(policy.start, now)
        self.assertEqual(policy.end, now + timedelta(hours=2))
        self.assertFalse(selected['network_activity'])
        self.assertFalse((self.root / 'data').exists())

    def test_invalid_selection_and_window_do_not_modify_configuration(self):
        original = self.path.read_bytes()
        for families, ids, hours in [([], [], 1), (['typo'], [], 1), ([], ['q999'], 1),
                                     (['emails'], [], 0), (['emails'], [], 169),
                                     (['emails'], [], float('nan'))]:
            with self.subTest(families=families, ids=ids, hours=hours), self.assertRaises(CollectionError):
                configure(self.root, families, ids, hours)
            self.assertEqual(self.path.read_bytes(), original)

    def test_dry_run_keeps_registry_unchanged(self):
        original = self.path.read_bytes()
        planned = configure(self.root, ['passwords'], hours=1, dry_run=True)
        self.assertEqual(planned['status'], 'planned')
        self.assertEqual(len(planned['query_ids']), 3)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.glob('.queries-*')), [])

    def test_legacy_queries_without_family_can_be_selected(self):
        data=json.loads(self.path.read_text())
        for query in data['queries']:query.pop('family',None)
        self.path.write_text(json.dumps(data))
        result=configure(self.root,['unknown'],dry_run=True)
        self.assertEqual(len(result['query_ids']),len(data['queries']))

    def test_missing_pilot_query_has_actionable_diagnostic(self):
        data=json.loads(self.path.read_text())
        data['queries']=[q for q in data['queries'] if q['id']!='q001']
        self.path.write_text(json.dumps(data))
        result=config_diagnostics(self.root,True)
        self.assertEqual(result['status'],'blocked')
        self.assertEqual(result['blockers'][0]['code'],'invalid_query')

    def test_doctor_reports_config_and_docker_problems_without_search(self):
        with patch('robin_collect.deployment.docker_binary', side_effect=RuntimeError('not found')):
            code, report = self.command('doctor')
        self.assertEqual(code, 1)
        self.assertEqual(report['health']['code'], 'docker_cli_unavailable')
        self.assertEqual({b['code'] for b in report['configuration']['blockers']},
                         {'no_enabled_queries', 'collection_dates_unset'})
        self.assertFalse(report['research_search_performed'])
        self.assertFalse((self.root / 'data').exists())

    def test_pilot_plan_bypasses_disabled_registry_only(self):
        self.assertEqual(config_diagnostics(self.root, True)['status'], 'ready')
        configure(self.root, ['emails'], now=datetime(2020, 1, 1, tzinfo=timezone.utc))
        report = config_diagnostics(self.root, True)
        self.assertEqual(report['status'], 'blocked')
        self.assertEqual(report['blockers'][0]['code'], 'outside_collection_window')

    def test_queries_filter_and_configure_are_available_in_cli(self):
        code, result = self.command('queries', '--families', 'government_ids')
        self.assertEqual(code, 0)
        self.assertEqual(len(result['queries']), 3)
        code, result = self.command('configure', '--families', 'emails', 'passwords', '--hours', '1')
        self.assertEqual(code, 0)
        self.assertEqual(len(result['query_ids']), 6)
        self.assertTrue(all(q['enabled'] == (q['family'] in {'emails', 'passwords'})
                            for q in query_catalog(self.root)))

    def test_unexpected_transport_error_never_prints_raw_details(self):
        with patch('robin_collect.collection.collect', side_effect=RuntimeError('private-source token=secret')):
            code, result = self.command('run', '--pilot')
        self.assertEqual(code, 2)
        self.assertEqual(result['code'], 'collection_failed')
        self.assertNotIn('private-source', json.dumps(result))
        self.assertNotIn('token=secret', json.dumps(result))

    def test_cli_review_updates_measurements_and_keeps_urls_private(self):
        from robin_collect.collection import collect
        from robin_collect.observations import observation
        configure(self.root, query_ids=['q016', 'q019'])
        (self.root/'deploy').mkdir()
        (self.root/'deploy/robin.lock.json').write_text((ROOT/'deploy/robin.lock.json').read_text())
        url='http://'+'a'*56+'.onion/synthetic-post'
        class Collector:
            def health(self):
                return {'exit_code':0,'status':'ready_engines_unchecked','code':'local_checks_passed'}
            def cleanup(self,name):return True
            def collect(self,query,context):
                item=observation({'title':'Emails and passwords leak announcement','link':url},
                    query['id'],context['key'],datetime.now(timezone.utc).isoformat(),datetime.now(timezone.utc))
                return {'status':'completed','returned_count':1,'observations':[item],'cleanup_confirmed':True,
                        'coverage':dict(engines_queried=1,engines_answered=1,engines_empty=0,engines_failed=0,
                                        results_raw=1,results_after_dedup=1,results_kept=1,results_dropped_abuse=0)}
        result=collect(self.root,'synthetic',collector=Collector())
        directory=Path(result['output_directory'])
        record=json.loads((directory/'observations.review.jsonl').read_text().splitlines()[0])
        initial=json.loads((directory/'analysis.metrics.json').read_text())
        self.assertEqual(initial['reviewed_candidate_pages'],0)
        code,_=self.command('review','--run-id','synthetic','--observation-id',record['observation_id'],
                            '--decision','candidate','--reason','consistent_with_scope','--reviewer','reviewer01',
                            '--categories','emails','passwords','--source-type','forum_post','--confidence','high')
        self.assertEqual(code,0)
        metrics=json.loads((directory/'analysis.metrics.json').read_text())
        self.assertEqual(metrics['reviewed_candidate_pages'],1)
        frequencies={item['category']:item['percentage'] for item in metrics['category_frequencies']}
        self.assertEqual(frequencies['emails'],100)
        self.assertEqual(frequencies['passwords'],100)
        self.assertIn(url,(directory/'sources.private.csv').read_text())
        for name in ['analysis.candidate.csv','analysis.metrics.json','observations.review.jsonl','quality.json','manifest.json']:
            self.assertNotIn(url,(directory/name).read_text())


if __name__ == '__main__':
    unittest.main()

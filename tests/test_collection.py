from datetime import datetime,timedelta,timezone
import json
import csv
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from robin_collect.collection import collect,prepare,load_key,exclusive,write_artifacts
from robin_collect.collection_store import CollectionStore
from robin_collect.observations import observation,validate_observation,pseudonym
from robin_collect.errors import CollectionError

ROOT=Path(__file__).resolve().parents[1]
KEY='synthetic-private-hmac-key-for-tests-123456'
URL='http://'+'a'*56+'.onion/post/1'


def coverage(answered=1,empty=0,failed=0,results=1):
    return dict(engines_queried=answered+empty+failed,engines_answered=answered,engines_empty=empty,engines_failed=failed,
        results_raw=results,results_after_dedup=results,results_kept=results,results_dropped_abuse=0)


class FakeCollector:
    def __init__(self,interrupt_at=None,outages=0,cleanup=True):
        self.calls=[];self.cleanups=[];self.interrupt_at=interrupt_at;self.outages=outages;self.cleaned=cleanup
    def health(self):return {'exit_code':0}
    def cleanup(self,name):self.cleanups.append(name);return self.cleaned
    def collect(self,query,context):
        self.calls.append((query['id'],context['operation_deadline_utc']))
        if len(self.calls)==self.interrupt_at:raise KeyboardInterrupt('synthetic interruption')
        if len(self.calls)<=self.outages:return {'status':'engines_unreachable','coverage':coverage(0,0,16,0),'returned_count':0,'observations':[],'cleanup_confirmed':True}
        row=observation({'title':'Northwind company customer database breach Alice Smith alice@example.invalid','link':URL},query['id'],context['key'],datetime.now(timezone.utc).isoformat(),datetime.fromisoformat(context['config']['scope']['collection_dates']['start_date_utc']),context['entities'])
        return {'status':'completed','coverage':coverage(),'returned_count':1,'observations':[row],'cleanup_confirmed':self.cleaned,'page_fetch_attempts':0,'model_calls':0}


class PrivacyTests(unittest.TestCase):
    def row(self,**changes):
        source={'title':'Northwind company database breach Alice Smith alice@example.invalid','snippet':'SSN 123-45-6789, 123 Main Street, token=synthetic-secret','link':URL,**changes}
        return observation(source,'q001',KEY,datetime.now(timezone.utc).isoformat(),datetime.now(timezone.utc),{'Northwind':['Northwind']})
    def test_every_unstructured_field_is_withheld_and_entities_are_stable(self):
        row=self.row();encoded=json.dumps(row)
        for sensitive in ['Northwind','Alice Smith','alice@example.invalid','123-45-6789','Main Street','synthetic-secret']:self.assertNotIn(sensitive,encoded)
        self.assertEqual(row['source_url'],URL)
        self.assertEqual(row['organization_pseudonyms'],[pseudonym(KEY,'organization','northwind')])
        self.assertEqual(row['relevance_reason'],'disallowed_content')
        self.assertEqual(row['review_status'],'pending_review')
        validate_observation(row,'q001')
    def test_source_identity_preserves_cross_source_and_changed_items(self):
        one=self.row();two=self.row(link=URL.replace('/1','/2'))
        self.assertNotEqual(one['observation_id'],two['observation_id'])
        self.assertEqual(one['content_pseudonym'],two['content_pseudonym'])
        changed=self.row(title='Northwind company database breach update')
        self.assertNotEqual(one['observation_id'],changed['observation_id'])
        formatting=self.row(title='  Northwind   company database breach Alice Smith alice@example.invalid  ')
        self.assertEqual(one['observation_id'],formatting['observation_id'])
    def test_unsafe_expansion_or_arbitrary_title_is_rejected(self):
        for field,value in [('title_sanitized','Alice Smith'),('extra','raw text'),('relevance_reason','secret source title'),('relevance_reason',[]),('title_sanitized',{}),('redaction_categories',[[]])]:
            row=self.row();row[field]=value
            with self.assertRaises(ValueError):validate_observation(row,'q001')
    def test_missing_dates_and_old_dates_have_explicit_decisions(self):
        row=self.row(snippet='')
        self.assertEqual(row['publication_date_status'],'unknown')
        self.assertEqual(row['relevance_decision'],'candidate')
        old=(datetime.now(timezone.utc)-timedelta(days=100)).isoformat()
        self.assertEqual(self.row(snippet='',publication_date=old)['relevance_reason'],'out_of_date')

    def test_source_url_contract_rejects_unsafe_or_unnormalized_values(self):
        for url in ['javascript:alert(1)','https://user:password@example.invalid/',
                    'https://example.invalid/\nprivate','https://example.invalid/?utm_source=test']:
            row=self.row();row['source_url']=url
            with self.subTest(url=url), self.assertRaises(ValueError):validate_observation(row,'q001')

    def test_long_source_url_preserves_locator_beyond_listing_cap(self):
        url=URL+'?topic='+('a'*600)+'&utm_source=search#section'
        row=self.row(link=url)
        self.assertEqual(row['source_url'],URL+'?topic='+('a'*600))
        self.assertTrue(row['listing_url_truncated'])
        validate_observation(row,'q001')


class CollectionTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory();self.root=Path(self.temporary.name)
        (self.root/'config').mkdir();(self.root/'deploy').mkdir()
        self.config=json.loads((ROOT/'config/queries.json').read_text())
        now=datetime.now(timezone.utc)
        self.config['scope']['collection_dates'].update(start_date_utc=(now-timedelta(minutes=1)).isoformat(),end_date_utc=(now+timedelta(hours=1)).isoformat())
        self.config['queries']=[{**q,'enabled':True} for q in self.config['queries'][:1]]
        self.write_config()
        (self.root/'deploy/robin.lock.json').write_text((ROOT/'deploy/robin.lock.json').read_text())
        directory=prepare(self.root);(directory/'hmac.key').write_text(KEY);(directory/'hmac.key').chmod(0o600)
    def tearDown(self):self.temporary.cleanup()
    def write_config(self):(self.root/'config/queries.json').write_text(json.dumps(self.config))
    def store(self):return CollectionStore(self.root/'data/live/collection.sqlite',KEY)
    def test_completed_query_resumes_without_a_second_network_dispatch(self):
        collector=FakeCollector();result=collect(self.root,'run1',collector=collector)
        self.assertEqual(result['status'],'completed');self.assertEqual(len(collector.calls),1)
        result=collect(self.root,'run1',resume=True,collector=collector)
        self.assertEqual(len(collector.calls),1)
        self.assertFalse(result['approved_export_available'])
        records=(Path(result['output_directory'])/'observations.review.jsonl').read_text()
        database=(self.root/'data/live/collection.sqlite').read_bytes()
        for raw in [b'Northwind',b'Alice Smith',b'alice@example.invalid']:self.assertNotIn(raw,database)
        self.assertIn(URL.encode(),database)
        self.assertNotIn('Northwind',records)
        self.assertNotIn(URL,records)

    def test_private_sources_export_links_queries_and_excludes_other_runs(self):
        self.config['queries']=[{**q,'enabled':True} for q in json.loads((ROOT/'config/queries.json').read_text())['queries'][:2]]
        self.write_config()
        result=collect(self.root,'sources',collector=FakeCollector())
        directory=Path(result['output_directory'])
        private=directory/'sources.private.csv'
        with private.open(newline='') as stream:rows=list(csv.DictReader(stream))
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['source_url'],URL)
        self.assertEqual(rows[0]['source_host'],'a'*56+'.onion')
        self.assertEqual(rows[0]['query_ids'],'q001;q002')
        self.assertEqual(rows[0]['url_status'],'retained')
        self.assertEqual(private.stat().st_mode & 0o777,0o600)
        self.assertEqual(directory.stat().st_mode & 0o777,0o700)
        for filename in ['manifest.json','quality.json','observations.review.jsonl']:
            self.assertNotIn(URL,(directory/filename).read_text())
        store=self.store()
        try:
            store.db.execute('INSERT INTO source_locations VALUES(?,?)',('unrelated','https://other.example.invalid/'))
            store.db.commit()
            self.assertEqual(len(store.source_locations('sources')),1)
            self.assertNotIn(URL,store.db.execute('SELECT safe_json FROM source_observations').fetchone()[0])
            # Previously saved observations cannot recover a discarded locator.
            store.db.execute('DELETE FROM source_locations');store.db.commit()
            result=write_artifacts(self.root,store,'sources')
            self.assertEqual(result['source_urls_missing'],1)
            with private.open(newline='') as stream:row=next(csv.DictReader(stream))
            self.assertEqual(row['source_url'],'')
            self.assertEqual(row['url_status'],'unavailable_legacy')
        finally:store.close()

    def test_review_decision_changes_quality_counts_and_private_index(self):
        collect(self.root,'review-counts',collector=FakeCollector())
        store=self.store()
        try:
            identity=store.observations('review-counts')[0]['observation_id']
            store.review(identity,'rejected','unrelated','reviewer01','review-counts')
            result=write_artifacts(self.root,store,'review-counts')
            self.assertEqual(result['relevance_counts'],{'candidate':0,'rejected':1,'needs_review':0})
            with (Path(result['output_directory'])/'sources.private.csv').open(newline='') as stream:
                self.assertEqual(next(csv.DictReader(stream))['effective_relevance_decisions'],'rejected')
        finally:store.close()

    def test_review_annotations_preserve_history_and_export_effective_labels(self):
        collect(self.root,'labels',collector=FakeCollector())
        store=self.store()
        try:
            identity=store.observations('labels')[0]['observation_id']
            store.review(identity,'candidate','consistent_with_scope','reviewer01','labels',
                         information_categories=['passwords','emails','emails'],source_type='forum_post',classification_confidence='high')
            store.review(identity,'needs_review','requires_source_review','reviewer02','labels')
            record=store.observations('labels')[0]
            self.assertEqual(record['effective_information_categories'],['emails','passwords'])
            self.assertEqual(record['effective_source_type'],'forum_post')
            self.assertEqual(record['effective_classification_confidence'],'high')
            self.assertEqual(record['category_label_origin'],'human_review')
            self.assertEqual(record['review_history'][0]['information_categories'],['emails','passwords'])
            result=write_artifacts(self.root,store,'labels')
            path=Path(result['output_directory'])/'analysis.candidate.csv'
            with path.open(newline='') as stream:row=next(csv.DictReader(stream))
            self.assertEqual(row['information_categories'],'emails;passwords')
            self.assertEqual(row['relevance_decision'],'needs_review')
            self.assertEqual(row['source_type'],'forum_post')
            self.assertNotIn(URL,path.read_text())
            store.review(identity,'rejected','unrelated','reviewer03','labels',information_categories=[],source_type='unknown',classification_confidence='unknown')
            record=store.observations('labels')[0]
            self.assertEqual(record['effective_information_categories'],[])
            self.assertEqual(len(record['review_history']),3)
            result=write_artifacts(self.root,store,'labels')
            with path.open(newline='') as stream:row=next(csv.DictReader(stream))
            self.assertEqual(row['information_categories'],'none_identified')
            self.assertEqual(row['category_label_origin'],'human_review')
        finally:store.close()

    def test_invalid_review_labels_are_not_stored(self):
        collect(self.root,'bad-labels',collector=FakeCollector())
        store=self.store()
        try:
            identity=store.observations('bad-labels')[0]['observation_id']
            for fields in [{'information_categories':'emails'},{'information_categories':['secret-value']},
                           {'source_type':'source-title'},{'classification_confidence':'certain'}]:
                with self.subTest(fields=fields),self.assertRaises(ValueError):
                    store.review(identity,'candidate','consistent_with_scope','reviewer01','bad-labels',**fields)
            self.assertEqual(store.observations('bad-labels')[0]['review_history'],[])
        finally:store.close()

    def test_export_failure_preserves_complete_previous_generation(self):
        result=collect(self.root,'atomic',collector=FakeCollector())
        directory=Path(result['output_directory'])
        (directory/'operator-note.md').write_text('keep this local note')
        original={p.name:p.read_bytes() for p in directory.iterdir()}
        store=self.store()
        try:
            identity=store.observations('atomic')[0]['observation_id']
            store.review(identity,'rejected','unrelated','reviewer01','atomic')
            real_open=__import__('os').open
            def fail_csv(path,*args,**kwargs):
                if str(path).endswith('sources.private.csv'):raise OSError('synthetic write failure')
                return real_open(path,*args,**kwargs)
            with patch('robin_collect.collection.os.open',side_effect=fail_csv),self.assertRaises(OSError):
                write_artifacts(self.root,store,'atomic')
            self.assertEqual({p.name:p.read_bytes() for p in directory.iterdir()},original)
            write_artifacts(self.root,store,'atomic')
            self.assertEqual((directory/'operator-note.md').read_text(),'keep this local note')
            self.assertEqual(json.loads((directory/'quality.json').read_text())['relevance_counts']['rejected'],1)
            # A kill between directory renames leaves a recoverable previous snapshot.
            directory.rename(directory.with_name('.atomic.previous'))
            write_artifacts(self.root,store,'atomic')
            self.assertEqual((directory/'operator-note.md').read_text(),'keep this local note')
        finally:store.close()

    def test_health_failure_is_persisted_without_raw_diagnostics(self):
        collector=FakeCollector()
        collector.health=lambda:{'status':'starting','code':'tor_bootstrapping','exit_code':1,'details':'synthetic-sensitive-value'}
        result=collect(self.root,'health',collector=collector)
        self.assertEqual(result['status'],'needs_attention')
        self.assertEqual(result['health'],{'status':'starting','code':'tor_bootstrapping','exit_code':1})
        self.assertEqual(collector.calls,[])
        manifest=(Path(result['output_directory'])/'manifest.json').read_text()
        self.assertNotIn('synthetic-sensitive-value',manifest)
        self.assertEqual(json.loads(manifest)['health']['code'],'tor_bootstrapping')

    def test_disabled_preflight_does_not_create_private_storage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'config').mkdir()
            data=json.loads((ROOT/'config/queries.json').read_text())
            (root/'config/queries.json').write_text(json.dumps(data))
            collector=FakeCollector()
            with self.assertRaises(CollectionError) as caught:collect(root,'disabled',collector=collector)
            self.assertEqual(caught.exception.code,'no_enabled_queries')
            self.assertFalse((root/'data').exists())
            self.assertEqual(collector.calls,[])

    def test_interrupted_container_cleanup_precedes_config_drift_rejection(self):
        with self.assertRaises(KeyboardInterrupt):collect(self.root,'drift',collector=FakeCollector(interrupt_at=1))
        self.config['version']='changed';self.write_config()
        collector=FakeCollector()
        with self.assertRaises(CollectionError) as caught:collect(self.root,'drift',resume=True,collector=collector)
        self.assertEqual(caught.exception.code,'run_configuration_changed')
        self.assertEqual(len(collector.cleanups),1)
        self.assertEqual(collector.calls,[])

    def test_missing_docker_is_reported_before_new_database_creation(self):
        with patch('robin_collect.collection.RobinMCPCollector',side_effect=RuntimeError('synthetic missing executable')):
            with self.assertRaises(CollectionError) as caught:collect(self.root,'no-docker')
        self.assertEqual(caught.exception.code,'docker_cli_unavailable')
        self.assertFalse((self.root/'data/live/collection.sqlite').exists())

    def test_last_in_run_time_tracks_return_to_an_earlier_content_version(self):
        self.config['queries']=[{**q,'enabled':True} for q in json.loads((ROOT/'config/queries.json').read_text())['queries'][:3]]
        self.write_config()
        class VariantCollector(FakeCollector):
            def collect(self,query,context):
                result=super().collect(query,context)
                index=int(query['id'][-1])
                title='Company database breach version '+('B' if index==2 else 'A')
                result['observations']=[observation({'title':title,'link':URL},query['id'],context['key'],
                    '2026-12-06T10:00:0'+str(index)+'+00:00',datetime.now(timezone.utc))]
                return result
        collect(self.root,'versions',collector=VariantCollector())
        store=self.store()
        try:
            rows=store.observations('versions')
            self.assertEqual(len(rows),2)
            returned=next(row for row in rows if len(row['query_ids'])==2)
            self.assertEqual(returned['collected_at_utc'],'2026-12-06T10:00:01+00:00')
            self.assertEqual(returned['last_collected_in_run_at_utc'],'2026-12-06T10:00:03+00:00')
        finally:store.close()

    def test_legacy_review_schema_upgrades_without_fabricating_category_labels(self):
        collect(self.root,'legacy',collector=FakeCollector())
        store=self.store()
        try:
            identity=store.observations('legacy')[0]['observation_id']
            store.review(identity,'candidate','consistent_with_scope','reviewer01','legacy')
            with store.db:
                for table in ['collection_reviews','collection_review_events']:
                    primary='event_id INTEGER PRIMARY KEY AUTOINCREMENT,' if table.endswith('events') else ''
                    suffix='' if table.endswith('events') else ', PRIMARY KEY(run_id,observation_id)'
                    store.db.execute('ALTER TABLE '+table+' RENAME TO '+table+'_newer')
                    store.db.execute('CREATE TABLE '+table+' ('+primary+'run_id TEXT NOT NULL,observation_id TEXT NOT NULL,decision TEXT NOT NULL,reason TEXT NOT NULL,reviewer TEXT NOT NULL,reviewed_at TEXT NOT NULL'+suffix+')')
                    columns='run_id,observation_id,decision,reason,reviewer,reviewed_at'
                    store.db.execute('INSERT INTO '+table+' ('+columns+') SELECT '+columns+' FROM '+table+'_newer')
                    store.db.execute('DROP TABLE '+table+'_newer')
                for table in ['source_observations','observation_matches']:
                    row=json.loads(store.db.execute('SELECT safe_json FROM '+table).fetchone()[0])
                    row.pop('information_categories',None);row.pop('classification_basis',None)
                    store.db.execute('UPDATE '+table+' SET safe_json=?',(json.dumps(row),))
        finally:store.close()
        store=self.store()
        try:
            record=store.observations('legacy')[0]
            self.assertEqual(record['effective_information_categories'],[])
            self.assertEqual(record['category_label_origin'],'unknown')
            self.assertEqual(record['effective_classification_confidence'],'unknown')
            self.assertEqual(record['review_history'][0]['decision'],'candidate')
            self.assertIsNone(record['human_review']['information_categories'])
        finally:store.close()
    def test_interruption_preserves_completed_work_and_charges_uncertain_attempt(self):
        original=json.loads((ROOT/'config/queries.json').read_text())['queries']
        self.config['queries']=[{**q,'enabled':True} for q in original[:3]];self.write_config()
        collector=FakeCollector(interrupt_at=2)
        with self.assertRaises(KeyboardInterrupt):collect(self.root,'interrupted',collector=collector)
        replacement=FakeCollector();result=collect(self.root,'interrupted',resume=True,collector=replacement)
        self.assertEqual([q for q,_ in replacement.calls],['q003'])
        self.assertEqual(len(replacement.cleanups),1)
        store=self.store()
        try:
            manifest=store.manifest('interrupted')
            q2=store.query('interrupted','q002');self.assertEqual(q2['state'],'uncertain');self.assertEqual(q2['attempts'],1)
            self.assertEqual(store.query('interrupted','q001')['attempts'],1)
            self.assertEqual(store.observations('interrupted')[0]['query_ids'],['q001','q003'])
        finally:store.close()
        self.assertEqual(result['status'],'needs_attention')
    def test_outage_retries_share_deadline_and_have_durable_reports(self):
        collector=FakeCollector(outages=1)
        with patch('robin_collect.collection.time.sleep'):
            result=collect(self.root,'retry',collector=collector)
        self.assertEqual(result['status'],'completed')
        self.assertEqual(len(collector.calls),2)
        self.assertEqual(collector.calls[0][1],collector.calls[1][1])
        store=self.store()
        try:
            attempts=store.manifest('retry')['attempts']
            self.assertEqual(len(attempts),2)
            self.assertEqual(attempts[0]['report']['coverage']['engines_failed'],16)
        finally:store.close()
    def test_unconfirmed_cleanup_never_commits_observations(self):
        result=collect(self.root,'uncertain',collector=FakeCollector(cleanup=False))
        self.assertEqual(result['record_count'],0)
        self.assertEqual(result['status'],'needs_attention')
    def test_unconfirmed_cleanup_is_retried_without_refunding_or_searching(self):
        collect(self.root,'cleanup-retry',collector=FakeCollector(cleanup=False))
        replacement=FakeCollector()
        result=collect(self.root,'cleanup-retry',resume=True,collector=replacement)
        self.assertEqual(replacement.calls,[])
        self.assertEqual(len(replacement.cleanups),1)
        self.assertEqual(result['status'],'needs_attention')
        store=self.store()
        try:
            manifest=store.manifest('cleanup-retry')
            self.assertEqual(manifest['queries'][0]['attempts'],1)
            self.assertTrue(manifest['attempts'][0]['cleanup_confirmed'])
        finally:store.close()

    def test_policy_or_key_drift_cannot_resume(self):
        collect(self.root,'frozen',collector=FakeCollector())
        self.config['version']='changed';self.write_config()
        with self.assertRaises(RuntimeError):collect(self.root,'frozen',resume=True,collector=FakeCollector())
        with self.assertRaises(ValueError):CollectionStore(self.root/'data/live/collection.sqlite','another-key-long-enough-to-pass-validation')
    def test_exclusive_controller_lock_prevents_competing_resume(self):
        with exclusive(self.root/'data/live/collection.lock'):
            with self.assertRaises(RuntimeError):collect(self.root,'concurrent',collector=FakeCollector())
    def test_two_reservations_cannot_dispatch_same_query(self):
        collector=FakeCollector(interrupt_at=1)
        with self.assertRaises(KeyboardInterrupt):collect(self.root,'charged',collector=collector)
        store=self.store()
        try:
            with self.assertRaises(RuntimeError):store.reserve('charged','q001',3,datetime.now(timezone.utc).isoformat(),'robin-capture-'+'c'*32)
            self.assertEqual(store.query('charged','q001')['attempts'],1)
        finally:store.close()
    def test_per_run_snapshots_and_append_only_review_history(self):
        collect(self.root,'snapshot1',collector=FakeCollector())
        entities=self.root/'data/live/entities.json'
        entities.write_text(json.dumps({'Northwind':['Northwind']}));entities.chmod(0o600)
        collect(self.root,'snapshot2',collector=FakeCollector())
        store=self.store()
        try:
            first=store.observations('snapshot1')[0];second=store.observations('snapshot2')[0]
            self.assertEqual(first['organization_detection'],'unknown')
            self.assertEqual(second['organization_detection'],'registry_match')
            self.assertEqual(first['observation_id'],second['observation_id'])
            self.assertNotEqual(first['collected_at_utc'],second['collected_at_utc'])
            identity=second['observation_id']
            store.review(identity,'candidate','consistent_with_scope','reviewer01','snapshot2')
            store.review(identity,'needs_review','requires_source_review','reviewer02','snapshot2')
            self.assertEqual(len(store.observations('snapshot2')[0]['review_history']),2)
            self.assertEqual(len(store.observations('snapshot1')[0]['review_history']),0)
            self.assertEqual(store.manifest('snapshot2')['dataset_approval'],'not_approved')
        finally:store.close()

    def test_cross_source_duplicates_are_review_candidates_and_changes_remain_distinct(self):
        collect(self.root,'one',collector=FakeCollector())
        store=self.store()
        try:
            start=self.config['scope']['collection_dates']['start_date_utc'];end=self.config['scope']['collection_dates']['end_date_utc']
            store.create_run('two','hash','entities',start,end,self.config['queries'],self.config['limits'],'image')
            number=store.reserve('two','q001',3,end,'robin-capture-'+'d'*32)
            rows=[observation({'title':'Northwind company customer database breach Alice Smith alice@example.invalid','link':URL.replace('/1','/2')},'q001',KEY,datetime.now(timezone.utc).isoformat(),datetime.fromisoformat(start)),observation({'title':'Northwind company customer database breach Alice Smith alice@example.invalid update','link':URL},'q001',KEY,datetime.now(timezone.utc).isoformat(),datetime.fromisoformat(start))]
            store.complete('two','q001',number,{'status':'completed','coverage':coverage(results=2),'returned_count':2,'observations':rows,'cleanup_confirmed':True})
            result=store.observations('two')
            self.assertEqual(len(result),2)
            self.assertTrue(any(r['cross_source_duplicate_candidate'] for r in result))
            self.assertTrue(any(r['near_duplicate_candidates'] for r in result))
            self.assertTrue(any(r['change_review']=='requires_review' for r in result))
        finally:store.close()


if __name__=='__main__':unittest.main()

import csv
from datetime import datetime, timezone
import json
import importlib.util
import inspect
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest

from robin_collect.evidence import allowed_page_url, capture_with_evidence, fetch_description, redact_excerpt
from robin_collect.observations import validate_observation, observation
from robin_collect.collection import collect, write_artifacts
from robin_collect.configuration import configure, query_catalog
import test_collection as fixtures
from test_collection import FakeCollector, KEY, URL, coverage


LIMITS = {'page_text_bytes': 2048, 'page_characters': 1000}


class Response:
    def __init__(self, body=b'<article><h1>Listing</h1><p>Selling email addresses and passwords.</p></article>', status=200, headers=None):
        self.body=body; self.status_code=status
        self.headers=headers or {'Content-Type':'text/html; charset=utf-8'}
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def iter_content(self,chunk_size):
        for i in range(0,len(self.body),chunk_size):yield self.body[i:i+chunk_size]


class Session:
    def __init__(self,response):self.response=response;self.calls=[]
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def get(self,url,**kwargs):self.calls.append((url,kwargs));return self.response


class EvidenceTests(unittest.TestCase):
    def fetch(self,response):
        session=Session(response)
        result=fetch_description(URL,LIMITS,time.monotonic()+30,session_factory=lambda:session)
        return result,session

    def test_prose_extracted_via_tor_without_scripts_samples_or_forms(self):
        body=b'<script>secret script</script><nav>nav secret</nav><pre>sample secret</pre><table>records secret</table><form>form secret</form><p>Selling email addresses and passwords.</p>'
        result,session=self.fetch(Response(body))
        self.assertEqual(result['status'],'fetched')
        self.assertIn('Selling email addresses',result['text'])
        self.assertNotIn('secret',result['text'])
        self.assertEqual(session.proxies['http'],'socks5h://127.0.0.1:9050')
        self.assertFalse(session.trust_env)
        self.assertFalse(session.calls[0][1]['allow_redirects'])
        self.assertTrue(session.calls[0][1]['stream'])

    def test_unsafe_locators_never_reach_network(self):
        for url in ['http://127.0.0.1/', 'http://example.com', URL.replace('.onion','.onion.example.com'),
                    URL+'.zip', URL+'?download=1',URL.replace('/post/1','/attachment'),URL+'.csv',
                    URL.replace('http://','http://user:pass@'), URL.replace('.onion','.onion:9050')]:
            with self.subTest(url=url):
                self.assertFalse(allowed_page_url(url))
                result=fetch_description(url,LIMITS,time.monotonic()+10,session_factory=lambda:self.fail('Network used'))
                self.assertEqual(result['status'],'blocked_url')

    def test_redirect_attachments_and_http_errors_are_not_read(self):
        for response,status in [(Response(status=302),'redirect_blocked'),
                                (Response(status=403),'http_error'),
                                (Response(headers={'Content-Type':'application/zip'}),'unsupported_content'),
                                (Response(headers={'Content-Type':'text/html','Content-Disposition':'attachment'}),'unsupported_content')]:
            result,_=self.fetch(response)
            self.assertEqual(result['status'],status)
            self.assertEqual(result['text'],'')

    def test_body_and_text_caps_mark_truncation(self):
        result,_=self.fetch(Response(b'<p>'+b'x'*5000+b'</p>'))
        self.assertTrue(result['truncated'])
        self.assertLessEqual(len(result['text']),1000)

    def test_expired_deadline_does_not_dispatch(self):
        result=fetch_description(URL,LIMITS,time.monotonic()-1,session_factory=lambda:self.fail('Network used'))
        self.assertEqual(result['status'],'deadline_exhausted')

    def test_redaction_is_bounded_and_idempotent(self):
        value='Acme selling emails alice@example.invalid password=hunter2, 123 Main Street; phone +1 555 123 4567; https://example.invalid/a'
        safe=redact_excerpt(value,{'Acme':['Acme']})
        for raw in ['Acme','alice@','hunter2','Main Street','555','example.invalid']:self.assertNotIn(raw,safe)
        self.assertEqual(redact_excerpt(safe),safe)
        self.assertLessEqual(len(redact_excerpt('hello '*2000)),1200)

    def capture(self,rows,budget=1,fetcher=None):
        snapshots=[]
        capture_with_evidence(rows,'q001',KEY,datetime.now(timezone.utc).isoformat(),{},90,LIMITS,
                              budget,time.monotonic()+30,lambda x:snapshots.append(json.loads(json.dumps(x))),
                              fetcher=fetcher or (lambda *args:{'status':'fetched','text':'Selling email addresses and passwords.','truncated':False}))
        return snapshots

    def test_page_evidence_produces_explained_hints_and_private_excerpt(self):
        snapshots=self.capture([{'title':'Listing','link':URL}])
        record=snapshots[-1]['observations'][0]
        validate_observation(record,'q001')
        self.assertEqual(record['information_categories'],['emails','passwords'])
        self.assertEqual(record['relevance_decision'],'candidate')
        self.assertEqual(record['evidence_basis'],'page_description')
        self.assertIn('Selling email',record['private_evidence']['excerpt'])
        self.assertIn('emails, passwords',record['classification_explanation'])
        self.assertEqual(record['review_status'],'pending_review')
        self.assertEqual(record['source_type_hint'],'marketplace_listing')
        self.assertEqual(snapshots[0]['page_fetch_attempts'],0)
        self.assertEqual(snapshots[1]['page_fetch_attempts'],1)

    def test_budget_failure_and_snippet_fallback_are_explicit(self):
        rows=[{'title':'Listing','link':URL},{'title':'Other','link':URL+'2'}]
        failed=lambda *args:{'status':'fetch_failed','text':'','truncated':False}
        snapshots=self.capture(rows,fetcher=failed)
        self.assertEqual(snapshots[-1]['page_fetch_attempts'],1)
        self.assertEqual([r['page_fetch_status'] for r in snapshots[-1]['observations']],['fetch_failed','budget_exhausted'])
        self.assertEqual(len(snapshots[-1]['observations']),2)
        snapshots=self.capture([{'title':'Listing','link':URL,'snippet':'Selling email addresses.'}],fetcher=lambda *a:self.fail('Unnecessary page fetch'))
        self.assertEqual(snapshots[-1]['observations'][0]['evidence_basis'],'search_snippet')

    def test_generated_container_code_preserves_checkpoint_when_fetch_is_killed(self):
        root=Path(__file__).resolve().parents[1]
        def load(name):
            spec=importlib.util.spec_from_file_location(name,root/'deploy'/f'{name}.py')
            module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
            return module
        pilot,probe=load('pilot_probe'),load('collect_probe')
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);key=base/'key';entities=base/'entities';stats=base/'stats';deadline=base/'deadline'
            key.write_text(KEY);entities.write_text('{}')
            request={'aggregate_source':inspect.getsource(pilot.aggregate),'page_fetch_budget':1,
                     'config':{'limits':LIMITS,'scope':{'collection_dates':{'publication_lookback_days':90}}}}
            source=probe.evidence_aggregate_source(request,{'id':'q001'},SimpleNamespace(start=datetime.now(timezone.utc)),key,entities,stats,deadline)
            generated=pilot.server_source(stats,20,source,deadline)
            compile(generated,'evidence-server','exec')
            fixture={'results':[{'title':'Listing','link':URL}], 'stats':coverage()}
            setup=f'''
import sys,types,time
from pathlib import Path
sys.path.insert(0,{str(root/'src')!r})
class Session:
 def __enter__(self):return self
 def __exit__(self,*a):pass
 def get(self,*a,**k):time.sleep(5)
sys.modules['requests']=types.SimpleNamespace(Session=Session)
sys.modules['requests.adapters']=types.SimpleNamespace(HTTPAdapter=object)
sys.modules['anyio']=types.SimpleNamespace(run=lambda f:f())
sys.modules['search']=types.SimpleNamespace(get_tor_session=lambda:None,get_search_results_detailed=lambda *a,**k:{fixture!r})
sys.modules['mcp_server']=types.SimpleNamespace(build_server=lambda search_fn:types.SimpleNamespace(run_stdio_async=lambda:search_fn('test',1)))
Path({str(deadline)!r}).write_text(str(time.monotonic()+1.5))
'''
            result=subprocess.run([sys.executable,'-c',setup+generated],capture_output=True,text=True,timeout=4)
            self.assertEqual(result.returncode,124,result.stderr)
            saved=json.loads(stats.read_text())
            self.assertEqual(saved['page_fetch_attempts'],1)
            self.assertEqual(len(saved['observations']),1)
            self.assertEqual(saved['observations'][0]['page_fetch_status'],'fetch_failed')
            validate_observation(saved['observations'][0],'q001')
            # Execute the same production-generated server through success.
            successful=setup.replace('time.sleep(5)', 'return Response()')
            response_code='''
class Response:
 status_code=200
 headers={'Content-Type':'text/html'}
 def __enter__(self):return self
 def __exit__(self,*a):pass
 def iter_content(self,chunk_size):yield b'<p>Selling emails and passwords.</p>'
'''
            result=subprocess.run([sys.executable,'-c',response_code+successful+generated],capture_output=True,text=True,timeout=4)
            self.assertEqual(result.returncode,0,result.stderr)
            saved=json.loads(stats.read_text())
            self.assertEqual(saved['observations'][0]['information_categories'],['emails','passwords'])
            self.assertEqual(saved['observations'][0]['page_fetch_status'],'fetched')
            validate_observation(saved['observations'][0],'q001')


class EvidenceStorageTests(unittest.TestCase):
    setUp = fixtures.CollectionTests.setUp
    tearDown = fixtures.CollectionTests.tearDown
    write_config = fixtures.CollectionTests.write_config
    store = fixtures.CollectionTests.store
    def test_single_csv_contains_evidence_and_labels_but_audit_json_does_not(self):
        class Collector(FakeCollector):
            def collect(self,query,context):
                snapshots=[]
                capture_with_evidence([{'title':'Listing','link':URL}],query['id'],context['key'],
                    context['config']['scope']['collection_dates']['start_date_utc'],{},90,LIMITS,
                    context['page_fetch_budget'],time.monotonic()+30,snapshots.append,
                    fetcher=lambda *a:{'status':'fetched','text':'Selling emails and passwords. Contact alice@example.invalid.','truncated':False})
                return {**snapshots[-1],'status':'completed','returned_count':1,'coverage':coverage(),'cleanup_confirmed':True}
        result=collect(self.root,'evidence',collector=Collector())
        path=Path(result['csv_file'])
        self.assertEqual(path.parent,self.root/'outputs/csv')
        self.assertEqual(list(path.parent.iterdir()),[path])
        with path.open(newline='') as stream:row=next(csv.DictReader(stream))
        self.assertIn('Selling emails',row['evidence_excerpt'])
        self.assertEqual(row['source_url'],URL)
        self.assertEqual(row['information_categories'],'emails;passwords')
        self.assertEqual(row['included_in_metrics'],'false')
        self.assertNotIn('alice@example.invalid',path.read_text())
        self.assertEqual(path.stat().st_mode & 0o777,0o600)
        audit=(Path(result['output_directory'])/'observations.review.jsonl').read_text()
        self.assertNotIn('Selling emails',audit)
        self.assertNotIn('private_evidence',audit)
        store=self.store()
        try:
            self.assertEqual(store.manifest('evidence')['page_fetch_attempts'],1)
            store.review(row['observation_id'],'candidate','consistent_with_scope','reviewer1','evidence',information_categories=['emails','passwords'])
            write_artifacts(self.root,store,'evidence')
            with path.open(newline='') as stream:reviewed=next(csv.DictReader(stream))
            self.assertEqual(reviewed['included_in_metrics'],'true')
        finally:store.close()

    def test_uncertain_attempt_keeps_page_reservation(self):
        with self.assertRaises(KeyboardInterrupt):collect(self.root,'interrupted-pages',collector=FakeCollector(interrupt_at=1))
        store=self.store()
        try:
            before=store.manifest('interrupted-pages')['page_attempts_charged']
            self.assertEqual(before,10)
            store.recover('interrupted-pages','q001',1,True)
            self.assertEqual(store.manifest('interrupted-pages')['page_attempts_charged'],before)
        finally:store.close()

    def test_study_preset_selects_twelve_distinct_families(self):
        (self.root/'config/queries.json').write_text((Path(__file__).resolve().parents[1]/'config/queries.json').read_text())
        selected=configure(self.root,study=True)
        enabled=[q for q in query_catalog(self.root) if q['enabled']]
        self.assertEqual(len(enabled),12)
        self.assertEqual(len({q['family'] for q in enabled}),12)
        self.assertEqual(selected['page_fetch_budget'],120)

    def test_page_budget_is_shared_across_queries_and_not_reset(self):
        self.config['queries']=[{**self.config['queries'][0],'id':f'q{i:03}','enabled':True} for i in range(1,5)]
        self.write_config()
        budgets=[]
        class Collector(FakeCollector):
            def collect(self,query,context):
                result=super().collect(query,context)
                budgets.append(context['page_fetch_budget'])
                result['page_fetch_attempts']=context['page_fetch_budget']
                return result
        collect(self.root,'shared-budget',collector=Collector())
        self.assertEqual(sum(budgets),30)
        self.assertTrue(all(0<b<=10 for b in budgets))
        store=self.store()
        try:self.assertEqual(store.manifest('shared-budget')['page_attempts_charged'],30)
        finally:store.close()

    def test_private_evidence_is_scoped_to_each_run(self):
        class Collector(FakeCollector):
            def collect(self,query,context):
                row=observation({'title':'Acme listing','snippet':'Selling emails.','link':URL,'evidence_enabled':True},query['id'],context['key'],datetime.now(timezone.utc).isoformat(),datetime.now(timezone.utc),context['entities'])
                return {'status':'completed','returned_count':1,'coverage':coverage(),'observations':[row],'cleanup_confirmed':True}
        first=collect(self.root,'original',collector=Collector())
        aliases=self.root/'data/live/entities.json'
        aliases.write_text(json.dumps({'Acme':['Acme']}));aliases.chmod(0o600)
        second=collect(self.root,'redacted',collector=Collector())
        store=self.store()
        try:
            write_artifacts(self.root,store,'original')
            with Path(first['csv_file']).open() as stream:a=next(csv.DictReader(stream))
            with Path(second['csv_file']).open() as stream:b=next(csv.DictReader(stream))
            self.assertEqual(a['title'],'Acme listing')
            self.assertEqual(b['title'],'[ENTITY_REDACTED] listing')
            self.assertEqual(a['observation_id'],b['observation_id'])
        finally:store.close()

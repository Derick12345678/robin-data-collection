"""Resumable collection with structured metadata and private source links and durable attempt budgets."""
from contextlib import contextmanager
from dataclasses import asdict
import csv
import io
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import secrets
import time
import uuid
from urllib.parse import urlsplit
from .adapters import RobinMCPCollector
from .collection_store import CollectionStore, utc
from .limits import load_policy, PolicyError
from .observations import validate_entities, pseudonym, POLICY_VERSION
from .sanitize import csv_safe
from .errors import CollectionError
from .analysis import summarize
from .diagnostics import safe_diagnostics


def prepare(root):
    directory=Path(root)/'data/live'
    directory.mkdir(parents=True,exist_ok=True,mode=0o700)
    directory.chmod(0o700)
    key_path=directory/'hmac.key'
    if not key_path.exists():
        if (directory/'collection.sqlite').exists():raise RuntimeError('Existing database requires its original key')
        descriptor=os.open(key_path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(descriptor,'w') as stream:stream.write(secrets.token_hex(32))
    return directory


def load_key(root):
    path=Path(root)/'data/live/hmac.key'
    if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:raise CollectionError('key_unavailable')
    key=path.read_text().strip()
    if len(key)<32:raise CollectionError('key_unavailable')
    return key


@contextmanager
def exclusive(path):
    import fcntl
    descriptor=os.open(path,os.O_RDWR|os.O_CREAT,0o600)
    with os.fdopen(descriptor,'a') as stream:
        try:fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise RuntimeError('A collection process is already active') from None
        try:yield
        finally:fcntl.flock(stream,fcntl.LOCK_UN)


def entities_for(root):
    path=Path(root)/'data/live/entities.json'
    if not path.exists():return {}
    if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:raise RuntimeError('Entity registry requires private permissions')
    return validate_entities(json.loads(path.read_text()))


def _run_id(value):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',value):raise ValueError('Invalid run ID')
    return value


def plan(root,pilot=False):
    policy=load_policy(Path(root)/'config/queries.json')
    config=json.loads((Path(root)/'config/queries.json').read_text())
    if pilot:
        chosen=next((q for q in config['queries'] if q['id']=='q001'),None)
        if chosen is None or len(chosen['text'].split())>5 or re.search(r'\b(?:AND|OR|NOT)\b',chosen['text']):raise CollectionError('invalid_query')
        ids=['q001']
    else:ids=sorted(policy.enabled_ids)
    for query in config['queries']:
        if query['id'] in ids and (len(query['text'].split())>5 or re.search(r'\b(?:AND|OR|NOT)\b',query['text'])):
            raise CollectionError('invalid_query')
    return {'mode':'single_query_pilot' if pilot else 'configured_batch','query_ids':ids,
        'base_config_sha256':policy.config_sha256,'limits':asdict(policy.limits),
        'main_registry_blockers':policy.blockers(),'network_activity':False,
        'privacy_mode':'structured_with_private_sources','dataset_approval':'not_approved'}


def _effective_policy(config, start, end, ids):
    config['scope']['collection_dates'].update(start_date_utc=start,end_date_utc=end)
    for query in config['queries']:query['enabled']=query['id'] in ids
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/'policy.json'
        path.write_text(json.dumps(config))
        return load_policy(path)


def _collector(root, collector, store=None, run_id=None):
    if collector is not None:return collector
    try:return RobinMCPCollector(root)
    except RuntimeError:
        if store is not None:
            store.record_health(run_id,{'status':'unavailable','code':'docker_cli_unavailable','exit_code':1})
            store.finish(run_id)
            write_artifacts(root,store,run_id)
        raise CollectionError('docker_cli_unavailable') from None


def collect(root,run_id=None,pilot=False,resume=False,collector=None):
    root=Path(root)
    run_id=_run_id(run_id or 'collection-'+uuid.uuid4().hex)
    database=root/'data/live/collection.sqlite'
    if not resume:
        # Validate configuration before creating a key, database, or run record.
        policy=load_policy(root/'config/queries.json')
        config=json.loads((root/'config/queries.json').read_text())
        requested=plan(root,pilot)
        ids=requested['query_ids']
        if not ids:raise CollectionError('no_enabled_queries')
        if not pilot and policy.blockers():raise CollectionError(policy.blockers()[0])
        now=datetime.now(timezone.utc)
        start=(policy.start or now).isoformat()
        end=(policy.end or now+timedelta(hours=1)).isoformat()
        effective=_effective_policy(config,start,end,ids)
        if effective.blockers():raise CollectionError(effective.blockers()[0])
        entities=entities_for(root)
        image=json.loads((root/'deploy/robin.lock.json').read_text())['image']
        collector=_collector(root,collector)
        directory=prepare(root)
    else:
        if not database.is_file():raise CollectionError('run_not_found')
        directory=database.parent
    key=load_key(root)
    with exclusive(directory/'collection.lock'):
        store=CollectionStore(database,key)
        try:
            if resume:
                try:metadata=store.run(run_id)
                except ValueError:raise CollectionError('run_not_found') from None
                # Cleanup is safe even if queries or policy changed since interruption.
                # Do it before reading the new config; no research request is made.
                outstanding=store.inflight(run_id)
                if outstanding:
                    collector=_collector(root,collector,store,run_id)
                    cleaned=True
                    for attempt in outstanding:
                        cleanup=collector.cleanup(attempt['container_name'])
                        store.recover(run_id,attempt['query_id'],attempt['attempt'],cleanup)
                        cleaned=cleaned and cleanup
                    if not cleaned:
                        store.finish(run_id)
                        write_artifacts(root,store,run_id)
                        raise CollectionError('cleanup_uncertain')
                policy=load_policy(root/'config/queries.json')
                config=json.loads((root/'config/queries.json').read_text())
                entities=entities_for(root)
                image=json.loads((root/'deploy/robin.lock.json').read_text())['image']
                entities_hash=pseudonym(key,'entities',json.dumps(entities,sort_keys=True))
                if metadata['config_hash']!=policy.config_sha256 or metadata['entities_hash']!=entities_hash or metadata['image']!=image or metadata['policy_version']!=POLICY_VERSION:
                    raise CollectionError('run_configuration_changed')
                start,end=metadata['window_start'],metadata['window_end']
                ids=json.loads(metadata['query_ids'])
                effective=_effective_policy(config,start,end,ids)
            else:
                entities_hash=pseudonym(key,'entities',json.dumps(entities,sort_keys=True))
                queries=[q for q in config['queries'] if q['id'] in ids]
                store.create_run(run_id,policy.config_sha256,entities_hash,start,end,queries,asdict(policy.limits),image)
            # Completed queries can be exported/resumed even after the window closes.
            unfinished=[qid for qid in ids if store.query(run_id,qid)['state'] not in {'completed','no_results'}]
            if not unfinished:
                return write_artifacts(root,store,run_id)
            collector=_collector(root,collector,store,run_id)
            health=collector.health()
            store.record_health(run_id,health)
            if health.get('exit_code')!=0:
                store.finish(run_id)
                return write_artifacts(root,store,run_id)
            for query in config['queries']:
                if query['id'] not in ids:continue
                state=store.query(run_id,query['id'])
                if state['state'] not in {'pending','retryable','engines_unreachable'}:continue
                while state['attempts']<1+policy.limits.max_retries:
                    try:effective.require_live(query['id'])
                    except PolicyError:
                        with store.db:
                            store.db.execute("UPDATE collection_queries SET state='blocked',error_code='collection_window_closed' WHERE run_id=? AND query_id=?",(run_id,query['id']))
                        break
                    if state['operation_deadline']:
                        deadline=datetime.fromisoformat(state['operation_deadline'])
                    else:
                        deadline=min(datetime.now(timezone.utc)+timedelta(seconds=policy.limits.timeout_seconds),effective.end)
                    if deadline<=datetime.now(timezone.utc):break
                    if state['state']=='engines_unreachable':store.allow_retry(run_id,query['id'])
                    name='robin-capture-'+uuid.uuid4().hex
                    number=store.reserve(run_id,query['id'],1+policy.limits.max_retries,deadline.isoformat(),name)
                    context={'container_name':name,'config':config,'key':key,'entities':entities,'operation_deadline_utc':deadline.isoformat(),
                             'page_fetch_budget':store.page_budget(run_id,query['id'],number)}
                    # Unexpected interruption leaves the reserved attempt in flight;
                    # resume first cleans it up and marks it uncertain, never refunds it.
                    stage='collector_result'
                    try:
                        outcome=collector.collect(query,context)
                        stage='store_completion'
                        store.complete(run_id,query['id'],number,outcome)
                    except (ValueError,RuntimeError) as error:
                        cleanup=collector.cleanup(name)
                        store.complete(run_id,query['id'],number,{'status':'failed','code':'capture_failed','observations':[],'returned_count':None,'cleanup_confirmed':cleanup,
                            'diagnostics':safe_diagnostics(error,stage)})
                    state=store.query(run_id,query['id'])
                    if state['state']!='engines_unreachable' or state['attempts']>=1+policy.limits.max_retries:break
                    delay=min(policy.limits.retry_backoff_initial_seconds*2**(state['attempts']-1),policy.limits.retry_backoff_max_seconds)
                    if datetime.now(timezone.utc)+timedelta(seconds=delay)>=deadline:break
                    time.sleep(delay)
            store.finish(run_id)
            return write_artifacts(root,store,run_id)
        finally:store.close()


def _csv_text(fields, rows):
    stream=io.StringIO(newline='')
    writer=csv.DictWriter(stream,fieldnames=fields)
    writer.writeheader()
    for row in rows:
        writer.writerow({key:csv_safe(str(value)) for key,value in row.items()})
    return stream.getvalue()


def _publish_artifacts(directory, artifacts):
    """Publish a complete generation; restore the previous directory on failure.

    A process kill between directory renames leaves a private .previous directory.
    The next export recovers it before retrying. Extra operator files are preserved.
    """
    directory.parent.mkdir(parents=True,exist_ok=True)
    backup=directory.with_name('.'+directory.name+'.previous')
    if directory.is_symlink() or backup.is_symlink():
        raise CollectionError('storage_error')
    if backup.exists():
        if not directory.exists():backup.rename(directory)
        else:shutil.rmtree(backup)
    temporary=Path(tempfile.mkdtemp(prefix='.'+directory.name+'.stage-',dir=directory.parent))
    try:
        if directory.exists():
            shutil.copytree(directory,temporary,dirs_exist_ok=True,symlinks=True)
        temporary.chmod(0o700)
        for name,content in artifacts.items():
            target=temporary/name
            if target.is_symlink():target.unlink()
            descriptor=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
            with os.fdopen(descriptor,'w',encoding='utf-8',newline='') as stream:
                os.fchmod(stream.fileno(),0o600)
                stream.write(content)
        if directory.exists():directory.rename(backup)
        try:temporary.rename(directory)
        except BaseException:
            if backup.exists():backup.rename(directory)
            raise
        if backup.exists():shutil.rmtree(backup)
    finally:
        if temporary.exists():shutil.rmtree(temporary)


def write_artifacts(root,store,run_id):
    records=store.observations(run_id)
    manifest=store.manifest(run_id)
    locations=store.source_locations(run_id)
    quality={'run_id':run_id,'record_count':len(records),'privacy_mode':'structured_with_private_sources','dataset_approval':'not_approved',
        'relevance_counts':{state:sum(r['effective_relevance_decision']==state for r in records) for state in ['candidate','rejected','needs_review']},
        'source_url_count':sum(row['source_url'] is not None for row in locations),
        'source_urls_missing':sum(row['source_url'] is None for row in locations),
        'missing_snippets':sum(not r['snippet_available'] for r in records),
        'publication_dates_unknown':sum(r['publication_date_status']!='known' for r in records),
        'changed_source_candidates':sum(r['change_review']=='requires_review' for r in records),
        'near_duplicate_candidates':sum(bool(r['near_duplicate_candidates']) for r in records),
        'human_category_review_count':sum(r['category_label_origin']=='human_review' for r in records),
        'health':manifest.get('health'),
        'review_required':True,'approved_export_available':False}
    # Audit internals stay beside the database; the user-facing output is one CSV.
    directory=Path(root)/'data/live/runs'/run_id
    # Raw locators may contain identifiers. Keep them in the explicitly private index.
    source_fields=['source_id','source_url','source_host','url_status','query_ids','observation_ids',
                   'collected_at_utc','effective_relevance_decisions']
    source_rows=[]
    for location in locations:
        matches=[r for r in records if r['source_pseudonym']==location['source_id']]
        source_rows.append({
            **location, 'source_url':location['source_url'] or '',
            'source_host':urlsplit(location['source_url']).hostname if location['source_url'] else '',
            'url_status':'retained' if location['source_url'] is not None else 'unavailable_legacy',
            'query_ids':';'.join(sorted({qid for r in matches for qid in r['query_ids']})),
            'observation_ids':';'.join(sorted(r['observation_id'] for r in matches)),
            'collected_at_utc':min(r['collected_at_utc'] for r in matches),
            'effective_relevance_decisions':';'.join(sorted({r['effective_relevance_decision'] for r in matches})),
        })
    analysis_fields=['observation_id','source_id','query_ids','collected_at_utc','last_collected_in_run_at_utc',
                     'information_categories','category_label_origin','source_type',
                     'classification_confidence','relevance_decision','review_status',
                     'duplicate_candidate','change_review']
    analysis_rows=[]
    for record in records:
        labels=record['effective_information_categories']
        category_text=';'.join(labels) if labels else 'none_identified' if record['category_label_origin']=='human_review' else 'unknown'
        analysis_rows.append({
            'observation_id':record['observation_id'], 'source_id':record['source_pseudonym'],
            'query_ids':';'.join(record['query_ids']), 'collected_at_utc':record['collected_at_utc'],
            'last_collected_in_run_at_utc':record['last_collected_in_run_at_utc'],
            'information_categories':category_text, 'category_label_origin':record['category_label_origin'],
            'source_type':record['effective_source_type'],
            'classification_confidence':record['effective_classification_confidence'],
            'relevance_decision':record['effective_relevance_decision'], 'review_status':record['review_status'],
            'duplicate_candidate':str(bool(record['near_duplicate_candidates'] or record['cross_source_duplicate_candidate'])).lower(),
            'change_review':record['change_review'],
        })
    artifacts={
        'observations.review.jsonl':''.join(json.dumps(r,sort_keys=True)+'\n' for r in records),
        'manifest.json':json.dumps(manifest,indent=2)+'\n',
        'quality.json':json.dumps(quality,indent=2)+'\n',
        'sources.private.csv':_csv_text(source_fields,source_rows),
        'analysis.candidate.csv':_csv_text(analysis_fields,analysis_rows),
        'analysis.metrics.json':json.dumps(summarize(records),indent=2)+'\n',
    }
    _publish_artifacts(directory,artifacts)
    evidence=store.evidence(run_id)
    query_provenance=store.query_provenance(run_id)
    urls={item['source_id']:item['source_url'] or '' for item in locations}
    latest={}
    for record in records:
        source=record['source_pseudonym']
        if source not in latest or (datetime.fromisoformat(record['last_collected_in_run_at_utc']),record['observation_id']) > (datetime.fromisoformat(latest[source]['last_collected_in_run_at_utc']),latest[source]['observation_id']):
            latest[source]=record
    csv_rows=[]
    for record in sorted(latest.values(),key=lambda r:r['source_pseudonym']):
        private=evidence.get(record['observation_id'],{})
        matches=[r for r in records if r['source_pseudonym']==record['source_pseudonym']]
        matching_query_ids=sorted({q for r in matches for q in r['query_ids']})
        labels=record['effective_information_categories']
        csv_rows.append({
            'run_id':run_id,'observation_id':record['observation_id'],'source_id':record['source_pseudonym'],
            'source_url':urls[record['source_pseudonym']],
            'query_ids':';'.join(matching_query_ids),
            'query_context':json.dumps([query_provenance.get(q, {'query_id':q,'text':None,'family':None})
                                        for q in matching_query_ids], ensure_ascii=False),
            'collected_at_utc':record['last_collected_in_run_at_utc'],
            'title':private.get('title',''),'evidence_excerpt':private.get('excerpt',''),
            'evidence_basis':record.get('evidence_basis','search_title'),
            'page_fetch_status':record.get('page_fetch_status','not_attempted'),
            'fetch_priority_reason':record.get('fetch_priority_reason','not_ranked'),
            'page_fetch_rank':record.get('page_fetch_rank',0),
            'evidence_truncated':str(record.get('evidence_truncated',False)).lower(),
            'information_categories':';'.join(labels),
            'mentioned_information_categories':';'.join(record.get('mentioned_information_categories',record.get('information_categories',[]))),
            'claim_context':record.get('claim_context','legacy_unassessed'),
            'category_evidence_basis':record.get('category_evidence_basis','legacy_unassessed'),
            'category_label_origin':record['category_label_origin'],
            'source_type':record['effective_source_type'],
            'source_type_hint':record.get('source_type_hint','unknown'),
            'classification_explanation':record.get('classification_explanation',''),
            'classification_confidence':record['effective_classification_confidence'],
            'relevance_decision':record['effective_relevance_decision'],
            'relevance_reason':record.get('human_review',{}).get('reason',record['relevance_reason']),
            'review_status':record['review_status'],
            'included_in_metrics':str(summarize(matches)['reviewed_candidate_pages']==1).lower(),
            'duplicate_candidate':str(bool(record['near_duplicate_candidates'] or record['cross_source_duplicate_candidate'])).lower(),
            'privacy_status':'private_redacted_requires_review',
        })
    fields=['run_id','observation_id','source_id','source_url','query_ids','query_context','collected_at_utc',
            'title','evidence_excerpt','evidence_basis','page_fetch_status','evidence_truncated',
            'fetch_priority_reason','page_fetch_rank','information_categories','mentioned_information_categories',
            'claim_context','category_evidence_basis','category_label_origin','source_type','source_type_hint',
            'classification_explanation','classification_confidence','relevance_decision',
            'relevance_reason','review_status','included_in_metrics','duplicate_candidate','privacy_status']
    csv_directory=Path(root)/'outputs/csv'
    _publish_artifacts(csv_directory,{run_id+'.csv':_csv_text(fields,csv_rows)})
    evidence_count=sum(bool(row['evidence_excerpt']) for row in csv_rows)
    relevant_evidence_count=sum(bool(row['evidence_excerpt'] and row['information_categories']) and
                                (row['category_evidence_basis'] in {'description','title_and_description'} or row['category_label_origin']=='human_review') and
                                row['relevance_decision'] in {'candidate','needs_review'} for row in csv_rows)
    readiness='ready_for_review' if relevant_evidence_count else 'insufficient_relevant_evidence' if evidence_count else 'insufficient_evidence'
    failed_queries=[{'query_id':q['query_id'],'state':q['state'],'code':q['error_code'],
                     'diagnostics':q['report'].get('diagnostics',[])} for q in manifest['queries']
                    if q['state'] not in {'completed','no_results'}]
    capture_warnings=[{'query_id':q['query_id'],'diagnostics':q['report']['diagnostics']}
                      for q in manifest['queries'] if q['state']=='completed' and q['report'].get('diagnostics')]
    if not csv_rows:
        readiness='capture_failed' if failed_queries else 'no_search_results'
    return {'run_id':run_id,'status':manifest['status'],'output_directory':str(directory),
            'csv_file':str(csv_directory/(run_id+'.csv')),'csv_rows':len(csv_rows),
            'rows_with_excerpts':evidence_count,'page_fetch_attempts':manifest['page_fetch_attempts'],
            'rows_with_relevant_evidence':relevant_evidence_count,
            'data_readiness':readiness,'failed_queries':failed_queries,'capture_warnings':capture_warnings,**quality}

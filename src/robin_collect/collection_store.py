"""Durable structured observations plus a separate private source URL mapping."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from .observations import pseudonym, POLICY_VERSION, validate_outcome
from .taxonomy import SOURCE_TYPES, CONFIDENCE_LEVELS, validate_categories

SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS collection_meta (key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS collection_runs (
 run_id TEXT PRIMARY KEY, config_hash TEXT NOT NULL, entities_hash TEXT NOT NULL,
 started TEXT NOT NULL, finished TEXT, status TEXT NOT NULL, window_start TEXT NOT NULL,
 window_end TEXT NOT NULL, query_ids TEXT NOT NULL, limits_json TEXT NOT NULL,
 image TEXT NOT NULL, collector_version TEXT NOT NULL, policy_version TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS collection_queries (
 run_id TEXT NOT NULL REFERENCES collection_runs, query_id TEXT NOT NULL,
 state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, operation_deadline TEXT,
 original_query_pseudonym TEXT NOT NULL, refined_query_pseudonym TEXT NOT NULL,
 report_json TEXT, error_code TEXT, PRIMARY KEY(run_id,query_id)
);
CREATE TABLE IF NOT EXISTS private_query_provenance (
 run_id TEXT NOT NULL, query_id TEXT NOT NULL,
 query_text TEXT NOT NULL, query_family TEXT,
 PRIMARY KEY(run_id,query_id),
 FOREIGN KEY(run_id,query_id) REFERENCES collection_queries(run_id,query_id)
);
CREATE TABLE IF NOT EXISTS collection_attempts (
 run_id TEXT NOT NULL, query_id TEXT NOT NULL, attempt INTEGER NOT NULL,
 container_name TEXT NOT NULL UNIQUE, state TEXT NOT NULL, charged_at TEXT NOT NULL,
 finished_at TEXT, cleanup_confirmed INTEGER NOT NULL DEFAULT 0, report_json TEXT,
 PRIMARY KEY(run_id,query_id,attempt),
 FOREIGN KEY(run_id,query_id) REFERENCES collection_queries(run_id,query_id)
);
CREATE TABLE IF NOT EXISTS source_observations (
 observation_id TEXT PRIMARY KEY, source_id TEXT NOT NULL, content_id TEXT NOT NULL,
 safe_json TEXT NOT NULL, first_collected TEXT NOT NULL,last_collected TEXT NOT NULL,
 change_review TEXT NOT NULL DEFAULT 'none'
);
CREATE TABLE IF NOT EXISTS source_locations (
 source_id TEXT PRIMARY KEY, source_url TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS private_evidence (
 run_id TEXT NOT NULL REFERENCES collection_runs,
 observation_id TEXT NOT NULL REFERENCES source_observations,
 evidence_json TEXT NOT NULL,
 PRIMARY KEY(run_id,observation_id)
);
CREATE TABLE IF NOT EXISTS observation_matches (
 run_id TEXT NOT NULL, query_id TEXT NOT NULL, observation_id TEXT NOT NULL REFERENCES source_observations,
 collected_at TEXT NOT NULL, safe_json TEXT NOT NULL, PRIMARY KEY(run_id,query_id,observation_id),
 FOREIGN KEY(run_id,query_id) REFERENCES collection_queries(run_id,query_id)
);
CREATE TABLE IF NOT EXISTS collection_reviews (
 run_id TEXT NOT NULL REFERENCES collection_runs,
 observation_id TEXT NOT NULL REFERENCES source_observations,
 decision TEXT NOT NULL,reason TEXT NOT NULL,reviewer TEXT NOT NULL,reviewed_at TEXT NOT NULL,
 PRIMARY KEY(run_id,observation_id)
);
CREATE TABLE IF NOT EXISTS collection_review_events (
 event_id INTEGER PRIMARY KEY AUTOINCREMENT,
 run_id TEXT NOT NULL REFERENCES collection_runs,
 observation_id TEXT NOT NULL REFERENCES source_observations,
 decision TEXT NOT NULL,reason TEXT NOT NULL,reviewer TEXT NOT NULL,reviewed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS collection_health (
 run_id TEXT PRIMARY KEY REFERENCES collection_runs,
 status TEXT NOT NULL, code TEXT NOT NULL, exit_code INTEGER NOT NULL
);
"""


def utc():
    return datetime.now(timezone.utc).isoformat()


class CollectionStore:
    def __init__(self, path: Path, key):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        if 'reserved_pages' not in {row[1] for row in self.db.execute('PRAGMA table_info(collection_attempts)')}:
            self.db.execute('ALTER TABLE collection_attempts ADD COLUMN reserved_pages INTEGER NOT NULL DEFAULT 0')
        # Upgrade the initial milestone development database without losing matches.
        if 'safe_json' not in {row[1] for row in self.db.execute('PRAGMA table_info(observation_matches)')}:
            with self.db:
                self.db.execute('ALTER TABLE observation_matches ADD COLUMN safe_json TEXT')
                self.db.execute('UPDATE observation_matches SET safe_json=(SELECT safe_json FROM source_observations WHERE observation_id=observation_matches.observation_id)')
        for table in ('collection_reviews', 'collection_review_events'):
            columns={row[1] for row in self.db.execute('PRAGMA table_info('+table+')')}
            for name in ('information_categories_json','source_type','classification_confidence'):
                if name not in columns:
                    self.db.execute('ALTER TABLE '+table+' ADD COLUMN '+name+' TEXT')
        fingerprint = pseudonym(key, "key-check", "collection-store")
        try:
            self.db.execute('BEGIN IMMEDIATE')
            old = self.db.execute("SELECT value FROM collection_meta WHERE key='key_fingerprint'").fetchone()
            if old and old[0] != fingerprint:
                raise ValueError("Database HMAC key mismatch")
            self.db.execute("INSERT OR IGNORE INTO collection_meta(key,value) VALUES('key_fingerprint',?)", (fingerprint,))
            self.db.commit()
        except BaseException:
            self.db.rollback()
            self.db.close()
            raise
        self.key = key

    def close(self):
        self.db.close()

    def create_run(self, run_id, config_hash, entities_hash, start, end, queries, limits, image):
        with self.db:
            # Older feature branches may have additional columns with defaults.
            # Name only fields owned by this collector; preserve the existing schema.
            self.db.execute("INSERT INTO collection_runs(run_id,config_hash,entities_hash,started,finished,status,window_start,window_end,query_ids,limits_json,image,collector_version,policy_version) VALUES(?,?,?,?,NULL,'running',?,?,?,?,?,?,?)",
                (run_id, config_hash, entities_hash, utc(), start, end, json.dumps([q['id'] for q in queries]), json.dumps(limits), image, '0.3.0', POLICY_VERSION))
            for query in queries:
                qhash = pseudonym(self.key, 'query', query['text'])
                self.db.execute("INSERT INTO collection_queries(run_id,query_id,state,original_query_pseudonym,refined_query_pseudonym) VALUES(?,?,'pending',?,?)", (run_id, query['id'], qhash, qhash))
                # Freeze the selected search metadata once. Do not reconstruct
                # historical query text from the user's current registry.
                self.db.execute("INSERT INTO private_query_provenance(run_id,query_id,query_text,query_family) VALUES(?,?,?,?)",
                    (run_id, query['id'], query['text'], query.get('family')))

    def query_provenance(self, run_id):
        """Private CSV metadata; absent legacy snapshots remain unavailable."""
        return {row['query_id']: {'query_id': row['query_id'], 'text': row['query_text'],
                                  'family': row['query_family']}
                for row in self.db.execute(
                    'SELECT query_id,query_text,query_family FROM private_query_provenance WHERE run_id=?',
                    (run_id,))}

    def run(self, run_id):
        value = self.db.execute("SELECT * FROM collection_runs WHERE run_id=?", (run_id,)).fetchone()
        if value is None:
            raise ValueError("Unknown run")
        return dict(value)

    def query(self, run_id, query_id):
        return dict(self.db.execute("SELECT * FROM collection_queries WHERE run_id=? AND query_id=?", (run_id, query_id)).fetchone())

    def reserve(self, run_id, query_id, max_attempts, deadline, container_name):
        # A second process cannot reserve the same query or refund an uncertain attempt.
        try:
            self.db.execute("BEGIN IMMEDIATE")
            query = self.query(run_id, query_id)
            if query['state'] not in {'pending', 'retryable'} or query['attempts'] >= max_attempts:
                raise RuntimeError("Query cannot be dispatched")
            attempt = query['attempts'] + 1
            limits = json.loads(self.run(run_id)['limits_json'])
            batch_used = self.db.execute('SELECT COALESCE(SUM(reserved_pages),0) FROM collection_attempts WHERE run_id=?', (run_id,)).fetchone()[0]
            query_used = self.db.execute('SELECT COALESCE(SUM(reserved_pages),0) FROM collection_attempts WHERE run_id=? AND query_id=?', (run_id,query_id)).fetchone()[0]
            remaining_queries = self.db.execute("SELECT COUNT(*) FROM collection_queries WHERE run_id=? AND state IN ('pending','retryable','engines_unreachable')", (run_id,)).fetchone()[0]
            # Allocate fairly across the remaining queries; reserve before dispatch.
            available = max(0, limits['pages_per_batch'] - batch_used)
            fair_share = (available + max(1,remaining_queries) - 1) // max(1,remaining_queries)
            reserved = min(max(0,limits['pages_per_query']-query_used), available, fair_share)
            self.db.execute("INSERT INTO collection_attempts(run_id,query_id,attempt,container_name,state,charged_at,finished_at,cleanup_confirmed) VALUES(?,?,?,?,'in_flight',?,NULL,0)", (run_id, query_id, attempt, container_name, utc()))
            self.db.execute('UPDATE collection_attempts SET reserved_pages=? WHERE run_id=? AND query_id=? AND attempt=?', (reserved,run_id,query_id,attempt))
            self.db.execute("UPDATE collection_queries SET state='in_flight',attempts=?,operation_deadline=COALESCE(operation_deadline,?) WHERE run_id=? AND query_id=?", (attempt, deadline, run_id, query_id))
            self.db.commit()
            return attempt
        except BaseException:
            self.db.rollback()
            raise

    def inflight(self, run_id):
        return [dict(row) for row in self.db.execute("SELECT * FROM collection_attempts WHERE run_id=? AND (state='in_flight' OR cleanup_confirmed=0)", (run_id,))]

    def recover(self, run_id, query_id, attempt, cleanup):
        with self.db:
            self.db.execute("UPDATE collection_attempts SET state='uncertain',finished_at=?,cleanup_confirmed=? WHERE run_id=? AND query_id=? AND attempt=?", (utc(), int(cleanup), run_id, query_id, attempt))
            self.db.execute("UPDATE collection_queries SET state='uncertain',error_code='interrupted_attempt_not_refunded' WHERE run_id=? AND query_id=?", (run_id, query_id))

    def complete(self, run_id, query_id, attempt, outcome):
        cap=json.loads(self.run(run_id)['limits_json'])['results_per_query']
        outcome=validate_outcome(outcome,cap,query_id)
        reserved = self.db.execute('SELECT reserved_pages FROM collection_attempts WHERE run_id=? AND query_id=? AND attempt=?', (run_id,query_id,attempt)).fetchone()[0]
        if outcome.get('page_fetch_attempts',0) > reserved:
            raise ValueError('Page reservation exceeded')
        with self.db:
            query = self.query(run_id, query_id)
            if query['state'] != 'in_flight' or query['attempts'] != attempt:
                raise RuntimeError("Stale completion")
            cleanup = bool(outcome['cleanup_confirmed'])
            status = outcome['status'] if cleanup else 'uncertain'
            if status in {'completed', 'no_results'}:
                for item in outcome['observations']:
                    item = dict(item)
                    source_url = item.pop('source_url')
                    evidence = item.pop('private_evidence', None)
                    if pseudonym(self.key, 'source', source_url) != item['source_pseudonym']:
                        raise ValueError('Source URL does not match source identity')
                    self.db.execute('INSERT OR IGNORE INTO source_locations(source_id,source_url) VALUES(?,?)',
                        (item['source_pseudonym'], source_url))
                    prior = self.db.execute("SELECT 1 FROM source_observations WHERE source_id=? AND observation_id<>?", (item['source_pseudonym'], item['observation_id'])).fetchone()
                    if prior:
                        self.db.execute("UPDATE source_observations SET change_review='requires_review' WHERE source_id=?", (item['source_pseudonym'],))
                    safe = json.dumps(item, sort_keys=True)
                    self.db.execute("INSERT INTO source_observations(observation_id,source_id,content_id,safe_json,first_collected,last_collected,change_review) VALUES(?,?,?,?,?,?,?) ON CONFLICT(observation_id) DO UPDATE SET first_collected=MIN(source_observations.first_collected,excluded.first_collected),last_collected=MAX(source_observations.last_collected,excluded.last_collected)", (item['observation_id'], item['source_pseudonym'], item['content_pseudonym'], safe, item['collected_at_utc'], item['collected_at_utc'], 'requires_review' if prior else 'none'))
                    if evidence is not None:
                        self.db.execute('INSERT INTO private_evidence(run_id,observation_id,evidence_json) VALUES(?,?,?) ON CONFLICT(run_id,observation_id) DO UPDATE SET evidence_json=excluded.evidence_json', (run_id,item['observation_id'], json.dumps(evidence)))
                    self.db.execute("INSERT OR IGNORE INTO observation_matches(run_id,query_id,observation_id,collected_at,safe_json) VALUES(?,?,?,?,?)", (run_id, query_id, item['observation_id'], item['collected_at_utc'], safe))
            summary = {k:v for k,v in outcome.items() if k != 'observations'}
            self.db.execute("UPDATE collection_attempts SET state=?,finished_at=?,cleanup_confirmed=?,report_json=? WHERE run_id=? AND query_id=? AND attempt=?", (status, utc(), int(cleanup), json.dumps(summary), run_id, query_id, attempt))
            self.db.execute("UPDATE collection_queries SET state=?,report_json=?,error_code=? WHERE run_id=? AND query_id=?", (status, json.dumps(summary), outcome.get('code'), run_id, query_id))
            if cleanup and status in {'completed','no_results','engines_unreachable'}:
                # A validated, cleaned-up result gives an exact count. Uncertain
                # interruptions keep the full reservation and cannot refund work.
                self.db.execute('UPDATE collection_attempts SET reserved_pages=? WHERE run_id=? AND query_id=? AND attempt=?', (outcome.get('page_fetch_attempts',0),run_id,query_id,attempt))

    def page_budget(self, run_id, query_id, attempt):
        return self.db.execute('SELECT reserved_pages FROM collection_attempts WHERE run_id=? AND query_id=? AND attempt=?', (run_id,query_id,attempt)).fetchone()[0]

    def evidence(self, run_id):
        return {row['observation_id']: json.loads(row['evidence_json']) for row in self.db.execute(
            'SELECT * FROM private_evidence WHERE run_id=?', (run_id,))}

    def allow_retry(self, run_id, query_id):
        with self.db:
            self.db.execute("UPDATE collection_queries SET state='retryable' WHERE run_id=? AND query_id=? AND state='engines_unreachable'", (run_id, query_id))

    def finish(self, run_id):
        states = [row[0] for row in self.db.execute("SELECT state FROM collection_queries WHERE run_id=?", (run_id,))]
        status = 'completed' if all(s in {'completed','no_results'} for s in states) else 'needs_attention'
        with self.db:
            self.db.execute("UPDATE collection_runs SET status=?,finished=? WHERE run_id=?", (status, utc(), run_id))
        return status

    def observations(self, run_id):
        result=[]
        for row in self.db.execute("SELECT o.*,(SELECT safe_json FROM observation_matches m WHERE m.run_id=? AND m.observation_id=o.observation_id ORDER BY collected_at LIMIT 1) AS run_json FROM source_observations o WHERE EXISTS(SELECT 1 FROM observation_matches m WHERE m.run_id=? AND m.observation_id=o.observation_id) ORDER BY o.observation_id", (run_id,run_id)):
            item=json.loads(row['run_json'])
            item['collected_at_utc']=self.db.execute('SELECT MIN(collected_at) FROM observation_matches WHERE run_id=? AND observation_id=?',(run_id,item['observation_id'])).fetchone()[0]
            item['last_collected_in_run_at_utc']=self.db.execute('SELECT MAX(collected_at) FROM observation_matches WHERE run_id=? AND observation_id=?',(run_id,item['observation_id'])).fetchone()[0]
            item.update(first_collected_at_utc=row['first_collected'],last_collected_at_utc=row['last_collected'],change_review=row['change_review'])
            item['query_ids']=[x[0] for x in self.db.execute("SELECT DISTINCT query_id FROM observation_matches WHERE run_id=? AND observation_id=? ORDER BY query_id",(run_id,item['observation_id']))]
            item.pop('query_id',None)
            # Equal text across sources is a review grouping, never a merge.
            count=self.db.execute("SELECT COUNT(*) FROM source_observations WHERE content_id=?",(row['content_id'],)).fetchone()[0]
            item['cross_source_duplicate_candidate']=count>1
            tokens=set(item['similarity_tokens'])
            near=[]
            for other in self.db.execute('SELECT observation_id,safe_json FROM source_observations WHERE observation_id<>?',(item['observation_id'],)):
                candidate=set(json.loads(other['safe_json'])['similarity_tokens'])
                union=tokens|candidate
                if union and len(tokens&candidate)/len(union)>=0.8:near.append(other['observation_id'])
            item['near_duplicate_candidates']=sorted(near)
            item.pop('similarity_tokens')
            review=self.db.execute("SELECT * FROM collection_reviews WHERE run_id=? AND observation_id=?",(run_id,item['observation_id'])).fetchone()
            if review:
                item['human_review']=self._review_record(review)
                item['review_status']='reviewed_pending_release'
            item['effective_relevance_decision']=review['decision'] if review else item['relevance_decision']
            categories=review['information_categories_json'] if review else None
            item['effective_information_categories']=json.loads(categories) if categories is not None else item.get('information_categories',[])
            item['category_label_origin']='human_review' if categories is not None else 'automatic_hint' if item.get('information_categories') else 'unknown'
            item['effective_source_type']=(review['source_type'] if review else None) or item.get('source_type','unknown')
            item['effective_classification_confidence']=(review['classification_confidence'] if review else None) or 'unknown'
            item['review_history']=[self._review_record(event) for event in self.db.execute('SELECT * FROM collection_review_events WHERE run_id=? AND observation_id=? ORDER BY event_id',(run_id,item['observation_id']))]
            result.append(item)
        return result

    @staticmethod
    def _review_record(row):
        result=dict(row)
        value=result.pop('information_categories_json')
        result['information_categories']=json.loads(value) if value is not None else None
        return result

    def record_health(self, run_id, health):
        """Persist only finite diagnosis fields; never raw provider or Docker text."""
        statuses={'ready','degraded','ready_engines_unchecked','unavailable','starting','unknown'}
        codes={'robin_ui_unavailable','tor_socks_unavailable','tor_bootstrapping',
               'tor_bootstrap_unverified','mcp_unavailable','mcp_tools_missing','mcp_tor_unavailable',
               'local_checks_passed','engine_probe_incomplete','all_engines_unavailable',
               'some_engines_unavailable','all_checks_passed','timeout','command_unavailable',
               'command_failed','docker_engine_unavailable','docker_cli_unavailable','robin_container_not_running',
               'running_image_mismatch','diagnostic_configuration_or_response_invalid'}
        status=health.get('status')
        code=health.get('code')
        exit_code=health.get('exit_code')
        status=status if isinstance(status,str) and status in statuses else 'unknown'
        code=code if isinstance(code,str) and code in codes else 'diagnostic_unavailable'
        exit_code=exit_code if type(exit_code) is int and exit_code in {0,1} else 1
        with self.db:
            self.db.execute('INSERT INTO collection_health(run_id,status,code,exit_code) VALUES(?,?,?,?) ON CONFLICT(run_id) DO UPDATE SET status=excluded.status,code=excluded.code,exit_code=excluded.exit_code',(run_id,status,code,exit_code))

    def source_locations(self, run_id):
        """Only return locators associated with this run, including legacy gaps."""
        return [dict(row) for row in self.db.execute(
            'SELECT DISTINCT o.source_id,l.source_url FROM source_observations o '
            'JOIN observation_matches m ON m.observation_id=o.observation_id '
            'LEFT JOIN source_locations l ON l.source_id=o.source_id WHERE m.run_id=? '
            'ORDER BY o.source_id', (run_id,))]

    def manifest(self, run_id):
        result=self.run(run_id)
        result['query_ids']=json.loads(result['query_ids'])
        result['limits']=json.loads(result.pop('limits_json'))
        result['queries']=[dict(row) for row in self.db.execute("SELECT * FROM collection_queries WHERE run_id=? ORDER BY query_id",(run_id,))]
        for query in result['queries']:
            query['report']=json.loads(query.pop('report_json') or '{}')
        result['attempts']=[dict(row) for row in self.db.execute("SELECT * FROM collection_attempts WHERE run_id=? ORDER BY query_id,attempt",(run_id,))]
        for attempt in result['attempts']:attempt['report']=json.loads(attempt.pop('report_json') or '{}')
        result['page_fetch_attempts']=sum(a['report'].get('page_fetch_attempts',0) for a in result['attempts'])
        result['page_attempts_charged']=sum(a['reserved_pages'] for a in result['attempts'])
        result['raw_content_persisted']=False
        result['source_urls_persisted']=any(row['source_url'] is not None for row in self.source_locations(run_id))
        health=self.db.execute('SELECT status,code,exit_code FROM collection_health WHERE run_id=?',(run_id,)).fetchone()
        result['health']=dict(health) if health else None
        result['record_count']=len(self.observations(run_id))
        result['dataset_approval']='not_approved'
        return result

    def review(self, observation_id, decision, reason, reviewer, run_id, *, information_categories=None, source_type=None, classification_confidence=None):
        if decision not in {'candidate','rejected','needs_review'} or reason not in {'insufficient_context','unrelated','generic_advertising','out_of_date','disallowed_content','requires_source_review','consistent_with_scope','service_offer_not_data','support_or_setup_not_exposure'}:
            raise ValueError("Unsupported review decision/reason")
        if not reviewer.isascii() or not reviewer.replace('-','').replace('_','').isalnum() or len(reviewer)>40:
            raise ValueError("Use an opaque reviewer ID")
        if not self.db.execute('SELECT 1 FROM observation_matches WHERE run_id=? AND observation_id=?',(run_id,observation_id)).fetchone():
            raise ValueError('Observation is not part of this run')
        if information_categories is not None:
            information_categories=validate_categories(information_categories)
        if source_type is not None and source_type not in SOURCE_TYPES:
            raise ValueError('Unsupported source type')
        if classification_confidence is not None and classification_confidence not in CONFIDENCE_LEVELS:
            raise ValueError('Unsupported classification confidence')
        with self.db:
            previous=self.db.execute('SELECT * FROM collection_reviews WHERE run_id=? AND observation_id=?',(run_id,observation_id)).fetchone()
            categories=json.dumps(information_categories) if information_categories is not None else previous['information_categories_json'] if previous else None
            source_type=source_type if source_type is not None else previous['source_type'] if previous else None
            classification_confidence=classification_confidence if classification_confidence is not None else previous['classification_confidence'] if previous else None
            stamp=utc()
            values=(run_id,observation_id,decision,reason,reviewer,stamp,categories,source_type,classification_confidence)
            self.db.execute('INSERT INTO collection_review_events(run_id,observation_id,decision,reason,reviewer,reviewed_at,information_categories_json,source_type,classification_confidence) VALUES(?,?,?,?,?,?,?,?,?)',values)
            self.db.execute('INSERT INTO collection_reviews(run_id,observation_id,decision,reason,reviewer,reviewed_at,information_categories_json,source_type,classification_confidence) VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(run_id,observation_id) DO UPDATE SET decision=excluded.decision,reason=excluded.reason,reviewer=excluded.reviewer,reviewed_at=excluded.reviewed_at,information_categories_json=excluded.information_categories_json,source_type=excluded.source_type,classification_confidence=excluded.classification_confidence',values)

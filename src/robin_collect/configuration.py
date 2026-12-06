"""Explicit query selection and bounded collection windows; no network calls."""
from datetime import datetime, timedelta, timezone
import json
import os
import re
from pathlib import Path
import tempfile

from .errors import CollectionError, diagnostic
from .limits import load_policy, PolicyError


def query_catalog(root):
    path = Path(root) / 'config/queries.json'
    try:
        load_policy(path)
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError, KeyError, TypeError):
        raise CollectionError('invalid_policy') from None
    return [{key: query.get(key, 'unknown') for key in
             ('id', 'text', 'family', 'category', 'enabled')} for query in data['queries']]


def configure(root, families=(), query_ids=(), hours=1, *, now=None, dry_run=False, study=False):
    """Replace enabled selection explicitly; do not silently enable the full registry."""
    if study and (families or query_ids):
        raise CollectionError('invalid_query')
    if not study and not families and not query_ids:
        raise CollectionError('invalid_query')
    path = Path(root) / 'config/queries.json'
    catalog = query_catalog(root)
    if study:
        from .taxonomy import INFORMATION_CATEGORIES
        # Freeze one registered query per category rather than running all 51.
        if set(INFORMATION_CATEGORIES)-{q['family'] for q in catalog}:
            raise CollectionError('invalid_query')
        query_ids = [next(q['id'] for q in catalog if q['family']==family) for family in INFORMATION_CATEGORIES]
    families, query_ids = set(families), set(query_ids)
    if families - {q['family'] for q in catalog} or query_ids - {q['id'] for q in catalog}:
        raise CollectionError('invalid_query')
    data = json.loads(path.read_text(encoding='utf-8'))
    if study:
        data['limits'].update(pages_per_batch=120, timeout_seconds=420)
    if isinstance(hours, bool) or not isinstance(hours, (int, float)) or not 0 < hours <= 24 * data['scope']['collection_dates']['window_days']:
        raise CollectionError('invalid_policy')
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise CollectionError('invalid_policy')
    start = now.astimezone(timezone.utc)
    end = start + timedelta(hours=hours)
    for query in data['queries']:
        query['enabled'] = query['id'] in query_ids or query.get('family', 'unknown') in families
        if query['enabled'] and (len(query['text'].split()) > 5 or re.search(r'\b(?:AND|OR|NOT)\b', query['text'])):
            raise CollectionError('invalid_query')
    if not any(query['enabled'] for query in data['queries']):
        raise CollectionError('invalid_query')
    data['scope']['collection_dates'].update(start_date_utc=start.isoformat(), end_date_utc=end.isoformat())
    # Validate the complete proposed policy before replacing the existing file.
    descriptor, name = tempfile.mkstemp(prefix='.queries-', suffix='.json', dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
            json.dump(data, stream, indent=2)
            stream.write('\n')
        policy = load_policy(temporary)
        if not dry_run:
            temporary.replace(path)
        return {'status': 'planned' if dry_run else 'configured',
                'query_ids': sorted(policy.enabled_ids), 'start_date_utc': start.isoformat(),
                'end_date_utc': end.isoformat(), 'network_activity': False,
                'page_fetch_budget': policy.limits.pages_per_batch,
                'next_step': 'Run doctor, then run with a new --run-id. Configuration alone does not start searches.'}
    except PolicyError:
        raise CollectionError('invalid_policy') from None
    finally:
        temporary.unlink(missing_ok=True)


def config_diagnostics(root, pilot=False):
    try:
        from .collection import plan
        result = plan(Path(root), pilot)
        blockers = result['main_registry_blockers']
        if pilot:
            blockers = [code for code in blockers if code not in {'no_enabled_queries', 'collection_dates_unset'}]
        return {'status': 'ready' if not blockers else 'blocked',
                'mode': result['mode'], 'query_ids': result['query_ids'],
                'blockers': [diagnostic(code) for code in blockers], 'network_activity': False}
    except CollectionError as error:
        return {'status': 'blocked', 'blockers': [diagnostic(error.code)], 'network_activity': False}
    except (OSError, ValueError, KeyError, TypeError):
        return {'status': 'blocked', 'blockers': [diagnostic('invalid_policy')], 'network_activity': False}

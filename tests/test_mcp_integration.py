"""Production capture over real MCP stdio, with deterministic offline sources.

Install mcp==1.30.0 and requests[socks] to run these tests. Only the source search
and HTTP response are fixtures; the MCP client/server, worker thread, generated
code, temporary module injection, validation, persistence and CSV export are real.
"""
import ast
import csv
from datetime import datetime, timedelta, timezone
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from robin_collect.collection import collect
from robin_collect.observations import validate_outcome


ROOT = Path(__file__).resolve().parents[1]
HAS_MCP = importlib.util.find_spec('mcp') is not None and importlib.util.find_spec('requests') is not None
KEY = 'synthetic-mcp-test-key-not-a-real-credential'
URL = 'http://' + 'a' * 56 + '.onion/listing'

SEARCH_SOURCE = '''
import requests
def get_tor_session():
    return requests.Session()
def get_search_results_detailed(query, max_workers):
    return FIXTURE
'''

# The upstream pinned robin_search uses anyio.to_thread.run_sync(search_fn).
# Preserve that execution model instead of calling the wrapper on the main thread.
SERVER_SOURCE = '''
import anyio
import functools
import requests
from mcp.server.fastmcp import FastMCP

class Response:
    status_code = 200
    headers = {'Content-Type': 'text/html; charset=utf-8'}
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def iter_content(self, chunk_size):
        yield b'<article><p>Selling email addresses and passwords.</p><p>Contact alice@example.invalid.</p></article>'

def offline_get(self, url, **kwargs):
    assert url.startswith('http://' + 'a' * 56 + '.onion/')
    assert kwargs['allow_redirects'] is False
    assert self.proxies['http'] == 'socks5h://127.0.0.1:9050'
    return Response()
requests.Session.get = offline_get

def build_server(search_fn):
    server = FastMCP('offline-robin-fixture')
    @server.tool()
    async def robin_health() -> str:
        return 'status: ok'
    @server.tool()
    async def robin_search(query: str, max_results: int = 20, threads: int = 4,
                           preset: str = '', user_chose: bool = False) -> str:
        result = await anyio.to_thread.run_sync(functools.partial(search_fn, query, threads))
        count = len(result['results'][:max_results])
        return 'status: ok\\n{} results for fixture'.format(count)
    return server
'''


@unittest.skipUnless(HAS_MCP and os.name == 'posix', 'Requires pinned MCP runtime and POSIX container watchdog')
class RealMCPIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.config = json.loads((ROOT / 'config/queries.json').read_text())
        now = datetime.now(timezone.utc)
        self.config['scope']['collection_dates'].update(
            start_date_utc=(now - timedelta(minutes=1)).isoformat(),
            end_date_utc=(now + timedelta(hours=1)).isoformat())
        self.config['queries'] = [{**self.config['queries'][0], 'enabled': True}]

    def run_capture(self, titles, *, failure=None):
        rows = [{'title': title, 'link': URL + str(i)} for i, title in enumerate(titles)]
        counts = dict(engines_queried=1, engines_answered=1, engines_empty=0, engines_failed=0,
                      results_raw=len(rows), results_after_dedup=len(rows), results_kept=len(rows), results_dropped_abuse=0)
        fixture = {'results': rows, 'stats': counts}
        source = SEARCH_SOURCE
        if failure == 'worker':
            source = source.replace('return FIXTURE', "raise ValueError('synthetic-secret-message alice@example.invalid')")
        if failure == 'bootstrap':
            source = "raise ImportError('synthetic-secret-message alice@example.invalid')\n" + source
        (self.directory / 'search.py').write_text('FIXTURE = ' + repr(fixture) + '\n' + source)
        (self.directory / 'mcp_server.py').write_text(SERVER_SOURCE)
        payload = (ROOT / 'deploy/collect_probe.py').read_text()
        # Use the production probe's injection allowlist, so added shared helpers
        # must be exercised here as well as in the Docker transport.
        allowed = next(ast.literal_eval(node.comparators[0]) for node in ast.walk(ast.parse(payload))
                       if isinstance(node, ast.Compare) and isinstance(node.left, ast.Name)
                       and node.left.id == 'filename' and isinstance(node.ops[0], ast.NotIn))
        pilot = (ROOT / 'deploy/pilot_probe.py').read_text()
        aggregate = next(node for node in ast.parse(pilot).body if isinstance(node, ast.FunctionDef) and node.name == 'aggregate')
        request = {
            'config': self.config, 'key': KEY, 'entities': {}, 'query_id': 'q001',
            'operation_deadline_utc': (datetime.now(timezone.utc) + timedelta(seconds=45)).isoformat(),
            'page_fetch_budget': len(rows), 'pilot_source': pilot,
            'aggregate_source': ast.get_source_segment(pilot, aggregate),
            'modules': {name: (ROOT / 'src/robin_collect' / name).read_text() for name in allowed},
        }
        result = subprocess.run([sys.executable, '-c', payload], input=json.dumps(request),
                                cwd=self.directory, capture_output=True, text=True, timeout=50)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(KEY, result.stdout + result.stderr)
        self.assertNotIn('synthetic-secret-message', result.stdout + result.stderr)
        outcome = json.loads(result.stdout)
        self.assertEqual(outcome['status'], 'failed' if failure else 'completed', outcome)
        outcome['cleanup_confirmed'] = True
        return validate_outcome(outcome, self.config['limits']['results_per_query'], 'q001')

    def test_real_mcp_capture_produces_csv_rows_with_evidence(self):
        outcome = self.run_capture(['First listing', 'Second listing'])
        self.assertEqual(outcome['page_fetch_attempts'], 2)
        self.assertEqual(len(outcome['observations']), 2)
        (self.directory / 'config').mkdir()
        (self.directory / 'config/queries.json').write_text(json.dumps(self.config))
        (self.directory / 'deploy').mkdir()
        (self.directory / 'deploy/robin.lock.json').write_text((ROOT / 'deploy/robin.lock.json').read_text())
        # Preserve the synthetic key used by the real capture when persisting.
        from robin_collect.collection import prepare
        key_path = prepare(self.directory) / 'hmac.key'
        key_path.write_text(KEY)
        class CapturedCollector:
            def health(self): return {'exit_code': 0}
            def cleanup(self, name): return True
            def collect(self, query, context): return outcome
        report = collect(self.directory, 'real-mcp-fixture', collector=CapturedCollector())
        with Path(report['csv_file']).open(newline='') as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 2)
        self.assertTrue(all('Selling email addresses' in row['evidence_excerpt'] for row in rows))
        self.assertTrue(all(row['information_categories'] == 'emails;passwords' for row in rows))
        self.assertTrue(all(row['page_fetch_status'] == 'fetched' for row in rows))
        self.assertTrue(all(row['category_label_origin'] == 'automatic_hint' for row in rows))
        self.assertNotIn('alice@example.invalid', Path(report['csv_file']).read_text())

    def test_real_mcp_capture_accepts_encoded_and_truncated_titles(self):
        outcome = self.run_capture(['A &amp;lt;b&amp;gt; listing', 'word ' * 100])
        self.assertEqual(len(outcome['observations']), 2)
        self.assertTrue(all(row['private_evidence']['title'] for row in outcome['observations']))

    def test_real_mcp_malformed_title_does_not_erase_valid_results(self):
        outcome = self.run_capture(['Valid listing', None])
        self.assertEqual(len(outcome['observations']), 1)
        self.assertEqual(outcome['invalid_locator_count'], 1)
        self.assertEqual(outcome['page_fetch_attempts'], 1)

    def test_real_mcp_worker_failure_retains_safe_diagnostics(self):
        outcome = self.run_capture(['Listing'], failure='worker')
        self.assertEqual(outcome['code'], 'capture_failed')
        self.assertIsNone(outcome['returned_count'])
        self.assertEqual(outcome['observations'], [])
        self.assertIn('ValueError', {item['exception_type'] for item in outcome['diagnostics']})

    def test_real_mcp_server_import_failure_retains_safe_diagnostics(self):
        outcome = self.run_capture(['Listing'], failure='bootstrap')
        self.assertEqual(outcome['code'], 'capture_failed')
        self.assertIn('ImportError', {item['exception_type'] for item in outcome['diagnostics']})

from contextlib import redirect_stdout
import io
import json
import unittest
from unittest.mock import patch

from robin_collect.diagnostics import safe_diagnostics, validate_diagnostics
from robin_collect.collection import collect
from robin_collect.observations import validate_outcome
import test_collection as fixtures
from test_configuration import cli


class DiagnosticTests(unittest.TestCase):
    def test_nested_errors_retain_type_and_locations_without_values(self):
        sensitive = 'token=synthetic-private-key https://private-source.invalid Alice'
        try:
            raise ValueError(sensitive)
        except ValueError as error:
            group = ExceptionGroup(sensitive, [error, ExceptionGroup(sensitive, [TypeError(sensitive)])])
        result = safe_diagnostics(group, 'outcome_validation')
        self.assertEqual([item['exception_type'] for item in result], ['ValueError', 'TypeError'])
        self.assertTrue(result[0]['frames'])
        self.assertNotIn('synthetic-private-key', json.dumps(result))
        self.assertNotIn('private-source', json.dumps(result))
        validate_diagnostics(result)
        outcome=validate_outcome({'status':'failed','code':'capture_failed','returned_count':None,
                                 'observations':[],'diagnostics':result},20,'q001')
        self.assertEqual(outcome['diagnostics'],result)

    def test_unknown_filenames_and_types_cannot_smuggle_text(self):
        namespace={}
        exec(compile('def fail():\n raise ValueError("private")','/secret-user/private-identifiers.py','exec'),namespace)
        try:namespace['fail']()
        except ValueError as error:result=safe_diagnostics(error,'transport')
        self.assertNotIn('secret-user',json.dumps(result))
        self.assertNotIn('private-identifiers',json.dumps(result))
        self.assertEqual(result[0]['frames'][-1]['file'],'external.py')
        arbitrary=type('SensitiveIdentifier',(Exception,),{})('secret')
        self.assertEqual(safe_diagnostics(arbitrary,'transport')[0]['exception_type'],'OtherError')

    def test_invalid_diagnostics_rejected_at_transport_boundary(self):
        valid={'stage':'transport','exception_type':'ValueError','frames':[]}
        for item in [{**valid,'message':'secret'}, {**valid,'exception_type':'secret'},
                     {**valid,'stage':[]}, {**valid,'frames':[{'file':'/private/key','line':1}]},
                     {**valid,'frames':[{'file':'evidence.py','line':True}]}]:
            with self.subTest(item=item), self.assertRaises(ValueError):validate_diagnostics([item])
        self.assertEqual(len(safe_diagnostics(ExceptionGroup('secret',[ValueError('secret') for _ in range(20)]),'transport')),8)


class FailureReportingTests(unittest.TestCase):
    setUp=fixtures.CollectionTests.setUp
    tearDown=fixtures.CollectionTests.tearDown
    write_config=fixtures.CollectionTests.write_config
    store=fixtures.CollectionTests.store

    def test_host_contract_failure_is_reported_in_cli_not_as_empty_search(self):
        class InvalidCollector(fixtures.FakeCollector):
            def collect(self,query,context):
                result=super().collect(query,context)
                result['observations'][0]['title_sanitized']='private source title token=secret'
                return result
        result=collect(self.root,'invalid-capture',collector=InvalidCollector())
        self.assertEqual(result['status'],'needs_attention')
        self.assertEqual(result['data_readiness'],'capture_failed')
        self.assertEqual(result['csv_rows'],0)
        failure=result['failed_queries'][0]
        self.assertEqual(failure['code'],'capture_failed')
        self.assertEqual(failure['diagnostics'][0]['exception_type'],'ValueError')
        self.assertEqual(failure['diagnostics'][0]['stage'],'store_completion')
        self.assertIn('observations.py',{f['file'] for f in failure['diagnostics'][0]['frames']})
        output=io.StringIO()
        with patch.object(cli,'ROOT',self.root), patch('robin_collect.collection.collect',return_value=result), redirect_stdout(output):
            code=cli.main(['run','--pilot','--run-id','invalid-capture'])
        self.assertEqual(code,1)
        self.assertEqual(json.loads(output.getvalue())['failed_queries'],result['failed_queries'])
        self.assertNotIn('private source',output.getvalue())
        self.assertNotIn('token=secret',output.getvalue())

    def test_empty_success_remains_distinct_from_failed_capture(self):
        class EmptyCollector(fixtures.FakeCollector):
            def collect(self,query,context):
                return {'status':'no_results','returned_count':0,'observations':[],
                        'coverage':fixtures.coverage(answered=0,empty=1,results=0),'cleanup_confirmed':True}
        result=collect(self.root,'empty-search',collector=EmptyCollector())
        self.assertEqual(result['status'],'completed')
        self.assertEqual(result['data_readiness'],'no_search_results')
        self.assertEqual(result['failed_queries'],[])

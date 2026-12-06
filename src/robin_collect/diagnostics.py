"""Finite diagnostics: exception types and code locations, never source values."""
from pathlib import PurePath

STAGES = {'bootstrap', 'mcp_initialize', 'mcp_search', 'search_aggregate',
          'evidence_capture', 'transport', 'transport_decode', 'outcome_validation',
          'collector_result', 'store_completion', 'container_capture'}
ERROR_TYPES = {'TimeoutError', 'ValueError', 'TypeError', 'KeyError', 'AttributeError',
               'ModuleNotFoundError', 'ImportError', 'SyntaxError', 'RuntimeError',
               'ConnectionError', 'EndOfStream', 'ClosedResourceError',
               'BrokenResourceError', 'McpError', 'ExceptionGroup', 'BaseExceptionGroup',
               'CancelledError', 'JSONDecodeError', 'CalledProcessError',
               'FileNotFoundError', 'IndexError', 'OperationalError', 'OtherError'}
FILES = {'collect_probe.py', 'pilot_probe.py', 'observations.py', 'evidence.py',
         'collection.py', 'collection_store.py', 'live_adapter.py', 'adapters.py',
         'limits.py', 'normalize.py', 'sanitize.py', 'taxonomy.py', 'diagnostics.py',
         'mcp_server.py', 'search.py', 'session.py', 'server.py', '__init__.py',
         'generated_capture.py', '<string>', 'external.py'}


def safe_diagnostics(error, stage):
    """Flatten capped ExceptionGroup leaves without formatting exceptions."""
    stage = stage if stage in STAGES else 'container_capture'
    results = []

    def visit(exc, depth=0):
        if len(results) >= 8:
            return
        children = getattr(exc, 'exceptions', ())
        if isinstance(children, (tuple, list)) and children and depth < 4:
            for child in children:
                visit(child, depth+1)
            return
        name = type(exc).__name__
        frames = []
        trace = exc.__traceback__
        while trace is not None:
            name_on_disk = PurePath(trace.tb_frame.f_code.co_filename).name
            frames.append({'file': name_on_disk if name_on_disk in FILES else 'external.py',
                           'line': max(1, min(trace.tb_lineno, 1_000_000))})
            trace = trace.tb_next
        results.append({'stage': stage, 'exception_type': name if name in ERROR_TYPES else 'OtherError',
                        'frames': frames[-8:]})

    visit(error)
    return results


def validate_diagnostics(value):
    if not isinstance(value, list) or len(value) > 8:
        raise ValueError('Invalid diagnostics')
    for item in value:
        if not isinstance(item, dict) or set(item) != {'stage', 'exception_type', 'frames'}:
            raise ValueError('Invalid diagnostic fields')
        if not isinstance(item['stage'], str) or item['stage'] not in STAGES:
            raise ValueError('Invalid diagnostic stage')
        if not isinstance(item['exception_type'], str) or item['exception_type'] not in ERROR_TYPES:
            raise ValueError('Invalid diagnostic type')
        if not isinstance(item['frames'], list) or len(item['frames']) > 8:
            raise ValueError('Invalid diagnostic frames')
        for frame in item['frames']:
            if not isinstance(frame, dict) or set(frame) != {'file', 'line'}:
                raise ValueError('Invalid diagnostic frame')
            if not isinstance(frame['file'], str) or frame['file'] not in FILES:
                raise ValueError('Invalid diagnostic file')
            if type(frame['line']) is not int or not 1 <= frame['line'] <= 1_000_000:
                raise ValueError('Invalid diagnostic line')
    return value

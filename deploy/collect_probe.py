"""MCP observation capture: sanitize in the disposable container before output."""
import asyncio
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import sys
import tempfile
import time


def is_timeout(error):
    return isinstance(error, TimeoutError) or any(is_timeout(child) for child in getattr(error, 'exceptions', ()))


def evidence_aggregate_source(request, query, policy, key_path, entities_path, stats_path, deadline_path):
    aggregate_source = request["aggregate_source"]
    aggregate_source += "\nbase_aggregate=aggregate\n"
    aggregate_source += "from robin_collect.evidence import capture_with_evidence\n"
    aggregate_source += "def aggregate(outcome,cap):\n"
    aggregate_source += " result=base_aggregate(outcome,cap)\n"
    aggregate_source += " def checkpoint(fields):\n  result.update(fields)\n  target=Path(" + repr(str(stats_path)) + ")\n  temporary=target.with_suffix('.pending')\n  temporary.write_text(json.dumps(result))\n  temporary.replace(target)\n"
    aggregate_source += " capture_with_evidence(outcome['results'][:cap]," + repr(query['id']) + ",Path(" + repr(str(key_path)) + ").read_text()," + repr(policy.start.isoformat()) + ",json.loads(Path(" + repr(str(entities_path)) + ").read_text())," + str(request['config']['scope']['collection_dates']['publication_lookback_days']) + "," + repr(request['config']['limits']) + "," + repr(request.get('page_fetch_budget',0)) + ",float(Path(" + repr(str(deadline_path)) + ").read_text()),checkpoint)\n"
    aggregate_source += " return result\n"
    return aggregate_source


async def run(request):
    helpers = {"__name__": "collection_helpers"}
    exec(compile(request["pilot_source"], "pilot_probe.py", "exec"), helpers)
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        package = directory / "robin_collect"
        package.mkdir()
        for filename, source in request["modules"].items():
            if filename not in {"__init__.py","normalize.py","sanitize.py","observations.py","limits.py","taxonomy.py","evidence.py","diagnostics.py","relevance.py"}:
                raise ValueError("Unexpected module")
            (package / filename).write_text(source)
        sys.path.insert(0, str(directory))
        from robin_collect.diagnostics import safe_diagnostics, validate_diagnostics
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        from robin_collect.limits import load_policy, LimitedExecutor
        config_path = directory / "config.json"
        config_path.write_text(json.dumps(request["config"]))
        key_path, entities_path = directory / "key", directory / "entities.json"
        descriptor = os.open(key_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(descriptor, "w") as stream:
            stream.write(request["key"])
        entities_path.write_text(json.dumps(request["entities"]))
        request["key"] = None
        policy = load_policy(config_path)
        query = next(q for q in request["config"]["queries"] if q["id"] == request["query_id"])
        deadline_path, stats_path = directory / "deadline", directory / "stats.json"
        diagnostics_path = directory / 'diagnostics.json'
        aggregate_source = evidence_aggregate_source(request, query, policy, key_path, entities_path, stats_path, deadline_path)
        code = helpers['server_source'](stats_path, policy.limits.results_per_query, aggregate_source, deadline_path,
            engine_timeout=(policy.limits.engine_connect_timeout_seconds, policy.limits.engine_read_timeout_seconds),
            diagnostics_path=diagnostics_path)
        # Catch server bootstrap errors too. Worker errors are recorded by observed()
        # before FastMCP converts them into a tool error. Never retain raw stderr.
        code = ("import json\nfrom pathlib import Path\nfrom robin_collect.diagnostics import safe_diagnostics\n"
                "try:\n exec(compile(" + repr(code) + ",'generated_capture.py','exec'))\n"
                "except BaseException as error:\n"
                " target=Path(" + repr(str(diagnostics_path)) + ")\n"
                " if not target.exists(): target.write_text(json.dumps(safe_diagnostics(error,'bootstrap')))\n"
                " raise\n")
        params = StdioServerParameters(command=sys.executable,args=["-c",code],env={**os.environ,"PYTHONPATH":str(directory)})
        stage='mcp_initialize'
        try:
            with open(os.devnull, "w") as errors:
                async with stdio_client(params, errlog=errors) as (reader,writer):
                    async with ClientSession(reader,writer,read_timeout_seconds=timedelta(seconds=policy.limits.timeout_seconds + 5)) as session:
                        await session.initialize()
                        tools=await session.list_tools()
                        if not {'robin_search','robin_health'} <= {t.name for t in tools.tools}:
                            raise RuntimeError("Required MCP tools unavailable")
                        captured=None
                        status=None
                        async def callback(remaining):
                            nonlocal captured,status,stage
                            operation_end=datetime.fromisoformat(request['operation_deadline_utc'])
                            remaining=min(remaining,(operation_end-datetime.now(timezone.utc)).total_seconds())
                            if remaining<=0:raise TimeoutError()
                            deadline_path.write_text(str(time.monotonic()+remaining))
                            stage='mcp_search'
                            try:
                                response=await session.call_tool('robin_search',{'query':query['text'],**policy.search_parameters(),'preset':'threat_intel','user_chose':True})
                            except BaseException as error:
                                # The server watchdog can end a slow enrichment pass.
                                # Its atomic checkpoint already contains the search results.
                                if stats_path.exists():
                                    captured=json.loads(stats_path.read_text())
                                    if captured.get('observations'):
                                        captured['diagnostics']=validate_diagnostics(json.loads(diagnostics_path.read_text())) if diagnostics_path.exists() else safe_diagnostics(error,'mcp_search')
                                        status='completed'
                                        return [{'id':str(i)} for i in range(captured['returned_count'])]
                                if datetime.now(timezone.utc)>=operation_end:raise TimeoutError() from None
                                raise
                            if response.isError:raise RuntimeError("MCP search refused")
                            text='\n'.join(b.text for b in response.content if b.type=='text')
                            captured=json.loads(stats_path.read_text())
                            status=helpers['search_status'](text,captured)
                            return [{'id':str(i)} for i in range(captured['returned_count'])]
                        await LimitedExecutor(policy).search(query['id'],callback)
                        if captured['returned_count'] and not captured['observations']:
                            return {**captured,'status':'failed','code':'all_locators_invalid','observations':[]}
                        return {**captured,'status':status,'model_calls':0}
        except Exception as error:
            diagnostics=validate_diagnostics(json.loads(diagnostics_path.read_text())) if diagnostics_path.exists() else safe_diagnostics(error,stage)
            # Teardown may also fail after the server deadline. Preserve the
            # atomically checkpointed, already-redacted records in that case.
            if stats_path.exists():
                saved = json.loads(stats_path.read_text())
                if saved.get('observations'):
                    return {**saved, 'status': 'completed', 'model_calls': 0,'diagnostics':diagnostics}
            return {'status':'timed_out' if is_timeout(error) else 'failed',
                    'code':'operation_deadline' if is_timeout(error) else 'capture_failed','returned_count':None,'observations':[],
                    'diagnostics':diagnostics}



if __name__=='__main__':
    try:
        result=asyncio.run(run(json.load(sys.stdin)))
    except BaseException as error:
        try:
            from robin_collect.diagnostics import safe_diagnostics
            diagnostics=safe_diagnostics(error,'container_capture')
        except ImportError:
            diagnostics=[{'stage':'bootstrap','exception_type':'OtherError','frames':[]}]
        result={'status':'timed_out' if is_timeout(error) else 'failed','code':'operation_deadline' if is_timeout(error) else 'capture_failed','returned_count':None,'observations':[], 'diagnostics':diagnostics}
    print(json.dumps(result))

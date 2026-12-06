"""Disposable-container single-query MCP pilot; emits aggregate metadata only."""
import asyncio
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import types


def aggregate(outcome, cap):
    rows = outcome["results"][:cap]
    # Bad source entries are counted/excluded by capture, not allowed to crash
    # the entire query while computing availability counters.
    def text_value(row, key):
        value = row.get(key, '') if isinstance(row, dict) else ''
        return value if isinstance(value, str) else ''
    stats = outcome["stats"]
    names = ["engines_queried", "engines_answered", "engines_empty", "engines_failed",
             "results_raw", "results_after_dedup", "results_kept", "results_dropped_abuse"]
    counts = {name: stats[name] for name in names}
    if any(type(value) is not int or value < 0 for value in counts.values()):
        raise ValueError("Invalid coverage counters")
    if counts["engines_answered"] + counts["engines_empty"] + counts["engines_failed"] != counts["engines_queried"]:
        raise ValueError("Inconsistent engine coverage")
    return {"coverage": counts, "returned_count": len(rows),
            "title_available_count": sum(bool(text_value(row, 'title')) for row in rows),
            "url_available_count": sum(bool(text_value(row, 'link')) for row in rows),
            "snippet_available_count": 0,
            "titles_exceeding_robin_character_cap": sum(len(text_value(row, 'title')) > 200 for row in rows),
            "urls_exceeding_robin_character_cap": sum(len(text_value(row, 'link')) > 500 for row in rows),
            "result_cap_applied": len(outcome["results"]) > cap}


def search_status(text, stats):
    status = text.split("\n", 1)[0]
    if status not in {"status: ok", "status: no_results", "status: engines_unreachable"}:
        raise ValueError("Unexpected search response")
    if status == "status: ok":
        match = re.match(r"status: ok\n(\d+) results", text)
        if not match or int(match.group(1)) != stats["returned_count"] or stats["returned_count"] < 1:
            raise ValueError("MCP returned count does not match adapter coverage")
        return "completed"
    if stats["returned_count"] != 0:
        raise ValueError("Empty status with nonempty results")
    answered = stats["coverage"]["engines_answered"] + stats["coverage"]["engines_empty"]
    if status == "status: no_results" and answered > 0:
        return "no_results"
    if status == "status: engines_unreachable" and answered == 0:
        return "engines_unreachable"
    raise ValueError("Search status and coverage disagree")


def server_source(stats_path, cap, aggregate_source, deadline_path=None, *, engine_timeout=(20, 30), diagnostics_path=None):
    if (not isinstance(engine_timeout, (tuple, list)) or len(engine_timeout) != 2
            or any(type(value) is not int or not 1 <= value <= 90 for value in engine_timeout)):
        raise ValueError("Invalid engine timeout")
    deadline_path = deadline_path or Path(stats_path).with_name("operation-deadline")
    diagnostic_handler = ''
    if diagnostics_path is not None:
        diagnostic_handler = (
            " except BaseException as error:\n"
            "  from robin_collect.diagnostics import safe_diagnostics\n"
            "  Path(" + repr(str(diagnostics_path)) + ").write_text(json.dumps(safe_diagnostics(error,'search_aggregate')))\n"
            "  raise\n"
        )
    return (
        "import anyio,json,os,signal,time,search,mcp_server; from pathlib import Path; from requests.adapters import HTTPAdapter\n"
        "signal.signal(signal.SIGALRM, lambda *_: os._exit(124))\n"
        "original=search.get_tor_session\n"
        "search.ENGINE_TIMEOUT=" + repr(tuple(engine_timeout)) + "\n"
        "def session():\n"
        " s=original()\n"
        " s.mount('http://',HTTPAdapter(max_retries=0))\n"
        " s.mount('https://',HTTPAdapter(max_retries=0))\n"
        " return s\n"
        "search.get_tor_session=session\n"
        + aggregate_source + "\n"
        "def observed(query,threads):\n"
        " remaining=float(Path(" + repr(str(deadline_path)) + ").read_text())-time.monotonic()\n"
        " if remaining<=0: os._exit(124)\n"
        " signal.setitimer(signal.ITIMER_REAL,remaining)\n"
        " try:\n"
        "  outcome=search.get_search_results_detailed(query,max_workers=threads)\n"
        "  with open(" + repr(str(stats_path)) + ",'w') as stream: json.dump(aggregate(outcome," + str(cap) + "),stream)\n"
        "  return outcome\n"
        + diagnostic_handler +
        " finally:\n"
        "  signal.setitimer(signal.ITIMER_REAL,0)\n"
        "anyio.run(mcp_server.build_server(search_fn=observed).run_stdio_async)"
    )


async def run(request):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    module = types.ModuleType("pilot_limits")
    sys.modules[module.__name__] = module
    exec(compile(request["limits_source"], "limits.py", "exec"), module.__dict__)
    config = request["config"]
    query = next(q for q in config["queries"] if q["id"] == "q001")
    with tempfile.TemporaryDirectory() as temporary:
        path = Path(temporary)
        policy_path, stats_path = path / "policy.json", path / "stats.json"
        deadline_path = path / "operation-deadline"
        policy_path.write_text(json.dumps(config))
        policy = module.load_policy(policy_path)
        executor = module.LimitedExecutor(policy)
        # Adapter instrumentation writes only numeric coverage, never source material.
        server_code = server_source(stats_path, policy.limits.results_per_query, request["aggregate_source"], deadline_path,
            engine_timeout=(policy.limits.engine_connect_timeout_seconds, policy.limits.engine_read_timeout_seconds))
        params = StdioServerParameters(command=sys.executable, args=["-c", server_code], env=dict(os.environ))
        with open(os.devnull, "w") as errors:
            async with stdio_client(params, errlog=errors) as (reader, writer):
                async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=policy.limits.timeout_seconds + 5)) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    if "robin_search" not in {tool.name for tool in tools.tools}:
                        raise RuntimeError("Search tool unavailable")
                    result_status = None
                    stats = None
                    async def callback(remaining):
                        nonlocal result_status, stats
                        # Share the exact absolute monotonic deadline with the server.
                        # Its SIGALRM watchdog kills the process and all worker threads;
                        # MCP cancellation/graceful shutdown cannot extend source activity.
                        deadline = time.monotonic() + remaining
                        deadline_path.write_text(str(deadline))
                        response = await session.call_tool("robin_search", {
                            "query": query["text"], **policy.search_parameters(),
                            "preset": "threat_intel", "user_chose": True,
                        })
                        if response.isError:
                            raise RuntimeError("MCP search refused")
                        text = "\n".join(block.text for block in response.content if block.type == "text")
                        stats = json.loads(stats_path.read_text())
                        result_status = search_status(text, stats)
                        return [{"id": f"pilot-{index}"} for index in range(stats["returned_count"])]
                    await executor.search("q001", callback)
                    return {"status": result_status, **stats, "page_fetch_attempts": executor.page_attempts,
                            "model_calls": 0, "search_tool_calls": 1, "raw_result_persistence": False,
                            "relevance_assessed": False, "protocol": "mcp_stdio"}


if __name__ == "__main__":
    try:
        request = json.load(sys.stdin)
        # The parent removes the entire container on timeout, including remote work.
        result = asyncio.run(run(request))
    except BaseException as exc:
        def timed_out(error):
            return isinstance(error, TimeoutError) or any(timed_out(child) for child in getattr(error, "exceptions", ()))
        result = {"status": "timed_out" if timed_out(exc) else "failed", "code": "pilot_operation_deadline" if timed_out(exc) else "pilot_transport_or_search_failed",
                  "returned_count": None, "raw_result_persistence": False}
    print(json.dumps(result))

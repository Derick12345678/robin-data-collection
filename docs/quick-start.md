# Collect, review, and measure

## Diagnose first

Run commands from this repository folder using Python 3.11+ (Python/SQLite inside
WSL for a WSL checkout). Docker Desktop must be installed and running.

```bash
python3 scripts/collect.py doctor --pilot
```

This checks configuration, Docker, Tor, and MCP without running research queries
or calling a model. Add `--check-engines` only when you want an engine availability
probe through Tor. Docker readiness does not guarantee search engines will answer.

For a new Docker deployment:

```bash
python3 scripts/robin.py prepare
python3 scripts/robin.py pull
python3 scripts/robin.py up
python3 scripts/collect.py doctor --pilot
```

If Tor is bootstrapping, wait for it to finish and run doctor again. A provider
API key is not needed for this search-only collection workflow.

## Select a bounded batch

```bash
python3 scripts/collect.py queries
python3 scripts/collect.py configure --families emails passwords --hours 1 --dry-run
python3 scripts/collect.py configure --families emails passwords --hours 1
python3 scripts/collect.py doctor
python3 scripts/collect.py run --run-id study-batch-01
```

`configure` selects exactly those families (or explicit `--query-ids q016 q019`),
replaces the previously enabled selection, and opens a UTC window starting now.
It makes no searches. Use a new run ID after changing the configuration. The
checked-in registry remains disabled until you configure it locally.

`run --pilot --run-id pilot-01` is a separate one-query check using q001 only.
After an interruption, `resume --run-id study-batch-01` cleans up outstanding
containers, preserves charged attempts, and resumes eligible unfinished work.
It does not restart timed-out or uncertain queries indefinitely.

## Inspect saved sources and record labels

The private `outputs/live/<run-id>/sources.private.csv` links source URLs to query
IDs and observation IDs. Open sources in your research environment to assess
context. URLs may change or disappear and are not proof of authentic breaches.

Use an observation ID from the index or review JSONL, and an opaque reviewer ID:

```bash
python3 scripts/collect.py review --run-id study-batch-01 \
  --observation-id OBSERVATION_HASH --decision candidate \
  --reason consistent_with_scope --reviewer reviewer01 \
  --categories emails passwords --source-type forum_post --confidence medium
```

Confidence is confidence in the category/source classification, not the truth of
the claimed breach. Omitting label flags preserves previous manual values;
`--categories` with no values explicitly records no supported category.
Source type and confidence may explicitly be `unknown`.

A relevance-only review does not confirm automatic category hints. Supply
`--categories` after reviewing the evidence if the page should enter statistics.

## Read the results

- `sources.private.csv`: internal source index; keep out of shared reports.
- `observations.review.jsonl`: structured metadata, automatic hints, manual labels, audit history.
- `analysis.candidate.csv`: observation-level table with effective labels and unknowns; still pending release review.
- `analysis.metrics.json`: unique-page category percentages, pairwise co-occurrence, and source-type counts.
- `quality.json`: review, missing-field, duplicate, and health counts/status.
- `manifest.json`: run configuration fingerprints, engine coverage, attempts, and diagnostics.

Metrics choose the most recently captured version per source URL within the run.
Conflicting simultaneous versions are excluded. Only candidate pages with manual
category labels enter the denominator. If none qualify, percentages are null;
that is not evidence that a category is absent. Multi-label percentages can sum
to more than 100%.

Exports are staged as a complete generation. A process kill during the directory
swap may leave `.<run-id>.previous`, which the next export recovers. Keep the
private output directory and database out of Git and public reports.

## Common blockers

| Code | Next step |
|---|---|
| no_enabled_queries / collection_dates_unset | Configure a batch, or use pilot mode |
| outside_collection_window | Set a new window and use a new run ID |
| docker_cli_unavailable | Install/start Docker Desktop and check PATH or WSL integration |
| robin_container_not_running | Run `python3 scripts/robin.py up` |
| tor_bootstrapping | Wait for Tor startup, then run doctor again |
| run_configuration_changed | Export old saved work and start a new run with the current configuration |
| engines_unreachable | Inspect engine health; do not count outage as zero findings |

The collector now defaults to 20s connect / 30s read per engine, four workers,
and a 240s shared operation deadline. These settings improve the allowance for
slow Tor requests; they cannot make unavailable engines return results.

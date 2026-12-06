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
API key is not needed for this collection workflow.

## Select a bounded batch

```bash
python3 scripts/collect.py queries
python3 scripts/collect.py configure --study --hours 2 --dry-run
python3 scripts/collect.py configure --study --hours 2
python3 scripts/collect.py doctor
python3 scripts/collect.py run --run-id study-batch-01
```

`configure --study` selects one query per information category. You can instead select
`--families emails passwords` or explicit `--query-ids q016 q019`. Configuration
replaces the previously enabled selection, and opens a UTC window starting now.
It makes no searches. Use a new run ID after changing the configuration. The
checked-in registry remains disabled until you configure it locally.

`run --pilot --run-id pilot-01` is a separate one-query check using q001 only.
After an interruption, `resume --run-id study-batch-01` cleans up outstanding
containers, preserves charged attempts, and resumes eligible unfinished work.
It does not restart timed-out or uncertain queries indefinitely.

After a successful pilot, try a small batch with more specific listing queries:

```bash
python3 scripts/collect.py configure --query-ids q017 q020 q023 --hours 1
python3 scripts/collect.py doctor
python3 scripts/collect.py run --run-id listing-check-01
```

These search for email database listings, credential sale listings, and credit
card data sale claims. Omit `--pilot` here: that flag always selects q001 instead
of your configured queries. This is a focused collection check, not a balanced
study sample or a guarantee of relevant results. Use `configure --study` for the
12-category batch. The CSV's `query_context` records the exact query text and family.

## Inspect saved sources and record labels

Open `outputs/csv/<run-id>.csv`. Read the redacted title, evidence excerpt,
category explanation, claim context, page priority and retrieval status next to
each source link. Raw keyword mentions are separate from supported labels. Review context
in your research environment where necessary. URLs may change or disappear and
are not proof of authentic breaches.

Use an observation ID from the CSV, and an opaque reviewer ID:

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

Use **`outputs/csv/<run-id>.csv`** for Pandas. See the [CSV guide](csv-analysis.md)
for a data dictionary and working analysis examples.

Internal checkpoints and audit files are under `data/live/runs/<run-id>/`.
You do not need them for everyday analysis. The CSV holds the latest observation
per source URL; conflicting latest versions remain excluded from final metrics.
Only candidate pages with manual category labels enter the denominator. If none
qualify, percentages are unavailable rather than zero. Multi-label percentages
can sum to more than 100%.

Exports replace generated files atomically. Keep manually edited working copies
under another filename. Private CSVs and the database should stay out of Git and
public reports; redaction does not guarantee anonymity.

## Common blockers

For a run reporting `capture_failed` or zero CSV rows after a failure, see the
[capture repair guide](capture-troubleshooting.md). The CLI now includes query
error codes and safe exception locations; preserve the database and use a new
pilot run ID after updating.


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
and a 240s shared operation deadline (420s with `--study`). These settings improve the allowance for
slow Tor requests; they cannot make unavailable engines return results.

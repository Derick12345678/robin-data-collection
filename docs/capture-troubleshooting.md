# A failed capture is not an empty search

If `status` is `needs_attention`, read `failed_queries` in the command output.
`capture_failed` means the pipeline failed; it does not mean the search found no
data. `no_search_results` is reserved for completed searches with no retained rows.

The December 6 repair fixes two reproduced failures:

- Older databases with an extra `collection_runs.options_json` column no longer
  break run creation. Inserts name their columns and preserve existing data.
- Titles/excerpts clipped at a whitespace boundary, or containing literal HTML
  entities, no longer fail their own redaction validation and erase a query.
  Invalid source entries are isolated and counted before transport validation.

These defects were reproduced with fixtures. The original failed runs did not
retain enough diagnostics to establish their exact cause retroactively.

## Retry one pilot first

After updating to the repaired code, run inside the existing WSL checkout:

```bash
python3 scripts/collect.py doctor --pilot
python3 scripts/collect.py run --pilot --run-id pilot-capture-repair-01
```

Use a new run ID if that ID already exists. Keep the existing database, original
HMAC key, configuration, and stashes. The repair does not require deleting them.
Do not enable the full study to diagnose a failing pilot.

Check the result:

- `csv_file` points to `outputs/csv/pilot-capture-repair-01.csv`.
- `csv_rows` counts retained source pages. It must be greater than zero for a
  usable pilot, but that alone does not establish relevance.
- `rows_with_excerpts` shows whether readable descriptions were retained.
- `page_fetch_attempts` shows whether direct-page reads were attempted.
- Open the CSV and inspect `title`, `evidence_excerpt`, `page_fetch_status`,
  `information_categories`, and `relevance_decision` before scaling collection.

Some sites may fail, refuse redirects, or lack relevant evidence. Those are
explicit row statuses, not fabricated findings. A pilot with 20 links and no
excerpts/category evidence is not a finished research dataset.

Once the pilot yields reviewable evidence, configure a category-balanced batch:

```bash
python3 scripts/collect.py configure --study --hours 2
python3 scripts/collect.py run --run-id study-capture-repair-01
```

Keep Python/Pandas analysis as a separate step after collection.

## Safe failure details

Each failed query includes its ID, state, error code and optional diagnostics:
the failing stage, exception type, and source filename/line. For example, an
`outcome_validation` / `ValueError` at `observations.py` points to a contract
failure, while `bootstrap` / `ImportError` points to server startup.

Worker exceptions are captured before MCP turns them into generic tool errors.
Nested exception groups are flattened. Exception messages, local variables,
request payloads, full paths, source text, source URLs, and keys are not logged.
Raw MCP stderr is still discarded; the structured exception record supplies
the relevant debugging detail without exposing source material.

`capture_warnings` reports interrupted enrichment when a saved checkpoint still
provides usable rows. Internal run records remain in `data/live/runs/<run-id>/`.
Share the command's safe status/diagnostics when requesting help, not private CSVs
or the HMAC key.

## Regression coverage

The integration suite exercises the actual `mcp==1.30.0` protocol runtime declared
by the pinned Robin source, including stdio, AnyIO worker threads, generated
capture code, private module injection, validation, SQLite and CSV export.
Install the optional test runtime to run these protocol tests:

```bash
python3 -m pip install -e ".[test]"
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Without those test dependencies, the five MCP integration tests are explicitly
skipped; the existing CI workflow runs the remaining regressions. All 127 tests,
including the real MCP tests, passed locally for this repair. Search and HTTP
responses are deterministic fixtures; these tests do not claim to measure live
Tor yield.

# Architecture

## Live collection

Validated query selection/window -> Docker/Tor/MCP health -> bounded Robin search
-> bounded direct-page prose -> in-container redaction and hints -> private SQLite transaction
-> complete staged export generation.

The transport retrieves descriptions from direct result pages through Tor. It
does not call a model. Redacted titles/excerpts are kept in `private_evidence`,
separate from structured audit observations; URLs remain in `source_locations`.
The main CSV joins these private fields for review and Pandas analysis. Full raw
bodies are discarded in the container.

- Runs, query states, charged attempts, finite health diagnostics, and cleanup
  evidence support bounded recovery.
- Source observations combine a normalized URL and content under keyed HMAC.
  Separate URLs stay distinct; repeated source/content keeps query associations.
  Changed content becomes another observation. Near duplicates are review hints.
- Per-run snapshots preserve capture fields. Earliest and latest capture times
  within each run remain separate from global history timestamps.
- Append-only review events retain decisions, category labels, source type, and
  classification confidence. Effective fields prefer the latest manual values.
- Keyword category hints are not research ground truth. Page-level metrics use
  human-reviewed categories from candidate pages, select the latest version per
  source in the run, and exclude conflicting simultaneous versions.

The user-facing output is `outputs/csv/<run-id>.csv`. JSONL, metrics, quality
counts, the manifest and source index remain internal under `data/live/runs/`.
Each export directory is staged before replacement; interrupted swaps retain a
recoverable private backup. The CSV can be regenerated from the database.

Configuration preflight precedes database creation. Resume cleans up interrupted
containers before checking changed policies; budgets are not refunded. Completed
queries are skipped. Unknown failures and exhausted deadlines are not retried
indefinitely. The process watchdog enforces the operation deadline inside Docker.

## Offline importer

The older `robin-collect --input` path imports supplied JSON, normalizes identifiers,
redacts known patterns, and exports a candidate CSV. Identity version 2 includes
the normalized source URL, keeping equal content from different sources distinct.
This path uses baseline regex redaction and is not a substitute for the live
privacy policy or its manual analysis workflow. Export follows the database
transaction; a failed offline export leaves the run processed.

## Remaining boundaries

Live engine coverage has not been revalidated by the latest offline test suite.
Search engines can be unavailable and upstream results may already be truncated.
Source URLs may change/disappear; retaining them is not archival evidence.
No breach authenticity, quantity of stolen records, original theft mechanism,
representative dark-web prevalence, or automated release approval is inferred.
An API-powered investigation agent remains a separate future integration.

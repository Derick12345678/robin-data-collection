# Collection limits

`config/queries.json` version 1.5 retains the approved numeric caps and makes retry
and timeout accounting explicit. Inspect/validate the policy without any network:

```bash
python3 scripts/robin.py limits
```

On Windows use `python`. When installed, `robin-limits --config config/queries.json`
is equivalent. Validation rejects malformed limits, booleans used as integers,
unsupported collection modes, duplicate query IDs, and invalid date windows.
The command prints limits, the configuration SHA-256, query counts, and live blockers.
A valid policy can still be disabled for collection; valid does not mean live-ready.

## Effective limits

| Setting | Value | Accounting |
|---|---|---|
| Results per query | 20 | Retain at most 20 returned search entries before page selection |
| Page fetches per query | 10 | Every dispatched attempt counts, including failures and retries |
| Page fetches per batch | 30 (120 with `--study`) | Shared across all queries; exhausted budgets are not refunded |
| Text characters per page | 10,000 | Retain at most this many Unicode code points |
| Text bytes per page | 100,000 | Retain at most this many UTF-8 bytes without splitting a character |
| Source request concurrency | 4 | Sequential MCP calls; search fan-out at most four workers |
| Operation timeout | 240 seconds (420 with `--study`) | Total after dispatch, including retries and backoff; also bounded by the collection window |
| Engine connect/read timeout | 20 / 30 seconds | Per-request waits inside the shared operation deadline |
| Retries | 2 | At most three attempts, only for explicitly classified transient failures |
| Retry backoff | 2, then 4 seconds | Exponential; maximum configured delay 10 seconds |

The live reader caps the decoded HTTP body at 100,000 bytes and extracted prose
at 10,000 characters, marking truncation. It does not save full bodies. It then
selects at most 1,200 characters of redacted evidence for the private CSV.
The search cap applies after upstream engine retrieval and filtering.

## Conditional page collection
Only retained search-result URLs may be read. Title/snippet evidence comes first;
a missing snippet or missing claim-supported category evidence triggers a bounded
page read. Results are ranked for inspection by explicit claim/data-listing
context before category-related, unknown, and directory/service results. Within
each priority group, one URL per hostname is considered before a second URL
from that hostname. These rounds preserve original result order and do not move
weaker matches ahead of explicit claims. Rank/reason are exported; every retained result stays
in the CSV, including low-priority and unfetched pages.
Pages are visited sequentially through Tor with no link following, redirects,
logins, attachment downloads, or recursive crawling. The study preset selects
one query per category and allows 120 attempts across 12 queries.

The host reserves page slots in SQLite before container dispatch, dividing
remaining slots across unfinished queries. A validated result with confirmed
container cleanup charges actual attempts; interrupted or uncertain attempts
keep their full reservation. Page failures are not retried automatically.
A failed page remains a CSV row with its retrieval status, not a zero finding.

## Implemented guard API
`robin_collect.limits` provides:
- `load_policy`: strict validation, immutable numeric limits, and live-window checks.
- `Policy.search_parameters`: explicit `max_results=20`, `threads=4`.
- `Policy.scrape_parameters`: one-page calls with `content_chars=10000`, `threads=1`,
  and `allow_clearweb=False`.
- `LimitedExecutor.search`: caps retained entries and registers direct result IDs.
- `LimitedExecutor.fetch_page`: requires an eligible ID/reason, charges every
  attempt atomically, applies retry/timeout rules, and bounds returned text.
- `bound_text`: UTF-8-safe output clipping with explicit truncation metadata.

Each executor represents one batch. It serializes MCP calls so Robin's internal
search workers cannot multiply concurrency across simultaneous queries. Callbacks
receive the remaining deadline and must honor cancellation. Only
`TransientCollectionError` is retried; authentication, scope refusals, malformed
responses, and unknown errors must not be classified as transient by default.

The collection window uses timezone-aware start/end timestamps, end-exclusive,
within the approved seven-day scheduling window. It is checked before dispatch,
before retries, and before accepting output. In-progress callbacks are cancelled
at the earlier operation/window deadline. Publication lookback is a separate
relevance rule, not the collection execution window.

## Integration boundary
The live adapter uses durable reservations in `collection_store.py`, streaming
page reads in `evidence.py`, atomic checkpoints in the container, and the server
watchdog. The async guard API above remains available for other adapters; the
live evidence reader uses the same configured limits with durable host accounting.
Manual browser actions and arbitrary MCP clients are outside this controller.

Tests use synthetic HTML and transport fixtures, including blocked downloads,
redirects, deadlines, exhausted budgets, and interrupted reservations.

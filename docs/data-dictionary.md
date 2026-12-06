# CSV data dictionary

For the main `outputs/csv/<run-id>.csv` export, use the [CSV column guide](csv-analysis.md).
The sections below describe internal and legacy formats.

## Legacy offline importer

Format: UTF-8, comma-separated, header row, standard CSV quoting. Multi-valued IDs
use semicolons. Text fields that could be spreadsheet formulas receive a leading
apostrophe. Each export includes only observations associated with its run.

| Field | Meaning |
|---|---|
| finding_id | Full keyed HMAC of normalized source URL plus original title/snippet; identity version 2 |
| run_id | Batch UUID or supplied opaque run identifier |
| query_ids | Sorted unique query IDs that retrieved the finding during this run |
| collected_at_utc | Earliest recorded collection timestamp for this finding within the run |
| source_ids | Sorted unique keyed HMAC IDs of normalized source URLs |
| title_sanitized | Plain-text title after baseline redaction and CSV formula defense |
| snippet_sanitized | Plain-text excerpt after baseline redaction and CSV formula defense |
| duplicate_group_id | Equals finding_id for the current exact-duplicate implementation |
| redaction_types | Semicolon-separated redaction categories detected |
| review_status | Always pending_review in this scaffold |

Source URLs are deliberately omitted from the CSV. The current database also does
not keep a raw source mapping. If source retracing is required, implement a separate
restricted mapping store before live collection and document its retention/access.

Planned fields include relevance decision/reason, category, language, publication
date with uncertainty, content truncation, collector version, and review audit.
They are not fabricated in the current exporter.

## Live structured observations

The live adapter uses a separate JSONL contract documented in
[live collection](live-collection.md). It stores source/organization pseudonyms,
source-scoped observation IDs, template-only titles/summaries, category and
relevance hints, missing-field/truncation markers, first/last and per-run collection
timestamps, query associations, change/duplicate review candidates, and review
history and `effective_relevance_decision` (latest human decision, otherwise
automatic). Review JSONL does not export raw snippets or locators. These records remain
`not_approved`; they are not the final analytical CSV.

## Private live source index

`sources.private.csv` is an internal research index, not the anonymized deliverable.
It contains one row per distinct normalized source URL in the selected run.

| Field | Meaning |
|---|---|
| source_id | Stable source HMAC; joins to `source_pseudonym` in review JSONL |
| source_url | Normalized discovered HTTP(S) URL; empty if never retained |
| source_host | Hostname for grouping pages from the same website |
| url_status | `retained` or `unavailable_legacy` |
| query_ids | Semicolon-separated query IDs that found the source in this run |
| observation_ids | Semicolon-separated observations associated with the source |
| collected_at_utc | Earliest collection timestamp within this run |
| effective_relevance_decisions | Distinct current decisions across this source's observations |

Original titles, excerpts, and leaked records are not added to this index.
A URL can still contain identifying details; keep the index private.
The live manifest reports `source_urls_persisted`. Quality reports expose only
`source_url_count` and `source_urls_missing`, never the URLs themselves.

## Analysis and manual classifications

`information_categories` holds zero or more explicit keyword hints from the 12
query families; `classification_basis` distinguishes keyword mentions from no
category evidence. Query-family membership never assigns a finding label.

Review records may supply `information_categories`, `source_type`, and
`classification_confidence` (unknown/low/medium/high). Original automatic decisions
remain saved. The effective fields prefer manual labels; `category_label_origin`
is `human_review`, `automatic_hint`, or `unknown`. Empty manual categories mean
`none_identified`; missing evidence is `unknown`.

`analysis.candidate.csv` is observation-level and contains coded IDs, query IDs,
collection timestamps, effective categories, label origin, source type, confidence,
relevance, review status, duplicate and change flags. It contains no source URLs.
Do not count its rows directly as unique pages: a source may have multiple versions.
`analysis.metrics.json` deduplicates by source and latest capture within the run,
excludes conflicting ties, and uses candidate pages with human-reviewed categories.
It reports its denominator and exclusions explicitly; zero eligible pages yields
null percentages. Unknown source type remains a separate count.

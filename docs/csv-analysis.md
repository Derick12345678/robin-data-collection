# Your research CSV

Run a batch, then use `outputs/csv/<run-id>.csv`. This is the only file you need
for Python or Pandas analysis. It is private research material, not a public dataset.

```bash
python3 scripts/collect.py configure --study --hours 2
python3 scripts/collect.py doctor
python3 scripts/collect.py run --run-id study-01
python3 -m pip install -e '.[analysis]'
python3 examples/analyze_csv.py outputs/csv/study-01.csv --include-unreviewed
```

The study preset freezes one query per category (12 queries), keeps at most 20
results per query, and permits at most 10 direct-page attempts per query / 120
per batch. It does not guarantee 30–50 relevant findings. Report the actual
number found, reviewed, rejected, and unavailable.

## Columns

| Column | Meaning |
|---|---|
| `run_id`, `observation_id`, `source_id` | IDs for the run, captured version, and source URL |
| `source_url` | Private source link; not proof of authenticity |
| `query_ids` | All matching queries in this run, separated by `;` |
| `collected_at_utc` | Latest capture time in this run; not the breach date |
| `title` | Redacted search title; blank for older runs without saved evidence |
| `evidence_excerpt` | Up to 1,200 characters of redacted page/snippet prose |
| `evidence_basis` | `page_description`, `search_snippet`, or `search_title` |
| `page_fetch_status` | `fetched`, `empty`, `fetch_failed`, `http_error`, `redirect_blocked`, `unsupported_content`, `blocked_url`, `budget_exhausted`, `deadline_exhausted`, or `not_attempted` |
| `evidence_truncated` | Whether the page byte/character bound clipped the collected description; excerpts are always selective |
| `information_categories` | Zero or more labels separated by `;`; blank means no supported label, not absence of a leak |
| `category_label_origin` | `automatic_hint`, `human_review`, or `unknown` |
| `classification_explanation` | Explanation of automatic keyword hints; does not change when a reviewer corrects labels |
| `source_type_hint` | Tentative type from wording; may be wrong or `unknown` |
| `source_type`, `classification_confidence` | Reviewed values, otherwise `unknown` |
| `relevance_decision`, `relevance_reason` | Candidate/rejected/needs-review and the reason |
| `review_status` | Pending review or reviewed pending release |
| `included_in_metrics` | Eligible reviewed candidate page, excluding conflicting latest versions |
| `duplicate_candidate` | Similar content needs checking; never automatically treated as another breach |
| `privacy_status` | Always `private_redacted_requires_review` |

One row is the latest captured observation per URL in this run, not one victim,
incident, host, or stolen record. If simultaneous versions conflict, the CSV
chooses one deterministically for inspection but excludes the page from metrics.
Do not concatenate batches and count repeated source IDs as independent findings.

```python
import pandas as pd

df = pd.read_csv("outputs/csv/study-01.csv", keep_default_na=False)
print(df["page_fetch_status"].value_counts())
print(df[["title", "evidence_excerpt", "classification_explanation"]].head())

# Reviewed page-level category frequencies. Empty labels stay in the denominator.
reviewed = df[df["included_in_metrics"].astype(str).str.lower().eq("true")]
labels = reviewed.assign(category=reviewed["information_categories"].str.split(";")).explode("category")
counts = labels[labels["category"].ne("")].groupby("category")["source_id"].nunique()
if len(reviewed):
    print((counts / len(reviewed) * 100).round(1))
else:
    print("No reviewed findings yet; frequencies are unavailable.")
```

Automatic hints can be explored before review, but are not the study's final
measurements. Categories can overlap, so percentages need not sum to 100%.

Use the [review command](quick-start.md) to save corrections and regenerate the
CSV. If editing a CSV manually, save your working copy under another filename:
re-exporting the run replaces its generated CSV. The collector does not import
manual CSV edits into its database.

## If collection fails

`capture_failed` is a pipeline error, not zero findings. Follow the
[capture troubleshooting guide](capture-troubleshooting.md) and inspect
`failed_queries` before starting a larger study.

## What changed from the old export

Old runs saved links and hash-only titles. They cannot recover missing evidence
by exporting again. Run a new batch to capture descriptions. Legacy audit files
are not deleted. New audit files are internal to `data/live/runs/<run-id>/`.

Page reads use Tor, never follow redirects or linked files, and exclude common
download routes and non-text content. HTML tables, sample/code blocks, scripts,
forms and navigation are omitted. Sources may still be unreachable, deceptive,
or require interaction; no login or payment is attempted.

Regex redaction cannot remove every name, address, or identifier. Private CSVs
and the private database retain redacted excerpts and source URLs; keep both out
of Git and public reports. The container discards raw bodies after extraction.

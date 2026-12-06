# Robin Data Collection

A research project that uses [Robin](https://github.com/apurvsinghgautam/robin) to study which types of personal and corporate information are advertised on the dark web.

We measure mentions and advertisements—not confirmed breaches or the amount of stolen data.

## Research workflow

```mermaid
flowchart LR
    A["Define 30–50<br/>research searches"] --> B["Automatically run<br/>searches in Robin"]
    B --> C["Collect<br/>results"]
    C --> D["Remove duplicates<br/>and sensitive information"]
    D --> E["Export research<br/>dataset as CSV"]
    classDef step fill:#e5f2ff,stroke:#d7dfe5,color:#3399ff,rx:20,ry:20;
    class A,B,C,D,E step;
```

Choose a research batch from **51 available queries**. The diagram shows the study workflow; categories, duplicate decisions, and the final dataset still need human review.

## What it does

- Runs selected searches through Robin and Tor with time and result limits.
- Saves website links privately so the team can revisit findings.
- Suggests 12 information categories and records manual corrections.
- Exports CSV files and category/co-occurrence statistics from reviewed findings.

The current collector uses search-result metadata. It does not download leaked datasets or determine how a breach happened.

## Get started

You need **Python 3.11+** and **Docker Desktop**. Follow the [setup and collection guide](docs/quick-start.md), then check readiness:

```bash
python3 scripts/collect.py doctor --pilot
```

Queries stay disabled until you select a batch. Search-only collection does not need a model API key.

## Saved results

Files are saved under `outputs/live/<run-id>/`:

| File | Purpose |
|---|---|
| `sources.private.csv` | Website links and matching query/finding IDs; keep private |
| `analysis.candidate.csv` | Findings and their reviewed or suggested labels |
| `analysis.metrics.json` | Category frequencies and co-occurrence for reviewed pages |
| `observations.review.jsonl` | Finding details and review history |
| `manifest.json` / `quality.json` | Run details, missing information, and diagnostics |

Original titles and excerpts are withheld. Source URLs can contain identifiers, so keep the private index, database, and collected results out of Git and public reports. Review the candidate dataset before sharing it.

## More information

- [Queries and categories](docs/query-coverage.md)
- [Collection and review](docs/live-collection.md)
- [Data dictionary](docs/data-dictionary.md)
- [Offline demo and tests](docs/offline-demo.md)
- [Architecture](docs/architecture.md) · [Collection limits](docs/collection-limits.md)
- [Contributing](CONTRIBUTING.md) · [Next research improvements](docs/research-next-steps.md)

Robin is maintained independently. This project is not affiliated with its maintainers. No project license has been selected yet.

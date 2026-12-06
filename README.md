<div align="center">
  <img src="docs/assets/research-banner.svg" alt="Robin Data Collection — from search results to reviewed research" width="100%">

  <p>
    <a href="https://github.com/Derick12345678/robin-data-collection/actions/workflows/ci.yml"><img src="https://github.com/Derick12345678/robin-data-collection/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI"></a>
    <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11 or later">
    <img src="https://img.shields.io/badge/Docker-Robin%20%2B%20Tor-2496ED?logo=docker&logoColor=white" alt="Robin and Tor run in Docker">
    <img src="https://img.shields.io/badge/Queries-51-38BDF8" alt="51 research queries">
    <img src="https://img.shields.io/badge/Categories-12-14B8A6" alt="12 information categories">
  </p>

  <h1>Robin Data Collection</h1>
  <p>A measurement study of sensitive information exposure on the dark web.</p>
  <p><b>Discover sources. Review the evidence. Measure the findings.</b></p>

  <p>
    <a href="#research-workflow">Workflow</a> &bull;
    <a href="#features">Features</a> &bull;
    <a href="#quick-start">Quick start</a> &bull;
    <a href="#research-outputs">Outputs</a> &bull;
    <a href="#documentation">Documentation</a>
  </p>
</div>

---

## The research question

**Which categories of potentially exposed personal and corporate information appear most frequently in dark-web search results?**

This project uses [Robin](https://github.com/apurvsinghgautam/robin) to collect search results, organize sources, and create a reviewed research dataset. We study **mentions and advertisements**—not confirmed breaches or the number of stolen records.

## Research workflow

```mermaid
flowchart TB
    subgraph search["1. Choose and run searches"]
        direction LR
        A("Select a batch from<br/>51 registered queries") --> B("Search with Robin and Tor<br/>inside Docker")
    end

    subgraph capture["2. Collect into one CSV per run"]
        direction LR
        C("Prioritize promising pages<br/>and different websites") --> D("Read bounded descriptions<br/>and redact excerpts")
        D --> E("Suggest categories from context<br/>Save links, evidence, queries and statuses")
    end

    subgraph research["3. Review and analyze after collection"]
        direction LR
        F("Review labels and exclusions<br/>Re-export the CSV") --> G("Analyze the CSV<br/>with Python and Pandas")
        G --> H("Create charts<br/>and the research report")
    end

    search --> capture --> research

    classDef collection fill:#e5f2ff,stroke:#93c5fd,stroke-width:1.5px,color:#1e3a8a;
    classDef dataset fill:#ccfbf1,stroke:#5eead4,stroke-width:1.5px,color:#134e4a;
    classDef review fill:#ede9fe,stroke:#c4b5fd,stroke-width:1.5px,color:#4c1d95;
    class A,B,C,D collection;
    class E dataset;
    class F,G,H review;
    style search fill:#f8fafc,stroke:#cbd5e1,color:#334155;
    style capture fill:#f8fafc,stroke:#cbd5e1,color:#334155;
    style research fill:#f8fafc,stroke:#cbd5e1,color:#334155;
    linkStyle default stroke:#94a3b8,stroke-width:1.5px;
```

The CSV keeps retained results, including rejected and unreadable pages, with their
status. Automatic labels are suggestions; only eligible, human-reviewed findings
enter the final study metrics. Redaction is best effort, so keep the CSV private.

## Features

- 🔎 **Broader searches** — 51 queries covering personal and corporate information.
- 🐳 **Docker-based collection** — Robin and Tor, with bounded requests and resumable runs.
- 🔗 **Evidence in one CSV** — source links, redacted titles, and short page excerpts.
- 🏷️ **Multiple information labels** — suggest categories, then record reviewer corrections and confidence.
- 📊 **Pandas-friendly output** — one row per source page with explicit review and retrieval status.
- 🩺 **Clear diagnostics** — identify configuration, Docker, Tor, and connection problems before collection.

### Information categories

| Personal information | Accounts and financial data | Corporate and technical data |
|---|---|---|
| Contact details | Email addresses | Internal documents |
| Government IDs | Passwords | Source code |
| Health records | Payment cards | API keys and tokens |
| Location data | Banking records | Browsing activity |

Categories describe information mentioned in a finding. Query wording alone does not assign a label. See the [query registry guide](docs/query-coverage.md).

## Quick start

**Requirements:** Python 3.11+ and Docker Desktop with Linux containers running. Tor is included in the pinned Robin image. No model API key is required.

### 1. Set up Robin

```bash
git clone https://github.com/Derick12345678/robin-data-collection.git
cd robin-data-collection

python3 scripts/robin.py prepare
python3 scripts/robin.py pull
python3 scripts/robin.py up
python3 scripts/collect.py doctor --pilot
```

If Tor is still starting, wait and run `doctor` again. For Windows/WSL instructions, see the [setup guide](docs/robin-setup.md).

### 2. Select and run a research batch

```bash
python3 scripts/collect.py queries
python3 scripts/collect.py configure --study --hours 2
python3 scripts/collect.py doctor
python3 scripts/collect.py run --run-id study-batch-01
```

`--study` selects one query from each of the 12 information categories, with up to 120 direct-page attempts. Use a new run ID for each batch. For a smaller selection, use `configure --families emails passwords --hours 1`. `--pilot` runs only one query and is a connection check, not a study sample.

### 3. Open your CSV

Your data is in **`outputs/csv/study-batch-01.csv`**. One row represents the latest captured version of a source page, with:

- Source URL, query IDs, saved query text/family, and collection date.
- Readable, redacted title and a short evidence excerpt.
- Category suggestions tied to exposure/data-sale context, with explanations.
- Separate raw keyword mentions, so support contacts are not confused with exposed data.
- Page retrieval status, source-type hint, and human review status.

Promising data listings receive page-read budget before generic directories and services. Within each priority group, different websites get a turn before another page from the same website. Every retained result stays visible with its priority and retrieval status. A successful run does not guarantee relevant findings or enough evidence.

### 4. Analyze with Pandas

```bash
python3 -m pip install -e '.[analysis]'
python3 examples/analyze_csv.py outputs/csv/study-batch-01.csv --include-unreviewed
```

Or write your own script:

```python
import pandas as pd

df = pd.read_csv("outputs/csv/study-batch-01.csv", keep_default_na=False)
print(df[["title", "evidence_excerpt", "information_categories", "page_fetch_status"]].head())
```

`--include-unreviewed` explores automatic hints. Omit it for statistics restricted to reviewed findings. See the [CSV guide](docs/csv-analysis.md) for column definitions and the [review walkthrough](docs/quick-start.md) for recording manual labels.

## Research outputs

**One CSV per run in `outputs/csv/`.** You do not need JSON files or SQLite to write analysis scripts. Collection checkpoints and audit records stay internally under `data/live/`.

> [!NOTE]
> The collector reads bounded descriptions from direct search-result pages through Tor. It does not follow links, download attached datasets, or establish how a breach happened. Treat advertisements and category hints as unverified.

> [!IMPORTANT]
> CSVs contain source links and redacted source text. Redaction is imperfect, especially for names and contextual identifiers. Keep these files private and review them before sharing. Existing hash-only exports cannot recover missing text: start a new collection run.

## Documentation

| Guide | Use it for |
|---|---|
| [Quick start](docs/quick-start.md) | Collecting, reviewing, and measuring findings |
| [Setup](docs/robin-setup.md) | Docker, Windows/WSL, and local configuration |
| [Query coverage](docs/query-coverage.md) | Search families and sampling choices |
| [Data dictionary](docs/data-dictionary.md) | Understanding labels and exported fields |
| [Live collection](docs/live-collection.md) | Recovery, source handling, and review details |
| [Collection limits](docs/collection-limits.md) | Request, timeout, and result budgets |
| [Architecture](docs/architecture.md) | How the components fit together |
| [Offline demo](docs/offline-demo.md) | Trying the pipeline with synthetic data |

## Development

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m unittest discover -s tests -v
```

Tests use synthetic fixtures and do not require Tor, API keys, or live searches. See [Contributing](CONTRIBUTING.md) and the [research roadmap](docs/research-next-steps.md).

---

<div align="center">
  <p>Built with <a href="https://github.com/apurvsinghgautam/robin">Robin</a> by Apurv Singh Gautam and contributors.</p>
  <sub>Independent research project. No affiliation with Robin's maintainers. A project license has not yet been selected.</sub>
</div>

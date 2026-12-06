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
flowchart LR
    A["Define 30–50<br/>research searches"] --> B["Automatically run<br/>searches in Robin"]
    B --> C["Collect<br/>results"]
    C --> D["Remove duplicates<br/>and sensitive information"]
    D --> E["Export research<br/>dataset as CSV"]

    classDef step fill:#e5f2ff,stroke:#b9d8f2,stroke-width:1.5px,color:#2489e8,rx:18,ry:18;
    class A,B,C,D,E step;
    linkStyle default stroke:#94a3b8,stroke-width:1.5px;
```

Choose a batch from **51 available queries**. The diagram describes the study workflow: categories, duplicate decisions, and the final dataset still need human review.

## Features

- 🔎 **Broader searches** — 51 queries covering personal and corporate information.
- 🐳 **Docker-based collection** — Robin and Tor, with bounded requests and resumable runs.
- 🔗 **Private source index** — keep discovered website links connected to their queries and findings.
- 🏷️ **Multiple information labels** — suggest categories, then record reviewer corrections and confidence.
- 📊 **Research-ready outputs** — candidate CSVs, category frequencies, and co-occurrence statistics.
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

**Requirements:** Python 3.11+ and Docker Desktop with Linux containers running. Tor is included in the pinned Robin image. A model API key is not required for the current search-only workflow.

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
python3 scripts/collect.py configure --families emails passwords --hours 1
python3 scripts/collect.py doctor
python3 scripts/collect.py run --run-id study-batch-01
```

`configure` selects a batch and sets its collection window; it does not start searches. The checked-in queries are disabled until you configure them. Use a new run ID for each new batch.

### 3. Review and analyze

Open the private source index, review each finding, and record its categories, source type, and confidence. Statistics count unique candidate pages with **manually reviewed categories**.

Follow the [collection and review walkthrough](docs/quick-start.md) for review commands, recovery, and troubleshooting.

## Research outputs

Each run saves its files under `outputs/live/<run-id>/`.

| File | What it gives you |
|---|---|
| `sources.private.csv` | Website links matched to query and finding IDs — **keep private** |
| `observations.review.jsonl` | Structured findings, category suggestions, and review history |
| `analysis.candidate.csv` | A table of findings with effective labels and review status |
| `analysis.metrics.json` | Category percentages, co-occurrence, and source-type counts |
| `manifest.json` | Collection settings, attempts, and engine coverage |
| `quality.json` | Missing fields, review counts, duplicates, and diagnostics |

> [!NOTE]
> The current collector uses search-result metadata. It does not download leaked datasets or establish how a breach happened. Search coverage is incomplete, and the final dataset still requires review before sharing.

> [!IMPORTANT]
> Original titles and excerpts are withheld. Source URLs may contain identifiers: keep the private source index, database, API keys, and collected results out of Git and public reports.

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

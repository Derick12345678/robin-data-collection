# CSV outputs

Each collection run writes **`csv/<run-id>.csv`** here. Load it directly with
Pandas; see the [CSV guide](../docs/csv-analysis.md). One row represents the latest
captured observation per source URL in that run.

These CSVs contain private source links and redacted evidence. They are ignored
by Git and require review before sharing. Keep manual working copies under a
separate filename because re-exporting a run replaces its generated CSV.

Internal checkpoints and audit files stay in `data/live/`. Older output folders
are preserved; they are not needed for new CSV-based analysis.

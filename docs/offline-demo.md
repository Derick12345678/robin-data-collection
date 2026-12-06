# Offline synthetic quick start (WSL/Linux, Python 3.11+)

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
export COLLECTION_HMAC_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
robin-collect --input examples/findings.synthetic.json --db data/demo-v2.sqlite --run-id demo-v2
python -m unittest discover -s tests -v
```

Run both Python and SQLite inside WSL when the project lives in the WSL filesystem;
Windows access through a network path can interfere with SQLite locking.

Keep the generated key in your team's secret manager for repeat collection with
that database. A new key is rejected for an existing database. `.env.example`
is documentation only; this project does not automatically load `.env` files.

The demo produces two findings from three synthetic inputs. Inspect
`outputs/demo-v2_findings_sanitized_candidate.csv` and `outputs/demo-v2_quality.json`.
Generated files and the local database are ignored by Git. For another run, use
a new run ID. Identical observations reuse the existing finding while preserving
each run's matches. Reusing a run ID is rejected to avoid overwriting provenance.


# Local working data
SQLite databases and imported results belong here and are ignored by Git.
This directory is not an access-control boundary. Restrict filesystem access and
apply the retention period agreed by your team. Do not put real data in issues.


## Current live collector

The private database, HMAC key and internal run audit files live under `live/`.
Short redacted excerpts and source links remain private research material;
redaction is not guaranteed anonymization. Raw page bodies are discarded in the
container. Use `outputs/csv/<run-id>.csv` for Pandas, rather than these internal
files. Keep the original HMAC key with the database for resumes and exports.

"""Deployment-layer assertions for Commit C-38.

Covers audit findings F-108 (`.env.dev` references nonexistent path),
F-109 (`.env.example` carries a functional dev `POSTGRES_PASSWORD`),
F-112 (development's configuration missing pragma comment about HTTP-localhost cookie
posture), and F-148 (env-only secrets posture migrated to operator-
optional Docker secrets).

Tests fall into two categories:

1. **Filesystem state** -- the files the audit reviewer inspects on
   disk are in the expected shape (.env.dev removed, .env.example
   sanitized, .gitignore covers .env.dev).
2. **Source-level structure** -- the production source files
   (`app/config.py`, `deploy/docker-compose.prod.yml`) carry the
   expected hooks for the file-backed secrets posture.

The entrypoints' secret loader, `_load_secret`, and its behavioural
tests live with the entrypoints, in `test_entrypoints.py`.  The backup
verification script's, `scripts/verify_backup.sh`, read the database
master password until ruling#3607 deleted the read: its guards live
in `tests/test_scripts/test_verify_backup.py`.

Style note: this file follows the test_seed_credential_hygiene.py
pattern from Commit C-34 (file-text + behaviour split, fixtures via
Path constants, parametrize for repetitive coverage).
"""

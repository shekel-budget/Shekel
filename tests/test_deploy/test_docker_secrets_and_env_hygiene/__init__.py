"""Deployment-layer assertions for Commit C-38.

Covers audit findings F-108 (`.env.dev` references nonexistent path),
F-109 (`.env.example` carries a functional dev `POSTGRES_PASSWORD`),
F-112 (DevConfig missing pragma comment about HTTP-localhost cookie
posture), and F-148 (env-only secrets posture migrated to operator-
optional Docker secrets).

Tests fall into three categories:

1. **Filesystem state** -- the files the audit reviewer inspects on
   disk are in the expected shape (.env.dev removed, .env.example
   sanitized, .gitignore covers .env.dev).
2. **Source-level structure** -- the production source files
   (`app/config.py`, `entrypoint.sh`, `deploy/docker-compose.prod.yml`)
   carry the expected hooks for the file-backed secrets posture.
3. **Behavioral runtime checks on the entrypoint loader** -- the
   `_load_secret` shell function is extracted from entrypoint.sh,
   rewritten to point at a test-local secrets directory, and
   exercised as a bash script.  This proves the loader actually
   reads, falls back, rejects empty files, and preserves special
   characters as the audit plan requires (the file-text-only
   assertions in category 1 cannot prove behaviour).

Style note: this file follows the test_seed_credential_hygiene.py
pattern from Commit C-34 (file-text + behaviour split, fixtures via
Path constants, parametrize for repetitive coverage).
"""

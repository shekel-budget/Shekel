"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_deploy/test_internal_tls_and_access.py``, moved verbatim by ``tools/split``, and
:data:`RUNBOOK_PARTS`, added after it.
"""

from __future__ import annotations

from tests._repo_root import REPO_ROOT


DEPLOY_DIR = REPO_ROOT / "deploy"


CLOUDFLARED_CONFIG = REPO_ROOT / "cloudflared" / "config.yml"


PROD_COMPOSE_OVERRIDE = DEPLOY_DIR / "docker-compose.prod.yml"


GENERATE_CERT_SCRIPT = REPO_ROOT / "scripts" / "generate_pg_cert.sh"


POSTGRES_DIR = DEPLOY_DIR / "postgres"


POSTGRES_README = POSTGRES_DIR / "README.md"


GITIGNORE = REPO_ROOT / ".gitignore"


RUNBOOK = REPO_ROOT / "docs" / "runbook.md"
#: Every file under ``docs/runbook/``: with :data:`RUNBOOK`, its front page, the one runbook.
RUNBOOK_PARTS = tuple(sorted((REPO_ROOT / "docs" / "runbook").glob("*.md")))

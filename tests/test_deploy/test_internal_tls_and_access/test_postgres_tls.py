"""C-37's internal TLS tests (F-154): the prod override's Postgres TLS and the TLS mode of the
app's and the migrate service's connections, the cert script, deploy/postgres/ and its .gitignore
entries, and the merged compose config.
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

from tests.test_deploy._compose import BASE_COMPOSE, load_compose, rendered

from ._helpers import (
    PROD_COMPOSE_OVERRIDE,
    GENERATE_CERT_SCRIPT,
    POSTGRES_DIR,
    POSTGRES_README,
    GITIGNORE,
)


# ──────────────────────────────────────────────────────────────────
# F-154: Postgres TLS via deploy/docker-compose.prod.yml.
# ──────────────────────────────────────────────────────────────────


class TestProdComposeOverridePostgresTLS:
    """The shared-mode override at deploy/docker-compose.prod.yml
    layers Postgres TLS onto the base file's plaintext db service.
    Audit finding F-154 / Commit C-37.
    """

    @pytest.fixture(scope="class")
    @classmethod
    def parsed(cls) -> dict:
        """Return the parsed prod override document."""
        return load_compose(PROD_COMPOSE_OVERRIDE)

    def test_db_service_overrides_command_with_ssl_on(
        self, parsed: dict
    ) -> None:
        """The override must declare a ``command:`` block on the db
        service that runs ``postgres -c ssl=on``.

        The base ``docker-compose.yml`` has no command override on
        the db service; without this layer, the postgres process
        starts with the image default (``ssl=off``) and every URL's
        ``?sslmode=require`` fails at every connect.
        """
        db = parsed["services"]["db"]
        command = db.get("command")
        assert isinstance(command, list) and command, (
            "deploy/docker-compose.prod.yml services.db has no "
            "command list (audit F-154); the postgres process would "
            "start with ssl=off"
        )
        # The command must include the literal ``ssl=on`` setting.
        # A regression to ``ssl=off`` or a typo like ``ssl=true``
        # would fail this assertion loudly.
        assert "ssl=on" in command, (
            f"deploy/docker-compose.prod.yml services.db.command "
            f"does not pass ``-c ssl=on`` (audit F-154): {command!r}"
        )

    def test_db_command_pins_ssl_cert_and_key_paths(
        self, parsed: dict
    ) -> None:
        """The ``command`` block names the cert/key files.

        Postgres looks for ssl_cert_file and ssl_key_file relative
        to PGDATA when the command-line directive is unset; the
        override pins explicit paths so the bind mount target is
        the source of truth and a future PGDATA tweak does not
        accidentally route Postgres to a non-existent default.
        """
        command = parsed["services"]["db"]["command"]
        joined = " ".join(str(c) for c in command)
        assert "ssl_cert_file=/etc/postgresql/certs/server.crt" in joined, (
            f"db.command does not pin ssl_cert_file to "
            f"/etc/postgresql/certs/server.crt (audit F-154): "
            f"{command!r}"
        )
        assert "ssl_key_file=/etc/postgresql/certs/server.key" in joined, (
            f"db.command does not pin ssl_key_file to "
            f"/etc/postgresql/certs/server.key (audit F-154): "
            f"{command!r}"
        )

    def test_db_command_pins_tls_minimum_version(
        self, parsed: dict
    ) -> None:
        """``ssl_min_protocol_version=TLSv1.2`` bars TLS 1.0 and 1.1.

        ASVS L2 V9.1.2 requires TLS 1.2 or higher.  Postgres 16's
        default minimum is already TLSv1.2, but pinning the
        directive explicitly prevents a future libssl downgrade
        (or a misconfigured Debian backport) from silently
        re-enabling 1.0 / 1.1.
        """
        command = parsed["services"]["db"]["command"]
        joined = " ".join(str(c) for c in command)
        assert "ssl_min_protocol_version=TLSv1.2" in joined, (
            f"db.command does not pin ssl_min_protocol_version to "
            f"TLSv1.2 (ASVS V9.1.2): {command!r}"
        )

    def test_db_volumes_include_cert_and_key_mounts(
        self, parsed: dict
    ) -> None:
        """Two read-only bind mounts expose the operator-generated
        cert and key inside the container.  Compose's per-service
        ``volumes`` list is additively merged with the base file's
        ``shekel-prod-pgdata`` mount, so the override contributes
        only the cert/key entries.

        We do not assert the pgdata mount is present here because
        that test belongs to the merge (compose) check below; the
        override's own volumes list contains only the new entries.
        """
        db = parsed["services"]["db"]
        volumes = db.get("volumes") or []
        # Each entry should be a string in the short-form
        # ``host_path:container_path:options`` format.
        assert any(
            "deploy/postgres/server.crt" in v
            and "/etc/postgresql/certs/server.crt" in v
            and ":ro" in v
            for v in volumes
        ), (
            f"deploy/docker-compose.prod.yml services.db.volumes "
            f"missing read-only mount for server.crt (audit "
            f"F-154): {volumes!r}"
        )
        assert any(
            "deploy/postgres/server.key" in v
            and "/etc/postgresql/certs/server.key" in v
            and ":ro" in v
            for v in volumes
        ), (
            f"deploy/docker-compose.prod.yml services.db.volumes "
            f"missing read-only mount for server.key (audit "
            f"F-154): {volumes!r}"
        )

    def test_db_initdb_args_include_data_checksums(
        self, parsed: dict
    ) -> None:
        """``POSTGRES_INITDB_ARGS=--data-checksums`` only takes effect
        on a fresh ``initdb``, but pinning it future-proofs the next
        cluster bootstrap.  The audit plan called this out as a paired
        hardening item; we assert it survives the override.
        """
        env = parsed["services"]["db"].get("environment") or {}
        initdb_args = env.get("POSTGRES_INITDB_ARGS")
        assert initdb_args, (
            "deploy/docker-compose.prod.yml services.db.environment "
            "missing POSTGRES_INITDB_ARGS (audit F-154 paired "
            "hardening)"
        )
        assert "--data-checksums" in initdb_args, (
            f"POSTGRES_INITDB_ARGS does not include --data-checksums: "
            f"{initdb_args!r}"
        )


class TestProdComposeOverrideConnectionTLS:
    """The override gives the two services that log in to the database
    the TLS mode each entrypoint builds its URL with, ``DB_SSLMODE``,
    and libpq's own default, ``PGSSLMODE``, so the SQLAlchemy engine and
    every ``psql`` refuse any connection the server cannot upgrade to
    TLS.  Audit finding F-154 / Commit C-37.

    No service is given a database URL to override: the web
    entrypoint builds the web login's (``DATABASE_URL_APP``) and the
    migrate service's the owner's (``DATABASE_URL``), each from
    ``DB_SSLMODE`` (``scripts/_entrypoint_lib.sh``, whose URL is graded
    in ``test_entrypoints.py``).
    """

    @pytest.fixture(scope="class")
    @classmethod
    def parsed(cls) -> dict:
        """Return the parsed prod override document."""
        return load_compose(PROD_COMPOSE_OVERRIDE)

    @pytest.mark.parametrize("service_name", ("app", "migrate"))
    def test_db_sslmode_env_var_set(self, parsed: dict, service_name: str) -> None:
        """``DB_SSLMODE=require`` is what the service's entrypoint
        appends as ``?sslmode=`` to the URL it builds: without it the
        web login's URL, or the owner's, would connect without TLS,
        defeating the C-37 fix at the very last hop.
        """
        env = parsed["services"][service_name].get("environment") or {}
        assert env.get("DB_SSLMODE") == "require", (
            f"deploy/docker-compose.prod.yml services.{service_name}"
            f".environment.DB_SSLMODE is not 'require' (audit F-154): "
            f"{env.get('DB_SSLMODE')!r}.  The entrypoint's URL "
            f"construction reads this env var."
        )

    @pytest.mark.parametrize("service_name", ("app", "migrate"))
    def test_pgsslmode_env_var_set(self, parsed: dict, service_name: str) -> None:
        """``PGSSLMODE=require`` is the standard libpq env var: the
        mode of every libpq connection that names none.  On migrate,
        that is the deploy's ``psql`` (``scripts/deploy.sh``'s schemas
        and grants), which takes no URL; on both, the entrypoint's wait
        for the server (``pg_isready``).
        """
        env = parsed["services"][service_name].get("environment") or {}
        assert env.get("PGSSLMODE") == "require", (
            f"deploy/docker-compose.prod.yml services.{service_name}"
            f".environment.PGSSLMODE is not 'require' (audit F-154): "
            f"{env.get('PGSSLMODE')!r}"
        )


# ──────────────────────────────────────────────────────────────────
# scripts/generate_pg_cert.sh: the cert generator helper.
# ──────────────────────────────────────────────────────────────────


class TestGenerateCertScript:
    """``scripts/generate_pg_cert.sh`` is the single source of
    truth for producing the deploy/postgres/server.{crt,key} pair
    with the modes and ownership Postgres requires.  Audit finding
    F-154 / Commit C-37.
    """

    def test_script_is_executable(self) -> None:
        """The committed script has the executable bit set so
        operators can ``./scripts/generate_pg_cert.sh`` directly.
        """
        assert GENERATE_CERT_SCRIPT.is_file(), (
            f"scripts/generate_pg_cert.sh missing at "
            f"{GENERATE_CERT_SCRIPT}"
        )
        # On POSIX systems os.access(X_OK) is the canonical check.
        assert os.access(GENERATE_CERT_SCRIPT, os.X_OK), (
            "scripts/generate_pg_cert.sh is not executable; the "
            "operator would have to chmod +x it manually"
        )

    def test_script_parses_cleanly(self) -> None:
        """``bash -n`` accepts the script."""
        result = subprocess.run(
            ["bash", "-n", str(GENERATE_CERT_SCRIPT)],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        assert result.returncode == 0, (
            f"bash -n failed for {GENERATE_CERT_SCRIPT}:\n"
            f"  stdout: {result.stdout}\n  stderr: {result.stderr}"
        )

    def test_help_runs_without_root(self) -> None:
        """``--help`` must succeed for any user (no sudo / openssl
        check) so an operator can read the doc before they realise
        sudo is needed."""
        result = subprocess.run(
            [str(GENERATE_CERT_SCRIPT), "--help"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        assert result.returncode == 0, (
            f"--help exited non-zero:\n  stdout: {result.stdout}\n"
            f"  stderr: {result.stderr}"
        )
        # The output must mention the load-bearing flags and the
        # finding number so the operator can cross-reference the
        # audit doc.
        for marker in (
            "--days",
            "--cn",
            "--force",
            "F-154",
            "C-37",
            "deploy/postgres",
        ):
            assert marker in result.stdout, (
                f"--help output does not mention {marker!r}"
            )

    def test_refuses_to_run_without_root(self, tmp_path: Path) -> None:
        """Running without sudo must produce a clean error rather
        than a partial cert + chown failure.  The suite runs as a
        user that is not root, on CI and on a developer's machine, and
        as root this refusal cannot be reached: so root fails the test
        rather than skipping it, which would pass a run that never
        graded the refusal.
        """
        assert os.geteuid() != 0, (
            "the suite is running as root, so generate_pg_cert.sh's "
            "refusal to run without root cannot be exercised; run the "
            "suite as a user that is not root"
        )
        result = subprocess.run(
            [
                str(GENERATE_CERT_SCRIPT),
                "--output-dir",
                str(tmp_path),
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        assert result.returncode != 0, (
            "generate_pg_cert.sh succeeded as a non-root user; "
            "the chown step would have failed silently"
        )
        combined = result.stdout + result.stderr
        assert "root" in combined.lower(), (
            "non-root error message does not mention root / sudo: "
            f"{combined!r}"
        )

    def test_validates_days_argument(self, tmp_path: Path) -> None:
        """``--days abc`` must fail with a clear error rather than
        passing the bad value through to openssl.  The output folder
        is the test's own, so a script that skipped the check could
        write nothing into the checkout's deploy/postgres/."""
        result = subprocess.run(
            [
                str(GENERATE_CERT_SCRIPT),
                "--days",
                "abc",
                "--output-dir",
                str(tmp_path),
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        assert result.returncode != 0, (
            "generate_pg_cert.sh accepted --days abc; argument "
            "validation is missing"
        )
        combined = result.stdout + result.stderr
        assert "positive integer" in combined.lower() or \
               "must be a" in combined.lower(), (
            f"non-numeric --days error message is not actionable: "
            f"{combined!r}"
        )

    @pytest.mark.parametrize(
        ("arguments", "group"),
        [((), "70"), (("--postgres-gid", "71"), "71")],
    )
    def test_the_key_is_roots_in_the_postgres_group_at_0640(
        self, tmp_path: Path, arguments: tuple[str, ...], group: str,
    ) -> None:
        """The key is root's, in the postgres group (70 unless
        ``--postgres-gid`` names another), mode 0640, and the cert
        0644: the one owner both postgres and production's deploy take.

        Postgres reads a root-owned key at 0640 or less through its
        group, and production's deploy refuses an entry of its stack's
        folder owned by any account but root (the script's comment on
        POSTGRES_GID).  The test cannot be root, so ``id`` answers 0
        and ``chown`` records what it was asked and the key's mode at
        that moment: the group is given while the key is still 0600,
        before its mode opens it to the group.
        """
        stubs = tmp_path / "stubs"
        stubs.mkdir()
        asked = tmp_path / "chown.log"
        (stubs / "id").write_text("#!/bin/sh\necho 0\n", encoding="utf-8")
        (stubs / "chown").write_text(
            f'#!/bin/sh\nprintf "%s %s %s\\n" "$1" "$2" "$(stat -c %a "$2")" >>"{asked}"\n',
            encoding="utf-8",
        )
        for stub in stubs.iterdir():
            stub.chmod(0o755)
        out = tmp_path / "out"
        result = subprocess.run(
            [str(GENERATE_CERT_SCRIPT), "--output-dir", str(out), "--days", "1", *arguments],
            env={**os.environ, "PATH": f"{stubs}:{os.environ['PATH']}"},
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        key = out / "server.key"
        assert asked.read_text(encoding="utf-8").splitlines() == [f"0:{group} {key} 600"]
        assert stat.S_IMODE(key.stat().st_mode) == 0o640
        assert stat.S_IMODE((out / "server.crt").stat().st_mode) == 0o644


# ──────────────────────────────────────────────────────────────────
# deploy/postgres/ directory shape + .gitignore guard.
# ──────────────────────────────────────────────────────────────────


class TestPostgresDirectoryShape:
    """deploy/postgres/ exists in the repo as the bind-mount source
    path for the cert/key.  It ships with a README and the logins'
    provisioning script (``provision_roles.sh``, ruling#3412 and
    ruling#3413), never the cert/key, which are gitignored.  Audit finding
    F-154 / Commit C-37.
    """

    def test_directory_exists(self) -> None:
        """The directory must exist on disk so ``compose config``
        does not fail to resolve the bind mount source path on a
        fresh checkout."""
        assert POSTGRES_DIR.is_dir(), (
            f"deploy/postgres/ missing at {POSTGRES_DIR}; the "
            f"bind-mount source path in deploy/docker-compose.prod.yml"
            f" would fail to resolve on a fresh clone"
        )

    def test_readme_present(self) -> None:
        """A README documents what the directory is for so a future
        operator does not delete it as "empty"."""
        assert POSTGRES_README.is_file(), (
            f"deploy/postgres/README.md missing at "
            f"{POSTGRES_README}; the directory has no inline doc"
        )

    @pytest.mark.parametrize(
        "marker",
        (
            "F-154",
            "C-37",
            "scripts/generate_pg_cert.sh",
            "server.crt",
            "server.key",
            "0644",
            "0640",
        ),
    )
    def test_readme_documents_marker(self, marker: str) -> None:
        """Each load-bearing reference appears in the README so the
        operator workflow is self-contained."""
        text = POSTGRES_README.read_text(encoding="utf-8")
        assert marker in text, (
            f"deploy/postgres/README.md does not mention {marker!r}; "
            f"operator workflow doc is incomplete"
        )


class TestGitignoreExcludesPostgresKeyAndCert:
    """``deploy/postgres/server.{crt,key}`` must be gitignored so a
    careless ``git add deploy/postgres`` cannot leak the private
    key.  Audit finding F-154 / Commit C-37.
    """

    @pytest.fixture(scope="class")
    @classmethod
    def text(cls) -> str:
        """Return the .gitignore source as a string."""
        return GITIGNORE.read_text(encoding="utf-8")

    def test_server_key_excluded(self, text: str) -> None:
        """``deploy/postgres/server.key`` (the private key) must be
        gitignored.  This is the load-bearing exclusion."""
        assert re.search(
            r"^deploy/postgres/server\.key\b",
            text,
            re.MULTILINE,
        ), (
            ".gitignore does not exclude deploy/postgres/server.key "
            "(audit F-154); the private key could leak via a stray "
            "``git add deploy/postgres``"
        )

    def test_server_cert_excluded(self, text: str) -> None:
        """``deploy/postgres/server.crt`` is also excluded.  The
        cert is operationally treated as private-by-default because
        a future upgrade to ``sslmode=verify-ca`` would promote it
        to a CA cert that operators distribute manually."""
        assert re.search(
            r"^deploy/postgres/server\.crt\b",
            text,
            re.MULTILINE,
        ), (
            ".gitignore does not exclude deploy/postgres/server.crt"
        )


# ──────────────────────────────────────────────────────────────────
# Merge fidelity: ``docker compose config`` carries the C-37 fields.
# ──────────────────────────────────────────────────────────────────


@pytest.mark.docker
class TestMergedComposeCarriesTLS:
    """Run ``docker compose config`` against the merged base + prod
    override and verify the C-37 fields appear on the merged result.

    This is the highest-fidelity check: it exercises the same merge
    logic compose uses at deploy time and catches a regression where
    the override accidentally clobbers a base field.

    Whether it runs is the package conftest's to say; once admitted it
    never skips (finding#4712).
    """

    @pytest.fixture(scope="class")
    @classmethod
    def merged(cls) -> dict:
        """Return the merged base + shared-mode override compose
        document as a parsed dict.

        Class-scoped so the subprocess only runs once per test
        session.
        """
        return rendered(BASE_COMPOSE, PROD_COMPOSE_OVERRIDE)

    def test_merged_db_command_runs_postgres_with_ssl_on(
        self, merged: dict
    ) -> None:
        """The merged db service must carry the ``-c ssl=on`` flag.

        Compose merges scalar / list keys differently per key
        (volumes are additive but command is replacement).  This
        test exercises the actual merge behaviour: even though
        the base file has no command, the override's command
        survives the merge.
        """
        db = merged["services"]["db"]
        command = db.get("command")
        assert isinstance(command, list) and "ssl=on" in command, (
            f"merged db service does not carry ``-c ssl=on``: "
            f"{command!r}"
        )

    def test_merged_db_volumes_include_pgdata_and_certs(
        self, merged: dict
    ) -> None:
        """The merged volumes list must include BOTH the base
        file's ``shekel-prod-pgdata`` mount AND the override's
        cert/key mounts.  Compose merges per-service volume
        lists additively (per the v2 docs); a regression that
        replaces the list would drop pgdata and lose the
        database on next ``up``.
        """
        volumes = merged["services"]["db"].get("volumes") or []
        # Volumes come back in long-form mapping shape after compose
        # config rendering.  Extract the source field for each entry.
        sources = []
        for entry in volumes:
            if isinstance(entry, dict):
                sources.append(str(entry.get("source") or ""))
            elif isinstance(entry, str):
                sources.append(entry)
        # The pgdata volume must survive the merge.
        assert any("shekel-prod-pgdata" in s for s in sources), (
            f"merged db service lost the shekel-prod-pgdata volume "
            f"(would lose all data on next up): {sources!r}"
        )
        # The cert/key bind mounts must be present.
        assert any("server.crt" in s for s in sources), (
            f"merged db service missing server.crt bind mount: "
            f"{sources!r}"
        )
        assert any("server.key" in s for s in sources), (
            f"merged db service missing server.key bind mount: "
            f"{sources!r}"
        )

    @pytest.mark.parametrize("service_name", ("app", "migrate"))
    def test_merged_service_carries_db_sslmode_and_pgsslmode(
        self, merged: dict, service_name: str
    ) -> None:
        """The merged app and migrate services' environments carry
        DB_SSLMODE and PGSSLMODE, so the URL each entrypoint builds
        and every libpq connection naming no mode require TLS, and
        neither is given a database URL the base file could leave in
        plaintext.
        """
        env = merged["services"][service_name].get("environment") or {}
        assert env.get("DB_SSLMODE") == "require", (
            f"merged {service_name} DB_SSLMODE != 'require': "
            f"{env.get('DB_SSLMODE')!r}"
        )
        assert env.get("PGSSLMODE") == "require", (
            f"merged {service_name} PGSSLMODE != 'require': "
            f"{env.get('PGSSLMODE')!r}"
        )
        assert "DATABASE_URL" not in env, (
            f"merged {service_name} is given a DATABASE_URL; its "
            f"entrypoint builds the one it connects by"
        )

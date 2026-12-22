"""``scripts/reconcile_prod_to_canonical.sh`` lays production out for the owner login.

task#3611 of card step#2166 (ruling#3412 and ruling#3413).  The
database container now makes the owner's and the web server's logins with
``deploy/postgres/provision_roles.sh``, reading their passwords as uid 70, and
the migrate service logs in as the owner.  So the reconcile script:

* makes ``secrets/owner_role_password``: ``.env``'s ``OWNER_ROLE_PASSWORD``
  when that holds a real value, else a new URL-safe one, never printed;
* sets each secret file's mode for the container users that read it, on every
  run, a file already there included: 0644 for the three the database
  container reads and for Valkey's, and 0640 for the two the app alone reads,
  which it first gives the group the app service is given (its ``group_add``),
  by ``sudo`` and only where a file is not in it yet (ruling#5384);
* never writes the placeholder its step 4 leaves in ``.env`` into a file as
  the secret, and refuses a migrated secret ``.env`` holds no value for;
* leaves the owner's placeholder in the rewritten ``.env``, which the base
  compose file's interpolation needs;
* copies the provisioning script to the host at 0755, snapshotting a copy
  already there, and its closing text runs it and names its rollback;
* asks the pinned image whether it holds the migrate service's entrypoint
  before it says what to run next, and prints no recreate to a host whose
  image does not (task#4771): under the files it just copied, that
  recreate would leave nothing serving, so it names ``shekel-deploy``.

**The script is never run whole here**: it writes production's
``/opt/docker/shekel`` (a hardcoded ``PROD_ROOT``).  Each test runs some of
its steps, read from its text, with ``PROD_ROOT`` a temporary tree, and
:func:`_run_steps` refuses a piece of text that sets ``PROD_ROOT`` itself, so
the script's own value never reaches a test.  Steps 3, 4 and 7 write under
``$PROD_ROOT`` alone; a step that spelled production's path outright would
still reach it, and none does.  ``docker`` is a stub's, whose ``DOCKER_HOST``
names no daemon: step 3's and step 7's ``docker compose config`` and the
pinned image's answer.  ``sudo`` is a stub's too, which runs nothing: a test
cannot give a file a group its user is not in, so step 3's call is graded by
what it asks and when.  The expected modes are worked from which container user
reads each file (``deploy/docker-compose.prod.yml``, DOCKER SECRETS).
"""
from __future__ import annotations

import functools
import json
import re
import stat
import subprocess
from pathlib import Path

import pytest

# Pylint: ``shekel-private-module-import`` -- the deploy tests' one home of
# the compose files' paths, the db service as parsed and the render the
# production override is graded by: a restatement here would grade its copy.
# pylint: disable-next=shekel-private-module-import
from tests.test_deploy._compose import (
    BASE_COMPOSE,
    PROD_COMPOSE_OVERRIDE,
    RENDER_TIMEOUT_S,
    config,
    production_compose_environment,
    rendered,
    service,
)
from tests.test_scripts._shell import docker_stub, run_bash, section_text

_REPO_ROOT = Path(__file__).resolve().parents[2]
_RECONCILE = _REPO_ROOT / "scripts" / "reconcile_prod_to_canonical.sh"
_PROVISION_ROLES = _REPO_ROOT / "deploy" / "postgres" / "provision_roles.sh"
_DEPLOYMENT_RUNBOOK = _REPO_ROOT / "docs" / "runbook" / "2_deployment.md"

#: What step 4 leaves in ``.env`` for each secret it moves to a file.
_PLACEHOLDER = "replaced_by_docker_secret"

#: The script's placeholder setting, the library it loads and its log, warn
#: and die, read from its text: everything between its paths and its first
#: check.
_HELPERS = section_text(
    _RECONCILE, "SECRET_PLACEHOLDER=", "# Sanity: run from repo root.",
)

#: Each step's heading, and the heading of the step after it (``None``: the
#: step runs to the script's end).
_STEP_ENDS = {"3": "# ── 4.", "4": "# ── 5.", "7": None}

#: Each file under ``secrets/``, the ``.env`` variable it comes from, and the
#: mode its readers need (ruling#5384).
_SECRET_FILES = {
    "secret_key": ("SECRET_KEY", 0o640),
    "totp_encryption_key": ("TOTP_ENCRYPTION_KEY", 0o640),
    "postgres_password": ("POSTGRES_PASSWORD", 0o644),
    "app_role_password": ("APP_ROLE_PASSWORD", 0o644),
    "owner_role_password": ("OWNER_ROLE_PASSWORD", 0o644),
    "valkey_password": ("SHEKEL_VALKEY_PASSWORD", 0o644),
}

#: The files the app alone reads, which step 3 gives the app's group: the app
#: service is given none of the others' groups, so it reads them as "other".
_APP_GROUP_FILES = ("secret_key", "totp_encryption_key")

#: The secrets a ``.env`` must hold a value for, since no new one can be made
#: in their place, each a value no other contains.  Each is one letter
#: repeated, so the committed-secret scan reads none as a key, and the
#: TOTP key's ``=`` shows a value holding one is read whole.
_MIGRATED = {
    "SECRET_KEY": "probe-" + "s" * 32,
    "TOTP_ENCRYPTION_KEY": "probe-" + "t" * 32 + "=",
    "POSTGRES_PASSWORD": "probe-" + "p" * 24,
    "APP_ROLE_PASSWORD": "probe-" + "a" * 24,
    "SHEKEL_VALKEY_PASSWORD": "probe-" + "v" * 24,
}

#: The owner's password as a bundled-mode ``.env`` holds it.
_OWNER = "probe-" + "o" * 24

#: A new password: ``secrets.token_urlsafe(32)``, 32 bytes in 43 characters
#: of the URL-safe alphabet, which a URL carries unencoded.
_NEW_PASSWORD = re.compile(r"[A-Za-z0-9_-]{43}")

#: The image pin step 4 carries forward, the image's full reference (ruling D11), as the
#: render's environment holds it.
_PIN = production_compose_environment()["SHEKEL_IMAGE"]

#: The stub's answers to steps 3 and 7: step 3's render of the repository's
#: compose files and step 7's of the copies, as JSON, each the file
#: ``merged.json`` beside the stub; step 7's merged config as YAML, as the three
#: fields its sanity checks look for; and the pinned image's answer, the status
#: in ``image.status``.
_STUB_ARMS = r"""
    "compose -f "*" config --no-interpolate --format json") cat "$(dirname "$0")/merged.json" ;;
    "compose config") printf 'services:\n  app:\n    read_only: true\n    networks:\n      shekel-frontend: null\nsecrets:\n' ;;
    "compose config --format json") cat "$(dirname "$0")/merged.json" ;;
    "run "*) exit "$(cat "$(dirname "$0")/image.status")" ;;
"""


@functools.cache
def _production_config() -> str:
    """Production's two compose files as ``docker compose config`` renders them, as JSON."""
    return json.dumps(rendered(BASE_COMPOSE, PROD_COMPOSE_OVERRIDE))


def _with_app_groups(groups: list[str] | None) -> str:
    """Production's render (:func:`_production_config`) with the app service given *groups*
    beyond its image's own, or given none at all for ``None``.

    Returns:
        The render, as JSON.
    """
    merged = json.loads(_production_config())
    if groups is None:
        del merged["services"]["app"]["group_add"]
    else:
        merged["services"]["app"]["group_add"] = groups
    return json.dumps(merged)


def _app_group() -> str:
    """The group production's render gives the app service beyond its image's own: its one
    ``group_add`` entry (ruling#5385)."""
    (group,) = json.loads(_production_config())["services"]["app"]["group_add"]
    return group


def _sudo_stub(bin_dir: Path) -> None:
    """Install a ``sudo`` that runs nothing.

    Each call is appended to ``sudo.log`` beside it, a line each: its words, each in
    brackets, then ``mode=`` and the mode its last word's file has at that moment, so a test
    reads what was asked and whether the file was still closed when it was.  It exits the
    status in ``sudo.status``.

    Args:
        bin_dir: Directory placed first on ``PATH``, which already exists.
    """
    stub = bin_dir / "sudo"
    stub.write_text(
        "#!/usr/bin/env bash\n"
        "{ printf '[%s]' \"$@\"; printf ' mode=%s\\n' \"$(stat -c %a \"${@: -1}\")\"; }"
        f" >>'{bin_dir}/sudo.log'\n"
        f"exit \"$(cat '{bin_dir}/sudo.status')\"\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)


def _sudo_calls(tmp_path: Path) -> list[str]:
    """Every call the ``sudo`` stub logged under *tmp_path*, a line each; none when it was
    never called."""
    log = tmp_path / "bin" / "sudo.log"
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def _env_text(values: dict[str, str]) -> str:
    """A ``.env`` setting each of *values*, and the image pin.

    Args:
        values: Each variable's value, by name.

    Returns:
        The file's text.
    """
    lines = [f"{key}={value}" for key, value in values.items()]
    return "\n".join([*lines, f"SHEKEL_IMAGE={_PIN}"]) + "\n"


def _prod_tree(tmp_path: Path, env: dict[str, str]) -> Path:
    """Lay out a temporary ``PROD_ROOT`` as steps 1 and 2 leave one.

    ``secrets/`` at 0700, ``deploy/postgres/`` (which step 1 makes), a
    ``.env`` setting *env*, and the two compose files step 7 snapshots.

    Args:
        tmp_path: pytest's per-test temporary directory.
        env: The ``.env``'s variables.

    Returns:
        The tree's root.
    """
    root = tmp_path / "prod"
    (root / "secrets").mkdir(parents=True)
    (root / "secrets").chmod(0o700)
    (root / "deploy" / "postgres").mkdir(parents=True)
    (root / ".env").write_text(_env_text(env), encoding="utf-8")
    for name in ("docker-compose.yml", "docker-compose.override.yml"):
        (root / name).write_text(f"# the previous {name}\n", encoding="utf-8")
    return root


def _run_steps(tmp_path: Path, root: Path, *steps: str,
               image_status: int = 0, merged: str | None = None,
               sudo_status: int = 0) -> subprocess.CompletedProcess:
    """Run the script's *steps*, read from its text, in order, against *root*.

    The helpers run first, then each step's section, with ``REPO_ROOT`` this
    checkout and ``PROD_ROOT`` *root*.  ``docker`` is a stub answering steps 3
    and 7's questions, and ``sudo`` one that runs nothing (:func:`_sudo_stub`),
    so no test reaches the real one.

    Args:
        tmp_path: pytest's per-test temporary directory, which holds *root*
            and the stubs.
        root: The temporary ``PROD_ROOT``.
        steps: The steps' numbers, ``"3"``, ``"4"`` or ``"7"``.
        image_status: What ``docker run`` on the pinned image exits with: 0
            when it holds the program asked of it, 1 when it does not, any
            other when docker could not run it.
        merged: The merged config as JSON, which steps 3 and 7 are each
            given; production's when omitted.
        sudo_status: What ``sudo`` exits with.

    Returns:
        The completed process.
    """
    pieces = [_HELPERS] + [
        section_text(_RECONCILE, f"# ── {step}.", _STEP_ENDS[step])
        for step in steps
    ]
    for piece in pieces:
        assert "PROD_ROOT=" not in piece, (
            "a piece of the script sets PROD_ROOT; run here, it could write "
            "production:\n" + piece
        )
    assert root.is_relative_to(tmp_path), root
    bin_dir = tmp_path / "bin"
    if not bin_dir.exists():
        docker_stub(bin_dir, arms=_STUB_ARMS)
        _sudo_stub(bin_dir)
    (bin_dir / "image.status").write_text(str(image_status), encoding="utf-8")
    (bin_dir / "sudo.status").write_text(str(sudo_status), encoding="utf-8")
    (bin_dir / "merged.json").write_text(
        _production_config() if merged is None else merged, encoding="utf-8",
    )
    return run_bash(
        'REPO_ROOT="$1"; PROD_ROOT="$2"; shift 2\n'
        'for piece in "$@"; do eval "$piece"; done',
        str(_REPO_ROOT), str(root), *pieces, path_prefix=bin_dir,
    )


def _mode(path: Path) -> int:
    """*path*'s permission bits."""
    return stat.S_IMODE(path.stat().st_mode)


def _output(result: subprocess.CompletedProcess) -> str:
    """Everything *result* printed, both streams."""
    return result.stdout + result.stderr


class TestStepThreeMakesEachFileAtItsReadersMode:
    """Step 3: each file's value, and the mode its readers need."""

    def test_each_file_holds_its_env_value_at_its_mode(self, tmp_path):
        """A bundled-mode ``.env``, its owner's password included: each file
        holds its value's exact bytes, at its mode, and no value is printed."""
        env = {**_MIGRATED, "OWNER_ROLE_PASSWORD": _OWNER}
        root = _prod_tree(tmp_path, env)
        result = _run_steps(tmp_path, root, "3")
        assert result.returncode == 0, _output(result)
        for name, (key, mode) in _SECRET_FILES.items():
            path = root / "secrets" / name
            assert path.read_bytes() == env[key].encode(), name
            assert _mode(path) == mode, (name, oct(_mode(path)))
            assert f"bytes, from .env's {key})" in result.stdout, result.stdout
            assert env[key] not in _output(result), key

    def test_a_host_the_old_script_laid_out_keeps_every_value_and_opens_the_web_login(
        self, tmp_path,
    ):
        """A host the previous script laid out: five files,
        ``app_role_password`` at the 0600 it wrote when the app alone read
        it (the db's uid 70 cannot), ``postgres_password`` at the old
        runbook's 0644, a ``.env`` holding the placeholder for each of the
        five and no ``OWNER_ROLE_PASSWORD``.  Every value is kept, the web
        login's file is opened to 0644, Valkey's too, the two the app alone
        reads go to 0640 in the app's group, and the owner's is new."""
        measured = {
            "secret_key": 0o600, "totp_encryption_key": 0o600,
            "postgres_password": 0o644, "app_role_password": 0o600,
            "valkey_password": 0o640,
        }
        root = _prod_tree(tmp_path, {key: _PLACEHOLDER for key in _MIGRATED})
        for name, mode in measured.items():
            path = root / "secrets" / name
            path.write_text(f"kept-{name}-0123456789", encoding="utf-8")
            path.chmod(mode)
        result = _run_steps(tmp_path, root, "3")
        assert result.returncode == 0, _output(result)
        for name in measured:
            path = root / "secrets" / name
            assert path.read_text(encoding="utf-8") == f"kept-{name}-0123456789"
            assert f"{path} already non-empty -- keeping its value" in result.stderr
        assert _mode(root / "secrets" / "app_role_password") == 0o644
        assert _mode(root / "secrets" / "valkey_password") == 0o644
        for name in _APP_GROUP_FILES:
            assert _mode(root / "secrets" / name) == 0o640, name
        owner = root / "secrets" / "owner_role_password"
        assert _NEW_PASSWORD.fullmatch(owner.read_text(encoding="utf-8"))
        assert _mode(owner) == 0o644

    @pytest.mark.parametrize("name", list(_SECRET_FILES))
    def test_a_file_already_there_at_another_mode_is_set_to_its_own(
        self, tmp_path, name,
    ):
        """Every run sets the mode, so a file left at 0666 is put right, its
        value kept."""
        root = _prod_tree(tmp_path, _MIGRATED)
        path = root / "secrets" / name
        path.write_text("kept-value-0123456789", encoding="utf-8")
        path.chmod(0o666)
        result = _run_steps(tmp_path, root, "3")
        assert result.returncode == 0, _output(result)
        assert path.read_text(encoding="utf-8") == "kept-value-0123456789"
        assert _mode(path) == _SECRET_FILES[name][1], oct(_mode(path))

    @pytest.mark.parametrize(
        "owner", [None, "", _PLACEHOLDER], ids=["absent", "empty", "placeholder"],
    )
    def test_the_owner_password_is_new_when_env_holds_none(self, tmp_path, owner):
        """No real value in ``.env``: a new URL-safe password, at 0644, said
        to be new, and never printed."""
        env = dict(_MIGRATED)
        if owner is not None:
            env["OWNER_ROLE_PASSWORD"] = owner
        root = _prod_tree(tmp_path, env)
        result = _run_steps(tmp_path, root, "3")
        assert result.returncode == 0, _output(result)
        path = root / "secrets" / "owner_role_password"
        password = path.read_text(encoding="utf-8")
        assert _NEW_PASSWORD.fullmatch(password), password
        assert _mode(path) == 0o644
        assert f"wrote {path} (43 bytes, a new password)" in result.stdout
        assert password not in _output(result)

    def test_a_second_run_keeps_the_new_owner_password(self, tmp_path):
        """The password the first run made is the one the database is given,
        so a second run keeps it."""
        root = _prod_tree(tmp_path, _MIGRATED)
        first = _run_steps(tmp_path, root, "3")
        assert first.returncode == 0, _output(first)
        path = root / "secrets" / "owner_role_password"
        made = path.read_text(encoding="utf-8")
        second = _run_steps(tmp_path, root, "3")
        assert second.returncode == 0, _output(second)
        assert path.read_text(encoding="utf-8") == made
        assert f"{path} already non-empty -- keeping its value" in second.stderr

    @pytest.mark.parametrize("key", list(_MIGRATED))
    @pytest.mark.parametrize(
        "value", [None, "", _PLACEHOLDER], ids=["absent", "empty", "placeholder"],
    )
    def test_a_migrated_secret_env_holds_no_value_for_is_refused(
        self, tmp_path, key, value,
    ):
        """It must be the value in use, so none is made: the script stops,
        naming the file and the variable, and the file is never written (the
        placeholder least of all)."""
        env = {k: v for k, v in _MIGRATED.items() if k != key}
        if value is not None:
            env[key] = value
        root = _prod_tree(tmp_path, env)
        name = next(n for n, (k, _) in _SECRET_FILES.items() if k == key)
        result = _run_steps(tmp_path, root, "3")
        assert result.returncode == 1, _output(result)
        target = root / "secrets" / name
        assert (
            f"FATAL: {target} is missing, and {root}/.env holds no value for {key}"
            in result.stderr
        ), result.stderr
        assert not target.exists()


class TestStepThreeGivesTheAppOnlyFilesTheAppsGroup:
    """Step 3: ``secret_key`` and ``totp_encryption_key`` in the group compose gives the app.

    The app service is given one group beyond its image's own (its ``group_add``,
    ruling#5385), whatever image runs, so the two files the app alone reads are of that group
    at 0640 (ruling#5384): this release's image reads them through it, and one from before
    ruling#5382, uid 1000, as their owner.  The invoking user is not in that group, so giving
    it takes ``sudo``.
    """

    def test_each_is_given_the_apps_group_while_it_is_still_closed(self, tmp_path):
        """One ``sudo chgrp`` each, of the group production's render gives the app, asked
        while the file is still at the 0600 it was written at, so it is never open to the
        invoking user's own group; no other file is asked about.  The run says what it
        changed, and asked compose for the repository's two files, unrendered."""
        root = _prod_tree(tmp_path, _MIGRATED)
        result = _run_steps(tmp_path, root, "3")
        assert result.returncode == 0, _output(result)
        group = _app_group()
        paths = [root / "secrets" / name for name in _APP_GROUP_FILES]
        assert _sudo_calls(tmp_path) == [
            f"[chgrp][{group}][{path}] mode=600" for path in paths]
        for path in paths:
            assert f"gave {path} group {group} (it was {path.stat().st_gid})" in result.stdout
        calls = (tmp_path / "bin" / "argv.log").read_text(encoding="utf-8").splitlines()
        assert (
            f"[compose][-f][{_REPO_ROOT}/docker-compose.yml]"
            f"[-f][{_REPO_ROOT}/deploy/docker-compose.prod.yml]"
            "[config][--no-interpolate][--format][json]"
        ) in calls, calls

    def test_the_command_it_asks_compose_with_names_the_apps_group(self, tmp_path):
        """The words step 3 handed the stub, run by the real ``docker compose`` with no
        variable of ``.env``'s set and from another directory: it renders, and names the
        group production's render gives the app.  So the group comes from the compose files
        themselves, and step 3 needs no value step 4 has yet to write."""
        root = _prod_tree(tmp_path, _MIGRATED)
        result = _run_steps(tmp_path, root, "3")
        assert result.returncode == 0, _output(result)
        calls = (tmp_path / "bin" / "argv.log").read_text(encoding="utf-8").splitlines()
        (asked,) = [call for call in calls if call.startswith("[compose][-f]")]
        ran = subprocess.run(
            ["docker", *re.findall(r"\[([^\]]*)\]", asked)], capture_output=True, text=True,
            timeout=RENDER_TIMEOUT_S, check=False, cwd=tmp_path,
            env={"PATH": production_compose_environment()["PATH"]},
        )
        assert ran.returncode == 0, ran.stderr
        assert json.loads(ran.stdout)["services"]["app"]["group_add"] == [_app_group()]

    def test_a_file_already_in_the_apps_group_asks_no_sudo(self, tmp_path):
        """A run that changes no group asks for no password: with the app's group the one
        the files are made in, ``sudo`` is never called and each file is still 0640."""
        root = _prod_tree(tmp_path, _MIGRATED)
        made_in = str((root / "secrets").stat().st_gid)
        result = _run_steps(tmp_path, root, "3", merged=_with_app_groups([made_in]))
        assert result.returncode == 0, _output(result)
        assert _sudo_calls(tmp_path) == []
        assert "gave " not in result.stdout
        for name in _APP_GROUP_FILES:
            assert _mode(root / "secrets" / name) == 0o640, name

    def test_a_refused_sudo_stops_the_run_with_the_file_still_closed(self, tmp_path):
        """``sudo`` exits 1 (a wrong password, or no right to run it): the run stops at the
        first file, naming the command, the file and its group, and the file is left at the
        0600 it was written at, never opened to the invoking user's group; the next file is
        not made."""
        root = _prod_tree(tmp_path, _MIGRATED)
        result = _run_steps(tmp_path, root, "3", sudo_status=1)
        assert result.returncode == 1, _output(result)
        target = root / "secrets" / _APP_GROUP_FILES[0]
        assert (
            f"FATAL: sudo chgrp {_app_group()} {target} failed (exit 1): {target} is left"
            f" in group {target.stat().st_gid} at its mode before this run"
        ) in result.stderr, result.stderr
        assert _mode(target) == 0o600
        assert not (root / "secrets" / _APP_GROUP_FILES[1]).exists()

    @pytest.mark.parametrize("groups", [None, [], "two"], ids=["none", "empty", "two"])
    def test_compose_files_giving_the_app_no_one_group_stop_the_run_first(
        self, tmp_path, groups,
    ):
        """Compose files that give the app no group, or two, name no group for the files:
        the run stops before it writes any file, saying where it looked."""
        root = _prod_tree(tmp_path, _MIGRATED)
        given = [_app_group()] * 2 if groups == "two" else groups
        result = _run_steps(tmp_path, root, "3", merged=_with_app_groups(given))
        assert result.returncode == 1, _output(result)
        assert (
            "FATAL: could not read the app service's one added group (its group_add) from"
            f" the compose files in {_REPO_ROOT}"
        ) in result.stderr, result.stderr
        assert not list((root / "secrets").iterdir())
        assert _sudo_calls(tmp_path) == []


def _env_values(text: str) -> dict[str, str]:
    """The variables an ``.env``'s text sets, by name; comments skipped."""
    return dict(
        line.split("=", 1) for line in text.splitlines()
        if line and not line.startswith("#")
    )


class TestStepFourLeavesAPlaceholderForEachFile:
    """Step 4's ``.env``: a placeholder where each secret was, named in its header."""

    def _rewritten(self, tmp_path: Path, env: dict[str, str]) -> tuple[Path, str]:
        """Run steps 3 and 4 on a tree whose ``.env`` sets *env*.

        Returns:
            The tree's root and the rewritten ``.env``'s text.
        """
        root = _prod_tree(tmp_path, env)
        result = _run_steps(tmp_path, root, "3", "4")
        assert result.returncode == 0, _output(result)
        return root, (root / ".env").read_text(encoding="utf-8")

    def test_each_secret_is_a_placeholder_and_no_value_remains(self, tmp_path):
        """The six secrets' variables hold the placeholder, the owner's among
        them, and no real value is left anywhere in the file."""
        env = {**_MIGRATED, "OWNER_ROLE_PASSWORD": _OWNER}
        _, text = self._rewritten(tmp_path, env)
        values = _env_values(text)
        for key, _ in _SECRET_FILES.values():
            assert values[key] == _PLACEHOLDER, key
        for key, value in env.items():
            assert value not in text, key

    def test_the_compose_files_render_with_it(self, tmp_path):
        """The placeholders are there for the base file's ``${VAR:?...}``:
        the production render, given the rewritten ``.env`` alone, passes.
        Without the owner's placeholder it is refused, naming the variable."""
        _, text = self._rewritten(tmp_path, _MIGRATED)
        env = {"PATH": production_compose_environment()["PATH"], **_env_values(text)}
        result = config(BASE_COMPOSE, PROD_COMPOSE_OVERRIDE, env=env)
        assert result.returncode == 0, result.stderr
        del env["OWNER_ROLE_PASSWORD"]
        refused = config(BASE_COMPOSE, PROD_COMPOSE_OVERRIDE, env=env)
        assert refused.returncode != 0
        assert "OWNER_ROLE_PASSWORD" in refused.stderr, refused.stderr

    def test_its_header_names_every_file_step_three_made(self, tmp_path):
        """Each file under ``secrets/`` is named in the ``.env``'s comments,
        so a reader of the placeholder knows where the value went."""
        root, text = self._rewritten(tmp_path, _MIGRATED)
        comments = "\n".join(
            line for line in text.splitlines() if line.startswith("#")
        )
        made = sorted(path.name for path in (root / "secrets").iterdir())
        assert made == sorted(_SECRET_FILES), made
        for name in made:
            assert re.search(rf"\b{name}\b", comments), name


def _closing_text_names() -> tuple[str, str]:
    """The db service's container and where it mounts the provisioning script.

    Read from ``docker-compose.yml``, the one file declaring both.

    Returns:
        The container's name and the script's path inside it.
    """
    db = service("db")
    targets = [
        volume["target"] for volume in db["volumes"]
        if isinstance(volume, dict)
        and volume.get("source") == "./deploy/postgres/provision_roles.sh"
    ]
    assert len(targets) == 1, db["volumes"]
    return db["container_name"], targets[0]


class TestStepSevenCopiesTheProvisioningScript:
    """Step 7: the host copy of ``deploy/postgres/provision_roles.sh``."""

    def _step_seven(self, tmp_path: Path, root: Path,
                    ) -> tuple[subprocess.CompletedProcess, Path]:
        """Run steps 3, 4 and 7 (the closing text names step 4's backup).

        Returns:
            The completed process and step 7's snapshot directory.
        """
        result = _run_steps(tmp_path, root, "3", "4", "7")
        assert result.returncode == 0, _output(result)
        snapshots = list(root.glob(".reconcile-snapshot-*"))
        assert len(snapshots) == 1, snapshots
        return result, snapshots[0]

    def test_it_is_copied_executable(self, tmp_path):
        """The repo's script, byte for byte, at 0755: the image runs an
        executable hook and sources any other.  None was there, so none is
        snapshotted."""
        root = _prod_tree(tmp_path, _MIGRATED)
        _, snapshot = self._step_seven(tmp_path, root)
        copy = root / "deploy" / "postgres" / "provision_roles.sh"
        assert copy.read_bytes() == _PROVISION_ROLES.read_bytes()
        assert _mode(copy) == 0o755
        assert not (snapshot / "provision_roles.sh.pre-reconcile").exists()

    def test_a_copy_already_there_is_snapshotted_and_the_key_beside_it_is_not(
        self, tmp_path,
    ):
        """The old copy is kept for the rollback, as it was.  The TLS key in
        the same directory is uid 70's and unreadable to the operating user,
        so the directory is never copied: a key made unreadable here would
        fail the run, and none reaches the snapshot."""
        root = _prod_tree(tmp_path, _MIGRATED)
        postgres = root / "deploy" / "postgres"
        old = postgres / "provision_roles.sh"
        old.write_text("#!/bin/sh\n# the previous copy\n", encoding="utf-8")
        old.chmod(0o750)
        key = postgres / "server.key"
        key.write_text("probe key\n", encoding="utf-8")
        key.chmod(0o000)
        try:
            _, snapshot = self._step_seven(tmp_path, root)
        finally:
            key.chmod(0o600)
        kept = snapshot / "provision_roles.sh.pre-reconcile"
        assert kept.read_text(encoding="utf-8") == "#!/bin/sh\n# the previous copy\n"
        assert _mode(kept) == 0o750
        assert old.read_bytes() == _PROVISION_ROLES.read_bytes()
        assert _mode(old) == 0o755, oct(_mode(old))
        assert not list(snapshot.rglob("server.key"))

    def test_the_closing_text_runs_it_before_the_stack_and_names_its_rollback(
        self, tmp_path,
    ):
        """The database comes up alone, the script runs in it, then the
        stack: the migrate service logs in as the owner, whom a database
        made before the script lacks.  The rollback names the snapshot."""
        root = _prod_tree(tmp_path, _MIGRATED)
        result, snapshot = self._step_seven(tmp_path, root)
        container, hook = _closing_text_names()
        lines = [line.strip() for line in result.stdout.splitlines()]
        order = [
            lines.index("docker compose down"),
            lines.index("docker compose up -d --wait db"),
            lines.index(f"docker exec {container} {hook}"),
            lines.index("docker compose up -d"),
        ]
        assert order == sorted(order), lines
        assert (
            f"# and deploy/postgres/provision_roles.sh from"
            f" {snapshot}/provision_roles.sh.pre-reconcile"
        ) in lines, result.stdout


class TestTheClosingTextIsWhatThePinnedImageCanRun:
    """Step 7's last question: can the image ``.env`` pins run under the files just copied?"""

    def _ending(self, tmp_path: Path, **answers: int | str,
                ) -> tuple[subprocess.CompletedProcess, str, Path]:
        """Run steps 3, 4 and 7 with the stub's *answers* (:func:`_run_steps`).

        Returns:
            The completed process, what it printed from the question on, and
            the tree's root.
        """
        root = _prod_tree(tmp_path, _MIGRATED)
        result = _run_steps(tmp_path, root, "3", "4", "7", **answers)
        _, asked, ending = result.stdout.partition("== What to run next")
        assert asked, _output(result)
        return result, ending, root

    @pytest.mark.parametrize("program", [None, "/probe/moved_entrypoint.sh"],
                             ids=["production's files", "files that moved it"])
    def test_the_pin_is_asked_for_the_program_the_copied_files_start(
        self, tmp_path, program,
    ):
        """The image asked is ``.env``'s pin, and the program is the migrate
        service's entrypoint as the merged config names it, so files that
        moved it are asked about where they put it.  The question starts
        nothing of the image's own."""
        merged = json.loads(_production_config())
        if program is None:
            program = service("migrate")["entrypoint"][0]
        else:
            merged["services"]["migrate"]["entrypoint"] = [program]
        result, _, _ = self._ending(tmp_path, merged=json.dumps(merged))
        assert result.returncode == 0, _output(result)
        calls = (tmp_path / "bin" / "argv.log").read_text(encoding="utf-8").splitlines()
        assert [call for call in calls if call.startswith("[run]")] == [
            f"[run][--rm][--entrypoint][/bin/sh][{_PIN}][-c][test -x '{program}']"
        ]

    def test_an_image_that_holds_it_is_given_the_recreate(self, tmp_path):
        """The recreate, and no word against it."""
        result, ending, _ = self._ending(tmp_path, image_status=0)
        assert result.returncode == 0, _output(result)
        assert "RECONCILIATION COMPLETE -- pending recreate." in ending
        assert "    docker compose up -d\n" in ending
        assert "DO NOT RECREATE" not in ending

    def test_an_image_without_it_is_given_no_recreate_and_shekel_deploy(self, tmp_path):
        """An image from before card step#2166, under files whose migrate
        service it cannot run: the text prints no docker command, says which
        image lacks which program, names ``shekel-deploy`` and the runbook's
        section on it to pin one that holds it, and the two paths that hold
        what the run replaced, the snapshot first."""
        result, ending, root = self._ending(tmp_path, image_status=1)
        assert result.returncode == 0, _output(result)
        assert "RECONCILIATION COMPLETE -- DO NOT RECREATE THE STACK." in ending
        assert "docker compose" not in ending, ending
        assert "docker exec" not in ending, ending
        lines = [line.strip() for line in ending.splitlines()]
        assert _PIN in lines, ending
        assert f"holds no {service('migrate')['entrypoint'][0]}," in lines, ending
        (snapshot,) = root.glob(".reconcile-snapshot-*")
        (backup,) = root.glob(".env.bak.*")
        assert lines.index(str(snapshot)) < lines.index(str(backup)), ending
        assert (
            "Then pin an image that holds that program with shekel-deploy"
            " (docs/runbook/2_deployment.md 2.1)"
        ) in " ".join(lines), ending
        runbook = _DEPLOYMENT_RUNBOOK.read_text(encoding="utf-8")
        (section,) = re.findall(r"^### 2\.1 .*?(?=^### )", runbook, flags=re.S | re.M)
        assert "scripts/owner_entrypoint.sh" in section, section

    @pytest.mark.parametrize("status", [125, 126, 127])
    def test_an_image_docker_cannot_ask_stops_the_run_with_neither(
        self, tmp_path, status,
    ):
        """125 is the daemon's own refusal, 126 and 127 a shell that could
        not run: none says whether the image holds the program, so the run
        stops, saying what it could not ask and what state it left."""
        result, ending, _ = self._ending(tmp_path, image_status=status)
        assert result.returncode == 1, _output(result)
        assert "RECONCILIATION COMPLETE" not in ending
        assert "docker compose" not in ending
        program = service("migrate")["entrypoint"][0]
        assert (
            f"FATAL: could not ask the pinned image ({_PIN}) whether it holds"
            f" {program} (docker run exited {status})."
        ) in result.stderr, result.stderr
        assert "no container has changed" in result.stderr

    def test_files_with_no_migrate_service_stop_the_run(self, tmp_path):
        """The merged config names no program to ask for, so no image is
        asked and neither text is printed."""
        merged = json.loads(_production_config())
        del merged["services"]["migrate"]
        result, ending, root = self._ending(tmp_path, merged=json.dumps(merged))
        assert result.returncode == 1, _output(result)
        assert "RECONCILIATION COMPLETE" not in ending
        assert (
            "FATAL: could not read the migrate service's entrypoint from the"
            f" merged config in {root}"
        ) in result.stderr, result.stderr
        log = (tmp_path / "bin" / "docker.log").read_text(encoding="utf-8")
        assert "run --rm" not in log, log

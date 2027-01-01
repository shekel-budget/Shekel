"""What each of CI's three deploys must end in, and what is refused before one starts.

CI makes the deploys themselves before every merge (``ci.yml``'s ``image`` job), so a passing
stack is graded there.  Graded here, in front of a ``docker`` that answers from a table, is what
a passing stack never shows: that each thing a deploy must end in refuses the deploy when it
does not hold, and that a daemon holding a stack is left alone.  The README's blocks are read
from the checkout, and its download and configuration steps run whole, as neither needs a
container.
"""
from __future__ import annotations

import dataclasses
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from app.utils.passkey_origin import relying_party_id
from scripts import postgres_pin
from tools.ci import deploy_runs, repo_root
from tools.ci.deploy_runs import (
    FIND_PASSWORDS,
    GUNICORNS_ENVIRONMENT,
    NIGHTLY,
    NOT_THE_OWNERS,
    RELEASED,
    DeployFailed,
    Install,
    Release,
    _check_deployed,
    _check_the_nightly_jobs,
    _check_web_credentials,
    _own_stack,
    block,
    restore,
    upgrade,
)
from tools.ci.gitcmd import git
from tools.ci.sign_in import SeededOwner, SignInFailed

UNDER_TEST = "shekel:ci"
#: The local name main's release is built under (``ci.yml``'s ``image`` job, ruling#5132).
MAIN = "shekel:main"
#: A ``docker`` that writes its arguments to the file ``LOG`` names and answers by the first row
#: of the file ``ANSWERS`` names (:func:`_rows`) that fits, else with nothing and 0.
DOCKER = f"""#!{sys.executable}
import json, os, sys
said = " ".join(sys.argv[1:])
with open(os.environ["LOG"], "a", encoding="utf-8") as log:
    print(said, file=log)
with open(os.environ["ANSWERS"], encoding="utf-8") as answers:
    rows = json.load(answers)
for part, output, status in rows:
    if part in said:
        print(output)
        sys.exit(status)
"""
#: What ``docker`` answers of a stack a deploy ended well in, the first row that fits winning.
PUBLIC = "pg_database_owner|{pg_database_owner=UC/pg_database_owner,=U/pg_database_owner}"
DEPLOYED = {
    "{{.State.Status}} {{.State.ExitCode}} shekel-prod-migrate": "exited 0",
    "{{.State.FinishedAt}} shekel-prod-migrate": "2026-12-16T17:46:40.123456789Z",
    "{{.State.StartedAt}} shekel-prod-app": "2026-12-16T17:46:40.223456789Z",
    NOT_THE_OWNERS: "0",
    "-d shekel -XAtq -v ON_ERROR_STOP=1 -c SELECT pg_get_userbyid(nspowner)": PUBLIC,
    "-d postgres -XAtq -v ON_ERROR_STOP=1 -c SELECT pg_get_userbyid(nspowner)": PUBLIC,
    "{{.State.Health.Status}} shekel-prod-app": "healthy",
    "{{.State.Health.Status}} shekel-prod-nginx": "healthy",
}


#: The PostgreSQL major the checkout's compose file pins.
PINNED = str(postgres_pin.major(postgres_pin.pinned_image(
    git(repo_root.REPO, "show", "HEAD:docker-compose.yml"))))


def _runs_major(major: str) -> dict[str, str]:
    """The row of a database that runs PostgreSQL ``major``, as its image prints its version."""
    return {"exec shekel-prod-db postgres --version": f"postgres (PostgreSQL) {major}.6"}


def _rows(answers: dict[str, str], status: int = 0) -> str:
    """``answers``, what :data:`DOCKER` prints to a command holding each text, as the file it
    reads: JSON, a ``[text, output, exit status]`` to a row."""
    return json.dumps([[part, output, status] for part, output in answers.items()])


@pytest.fixture(name="signed_in", autouse=True)
def _signed_in(monkeypatch) -> list[str]:
    """Where the seeded owner signed in, each written down in place of a browser's visit."""
    where: list[str] = []
    monkeypatch.setattr(SeededOwner, "sign_in", lambda _owner, base: where.append(base))
    return where


@pytest.fixture(name="answer")
def _answer(tmp_path, monkeypatch) -> Callable[..., None]:
    """Put :data:`DOCKER` first on ``PATH``, answering nothing; a function that sets what it
    answers, in rows like :data:`DEPLOYED`'s, and the exit status of each."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "docker").write_text(DOCKER, encoding="utf-8")
    (bindir / "docker").chmod(0o755)
    log, table = tmp_path / "docker.log", tmp_path / "answers.json"
    log.touch()
    monkeypatch.setenv("PATH", f"{bindir}:/usr/bin:/bin")
    monkeypatch.setenv("LOG", str(log))
    monkeypatch.setenv("ANSWERS", str(table))

    def answers(rows: dict[str, str], status: int = 0) -> None:
        """Answer by ``rows``, each command they fit exiting ``status``."""
        table.write_text(_rows(rows, status), encoding="utf-8")

    answers({})
    return answers


def _asked(tmp_path: Path) -> list[str]:
    """What ``docker`` was asked, a line to a command."""
    return (tmp_path / "docker.log").read_text("utf-8").splitlines()


@pytest.fixture(name="install")
def _install(tmp_path) -> Install:
    """An install in a folder not made yet, the image under test and main's release each of the
    checkout's own index: ``HEAD``'s files in CI, and in the commit hook those of the commit
    being made, so a commit that breaks a step the README names is refused and one that mends it
    is not.  A tree stands where a release has a commit: each is a name git reads files at."""
    # Written from a copy, since git locks the index it writes a tree from, which tests running
    # beside this one would then find locked.
    index = tmp_path / "index"
    held = git(repo_root.REPO, "rev-parse", "--git-path", "index").strip()
    shutil.copy(repo_root.REPO / held, index)
    tree = git(repo_root.REPO, "write-tree", environment={"GIT_INDEX_FILE": str(index)}).strip()
    readme = git(repo_root.REPO, "show", f"{tree}:README.md")
    return Install(tmp_path / "install", 8080,
                   SeededOwner("owner@example.com", "a password of the owner's"), repo_root.REPO,
                   Release(UNDER_TEST, tree, readme), Release(MAIN, tree, readme))


# ------------------------------------------------------------------- the README's blocks


GUIDE = """# Guide

### Start

```bash
# make it
make it
```

1. Once:

   ```bash
   cp a b
   run b
   ```

```bash
cp c d
```

### Update

```bash
run c
```
"""


def test_a_block_is_the_one_under_its_heading_that_runs_the_command():
    """Its lines as the shell reads them, a list item's indentation off; a comment in a block is
    no heading, and another section's block is not this one's."""
    assert block(GUIDE, "### Start", "make it") == "# make it\nmake it\n"
    assert block(GUIDE, "### Start", "run b") == "cp a b\nrun b\n"
    assert block(GUIDE, "### Update", "run") == "run c\n"


@pytest.mark.parametrize(("heading", "command", "said"), [
    ("### Absent", "make it", "no section '### Absent'"),
    ("### Start", "run c", "0 blocks run 'run c'"),
    ("### Start", "cp", "2 blocks run 'cp'"),
])
def test_a_block_the_readme_lacks_or_doubles_is_refused(heading, command, said):
    """A step the README dropped, or moved to another section, fails the deploy that needs it;
    so does a command two blocks run, as either could be the one meant."""
    with pytest.raises(DeployFailed, match=re.escape(said)):
        block(GUIDE, heading, command)


# ------------------------------------------------------------------------ one install


def _settings(install: Install) -> dict[str, str]:
    """The install's ``.env``, each setting by its name."""
    lines = (install.folder / ".env").read_text("utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if re.match(r"[A-Z_]+=", line))


def test_an_install_is_laid_out_by_the_readme_s_own_steps(install, answer):
    """README steps 2 and 3, run: each file the compose file mounts is the commit's, the
    provisioning script executable, and ``.env`` gives a value to every setting the README's
    table requires, the image pinned to the one under test."""
    answer({})
    install.lay_out(install.under_test)
    for name in ("docker-compose.yml", ".env.example", "deploy/nginx-bundled/nginx.conf",
                 "deploy/valkey/users.acl", "deploy/valkey/start.sh",
                 "deploy/postgres/provision_roles.sh"):
        held = git(repo_root.REPO, "show", f"{install.under_test.revision}:{name}")
        assert (install.folder / name).read_text("utf-8") == held, name
    assert (install.folder / "deploy/postgres/provision_roles.sh").stat().st_mode & 0o100
    required = re.findall(r"^\| `(\w+)` \| (?:Yes|With `SEED_USER_EMAIL`) \|",
                          install.under_test.readme, re.MULTILINE)
    assert len(required) == 9, required
    settings = _settings(install)
    example = git(repo_root.REPO, "show", f"{install.under_test.revision}:.env.example")
    for name in required:
        assert settings[name], name
        assert f"\n{name}={settings[name]}\n" not in example, name
    assert settings["SHEKEL_IMAGE"] == UNDER_TEST
    assert settings["NGINX_PORT"] == "8080"
    assert settings["PASSKEY_ORIGIN"] == "http://localhost:8080"


@pytest.mark.parametrize(("port", "origin"), [(80, "http://localhost"),
                                              (8080, "http://localhost:8080")])
def test_an_install_s_origin_is_what_a_browser_writes(install, port, origin):
    """HTTP's own port is left out, as a browser leaves it out: the app's production
    configuration refuses to start on ``http://localhost:80`` (step#2538)."""
    assert dataclasses.replace(install, port=port).origin == origin
    assert relying_party_id(origin) == "localhost"


def test_a_release_s_blocks_install_its_own_image_and_files(install, answer, tmp_path):
    """A block of main's release's README pulls main's image, which no registry is asked for,
    and its files are at main's commit: the stand-ins answer for the release the block installs,
    not for the image under test, here of a commit git does not hold."""
    answer({})
    unheld = dataclasses.replace(install, under_test=dataclasses.replace(
        install.under_test, revision="c" * 40))
    unheld.lay_out(unheld.released)
    assert not [line for line in _asked(tmp_path) if line.startswith("pull")]
    assert f"image inspect --format held: {{{{.Id}}}} {MAIN}" in _asked(tmp_path)
    compose = git(repo_root.REPO, "show", f"{unheld.released.revision}:docker-compose.yml")
    assert (unheld.folder / "docker-compose.yml").read_text("utf-8") == compose
    assert _settings(unheld)["SHEKEL_IMAGE"] == MAIN


def test_an_update_hands_the_database_over_only_where_it_has_no_owner_login(
        install, tmp_path, answer):
    """README "Updating" step 4, "once": an install whose ``.env`` names no owner password gets
    one and the provisioning run, before the new release starts; a second update runs neither."""
    answer(_runs_major(PINNED))
    install.lay_out(install.under_test)
    env = install.folder / ".env"
    env.write_text(re.sub(r"^OWNER_ROLE_PASSWORD=.*\n", "", env.read_text("utf-8"),
                          flags=re.MULTILINE), encoding="utf-8")
    handed = "exec shekel-prod-db /docker-entrypoint-initdb.d/10-provision-roles.sh"
    started = "compose up --pull missing -d --remove-orphans"
    install.update_to(install.under_test)
    assert [line for line in _asked(tmp_path) if line in (handed, started)] == [handed, started]
    password = _settings(install)["OWNER_ROLE_PASSWORD"]
    install.update_to(install.under_test)
    assert [line for line in _asked(tmp_path) if line in (handed, started)] == [
        handed, started, started]
    assert _settings(install)["OWNER_ROLE_PASSWORD"] == password


def test_an_update_moves_the_database_only_where_the_files_pin_another_major(
        install, tmp_path, answer):
    """README "Updating" step 3: the app stopped, the dump written and read back, the volume
    emptied, the new major started on it and the dump loaded, in that order and before the new
    release starts; and none of it where the database runs the major the files pin."""
    answer(_runs_major("9"))
    install.lay_out(install.under_test)
    acts = ["stop shekel-prod-app", "exec shekel-prod-db pg_dump",
            "exec -i shekel-prod-db pg_restore -f /dev/null", "volume rm shekel-prod-pgdata",
            "volume create shekel-prod-pgdata", "compose up --pull missing -d --wait db",
            "exec -i shekel-prod-db pg_restore -U shekel_user -d shekel --single-transaction",
            "exec shekel-prod-db /docker-entrypoint-initdb.d/10-provision-roles.sh",
            "compose up --pull missing -d --remove-orphans"]

    def ran() -> list[str]:
        """Which of ``acts`` docker was asked for, in the order it was asked."""
        return [act for line in _asked(tmp_path) for act in acts if line.startswith(act)]

    install.update_to(install.under_test)
    assert ran() == acts
    answer(_runs_major(PINNED))
    install.update_to(install.under_test)
    assert ran() == [*acts, acts[-1]]


def test_an_update_that_cannot_read_the_running_major_is_refused(install, tmp_path, answer):
    """Not taken for the same major: a stack that is moved without need or started on another
    major's files would be graded as the README's."""
    answer({})
    install.lay_out(install.under_test)
    with pytest.raises(DeployFailed, match="named not both"):
        install.update_to(install.under_test)
    assert not [line for line in _asked(tmp_path) if line.startswith(("compose", "stop"))]


def test_an_update_names_the_passkey_origin_only_where_the_install_predates_it(
        install, answer):
    """README "Updating" step 6, "once": an install from before passkeys, whose ``.env`` has no
    line for the origin, gets one; an update of an install that names its own leaves it."""
    answer(_runs_major(PINNED))
    install.lay_out(install.under_test)
    env = install.folder / ".env"
    env.write_text(re.sub(r"^PASSKEY_ORIGIN=.*\n", "", env.read_text("utf-8"),
                          flags=re.MULTILINE), encoding="utf-8")
    assert "PASSKEY_ORIGIN" not in _settings(install)
    install.update_to(install.under_test)
    assert _settings(install)["PASSKEY_ORIGIN"] == "http://localhost:8080"
    install.set("PASSKEY_ORIGIN", "https://shekel.example.com")
    install.update_to(install.under_test)
    assert _settings(install)["PASSKEY_ORIGIN"] == "https://shekel.example.com"


def test_the_upgrade_starts_from_main_s_release_and_asks_no_registry(
        install, tmp_path, answer, monkeypatch):
    """Run 2: main's release, the image the job built from main's commit (ruling#5132), laid out
    and started by its own README to a healthy app, then updated to the image under test, with
    neither image asked of a registry; then the checks every deploy ends in, which the tests
    below grade."""
    checked: list[str] = []
    for name in ("_check_deployed", "_check_verified", "_check_web_credentials"):
        monkeypatch.setattr(deploy_runs, name,
                            lambda *_args, name=name: checked.append(name))
    answer({"{{.State.Health.Status}} shekel-prod-app": "healthy", **_runs_major(PINNED)})
    upgrade(install)
    asked = _asked(tmp_path)
    assert not [line for line in asked if line.startswith("pull")]
    in_order = [f"image inspect --format held: {{{{.Id}}}} {MAIN}",
                "volume create shekel-prod-pgdata", "compose up --pull missing -d",
                "inspect --format {{.State.Health.Status}} shekel-prod-app",
                f"image inspect --format held: {{{{.Id}}}} {UNDER_TEST}",
                "compose pull --quiet --policy missing",
                "compose up --pull missing -d --remove-orphans"]
    assert [line for line in asked if line in in_order] == in_order
    assert _settings(install)["SHEKEL_IMAGE"] == UNDER_TEST
    assert checked == ["_check_deployed", "_check_verified", "_check_web_credentials"]


# ------------------------------------------------------------------ what each must end in


@pytest.fixture(name="unwaited")
def _unwaited(monkeypatch):
    """The check gives a container no time to be healthy."""
    monkeypatch.setattr(deploy_runs, "_HEALTHY_SECONDS", 0)


def test_a_deploy_that_ended_well_is_signed_in_to(install, answer, signed_in):
    """The control of every case below."""
    answer(DEPLOYED)
    _check_deployed(install)
    assert signed_in == ["http://localhost:8080"]


@pytest.mark.parametrize(("wrong", "said"), [
    ({"{{.State.Status}} {{.State.ExitCode}} shekel-prod-migrate": "exited 3"},
     "is 'exited 3'"),
    ({"{{.State.Status}} {{.State.ExitCode}} shekel-prod-migrate": "running 0"},
     "is 'running 0'"),
    ({"{{.State.StartedAt}} shekel-prod-app": "2026-12-16T17:46:40.023456789Z"},
     "the app started before the deploy finished"),
    ({NOT_THE_OWNERS: "3"}, "3 objects are not shekel_owner's"),
    ({"-d shekel -XAtq -v ON_ERROR_STOP=1 -c SELECT pg_get_userbyid(nspowner)": "shekel_user|"},
     re.escape(f"schema public is 'shekel_user|', not a new database's '{PUBLIC}'")),
    ({"{{.State.Health.Status}} shekel-prod-app": "starting"}, "app is starting after 0 s"),
    ({"{{.State.Health.Status}} shekel-prod-nginx": "unhealthy"},
     "nginx is unhealthy after 0 s"),
])
@pytest.mark.usefixtures("unwaited")
def test_a_deploy_that_did_not_end_as_it_must_is_refused(install, answer, signed_in, wrong, said):
    """Each thing a deploy must end in, alone not holding, and the owner never signed in."""
    assert set(wrong) < set(DEPLOYED)
    answer({**DEPLOYED, **wrong})
    with pytest.raises(DeployFailed, match=said):
        _check_deployed(install)
    assert not signed_in


def test_a_deploy_whose_owner_cannot_sign_in_is_refused(install, answer, monkeypatch):
    """Every container healthy and the database in order, yet the seeded owner is sent back."""
    answer(DEPLOYED)

    def refused(_owner, _base):
        """The password leads back to the sign-in page."""
        raise SignInFailed("the password led to /login")

    monkeypatch.setattr(SeededOwner, "sign_in", refused)
    with pytest.raises(SignInFailed, match="led to /login"):
        _check_deployed(install)


@pytest.mark.usefixtures("answer")
def test_each_nightly_job_is_run_by_its_unit_s_own_command(install, tmp_path):
    """The command is the one the timer's service holds, and it starts the script by its path:
    the cleanup as the database owner, and the forecasts as the web server's own login."""
    install.folder.mkdir()
    _check_the_nightly_jobs(install)
    assert _asked(tmp_path) == [
        "compose run --rm --no-deps --pull never migrate python scripts/audit_cleanup.py",
        "compose run --rm --no-deps --pull never app python scripts/keep_forecasts.py",
    ]


@pytest.mark.parametrize("script", ["audit_cleanup.py", "keep_forecasts.py"])
def test_a_nightly_job_that_fails_refuses_the_deploy(install, answer, script):
    """One that exits non-zero, as a script that cannot find the app does."""
    install.folder.mkdir()
    answer({script: "ModuleNotFoundError: No module named 'app'"}, 1)
    with pytest.raises(DeployFailed, match="exit 1 from docker compose run"):
        _check_the_nightly_jobs(install)


@pytest.mark.parametrize("held", [[], ["docker a", "docker b"]], ids=["none", "two"])
def test_a_unit_that_holds_not_one_command_is_refused(install, answer, tmp_path, held):
    """No command to run, or two to choose from: the check names the file and runs neither."""
    answer({})
    unit = tmp_path / "checkout" / NIGHTLY[0]
    unit.parent.mkdir(parents=True)
    unit.write_text("".join(f"ExecStart={line}\n" for line in held), encoding="utf-8")
    elsewhere = dataclasses.replace(install, checkout=tmp_path / "checkout")
    with pytest.raises(DeployFailed, match=f"holds {len(held)} ExecStart lines, not one"):
        _check_the_nightly_jobs(elsewhere)
    assert not _asked(tmp_path)


#: What the search of a web server that holds its own login's password alone prints.
HELD_WELL = {"APP_ROLE_PASSWORD": [GUNICORNS_ENVIRONMENT], "POSTGRES_PASSWORD": [],
             "OWNER_ROLE_PASSWORD": []}
#: The command that runs the search, its program aside.
SEARCH = "exec --interactive shekel-prod-app python -c"


def test_a_web_server_that_holds_its_own_password_alone_passes(install, tmp_path, answer):
    """The control of the two cases below; and no password is in a command's arguments, which any
    process of the host could read."""
    answer({SEARCH: json.dumps(HELD_WELL)})
    install.lay_out(install.under_test)
    _check_web_credentials(install)
    asked = (tmp_path / "docker.log").read_text("utf-8")
    assert SEARCH in asked
    for name in HELD_WELL:
        assert _settings(install)[name] not in asked, name


@pytest.mark.parametrize(("wrong", "said"), [
    ({"POSTGRES_PASSWORD": [GUNICORNS_ENVIRONMENT, "/home/shekel/app/.env"]},
     "holds POSTGRES_PASSWORD in /proc/1/environ, /home/shekel/app/.env"),
    ({"OWNER_ROLE_PASSWORD": ["/run/secrets/anything"]},
     "holds OWNER_ROLE_PASSWORD in /run/secrets/anything"),
    ({"APP_ROLE_PASSWORD": []}, "did not find the web server's own APP_ROLE_PASSWORD"),
])
def test_a_web_server_that_holds_another_password_or_was_not_read_is_refused(
        install, answer, wrong, said):
    """Either password in any place, named with each; and a search that did not find even the web
    server's own, which would otherwise pass having read nothing."""
    answer({SEARCH: json.dumps({**HELD_WELL, **wrong})})
    install.lay_out(install.under_test)
    with pytest.raises(DeployFailed, match=re.escape(said)):
        _check_web_credentials(install)


def test_an_install_that_gives_no_password_to_search_for_is_refused(install, answer):
    """A setting left blank would be found in every file, and one absent in none."""
    answer({SEARCH: json.dumps(HELD_WELL)})
    install.lay_out(install.under_test)
    install.set("OWNER_ROLE_PASSWORD", "")
    with pytest.raises(DeployFailed, match="gives no OWNER_ROLE_PASSWORD to search for"):
        _check_web_credentials(install)


def test_the_search_finds_a_password_by_its_value_wherever_it_is(tmp_path):
    """The program itself, on a process environment and a file tree of the test's: a password is
    found under a variable of any name, inside a URL, and in a file of any name in any folder; the
    kernel's trees, a link, a pipe and a file it may not read are passed over."""
    superuser, owner, own = "5" * 48, "6" * 48, "7" * 48
    environ, root = tmp_path / "environ", tmp_path / "root"
    environ.write_bytes(f"NOTE=postgresql://a:{superuser}@db/x\0OWN={own}\0".encode())
    for folder in ("app", "run/secrets", "proc/1", "opt/proc"):
        (root / folder).mkdir(parents=True)
    (root / "app/.env").write_text(f"X=1\nANY='{owner}'\n", encoding="utf-8")
    (root / "run/secrets/any_name").write_bytes(b"\xff" + superuser.encode())
    (root / "opt/proc/deep").write_text(owner, encoding="utf-8")
    (root / "proc/1/environ").write_text(owner, encoding="utf-8")
    (root / "app/link").symlink_to(root / "app/.env")
    os.mkfifo(root / "app/pipe")
    (root / "app/refused").write_text(owner, encoding="utf-8")
    (root / "app/refused").chmod(0)
    ran = subprocess.run(
        [sys.executable, "-c", FIND_PASSWORDS, str(root), str(environ)], check=True,
        input=json.dumps({"SUPERUSER": superuser, "OWNER": owner, "OWN": own}),
        capture_output=True, text=True, timeout=30)
    found = {name: sorted(places) for name, places in json.loads(ran.stdout).items()}
    assert found == {
        "SUPERUSER": sorted([str(environ), str(root / "run/secrets/any_name")]),
        "OWNER": [str(root / "app/.env"), str(root / "opt/proc/deep")],
        "OWN": [str(environ)]}


BACKUP = """#!/bin/sh
mkdir -p "${BACKUP_LOCAL_DIR}"
: >"${BACKUP_LOCAL_DIR}/shekel_backup_20261216_124656.sql.gz"
"""
#: A ``restore.sh`` that says ``{said}`` and leaves docker answering of the stack ``{left}``.
RESTORE = "#!/bin/sh\necho '{said}'\ncp '{left}' \"${{ANSWERS}}\"\n"
HANDED = "NOTICE:  shekel_owner and shekel_app provisioned; 123 object(s) handed to shekel_owner."
#: The stack once a later deploy has run on it.
REDEPLOYED = {
    **DEPLOYED,
    "{{.State.FinishedAt}} shekel-prod-migrate": "2026-12-16T17:47:05Z",
    "{{.State.StartedAt}} shekel-prod-app": "2026-12-16T17:47:06Z",
}


def _to_restore(install: Install, said: str, left: dict[str, str]) -> Install:
    """``install``, its checkout's two scripts stand-ins: the restore says ``said``, and leaves
    docker answering of the stack ``left``."""
    checkout = install.folder.parent / "checkout"
    scripts = checkout / "scripts"
    scripts.mkdir(parents=True)
    (checkout / "left.json").write_text(_rows(left), encoding="utf-8")
    (scripts / "backup.sh").write_text(BACKUP, encoding="utf-8")
    (scripts / "restore.sh").write_text(
        RESTORE.format(said=said, left=checkout / "left.json"), encoding="utf-8")
    install.folder.mkdir()
    return dataclasses.replace(install, checkout=checkout)


def test_a_restore_that_hands_over_and_deploys_is_signed_in_to(install, answer, signed_in):
    """The control of every case below."""
    answer(DEPLOYED)
    restore(_to_restore(install, HANDED, REDEPLOYED))
    assert signed_in == ["http://localhost:8080"]


@pytest.mark.parametrize(("said", "left", "refusal"), [
    (HANDED.replace("123", "0"), REDEPLOYED, "handed nothing to shekel_owner"),
    ("Restore complete.", REDEPLOYED, "handed nothing to shekel_owner"),
    (HANDED, DEPLOYED, "the restore's start ran no deploy"),
])
def test_a_restore_must_hand_the_database_over_and_run_the_deploy(
        install, answer, said, left, refusal):
    """A restore whose script hands nothing to the owner, or says nothing of it, or whose start
    runs no deploy of its own, is refused, though the stack it leaves is in order."""
    answer(DEPLOYED)
    with pytest.raises(DeployFailed, match=refusal):
        restore(_to_restore(install, said, left))


# ---------------------------------------------------------------------------- the stack


@pytest.mark.parametrize("held", [{"ps --all": "shekel-prod-db"},
                                  {"volume ls": "shekel-prod-pgdata"}])
def test_a_daemon_that_holds_a_stack_is_refused_and_left_alone(tmp_path, answer, held):
    """A container of the stack's, running or not, or its database volume alone: nothing is
    started, and above all nothing is removed."""
    answer(held)
    (name,) = held.values()
    with pytest.raises(DeployFailed, match=f"already holds a Shekel stack.*{name}"):
        with _own_stack(tmp_path):
            pytest.fail("a stack was made beside the one the daemon holds")
    assert [line.split()[:2] for line in _asked(tmp_path)] == [["ps", "--all"], ["volume", "ls"]]


def test_a_daemon_that_does_not_answer_is_refused(tmp_path, answer):
    """A question that fails is no answer of "no stack"."""
    answer({"ps --all": ""}, status=1)
    with pytest.raises(DeployFailed, match="docker ps --all"):
        with _own_stack(tmp_path):
            pytest.fail("a stack was made on a daemon that did not answer")
    assert len(_asked(tmp_path)) == 1


def test_a_stack_is_removed_whole_and_a_failed_one_s_logs_are_read_first(tmp_path, answer):
    """The containers, networks and volumes by the project's name, then the database volume,
    which compose leaves; after a failure, each container's state and log before either, and the
    failure goes on."""
    answer({})
    removed = ["compose --project-name shekel-prod down --volumes --remove-orphans",
               "volume rm --force shekel-prod-pgdata"]
    with _own_stack(tmp_path):
        pass
    assert _asked(tmp_path)[2:] == removed
    with pytest.raises(DeployFailed, match="planted"):
        with _own_stack(tmp_path):
            raise DeployFailed("planted")
    assert _asked(tmp_path)[6:] == [
        "compose --project-name shekel-prod ps --all",
        "compose --project-name shekel-prod logs --no-color --tail 60", *removed]


def test_the_tool_makes_the_three_deploys_on_two_stacks_and_names_the_one_that_failed(
        monkeypatch, answer, capsys):
    """Exit 0 once all three end as they must, the restore on the upgraded install, each install
    given the image under test and main's release as named; exit 1 naming the run that failed,
    with none after it."""
    answer({})
    made: list[tuple[str, str]] = []
    head = git(repo_root.REPO, "rev-parse", "HEAD").strip()
    given: set[tuple[str, str, str, str]] = set()

    def recorded(name: str, fails: bool = False) -> Callable[[Install], None]:
        """A deploy that writes down its install, then passes or fails."""
        def deploy(install: Install) -> None:
            made.append((name, install.folder.name))
            given.add((install.under_test.image, install.under_test.revision,
                       install.released.image, install.released.revision))
            if fails:
                raise DeployFailed("planted")
        deploy.__name__ = name
        return deploy

    for name in ("from_scratch", "upgrade", "restore"):
        monkeypatch.setattr(deploy_runs, name, recorded(name))
    arguments = ["--image", UNDER_TEST, "--released", MAIN, "--released-revision", head]
    assert deploy_runs.main(arguments) == 0
    assert made == [("from_scratch", "from_scratch"), ("upgrade", "upgrade"),
                    ("restore", "upgrade")]
    assert given == {(UNDER_TEST, head, MAIN, head)}
    made.clear()
    monkeypatch.setattr(deploy_runs, "upgrade", recorded("upgrade", fails=True))
    assert deploy_runs.main(arguments) == 1
    assert [name for name, _folder in made] == ["from_scratch", "upgrade"]
    assert "FAILED, upgrade: planted" in capsys.readouterr().err


def test_the_released_image_is_the_one_the_readme_installs(install):
    """``RELEASED`` is what stands for the image a block installs, so the README must name it:
    renamed there alone, the blocks would install the published release and grade nothing
    new."""
    assert f"docker pull {RELEASED}\n" in install.under_test.readme

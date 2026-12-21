"""``update.sh``, the weekly update's commands on this host (rulings plan#5013, plan#5023), run
against repositories of its own: a bare origin stands in for Gitea's, reached at Gitea's address
through git's ``insteadOf``, and each commit on its ``dev`` holds stand-ins for the Dockerfile's uv
export, uv, the refresh, the publish, the queue, the notice of a release due, Renovate's compose
file and the reading of its log, each labelled with the commit it came in, so a test reads which
commit's code ran.

What these cannot run is the refresh's account reading a copy josh owns: git refuses that clone
unless told the copy is safe, which was measured by hand (2026-12-20, git 2.56.1). Nor do they run
Docker: a stand-in for ``docker`` says what Renovate's run was handed.
"""

import fcntl
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

from tools.ci import gitcmd

SCRIPT = Path(__file__).resolve().with_name("update.sh")
#: Gitea's address for the repository, as /etc/shekel-update/update.env names it.
REPOSITORY = "http://127.0.0.1:3000/owner/name.git"
#: What every git and script run here is handed: no setting of this machine's, and an author.
ENVIRONMENT = {
    "PATH": "/usr/bin:/bin",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "test",
    "GIT_AUTHOR_EMAIL": "test@forge.invalid",
    "GIT_COMMITTER_NAME": "test",
    "GIT_COMMITTER_EMAIL": "test@forge.invalid",
}
#: The variables the stand-in for uv keeps, beside its arguments and where it ran.
UV_KEEPS = ("HOME", "TMPDIR", "UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR", "UV_PYTHON_PREFERENCE")

#: The stand-in for uv: it keeps a line for each run in the file ``UV_LOG`` names, and ``sync``
#: makes a venv whose python is this test's, where there is none.
UV = f"""#!{sys.executable}
import json, os, sys
from pathlib import Path
with open(os.environ["UV_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps({{"label": "LABEL", "args": sys.argv[1:], "cwd": os.getcwd(),
                          **{{name: os.environ.get(name) for name in {UV_KEEPS!r}}}}}) + "\\n")
if sys.argv[1] == "sync" and not Path(".venv/bin/python").exists():
    Path(".venv/bin").mkdir(parents=True)
    Path(".venv/bin/python").symlink_to(sys.executable)
"""
#: The stand-in for ``scripts/dockerfile_uv.sh``: the stand-in for uv, written into the folder
#: it is given, both readable by their owner alone, as BuildKit's export leaves its folder
#: (measured 2026-12-20).
EXPORT = f"""#!/bin/sh
mkdir -m 0700 "$1"
cat > "$1/uv" <<'EOF'
{UV}EOF
chmod 0700 "$1/uv"
"""
#: The stand-in for the refresh: it writes its report into the folder it is given, saying which
#: commit's code it is and where it ran, and exits ``STATUS``.
REFRESH = """import json, os, sys
from pathlib import Path
Path(sys.argv[1]).mkdir(parents=True, exist_ok=True)
Path(sys.argv[1], "summary.md").write_text(json.dumps({"label": "LABEL", "cwd": os.getcwd()}))
sys.exit(STATUS)
"""
#: The stand-in for a command the keyed half runs: it keeps a line in the file ``RAN`` names,
#: saying which command, which commit's code, where and with what, and exits as the variable
#: ``VARIABLE`` says, ``<NAME>_STATUS`` in capitals, else 0.
KEYED = """import json, os, sys
with open(os.environ["RAN"], "a", encoding="utf-8") as ran:
    ran.write(json.dumps({"name": "NAME", "label": "LABEL", "args": sys.argv[1:],
                          "cwd": os.getcwd()}) + "\\n")
sys.exit(int(os.environ.get("VARIABLE", "0")))
"""
#: The stand-in for Renovate's compose file: its label is the commit's.
COMPOSE = "# LABEL\n"
#: The stand-in for the reading of Renovate's log: it keeps a line in the file ``READ_LOG`` names,
#: saying which commit's code it is and what it was handed, and exits ``READ_STATUS``, else 0.
READING = """import json, os, sys
with open(os.environ["READ_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps({"label": "LABEL", "read": sys.stdin.read()}) + "\\n")
sys.exit(int(os.environ.get("READ_STATUS", "0")))
"""
#: The stand-in for docker: it keeps what it was handed in the file ``DOCKER_LOG`` names, the
#: compose file it was given and whether Renovate's settings were beside it, says ``its log`` as
#: Renovate would its own, and exits ``DOCKER_STATUS``, else 0.
DOCKER = f"""#!{sys.executable}
import json, os, sys
from pathlib import Path
compose = Path(sys.argv[sys.argv.index("--file") + 1])
settings = compose.with_name("renovate.yaml")
with open(os.environ["DOCKER_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps({{"args": sys.argv[1:], "compose": compose.read_text(encoding="utf-8"),
                          "settings": settings.read_text(encoding="utf-8"),
                          "token": os.environ.get("RENOVATE_TOKEN"),
                          "repositories": os.environ.get("RENOVATE_REPOSITORIES")}}) + "\\n")
print("its log")
sys.exit(int(os.environ.get("DOCKER_STATUS", "0")))
"""


def git(*args: str, cwd: Path) -> str:
    """One git command in ``cwd``: its output, stripped."""
    return subprocess.run(["git", *args], cwd=cwd, env=ENVIRONMENT, check=True,
                          capture_output=True, text=True).stdout.strip()


@dataclass
class Host:
    """Gitea's repository (``origin``, bare), the clone josh's half runs at (``clone``), the
    folder josh shares (``share``), the refresh's account's own (``folder``), and the files the
    stand-ins keep their runs in."""

    root: Path

    @property
    def origin(self) -> Path:
        """Gitea's repository, where its address leads."""
        return self.root / "owner/name.git"

    @property
    def clone(self) -> Path:
        """The clone josh's half runs at."""
        return self.root / "clone"

    @property
    def share(self) -> Path:
        """The folder josh shares."""
        return self.root / "share"

    @property
    def folder(self) -> Path:
        """The refresh's account's own folder."""
        return self.root / "folder"

    @property
    def credentials(self) -> Path:
        """What systemd hands the unit: Renovate's account's credential."""
        return self.root / "credentials"

    def push(self, label: str, status: int = 0, export: str = EXPORT) -> str:
        """A commit labelled ``label`` made the tip of origin's ``dev``, whatever it held, its
        refresh exiting ``status``, its export ``export``: its id."""
        work = self.root / f"work-{label}"
        keyed = {f"tools/update/{name}.py": KEYED.replace("LABEL", label).replace("NAME", name)
                                                 .replace("VARIABLE", f"{name.upper()}_STATUS")
                 for name in ("gitea_publish", "gitea_queue", "release_told")}
        files = {"scripts/dockerfile_uv.sh": export.replace("LABEL", label),
                 "tools/__init__.py": "", "tools/update/__init__.py": "",
                 "tools/update/refresh.py": REFRESH.replace("LABEL", label)
                                                   .replace("STATUS", str(status)),
                 "forge/updates/docker-compose.yml": COMPOSE.replace("LABEL", label),
                 "forge/updates/renovate.yaml": f"# {label}\n",
                 "forge/updates/renovate_run.py": READING.replace("LABEL", label), **keyed}
        git("init", "--quiet", "--initial-branch=dev", str(work), cwd=self.root)
        for name, text in files.items():
            (work / name).parent.mkdir(parents=True, exist_ok=True)
            (work / name).write_text(text, encoding="utf-8")
        (work / "scripts/dockerfile_uv.sh").chmod(0o755)
        git("add", ".", cwd=work)
        git("commit", "--quiet", "-m", label, cwd=work)
        git("push", "--quiet", "--force", str(self.origin), "dev", cwd=work)
        return git("rev-parse", "HEAD", cwd=work)

    def environment(self, **more: str) -> dict[str, str]:
        """What a unit hands the script: Gitea's address leading to ``origin``, the stand-ins'
        logs, and ``more``."""
        stand_ins = self.root / "bin"
        stand_ins.mkdir(exist_ok=True)
        (stand_ins / "docker").write_text(DOCKER, encoding="utf-8")
        (stand_ins / "docker").chmod(0o755)
        return {**ENVIRONMENT, "PATH": f"{stand_ins}:{ENVIRONMENT['PATH']}",
                "REPOSITORY": REPOSITORY, "GIT_CONFIG_COUNT": "1",
                "GIT_CONFIG_KEY_0": f"url.{self.root}/.insteadOf",
                "GIT_CONFIG_VALUE_0": "http://127.0.0.1:3000/",
                "UV_LOG": str(self.root / "uv.log"), "RAN": str(self.root / "ran.log"),
                "DOCKER_LOG": str(self.root / "docker.log"),
                "READ_LOG": str(self.root / "read.log"), **more}

    def started(self, *args: str | Path, cwd: Path | None = None,
                **more: str) -> subprocess.Popen[str]:
        """``update.sh`` with ``args`` started, at the clone's root unless ``cwd`` says
        elsewhere, handed :meth:`environment` with ``more``."""
        return subprocess.Popen([SCRIPT, *map(str, args)], cwd=cwd or self.clone,
                                env=self.environment(**more), stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)

    def run(self, *args: str | Path, cwd: Path | None = None,
            **more: str) -> subprocess.CompletedProcess[str]:
        """``update.sh`` with ``args``, finished, as :meth:`started` starts it."""
        process = self.started(*args, cwd=cwd, **more)
        out, err = process.communicate(timeout=60)
        return subprocess.CompletedProcess(process.args, process.returncode, out, err)

    def prepared(self, cwd: Path | None = None) -> None:
        """``prepare``, which must succeed."""
        done = self.run("prepare", self.share, cwd=cwd)
        assert done.returncode == 0, done.stderr

    def copied(self) -> str:
        """The commit the copy's ``dev`` holds."""
        return git("rev-parse", "refs/heads/dev", cwd=self.share / "dev.git")

    def at(self) -> str:
        """The commit the clone's checkout holds."""
        return git("rev-parse", "HEAD", cwd=self.clone)

    def log(self, name: str) -> list[dict[str, object]]:
        """Each line the stand-in keeping the log ``name`` (``uv``, ``ran``, ``docker``,
        ``read``) kept."""
        path = self.root / f"{name}.log"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def renovate_credential(self, text: str) -> None:
        """Renovate's account's credential, as systemd hands it, holding ``text``."""
        self.credentials.mkdir(exist_ok=True)
        (self.credentials / "renovate").write_text(text, encoding="utf-8")


@pytest.fixture(name="host")
def _host(tmp_path: Path) -> Host:
    """Gitea's repository holding ``A`` on ``dev``, and josh's clone of it."""
    host = Host(tmp_path)
    host.origin.parent.mkdir()
    git("init", "--quiet", "--bare", "--initial-branch=dev", str(host.origin), cwd=tmp_path)
    host.push("A")
    git("clone", "--quiet", str(host.origin), str(host.clone), cwd=tmp_path)
    return host


def test_prepare_copies_dev_and_exports_that_commits_uv(host: Host) -> None:
    """The copy, made where there is none, holds dev's commit on its ``dev``; its uv is the one
    that commit's own script exported; the clone's checkout is not moved."""
    at = host.at()
    host.prepared()
    assert host.copied() == at
    assert git("for-each-ref", "--format=%(refname)",
               cwd=host.share / "dev.git") == "refs/heads/dev"
    assert '"label": "A"' in (host.share / "uv/uv").read_text(encoding="utf-8")
    assert host.at() == at


def test_the_first_run_makes_the_clone_from_nothing(host: Host) -> None:
    """An empty folder becomes a repository whose origin is Gitea's address, and dev is copied
    from it."""
    empty = host.root / "empty"
    empty.mkdir()
    host.prepared(cwd=empty)
    assert git("config", "remote.origin.url", cwd=empty) == REPOSITORY
    assert host.copied() == git("rev-parse", "HEAD", cwd=host.clone)


def test_the_clone_follows_the_repository_the_environment_names(host: Host) -> None:
    """A clone whose origin is elsewhere fetches from REPOSITORY, and keeps it as its origin."""
    git("remote", "set-url", "origin", "http://127.0.0.1:3000/other/repository.git",
        cwd=host.clone)
    host.prepared()
    assert git("config", "remote.origin.url", cwd=host.clone) == REPOSITORY


def test_josh_s_own_git_settings_are_never_read(host: Host) -> None:
    """His global file names the sessions' token for Gitea's address, which git would ask before
    the unit's: one whose settings send Gitea's address nowhere changes nothing."""
    settings = host.root / "gitconfig"
    settings.write_text('[url "/nowhere/"]\n\tinsteadOf = http://127.0.0.1:3000/\n',
                        encoding="utf-8")
    done = host.run("prepare", host.share, GIT_CONFIG_GLOBAL=str(settings))
    assert done.returncode == 0, done.stderr


def test_the_tools_git_is_handed_the_update_account_s_credential(
        host: Host, monkeypatch: pytest.MonkeyPatch) -> None:
    """The publish, the queue and the notice run git by ``tools/ci/gitcmd.py``, which drops every
    setting handed to it in the environment: asked there for Gitea's password, git answers with the
    unit's credential, and for another address it has none."""
    host.prepared()
    host.credentials.mkdir()
    (host.credentials / "gitea").write_text("username=shekel-update\npassword=its-token\n",
                                            encoding="utf-8")
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(host.credentials))
    asked = "protocol=http\nhost={}\n\n"
    alone = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
             "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": ""}
    answered = gitcmd.git(host.clone, "credential", "fill", stdin=asked.format("127.0.0.1:3000"),
                          environment=alone)
    assert {"username=shekel-update", "password=its-token"} <= set(answered.splitlines())
    elsewhere = gitcmd.run(host.clone, "credential", "fill", stdin=asked.format("127.0.0.1:3001"),
                           environment=alone)
    assert elsewhere.returncode != 0 and "its-token" not in elsewhere.stdout


def test_a_run_waits_for_the_lock_on_the_clone(host: Host) -> None:
    """While another holds the lock on the clone's folder, as flock(1) takes it, nothing is
    fetched or copied; once it lets go, the run goes on."""
    held = os.open(host.clone, os.O_RDONLY)
    try:
        fcntl.flock(held, fcntl.LOCK_EX)
        process = host.started("prepare", host.share)
        time.sleep(1)
        assert process.poll() is None
        assert not host.share.exists()
    finally:
        os.close(held)
    _, err = process.communicate(timeout=60)
    assert process.returncode == 0, err
    assert host.copied() == host.at()


def test_what_prepare_shares_the_refresh_account_can_read(host: Host) -> None:
    """Whatever mask it was started with, and though the export leaves its uv to its owner
    alone: the copy, each of its objects, the uv folder and uv itself, which it runs."""
    done = subprocess.run(["sh", "-c", 'umask 077 && exec "$0" "$@"', SCRIPT, "prepare",
                           str(host.share)],
                          cwd=host.clone, env=host.environment(), capture_output=True, text=True,
                          check=False, timeout=60)
    assert done.returncode == 0, done.stderr
    shared = [host.share / "dev.git", *(host.share / "dev.git").rglob("*"), host.share / "uv",
              host.share / "uv/uv"]
    for path in shared:
        assert path.stat().st_mode & 0o004, path
    for path in [host.share / "uv/uv", *(path for path in shared if path.is_dir())]:
        assert path.stat().st_mode & 0o001, path


def test_prepare_follows_dev_wherever_it_moves(host: Host) -> None:
    """dev made again from nothing, no descendant of what the copy holds: the copy follows it,
    its uv is exported again by the new commit, and nothing of the old uv is left."""
    first = host.at()
    host.prepared()
    (host.share / "uv/left-over").write_text("", encoding="utf-8")
    second = host.push("B")
    host.prepared()
    assert host.copied() == second
    assert sorted(path.name for path in (host.share / "uv").iterdir()) == ["uv"]
    assert '"label": "B"' in (host.share / "uv/uv").read_text(encoding="utf-8")
    assert host.at() == first


def test_a_failed_export_fails_prepare_and_leaves_no_uv(host: Host) -> None:
    """No uv of an earlier week's is left for the refresh to run."""
    host.prepared()
    host.push("B", export="#!/bin/sh\nexit 1\n")
    assert host.run("prepare", host.share).returncode == 1
    assert not (host.share / "uv").exists()


def test_run_refreshes_the_commit_the_copy_holds_in_a_clone_of_its_own(host: Host) -> None:
    """The commit the copy holds, not one dev has moved to since, cloned into its folder with
    its objects copied, none linked to the copy's; the landing group installed by the copy's uv
    with uv's own Python, everything uv writes, and the run's home and temporary files, in its
    folder; then that commit's refresh, writing the folder the publish reads."""
    prepared = host.at()
    host.prepared()
    host.push("B")
    done = host.run("run", host.share, host.folder, cwd=host.root)
    assert done.returncode == 0, done.stderr
    work, checkout = host.folder / "work", host.folder / "work/checkout"
    assert git("rev-parse", "HEAD", cwd=checkout) == prepared
    objects = [path for path in (checkout / ".git/objects").rglob("*") if path.is_file()]
    assert objects and all(path.stat().st_nlink == 1 for path in objects)
    assert host.log("uv") == [{
        "label": "A", "args": ["sync", "--locked", "--only-group", "landing"],
        "cwd": str(checkout), "HOME": str(work), "TMPDIR": str(work / "tmp"),
        "UV_CACHE_DIR": str(work / "cache"), "UV_PYTHON_INSTALL_DIR": str(work / "python"),
        "UV_PYTHON_PREFERENCE": "only-managed"}]
    assert json.loads((host.folder / "out/summary.md").read_text(encoding="utf-8")) == {
        "label": "A", "cwd": str(checkout)}


def test_each_run_starts_from_nothing(host: Host) -> None:
    """Whatever an earlier run left in its folder, its package code's or the refresh's, is gone
    before the clone is made: beside ``work`` too, where uv would read a ``pyproject.toml`` as the
    workspace the clone is in.  What a link there leads to is another's, and stays."""
    host.prepared()
    kept = host.root / "kept"
    kept.write_text("", encoding="utf-8")
    for left in ("work/checkout/planted", "work/cache/planted", "out/major/planted/title.txt",
                 "planted/uv.toml", ".planted"):
        (host.folder / left).parent.mkdir(parents=True, exist_ok=True)
        (host.folder / left).write_text("", encoding="utf-8")
    (host.folder / "link").symlink_to(host.root)
    assert host.run("run", host.share, host.folder, cwd=host.root).returncode == 0
    assert kept.is_file()
    assert sorted(path.name for path in host.folder.iterdir()) == ["out", "work"]
    assert not list(host.folder.rglob("*planted"))
    assert [path.name for path in (host.folder / "out").iterdir()] == ["summary.md"]


def test_the_folder_it_writes_is_readable_by_josh(host: Host) -> None:
    """Whatever mask the run was started with, the publish, another account, can read what the
    refresh wrote."""
    host.prepared()
    done = subprocess.run(["sh", "-c", 'umask 077 && exec "$0" "$@"', SCRIPT, "run",
                           str(host.share), str(host.folder)],
                          cwd=host.root, env=host.environment(), capture_output=True, text=True,
                          check=False, timeout=60)
    assert done.returncode == 0, done.stderr
    for path in (host.folder / "out", host.folder / "out/summary.md"):
        assert path.stat().st_mode & 0o004, path


def test_a_failed_refresh_fails_the_run(host: Host) -> None:
    """Its exit status is the refresh's."""
    host.push("B", status=3)
    host.prepared()
    assert host.run("run", host.share, host.folder, cwd=host.root).returncode == 3


def test_publish_runs_the_commit_the_refresh_read(host: Host) -> None:
    """dev moved since, and the clone moved to it: the clone's checkout is moved back to the
    commit the copy holds, its venv synced to that commit's lock by the copy's uv with uv's own
    Python, and that commit's publish is handed Gitea's address, the refresh's folder and that
    commit."""
    prepared = host.at()
    host.prepared()
    moved = host.push("B")
    git("fetch", "--quiet", str(host.origin), "dev", cwd=host.clone)
    git("switch", "--quiet", "--detach", moved, cwd=host.clone)
    done = host.run("publish", host.share, host.folder)
    assert done.returncode == 0, done.stderr
    assert host.at() == prepared
    assert [(run["label"], run["args"], run["cwd"], run["UV_PYTHON_PREFERENCE"])
            for run in host.log("uv")] == [
        ("A", ["sync", "--quiet", "--locked", "--only-group", "landing"], str(host.clone),
         "only-managed")]
    assert host.log("ran") == [{"name": "gitea_publish", "label": "A",
                                "args": [REPOSITORY, str(host.folder / "out"), prepared],
                                "cwd": str(host.clone)}]


def test_publish_takes_the_commit_from_its_record_alone(host: Host) -> None:
    """A clone that never fetched it, made from nothing, gets the commit from the copy: what
    origin holds now plays no part."""
    prepared = host.at()
    host.prepared()
    host.push("B")
    empty = host.root / "empty"
    empty.mkdir()
    done = host.run("publish", host.share, host.folder, cwd=empty)
    assert done.returncode == 0, done.stderr
    assert git("rev-parse", "HEAD", cwd=empty) == prepared
    assert [run["label"] for run in host.log("ran")] == ["A"]


def test_a_failed_publish_fails_with_its_status(host: Host) -> None:
    """Its exit status is the publish's."""
    host.prepared()
    done = host.run("publish", host.share, host.folder, GITEA_PUBLISH_STATUS="1")
    assert done.returncode == 1


def test_daily_runs_dev_s_tip_queue_then_notice(host: Host) -> None:
    """The clone moved to dev's tip, fetched as it starts, its venv synced by that commit's own
    uv; then that commit's queue, handed Gitea's address, and its notice of a release due, each
    in the clone."""
    tip = host.push("B")
    done = host.run("daily")
    assert done.returncode == 0, done.stderr
    assert host.at() == tip
    assert [(run["label"], run["args"]) for run in host.log("uv")] == [
        ("B", ["sync", "--quiet", "--locked", "--only-group", "landing"])]
    assert host.log("ran") == [
        {"name": "gitea_queue", "label": "B", "args": [REPOSITORY], "cwd": str(host.clone)},
        {"name": "release_told", "label": "B", "args": [], "cwd": str(host.clone)}]


@pytest.mark.parametrize(("queue", "notice", "status"), [
    ("1", "0", 1), ("0", "1", 1), ("3", "4", 3),
], ids=["the queue failed", "the notice failed", "both failed"])
def test_daily_tells_of_a_release_due_whatever_the_queue_did(
        host: Host, queue: str, notice: str, status: int) -> None:
    """Both run each day; the run fails when either did, with the queue's status first."""
    done = host.run("daily", GITEA_QUEUE_STATUS=queue, RELEASE_TOLD_STATUS=notice)
    assert done.returncode == status
    assert [run["name"] for run in host.log("ran")] == ["gitea_queue", "release_told"]


def test_daily_leaves_no_uv_behind(host: Host) -> None:
    """The uv it exported for the day is removed with the run, as TMPDIR holds it."""
    scratch = host.root / "tmp"
    scratch.mkdir()
    assert host.run("daily", TMPDIR=str(scratch)).returncode == 0
    assert not list(scratch.iterdir())


def test_renovate_runs_dev_s_tip_compose_file_with_its_token(host: Host) -> None:
    """dev's tip's compose file, with its settings beside it, run once on docker, handed the
    password of Renovate's credential and the repository Gitea's address names; then gone."""
    host.push("B")
    host.renovate_credential("username=shekel-renovate\npassword=its-token\n")
    scratch = host.root / "tmp"
    scratch.mkdir()
    done = host.run("renovate", CREDENTIALS_DIRECTORY=str(host.credentials), TMPDIR=str(scratch))
    assert done.returncode == 0, done.stderr
    (handed,) = host.log("docker")
    assert handed["args"][0] == "compose"
    assert handed["args"][3:] == ["run", "--rm", "--no-deps", "renovate"]
    assert (handed["compose"], handed["settings"]) == ("# B\n", "# B\n")
    assert (handed["token"], handed["repositories"]) == ("its-token", "owner/name")
    assert not list(scratch.iterdir())


def test_a_failed_renovate_run_fails_with_docker_s_status(host: Host) -> None:
    """Its exit status is Renovate's, as docker passes it on."""
    host.renovate_credential("username=shekel-renovate\npassword=its-token\n")
    done = host.run("renovate", CREDENTIALS_DIRECTORY=str(host.credentials), DOCKER_STATUS="5")
    assert done.returncode == 5


@pytest.mark.parametrize(("docker", "reading", "status"), [
    ("0", "0", 0), ("0", "1", 1), ("5", "1", 5),
], ids=["both passed", "the reading failed", "both failed"])
def test_what_renovate_logged_is_read_by_dev_s_tip(
        host: Host, docker: str, reading: str, status: int) -> None:
    """Renovate exits 0 for a run that did nothing, so dev's tip's own reading of its log is run
    whatever docker's status was, and fails the run too, with docker's status first."""
    host.push("B")
    host.renovate_credential("username=shekel-renovate\npassword=its-token\n")
    done = host.run("renovate", CREDENTIALS_DIRECTORY=str(host.credentials), DOCKER_STATUS=docker,
                    READ_STATUS=reading)
    assert done.returncode == status
    assert host.log("read") == [{"label": "B", "read": "its log\n"}]


@pytest.mark.parametrize("credential", [None, "username=shekel-renovate\n"],
                         ids=["no credential", "no password in it"])
def test_renovate_with_no_token_is_refused(host: Host, credential: str | None) -> None:
    """Exit 2, and the clone untouched."""
    if credential is not None:
        host.renovate_credential(credential)
    empty = host.root / "empty"
    empty.mkdir()
    done = host.run("renovate", cwd=empty, CREDENTIALS_DIRECTORY=str(host.credentials))
    assert done.returncode == 2
    assert done.stderr
    assert not list(empty.iterdir())
    assert host.log("docker") == []


@pytest.mark.parametrize("args", [("prepare", "/a"), ("publish", "/a", "/b"), ("daily",)],
                         ids=["prepare", "publish", "daily"])
def test_a_command_using_the_clone_needs_its_repository(host: Host, args: tuple[str, ...]) -> None:
    """Exit 2, and nothing done."""
    empty = host.root / "empty"
    empty.mkdir()
    done = host.run(*args, cwd=empty, REPOSITORY="")
    assert done.returncode == 2
    assert "REPOSITORY" in done.stderr
    assert not list(empty.iterdir())


@pytest.mark.parametrize("args", [
    (), ("prepare",), ("prepare", "/a", "/b"), ("run", "/a"), ("publish", "/a", "/b", "/c"),
    ("refresh", "/a", "/b"), ("prepare", "share"), ("run", "/a", "folder"),
    ("publish", "share", "/b"), ("daily", "/a"), ("renovate", "/a"),
], ids=["nothing", "prepare with no folder", "prepare with two", "run with one",
        "publish with three", "no such verb", "a relative share", "a relative folder",
        "a relative share to publish", "daily with a folder", "renovate with a folder"])
def test_a_command_line_it_does_not_take_is_refused(host: Host, args: tuple[str, ...]) -> None:
    """Exit 2, and nothing done."""
    done = host.run(*args)
    assert done.returncode == 2
    assert done.stderr
    assert not host.share.exists() and not host.folder.exists()
    assert host.log("ran") == [] and host.log("docker") == []


def test_it_is_installable_as_a_program() -> None:
    """Executable, as a unit runs it."""
    assert os.access(SCRIPT, os.X_OK)

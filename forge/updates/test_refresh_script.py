"""``refresh.sh``, the Monday refresh's two halves on this host (ruling plan#5013), run against
repositories of its own: a bare origin stands in for Gitea's, and each commit on its ``dev`` holds
stand-ins for the Dockerfile's uv export, uv and the refresh, each labelled with the commit it
came in, so a test reads which commit's code ran.

What these cannot run is the refresh's account reading a copy josh owns: git refuses that clone
unless told the copy is safe, which was measured by hand (2026-12-20, git 2.56.1).
"""

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().with_name("refresh.sh")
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
#: makes a venv whose python is this test's.
UV = f"""#!{sys.executable}
import json, os, sys
from pathlib import Path
with open(os.environ["UV_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps({{"label": "LABEL", "args": sys.argv[1:], "cwd": os.getcwd(),
                          **{{name: os.environ.get(name) for name in {UV_KEEPS!r}}}}}) + "\\n")
if sys.argv[1] == "sync":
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


def git(*args: str, cwd: Path) -> str:
    """One git command in ``cwd``: its output, stripped."""
    return subprocess.run(["git", *args], cwd=cwd, env=ENVIRONMENT, check=True,
                          capture_output=True, text=True).stdout.strip()


@dataclass
class Host:
    """Gitea's repository (``origin``, bare), the clone josh's half runs at (``clone``), the
    folder josh shares (``share``), the refresh's account's own (``folder``), and the file the
    stand-in for uv keeps its runs in (``uv_log``)."""

    root: Path

    @property
    def origin(self) -> Path:
        """Gitea's repository."""
        return self.root / "origin.git"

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
    def uv_log(self) -> Path:
        """The stand-in for uv's runs."""
        return self.root / "uv.log"

    def push(self, label: str, status: int = 0, export: str = EXPORT) -> str:
        """A commit labelled ``label`` made the tip of origin's ``dev``, whatever it held, its
        refresh exiting ``status``, its export ``export``: its id."""
        work = self.root / f"work-{label}"
        files = {"scripts/dockerfile_uv.sh": export.replace("LABEL", label),
                 "tools/__init__.py": "", "tools/update/__init__.py": "",
                 "tools/update/refresh.py": REFRESH.replace("LABEL", label)
                                                   .replace("STATUS", str(status))}
        git("init", "--quiet", "--initial-branch=dev", str(work), cwd=self.root)
        for name, text in files.items():
            (work / name).parent.mkdir(parents=True, exist_ok=True)
            (work / name).write_text(text, encoding="utf-8")
        (work / "scripts/dockerfile_uv.sh").chmod(0o755)
        git("add", ".", cwd=work)
        git("commit", "--quiet", "-m", label, cwd=work)
        git("push", "--quiet", "--force", str(self.origin), "dev", cwd=work)
        return git("rev-parse", "HEAD", cwd=work)

    def run(self, *args: str | Path, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        """``refresh.sh`` with ``args``, at the clone's root unless ``cwd`` says elsewhere."""
        return subprocess.run([SCRIPT, *map(str, args)], cwd=cwd or self.clone,
                              env={**ENVIRONMENT, "UV_LOG": str(self.uv_log)},
                              capture_output=True, text=True, check=False, timeout=60)

    def prepared(self) -> None:
        """``prepare``, which must succeed."""
        done = self.run("prepare", self.share)
        assert done.returncode == 0, done.stderr

    def copied(self) -> str:
        """The commit the copy's ``dev`` holds."""
        return git("rev-parse", "refs/heads/dev", cwd=self.share / "dev.git")

    def uv_runs(self) -> list[dict[str, object]]:
        """Each run of the stand-in for uv."""
        return [json.loads(line) for line in self.uv_log.read_text(encoding="utf-8").splitlines()]


@pytest.fixture(name="host")
def _host(tmp_path: Path) -> Host:
    """Gitea's repository holding ``A`` on ``dev``, and josh's clone of it."""
    host = Host(tmp_path)
    git("init", "--quiet", "--bare", "--initial-branch=dev", str(host.origin), cwd=tmp_path)
    host.push("A")
    git("clone", "--quiet", str(host.origin), str(host.clone), cwd=tmp_path)
    return host


def test_prepare_copies_dev_and_exports_that_commits_uv(host: Host) -> None:
    """The copy, made where there is none, holds dev's commit on its ``dev``; its uv is the one
    that commit's own script exported; the clone's checkout is not moved."""
    at = git("rev-parse", "HEAD", cwd=host.clone)
    host.prepared()
    assert host.copied() == at
    assert git("for-each-ref", "--format=%(refname)",
               cwd=host.share / "dev.git") == "refs/heads/dev"
    assert '"label": "A"' in (host.share / "uv/uv").read_text(encoding="utf-8")
    assert git("rev-parse", "HEAD", cwd=host.clone) == at


def test_what_prepare_shares_the_refresh_account_can_read(host: Host) -> None:
    """Whatever mask it was started with, and though the export leaves its uv to its owner
    alone: the copy, each of its objects, the uv folder and uv itself, which it runs."""
    done = subprocess.run(["sh", "-c", 'umask 077 && exec "$0" "$@"', SCRIPT, "prepare",
                           str(host.share)],
                          cwd=host.clone, env=ENVIRONMENT, capture_output=True, text=True,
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
    first = git("rev-parse", "HEAD", cwd=host.clone)
    host.prepared()
    (host.share / "uv/left-over").write_text("", encoding="utf-8")
    second = host.push("B")
    host.prepared()
    assert host.copied() == second
    assert sorted(path.name for path in (host.share / "uv").iterdir()) == ["uv"]
    assert '"label": "B"' in (host.share / "uv/uv").read_text(encoding="utf-8")
    assert git("rev-parse", "HEAD", cwd=host.clone) == first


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
    prepared = git("rev-parse", "HEAD", cwd=host.clone)
    host.prepared()
    host.push("B")
    done = host.run("run", host.share, host.folder, cwd=host.root)
    assert done.returncode == 0, done.stderr
    work, checkout = host.folder / "work", host.folder / "work/checkout"
    assert git("rev-parse", "HEAD", cwd=checkout) == prepared
    objects = [path for path in (checkout / ".git/objects").rglob("*") if path.is_file()]
    assert objects and all(path.stat().st_nlink == 1 for path in objects)
    assert host.uv_runs() == [{
        "label": "A", "args": ["sync", "--locked", "--only-group", "landing"],
        "cwd": str(checkout), "HOME": str(work), "TMPDIR": str(work / "tmp"),
        "UV_CACHE_DIR": str(work / "cache"), "UV_PYTHON_INSTALL_DIR": str(work / "python"),
        "UV_PYTHON_PREFERENCE": "only-managed"}]
    assert json.loads((host.folder / "out/summary.md").read_text(encoding="utf-8")) == {
        "label": "A", "cwd": str(checkout)}


def test_each_run_starts_from_nothing(host: Host) -> None:
    """Whatever an earlier run left in its folder, its package code's or the refresh's, is gone
    before the clone is made."""
    host.prepared()
    for left in ("work/checkout/planted", "work/cache/planted", "out/major/planted/title.txt"):
        (host.folder / left).parent.mkdir(parents=True)
        (host.folder / left).write_text("", encoding="utf-8")
    assert host.run("run", host.share, host.folder, cwd=host.root).returncode == 0
    assert not list(host.folder.rglob("planted"))
    assert [path.name for path in (host.folder / "out").iterdir()] == ["summary.md"]


def test_the_folder_it_writes_is_readable_by_josh(host: Host) -> None:
    """Whatever mask the run was started with, the publish, another account, can read what the
    refresh wrote."""
    host.prepared()
    done = subprocess.run(["sh", "-c", 'umask 077 && exec "$0" "$@"', SCRIPT, "run",
                           str(host.share), str(host.folder)],
                          cwd=host.root, env={**ENVIRONMENT, "UV_LOG": str(host.uv_log)},
                          capture_output=True, text=True, check=False, timeout=60)
    assert done.returncode == 0, done.stderr
    for path in (host.folder / "out", host.folder / "out/summary.md"):
        assert path.stat().st_mode & 0o004, path


def test_a_failed_refresh_fails_the_run(host: Host) -> None:
    """Its exit status is the refresh's."""
    host.push("B", status=3)
    host.prepared()
    assert host.run("run", host.share, host.folder, cwd=host.root).returncode == 3


def test_publish_names_the_commit_the_copy_holds(host: Host) -> None:
    """The publish is handed the repository the clone fetches from, the refresh's folder, and the
    commit the copy holds, not the one dev has moved to since; it runs on the clone's venv."""
    prepared = git("rev-parse", "HEAD", cwd=host.clone)
    host.prepared()
    host.push("B")
    git("fetch", "--quiet", "origin", cwd=host.clone)
    python = host.clone / ".venv/bin/python"
    python.parent.mkdir(parents=True)
    python.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > {host.root}/published\n',
                      encoding="utf-8")
    python.chmod(0o755)
    assert host.run("publish", host.share, host.folder).returncode == 0
    assert (host.root / "published").read_text(encoding="utf-8").splitlines() == [
        "-m", "tools.update.gitea_publish", str(host.origin), str(host.folder / "out"), prepared]


@pytest.mark.parametrize("args", [
    (), ("prepare",), ("prepare", "/a", "/b"), ("run", "/a"), ("publish", "/a", "/b", "/c"),
    ("refresh", "/a", "/b"), ("prepare", "share"), ("run", "/a", "folder"),
    ("publish", "share", "/b"),
], ids=["nothing", "prepare with no folder", "prepare with two", "run with one",
        "publish with three", "no such verb", "a relative share", "a relative folder",
        "a relative share to publish"])
def test_a_command_line_it_does_not_take_is_refused(host: Host, args: tuple[str, ...]) -> None:
    """Exit 2, and nothing done."""
    done = host.run(*args)
    assert done.returncode == 2
    assert done.stderr
    assert not host.share.exists() and not host.folder.exists()


def test_it_is_installable_as_a_program() -> None:
    """Executable, as a unit runs it."""
    assert os.access(SCRIPT, os.X_OK)

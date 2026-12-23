"""``workflow-audit.sh``, the daily workflow audit's runner on this host (ruling#5134), run against
a repository of its own: a bare origin stands in for GitHub's, and each commit on its ``dev``
holds stand-ins for the Dockerfile's uv export, uv and the audit, each labelled with the commit it
came in, so a test reads which commit's code ran and how it was run.

What these cannot run is Docker, uv or zizmor themselves, nor GitHub's address; a first run on
this host, its clone, uv's cache and its Python made from nothing, was measured by hand
(2026-12-21, shekel-workflow-audit.service's time limit).
"""
from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

RUNNER = Path(__file__).resolve().with_name("workflow-audit.sh")
#: What every git and runner run here is handed: no setting of this machine's, and an author.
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
UV_KEEPS = ("UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR", "UV_PYTHON_PREFERENCE")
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
#: it is given, both readable by their owner alone, as BuildKit's export leaves its folder.
EXPORT = f"""#!/bin/sh
mkdir -m 0700 "$1"
cat > "$1/uv" <<'EOF'
{UV}EOF
chmod 0700 "$1/uv"
"""
#: The stand-in for the audit: it keeps a line in the file ``AUDIT_LOG`` names, saying which
#: commit's code it is and where it ran, and exits ``AUDIT_STATUS``, else 0.
AUDIT = """import json, os, sys
with open(os.environ["AUDIT_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps({"label": "LABEL", "cwd": os.getcwd()}) + "\\n")
sys.exit(int(os.environ.get("AUDIT_STATUS", "0")))
"""


def git(*args: str, cwd: Path) -> str:
    """One git command in ``cwd``: its output, stripped."""
    return subprocess.run(["git", *args], cwd=cwd, env=ENVIRONMENT, check=True,
                          capture_output=True, text=True).stdout.strip()


@dataclass
class Host:
    """The repository the runner fetches (``origin``, bare), the service's state folder
    (``state``), the folder its temporary files go in (``tmp``), and the files the stand-ins keep
    their runs in."""

    root: Path

    @property
    def origin(self) -> Path:
        """The repository whose ``dev`` is audited."""
        return self.root / "origin.git"

    @property
    def state(self) -> Path:
        """The service's state folder, which systemd makes."""
        return self.root / "state"

    @property
    def tmp(self) -> Path:
        """Where the runner's temporary folders are made."""
        return self.root / "tmp"

    def commit(self, label: str) -> str:
        """A commit on ``dev`` at ``origin`` whose stand-ins say ``label``: its id."""
        work = self.root / "work"
        if not work.exists():
            git("clone", "--quiet", str(self.origin), str(work), cwd=self.root)
            git("switch", "--quiet", "--orphan", "dev", cwd=work)
        for path, text, mode in (("scripts/dockerfile_uv.sh", EXPORT, 0o755),
                                 ("tools/__init__.py", "", 0o644),
                                 ("tools/update/__init__.py", "", 0o644),
                                 ("tools/update/workflow_audit.py", AUDIT, 0o644),
                                 ("README.md", f"{label}\n", 0o644)):
            file = work / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text.replace("LABEL", label), encoding="utf-8")
            file.chmod(mode)
        git("add", "--all", cwd=work)
        git("commit", "--quiet", "--message", label, cwd=work)
        git("push", "--quiet", "origin", "HEAD:refs/heads/dev", cwd=work)
        return git("rev-parse", "HEAD", cwd=work)

    def run(self, **variables: str) -> subprocess.CompletedProcess[str]:
        """The runner, as the service runs it, handed ``variables`` beside what the service sets
        and where the stand-ins keep their runs."""
        handed = {**ENVIRONMENT, "REPOSITORY": f"file://{self.origin}",
                  "STATE_DIRECTORY": str(self.state), "TMPDIR": str(self.tmp),
                  "UV_LOG": str(self.root / "uv.log"),
                  "AUDIT_LOG": str(self.root / "audit.log"), **variables}
        return subprocess.run([str(RUNNER)], cwd=self.root, env=handed, check=False,
                              capture_output=True, text=True, timeout=60)

    def ran(self, name: str) -> list[dict]:
        """Each run the stand-in keeping ``name``'s log made, in order."""
        log = self.root / f"{name}.log"
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


@pytest.fixture(name="host")
def _host(tmp_path: Path) -> Host:
    """A host where the runner has never run: an origin, and the state and temporary folders
    systemd makes."""
    made = Host(tmp_path)
    git("init", "--quiet", "--bare", str(made.origin), cwd=tmp_path)
    made.state.mkdir()
    made.tmp.mkdir()
    return made


def test_a_first_run_audits_dev_by_its_own_code_and_lock(host: Host) -> None:
    """The clone is made from nothing under the state folder, at dev's tip; its venv is synced to
    that commit's lock by that commit's uv, the dev and landing groups, uv's cache and Python
    beside the clone; and that commit's audit runs in it.  The uv exported is gone after."""
    commit = host.commit("first")
    done = host.run()
    assert (done.returncode, done.stderr) == (0, "")
    clone = host.state / "clone"
    assert git("rev-parse", "HEAD", cwd=clone) == commit
    assert git("remote", "get-url", "origin", cwd=clone) == f"file://{host.origin}"
    assert host.ran("uv") == [{
        "label": "first", "args": ["sync", "--quiet", "--locked", "--only-group", "dev",
                                   "--only-group", "landing"], "cwd": str(clone),
        "UV_CACHE_DIR": f"{host.state}/uv/cache",
        "UV_PYTHON_INSTALL_DIR": f"{host.state}/uv/python",
        "UV_PYTHON_PREFERENCE": "only-managed"}]
    assert host.ran("audit") == [{"label": "first", "cwd": str(clone)}]
    assert f"workflow audit: dev at {commit}" in done.stdout
    assert not list(host.tmp.iterdir())


def test_a_later_run_audits_the_new_tip_whatever_the_checkout_held(host: Host) -> None:
    """dev moved, and a file of the checkout changed since: the run moves the clone to the new
    tip, the change thrown away, and runs the new commit's code."""
    host.commit("first")
    assert host.run().returncode == 0
    (host.state / "clone" / "README.md").write_text("changed\n", encoding="utf-8")
    commit = host.commit("second")
    done = host.run()
    assert (done.returncode, done.stderr) == (0, "")
    clone = host.state / "clone"
    assert git("rev-parse", "HEAD", cwd=clone) == commit
    assert git("status", "--porcelain", "--untracked-files=no", cwd=clone) == ""
    assert [run["label"] for run in host.ran("audit")] == ["first", "second"]
    assert [run["label"] for run in host.ran("uv")] == ["first", "second"]


def test_the_audit_s_failure_is_the_run_s(host: Host) -> None:
    """The audit exits 1, saying so: the runner exits 1, and still removes the uv it exported."""
    host.commit("first")
    done = host.run(AUDIT_STATUS="1")
    assert done.returncode == 1
    assert not list(host.tmp.iterdir())


def test_josh_s_own_git_settings_are_never_read(host: Host) -> None:
    """A global setting that would send the fetch elsewhere, as josh's name a token for Gitea's
    address, is not read: the runner fetches the repository the service names."""
    other = host.root / "other.git"
    git("init", "--quiet", "--bare", str(other), cwd=host.root)
    settings = host.root / "gitconfig"
    settings.write_text(f'[url "file://{other}"]\n\tinsteadOf = file://{host.origin}\n',
                        encoding="utf-8")
    commit = host.commit("first")
    done = host.run(GIT_CONFIG_GLOBAL=str(settings))
    assert (done.returncode, done.stderr) == (0, "")
    assert git("rev-parse", "HEAD", cwd=host.state / "clone") == commit


@pytest.mark.parametrize("unset", ["REPOSITORY", "STATE_DIRECTORY"])
def test_a_run_the_service_did_not_set_up_is_refused(host: Host, unset: str) -> None:
    """Without the repository or the state folder it exits 2, saying which, and makes
    nothing."""
    host.commit("first")
    done = host.run(**{unset: ""})
    assert done.returncode == 2
    assert f"{unset} is not set" in done.stderr
    assert not list(host.state.iterdir())
    assert host.ran("audit") == []

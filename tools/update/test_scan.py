"""The daily image scan (:mod:`tools.update.scan`) of production's image (ruling plan#3822):
production's image read on its daemon and scanned on the rootless one, run with a stand-in for
docker, and the lock's set worked out by a stand-in for uv from this checkout's own commit
(rulings plan#3877, plan#3884), answering ``recorded/tree.json`` (``test_scan_lock.py``).  The
scanner answers the trimmed copy of a real scan, ``recorded/scan.json``, whose judge
``test_scan_judge.py`` tests, and writes the recorded catalog (``recorded/catalog.json``, read
in ``test_scan_seen.py``), which lists each package those matches name at the version they
name it."""
from __future__ import annotations

import json
import os
import platform
import re
import signal
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import private_cluster
from tools.ci.arcs import REPO
from tools.ci.gitcmd import GitError, git
from tools.update import scan, scan_seen

#: The trimmed copy of a real scan.
RECORDED = Path(__file__).resolve().parent / "recorded" / "scan.json"
#: The trimmed copy of a real catalog, the scanner's second report (ruling plan#3875).
CATALOGUED = RECORDED.with_name("catalog.json")
#: The trimmed copy of a real ``uv tree``, the lock's set for the image (ruling plan#3877).
TREE = RECORDED.with_name("tree.json")
#: Real copies of an image's os-release and of its dpkg status file, trimmed to the stanzas of
#: the four Debian packages the recorded catalog lists (``test_scan_debian.py``).
RELEASED, STATUS = RECORDED.with_name("os-release"), RECORDED.with_name("status")
#: The one match of the recorded scan that counts: the interpreter's CRITICAL CVE.
_CRITICAL = scan.Counted("CVE-2026-1999903", "binary", "python", "3.14.8",
                         ("3.11.18", "3.12.16", "3.13.18", "3.14.10", "3.15.2", "3.16.0"),
                         scan.RATINGS.index("critical"), False)


def _recorded() -> dict:
    """The recorded scan, read afresh, so a test may change it."""
    return json.loads(RECORDED.read_text(encoding="utf-8"))


# -- the scan of production's image ----------------------------------------------------------

#: The daemon the stand-in names rootless.
_ROOTLESS = "unix:///run/user/1000/docker.sock"
#: The digest the stand-in's production container runs.
_IMAGE = "sha256:" + "4f19" * 16
#: The commit the stand-in's image was built from: this checkout's own, so the scan reads the
#: lock and the Dockerfile of a commit its git holds.
_BUILT_FROM = git(REPO, "rev-parse", "HEAD").strip()


def _labelled(labels: object) -> dict:
    """The recorded scan as Grype writes it of an image whose labels are ``labels``."""
    scanned = _recorded()
    scanned["source"]["target"]["labels"] = labels
    return scanned


#: What the stand-in's image's python reports of itself: the interpreter the recorded catalog
#: lists (``recorded/catalog.json``), at its version and file, the venv it lists the lock's
#: packages in, production's platform, the release the recorded scan names and the recorded
#: status file, which lists installed the Debian packages the catalog lists.
_REPORTED = {"version": "3.14.8", "executable": "/usr/local/bin/python3.14", "prefix": "/opt/venv",
             "implementation": "cpython", "platform": "linux", "machine": "x86_64",
             "libc": "glibc", "release": {"ID": "debian", "VERSION_ID": "13"},
             "dpkg": STATUS.read_text(encoding="utf-8")}
#: What the stand-in's uv is run with: the lock's set for that image and the groups the
#: Dockerfile installs (ruling plan#3884).
_TREE = ["tree", "--frozen", "--offline", "--python", "cpython", "--python-platform",
         "x86_64-unknown-linux-gnu", "--python-version", "3.14.8", "--format", "json",
         "--no-default-groups", "--group", "server"]


def _command(arguments: list[str]) -> str:
    """The name of the docker command ``arguments`` runs: its first, but a compose run's
    service, ``probe`` or ``scan``, the compose project's teardown, ``down``, and the removal
    of an image's name, ``rm``."""
    if arguments[0] == "compose":
        return "down" if arguments[3] == "down" else arguments[arguments.index("--no-TTY") + 1]
    return "rm" if arguments[:2] == ["image", "rm"] else arguments[0]


class _Docker:
    """A stand-in for docker (:data:`tools.update.scan.Docker`): each call recorded, as its
    daemon, its arguments, the variables it adds and its seconds.  An inspect answers
    ``image``; a save writes the file it names as docker does, 0600; the scanner writes its
    catalog into the catalog's file, the modes of the files it was handed recorded as it runs;
    each command answers its answer (:func:`_command` names it); and each command ``failing``
    names raises as a failed one."""

    def __init__(self, image: str = _IMAGE, failing: frozenset[str] = frozenset(),
                 **answers: bytes) -> None:
        """A stand-in whose inspect answers ``image`` and whose ``failing`` commands fail;
        ``answers`` replace, by name, what it answers otherwise: ``load``, that it loaded
        ``image``; ``tag``, nothing, as docker's tag writes on its standard output;
        ``probe``, :data:`_REPORTED`; ``rm``, that it removed the probe's name; ``scan``, a
        labelled copy of the recorded scan; ``down``, nothing, as compose's teardown writes on
        its standard output; and ``catalog``, what the scanner writes, the recorded catalog."""
        self.calls: list[tuple[str, list[str], dict[str, str], int]] = []
        self.image = image
        self.failing = failing
        self.answers = {"load": f"Loaded image ID: {image}\n".encode(),
                        "tag": b"", "probe": json.dumps(_REPORTED).encode(),
                        "rm": f"Untagged: {scan.PROBED}:a-run-s-tag\n".encode(),
                        "scan": json.dumps(_labelled({scan.REVISION: _BUILT_FROM})).encode(),
                        "down": b"", "catalog": CATALOGUED.read_bytes(), **answers}
        self.modes: tuple[int, ...] | None = None

    def __call__(self, daemon, arguments, added, seconds) -> bytes:
        """One docker command, as the class says."""
        self.calls.append((daemon, list(arguments), dict(added), seconds))
        if (command := _command(list(arguments))) in self.failing:
            raise scan.ScanFailed(f"docker {command} failed")
        if command == "inspect":
            return f"{self.image}\n".encode()
        if command == "save":
            saved = Path(arguments[arguments.index("--output") + 1])
            saved.write_bytes(b"an image")
            saved.chmod(0o600)
            return b""
        if command == "scan":
            self.modes = tuple(stat.S_IMODE(Path(added[name]).stat().st_mode)
                               for name in ("SCAN_IMAGE", "SCAN_CATALOG"))
            Path(added["SCAN_CATALOG"]).write_bytes(self.answers["catalog"])
        return self.answers[command]


class _Uv:
    """A stand-in for uv (:data:`tools.update.scan.Uv`): each call recorded, as its arguments
    and its seconds, with each file of the directory it ran in, by name, and its text; it
    answers ``answer``, the recorded tree, or fails where ``fails``."""

    def __init__(self, answer: bytes = TREE.read_bytes(), fails: bool = False) -> None:
        """A stand-in answering ``answer``, or failing where ``fails``."""
        self.calls: list[tuple[list[str], int]] = []
        self.files: dict[str, str] = {}
        self.directory: Path | None = None
        self.answer = answer
        self.fails = fails

    def __call__(self, directory, arguments, seconds) -> bytes:
        """One uv command, as the class says."""
        self.calls.append((list(arguments), seconds))
        self.directory = directory
        self.files = {path.name: path.read_text(encoding="utf-8")
                      for path in directory.iterdir()}
        if self.fails:
            raise scan.ScanFailed("uv tree failed")
        return self.answer


@pytest.fixture(name="rootless")
def _rootless(monkeypatch):
    """The cluster module's daemon, the rootless one, says it is rootless; and production's
    container is named by this checkout's own deploy script, at its own commit, as CI's
    checkout holds no ``main`` (``test_scan_container.py`` reads main's)."""
    monkeypatch.setattr(private_cluster, "endpoint", lambda: _ROOTLESS)
    monkeypatch.setattr(private_cluster, "asked_rootless", lambda: True)
    monkeypatch.setattr(scan, "DEPLOYED", "HEAD")


def _saved(docker: _Docker) -> Path:
    """The file the stand-in's save wrote."""
    save, = (arguments for _, arguments, _, _ in docker.calls if arguments[0] == "save")
    return Path(save[save.index("--output") + 1])


#: The compose run each service of the scanner's file is run by.
_RUN = ["compose", "--file", str(REPO / scan.COMPOSE), "run", "--rm", "--no-TTY"]
#: The teardown of the scanner's compose project (plan#3864).
_DOWN = ["compose", "--file", str(REPO / scan.COMPOSE), "down"]


#: The name the scan gives its loaded copy of production's image: its repository and a tag of
#: the run's own, a uuid's 32 hex digits (ruling plan#4274).
_PROBE_NAME = re.compile(re.escape(scan.PROBED) + r":[0-9a-f]{32}")


def _named(docker: _Docker) -> str:
    """The name the stand-in's scan handed its first compose command as the image the probe
    runs, which is the run's own (:data:`_PROBE_NAME`)."""
    name = next(added for _, arguments, added, _ in docker.calls
                if arguments[0] == "compose")["SCAN_PROBE"]
    assert _PROBE_NAME.fullmatch(name), name
    return name


def _handed(docker: _Docker) -> dict[str, str]:
    """The variables each compose command of the stand-in's scan is handed: the file its save
    wrote, the catalog's file beside it, and the name of the run's own the probe runs the
    loaded image by (:func:`_named`)."""
    saved = _saved(docker)
    return {"SCAN_IMAGE": str(saved), "SCAN_CATALOG": str(saved.with_name("catalog.json")),
            "SCAN_PROBE": _named(docker)}


@pytest.mark.usefixtures("rootless")
def test_a_scan_reads_production_on_its_daemon_and_scans_the_saved_file_on_the_rootless_one():
    """Production's container's image is read and saved on the system daemon, by its digest;
    on the rootless daemon the saved file is loaded, given a name of the run's own, the
    image's own python run in it by that name and that name removed, no other (rulings
    plan#3876, plan#4274), then the scanner reads the file, world-readable,
    and writes its catalog to a file made for it to write (ruling plan#3875), each run handed
    every variable the compose file names; the commit is the scanned image's label; uv works
    out the lock's set from that commit's lock, for the groups its Dockerfile installs and the
    platform the image's python reported (rulings plan#3877, plan#3884); the scanner's compose
    project is taken down, handed the same variables, so the network compose made for the
    scanner goes too (plan#3864); the files are gone once the scan ends (ruling plan#3822); and
    each Debian package's source is the recorded status file's (ruling plan#4166)."""
    docker, uv = _Docker(), _Uv()
    assert scan.scanned(REPO, docker, uv) == scan.Scanned(_IMAGE, _BUILT_FROM, (_CRITICAL,), {
        "libc-bin": "glibc", "libkrb5-3": "krb5", "openssl": "openssl", "perl": "perl"})
    saved, added, name = str(_saved(docker)), _handed(docker), _named(docker)
    assert docker.calls == [
        (scan.PRODUCTION, ["inspect", "--format", "{{.Image}}", "shekel-prod-app"], {},
         scan.DOCKER_SECONDS),
        (scan.PRODUCTION, ["save", "--output", saved, _IMAGE], {}, scan.DOCKER_SECONDS),
        (_ROOTLESS, ["load", "--input", saved], {}, scan.DOCKER_SECONDS),
        (_ROOTLESS, ["tag", _IMAGE, name], {}, scan.DOCKER_SECONDS),
        (_ROOTLESS, [*_RUN, "probe", scan.REPORT], added, scan.DOCKER_SECONDS),
        (_ROOTLESS, ["image", "rm", name], {}, scan.DOCKER_SECONDS),
        (_ROOTLESS, [*_RUN, "scan"], added, scan.SCAN_SECONDS),
        (_ROOTLESS, _DOWN, added, scan.DOCKER_SECONDS)]
    assert docker.modes == (0o644, 0o666)
    assert not Path(saved).parent.exists()
    assert uv.calls == [(_TREE, scan.UV_SECONDS)]
    assert uv.files == {name: git(REPO, "cat-file", "blob", f"{_BUILT_FROM}:{name}")
                        for name in ("pyproject.toml", "uv.lock")}
    assert uv.directory is not None and not uv.directory.exists()


#: The probe's script, its fourth argument, run with its reads of os-release, which
#: ``platform`` opens first at ``/etc/os-release``, and of the file its third names, dpkg's
#: status file, pointed at the copies its first and second name, as this host need hold neither.
_POINTED = ("import builtins, sys; real = builtins.open; "
            "paths = {'/etc/os-release': sys.argv[1], sys.argv[3]: sys.argv[2]}; "
            "builtins.open = lambda file, *more, **named: real(paths.get(file, file), *more, "
            "**named); exec(sys.argv[4])")


def test_the_probe_s_script_reports_this_interpreter_as_the_scan_reads_it():
    """The script the probe runs, run by this interpreter, its reads of the image's files
    pointed at the recorded copies: its report reads as this one's version, the real path of
    the file it runs from, its venv and its platform, and holds the copies' release and text."""
    done = subprocess.run([sys.executable, "-I", "-c", _POINTED, str(RELEASED), str(STATUS),
                           scan_seen.STATUS, scan.REPORT], capture_output=True, check=True)
    assert scan.reported(done.stdout).interpreter == scan.Interpreter(
        ".".join(map(str, sys.version_info[:3])), os.path.realpath(sys.executable), sys.prefix,
        sys.implementation.name, sys.platform, platform.machine(), platform.libc_ver()[0])
    written = json.loads(done.stdout)
    assert (written["release"], written["dpkg"]) == ({"ID": "debian", "VERSION_ID": "13"},
                                                     STATUS.read_text(encoding="utf-8"))


@pytest.mark.usefixtures("rootless")
def test_a_venv_that_is_not_the_lock_s_set_refuses_the_scan():
    """uv's set for the image lacking a package the catalog lists in the venv: the scan is
    refused, naming it (ruling plan#3788), the lock's files gone all the same."""
    tree = json.loads(TREE.read_text(encoding="utf-8"))
    del tree["resolution"]["alembic==1.20.0@registry+https://pypi.org/simple"]
    uv = _Uv(json.dumps(tree).encode())
    with pytest.raises(scan.NotAScan, match="in it, but not in the lock's set: alembic 1.20.0$"):
        scan.scanned(REPO, _Docker(), uv)
    assert uv.directory is not None and not uv.directory.exists()


@pytest.mark.usefixtures("rootless")
def test_a_uv_that_fails_fails_the_scan_its_lock_s_files_gone():
    """A uv that cannot work the set out is a scan that could not run, never a clean one."""
    uv = _Uv(fails=True)
    with pytest.raises(scan.ScanFailed, match="^uv tree failed$"):
        scan.scanned(REPO, _Docker(), uv)
    assert uv.directory is not None and not uv.directory.exists()


@pytest.mark.usefixtures("rootless")
def test_an_image_built_from_a_commit_this_checkout_lacks_runs_no_uv():
    """The lock is read from the git of the checkout the scan runs from, which must hold the
    commit the image was built from: one it lacks fails the scan, uv never run."""
    lacking = "0123456789abcdef" * 2 + "01234567"
    uv = _Uv()
    with pytest.raises(GitError, match=f"cat-file blob {lacking}:Dockerfile"):
        scan.scanned(REPO, _Docker(scan=json.dumps(_labelled({scan.REVISION: lacking})).encode()),
                     uv)
    assert not uv.calls


@pytest.mark.usefixtures("rootless")
def test_an_image_whose_python_uv_cannot_be_told_of_runs_no_uv():
    """An image whose python is no CPython is refused before uv runs (ruling plan#3877)."""
    uv = _Uv()
    with pytest.raises(scan.NotAScan, match="the image's python is pypy"):
        scan.scanned(REPO, _Docker(probe=json.dumps({**_REPORTED, "implementation": "pypy"})
                                   .encode()), uv)
    assert not uv.calls


@pytest.mark.usefixtures("rootless")
@pytest.mark.parametrize("failing", ["probe", "scan"])
def test_the_run_s_name_is_removed_before_the_scanner_runs_however_the_probe_ends(failing):
    """The name the scan gives its loaded copy of production's image stands on the rootless
    daemon only while the probe runs: removed after a probe that fails, which is then the
    failure, and before the scanner runs."""
    docker = _Docker(failing=frozenset({failing}))
    with pytest.raises(scan.ScanFailed, match=f"^docker {failing} failed$"):
        scan.scanned(REPO, docker, _Uv())
    commands = [_command(arguments) for _, arguments, _, _ in docker.calls]
    assert commands[2:] == ["load", "tag", "probe", "rm",
                            *(["scan"] if failing == "scan" else []), "down"]


@pytest.mark.usefixtures("rootless")
@pytest.mark.parametrize("probe_fails", [False, True])
def test_a_removal_that_fails_is_reported_never_read_as_a_clean_scan(probe_fails):
    """The scan's name for its loaded image left on the rootless daemon fails the scan, the
    scanner never run; the failure names it, and the probe's own failure where the removal
    followed one."""
    docker = _Docker(failing=frozenset({"rm", *(["probe"] if probe_fails else [])}))
    with pytest.raises(scan.ScanFailed) as failed:
        scan.scanned(REPO, docker, _Uv())
    assert str(failed.value) == (
        f"the name {_named(docker)} given the copy of production's image loaded onto "
        f"{_ROOTLESS} was not removed: docker rm failed"
        + (", after this failure: docker probe failed" if probe_fails else ""))
    assert "scan" not in [_command(arguments) for _, arguments, _, _ in docker.calls]


@pytest.mark.usefixtures("rootless")
def test_a_load_that_names_another_image_runs_no_probe():
    """The probe runs the image the load says it loaded, production's, or nothing runs; the
    scan named nothing, so it removes nothing (ruling plan#4274)."""
    docker = _Docker(load=b"Loaded image: shekel:latest\n")
    with pytest.raises(scan.ScanFailed, match=f"loaded no image {_IMAGE}, production's"):
        scan.scanned(REPO, docker, _Uv())
    assert [_command(arguments) for _, arguments, _, _ in docker.calls][2:] == ["load", "down"]


@pytest.mark.usefixtures("rootless")
def test_a_tag_that_fails_removes_nothing():
    """A tag that fails gave the loaded image no name of the run's: the probe never runs, and
    the scan removes nothing, as any name the image holds is another's (ruling plan#4274)."""
    docker = _Docker(failing=frozenset({"tag"}))
    with pytest.raises(scan.ScanFailed, match="^docker tag failed$"):
        scan.scanned(REPO, docker, _Uv())
    assert [_command(arguments) for _, arguments, _, _ in docker.calls][2:] == ["load", "tag",
                                                                                "down"]


@pytest.mark.usefixtures("rootless")
def test_each_scan_names_the_loaded_image_by_a_tag_of_its_own():
    """Two scans give production's image two names, each the scan's repository and a tag of
    the run's own, so neither removes a name the other made (ruling plan#4274)."""
    names = []
    for _ in range(2):
        docker = _Docker()
        scan.scanned(REPO, docker, _Uv())
        names.append(_named(docker))
    assert names[0] != names[1]


@pytest.mark.usefixtures("rootless")
@pytest.mark.parametrize("failing", ["load", "tag", "probe", "scan"])
def test_the_compose_project_is_taken_down_however_its_runs_end(failing):
    """A load, a tag, a probe or a scanner that fails: the scanner's compose project is taken
    down all the same, last, on the rootless daemon, handed the variables the runs are, and the
    failure is the one that ended the runs (plan#3864)."""
    docker = _Docker(failing=frozenset({failing}))
    with pytest.raises(scan.ScanFailed, match=f"^docker {failing} failed$"):
        scan.scanned(REPO, docker, _Uv())
    assert docker.calls[-1] == (_ROOTLESS, _DOWN, _handed(docker), scan.DOCKER_SECONDS)
    assert [_command(arguments) for _, arguments, _, _ in docker.calls].count("down") == 1


@pytest.mark.usefixtures("rootless")
@pytest.mark.parametrize(("failing", "answers", "after"), [
    (frozenset(), {}, ""),
    (frozenset({"scan"}), {}, ", after this failure: docker scan failed"),
    (frozenset(), {"probe": b"Traceback"},
     ", after this failure: the image's python's report: it is no JSON: Expecting value: line 1 "
     "column 1 (char 0)"),
], ids=["clean_scan", "scanner_failed", "scan_refused"])
def test_a_teardown_that_fails_is_reported_never_read_as_a_clean_scan(failing, answers, after):
    """A compose project left standing fails the scan, a scan that was clean among them, and no
    lock's set is worked out; the failure says so, and names what ended the runs where the
    teardown followed a failure or a refusal; the files are gone all the same."""
    docker, uv = _Docker(failing=failing | {"down"}, **answers), _Uv()
    said = (f"the scanner's compose project on {_ROOTLESS} was not taken down: docker down "
            f"failed{after}")
    with pytest.raises(scan.ScanFailed, match=f"^{re.escape(said)}$"):
        scan.scanned(REPO, docker, uv)
    assert not uv.calls
    assert not _saved(docker).parent.exists()


@pytest.mark.usefixtures("rootless")
@pytest.mark.parametrize(("answers", "said"), [
    ({"catalog": b""}, "the scanner's catalog: it is no JSON"),
    ({"probe": b"Traceback"}, "the image's python's report: it is no JSON"),
    ({"probe": json.dumps({**_REPORTED, "version": "3.14.9"}).encode()},
     "lists no binary package python at 3.14.9 found at /usr/local/bin/python3.14"),
], ids=["no_catalog_written", "no_report", "another_interpreter"])
def test_a_scan_that_did_not_see_the_interpreter_is_refused(answers, said):
    """A scanner that wrote no catalog, a probe that reported nothing, or a catalog that lists
    not the interpreter the image runs: the scan is refused (ruling plan#3788), the files gone
    all the same."""
    docker = _Docker(**answers)
    with pytest.raises(scan.NotAScan, match=re.escape(said)):
        scan.scanned(REPO, docker, _Uv())
    assert not _saved(docker).parent.exists()


@pytest.mark.parametrize("asked, said", [(False, "is not rootless"),
                                         (None, "could not be asked what it is")])
def test_a_scanner_daemon_not_rootless_refuses_the_scan_before_production_is_read(
        asked, said, monkeypatch):
    """No sanction lets the scanner run on another daemon than a rootless one, and the refusal
    comes before any read of production, saying how to start the rootless daemon."""
    monkeypatch.setattr(private_cluster, "endpoint", lambda: "")
    monkeypatch.setattr(private_cluster, "asked_rootless", lambda: asked)
    monkeypatch.setenv("SHEKEL_ALLOW_HOST_DOCKER", "1")
    docker = _Docker()
    with pytest.raises(scan.ScanFailed, match=f"docker's default daemon {said}: start it"):
        scan.scanned(REPO, docker, _Uv())
    assert not docker.calls


@pytest.mark.usefixtures("rootless")
@pytest.mark.parametrize("image", ["", "4f19" * 16, "sha256:" + "4F19" * 16,
                                   f"ghcr.io/saltyreformed-labs/shekel@{_IMAGE}"])
def test_a_container_that_names_no_image_digest_saves_nothing(image):
    """What the inspect answers is a digest or the scan stops there."""
    docker = _Docker(image=image)
    with pytest.raises(scan.ScanFailed, match="which is no image digest"):
        scan.scanned(REPO, docker, _Uv())
    assert [arguments[0] for _, arguments, _, _ in docker.calls] == ["inspect"]


@pytest.mark.usefixtures("rootless")
@pytest.mark.parametrize("failing", ["save", "load", "tag", "probe", "scan"])
def test_the_saved_file_is_deleted_however_the_scan_fails(failing):
    """A save, a load, a tag, a probe or a scan that fails leaves no saved image and no catalog
    behind."""
    docker = _Docker(failing=frozenset({failing}))
    with pytest.raises(scan.ScanFailed, match=f"docker {failing} failed"):
        scan.scanned(REPO, docker, _Uv())
    assert not _saved(docker).parent.exists()


class _Terminated:
    """An action for SIGTERM that records each one and goes on, so a scan that did not take
    the signal as its exit runs to its end, failing its test, where the signal's own action
    would end the test's process."""

    def __init__(self) -> None:
        """An action that has recorded no signal yet."""
        self.caught: list[int] = []

    def __call__(self, signum: int, _frame: object) -> None:
        """One SIGTERM, recorded."""
        self.caught.append(signum)


@pytest.fixture(name="terminated")
def _terminated():
    """SIGTERM's action for the test, a :class:`_Terminated`, the one before it restored
    after."""
    action = _Terminated()
    before = signal.signal(signal.SIGTERM, action)
    yield action
    signal.signal(signal.SIGTERM, before)


class _Stopping(_Docker):
    """The stand-in for docker, the process sent SIGTERM once the command ``at`` names has
    answered, still inside the scan's call to it, as systemd stops a run at its unit's limit or
    at a shutdown.  So it stops a scan between a command's end and its next step, never one
    whose command docker is still at work on, which plan#4400 is for."""

    def __init__(self, at: str) -> None:
        """A stand-in that answers as :class:`_Docker` does, sending SIGTERM at ``at``."""
        super().__init__()
        self.at = at

    def __call__(self, daemon, arguments, added, seconds) -> bytes:
        """One docker command, SIGTERM sent once it has answered where it is ``at``."""
        answer = super().__call__(daemon, arguments, added, seconds)
        if _command(list(arguments)) == self.at:
            os.kill(os.getpid(), signal.SIGTERM)
        return answer


@pytest.mark.usefixtures("rootless")
@pytest.mark.parametrize(("at", "ran"), [
    ("probe", ["inspect", "save", "load", "tag", "probe", "rm", "down"]),
    ("scan", ["inspect", "save", "load", "tag", "probe", "rm", "scan", "down"]),
])
def test_a_scan_systemd_stops_removes_what_it_made_then_exits(at, ran, terminated):
    """SIGTERM as the probe or the scanner answers (:class:`_Stopping`): the scan exits as a
    shell reports a process the signal ended, 143, once the run's name for the loaded image is
    removed and the compose project taken down, the saved file gone; the signal is the scan's
    alone, and SIGTERM's action before the scan is its action again after."""
    docker = _Stopping(at)
    with pytest.raises(SystemExit) as stopped:
        scan.scanned(REPO, docker, _Uv())
    assert stopped.value.code == 128 + signal.SIGTERM
    assert [_command(arguments) for _, arguments, _, _ in docker.calls] == ran
    assert not _saved(docker).parent.exists()
    assert not terminated.caught
    assert signal.getsignal(signal.SIGTERM) is terminated


@pytest.mark.usefixtures("rootless")
def test_a_scan_that_ends_leaves_sigterm_s_action_as_it_found_it(terminated):
    """A clean scan restores SIGTERM's action as it returns: the exit is the scan's alone."""
    assert scan.scanned(REPO, _Docker(), _Uv()).found == (_CRITICAL,)
    assert signal.getsignal(signal.SIGTERM) is terminated


@pytest.mark.usefixtures("rootless")
def test_the_venv_held_to_the_lock_is_the_one_the_image_s_python_reports():
    """The lock's set is held to the packages the catalog lists under the venv the image's
    python reports (its ``sys.prefix``), wherever that is: an image whose venv is
    ``/srv/venv``, its packages listed there, is clean, and is refused where the catalog lists
    them in ``/opt/venv``, none of them then in the venv it reports."""
    reported = json.dumps({**_REPORTED, "prefix": "/srv/venv"}).encode()
    moved = CATALOGUED.read_bytes().replace(b'"/opt/venv/', b'"/srv/venv/')
    assert moved != CATALOGUED.read_bytes()
    assert scan.scanned(REPO, _Docker(probe=reported, catalog=moved), _Uv()).found == (_CRITICAL,)
    with pytest.raises(scan.NotAScan, match="^Grype's catalog of the venv /srv/venv is not the "
                                            "lock's set for the image, .*: missing from it"):
        scan.scanned(REPO, _Docker(probe=reported), _Uv())


@pytest.mark.usefixtures("rootless")
@pytest.mark.parametrize("labels", [None, {}, {scan.REVISION: "latest"},
                                    {scan.REVISION: _BUILT_FROM[:12]},
                                    {scan.REVISION: _BUILT_FROM.upper()},
                                    {scan.REVISION: 7}])
def test_a_scanned_image_naming_no_commit_is_refused(labels):
    """The commit later steps read the image's fixes at is the label's whole sha, or the scan
    is refused: dev's recorded image, built with no label, among them."""
    docker = _Docker(scan=json.dumps(_labelled(labels)).encode())
    with pytest.raises(scan.NotAScan, match="names no commit it was built from"):
        scan.scanned(REPO, docker, _Uv())
    with pytest.raises(scan.NotAScan, match="names no commit it was built from"):
        scan.revision(_recorded())


@pytest.mark.usefixtures("rootless")
def test_a_scanner_answer_that_is_no_scan_is_refused():
    """What the scanner writes is judged as data: no JSON is no scan."""
    with pytest.raises(scan.NotAScan, match="it is no JSON"):
        scan.scanned(REPO, _Docker(scan=b"Error: no image"), _Uv())


# -- the scan's docker, a real process -------------------------------------------------------

#: A stand-in ``docker`` on the path: what each command does is the script's, which records
#: the daemon it was handed, and the variable naming the saved file, for each command it runs;
#: the probe and the scanner are told apart by the service compose is to run, its seventh
#: argument, and the project's teardown, which has none, answers nothing, as compose's does.
_FAKE_DOCKER = """#!/bin/sh
printf '%s %s %s\\n' "$1" "$DOCKER_HOST" "$SCAN_IMAGE" >> "$SCAN_TEST_LOG"
case "$1" in
  inspect) {inspect} ;;
  save) printf 'an image' > "$3"; chmod 600 "$3" ;;
  load) echo 'Loaded image ID: {image}' ;;
  tag) ;;
  image) echo "Untagged: $3" ;;
  compose)
    case "$7" in
      probe) cat "$SCAN_TEST_REPORT" ;;
      scan) cat "$SCAN_TEST_CATALOG" > "$SCAN_CATALOG"; cat "$SCAN_TEST_ANSWER" ;;
    esac ;;
esac
"""


def _on_path(tmp_path: Path, monkeypatch, inspect: str) -> Path:
    """A stand-in ``docker`` first on the path whose inspect runs ``inspect``, its log's path;
    its load names :data:`_IMAGE`, its removal the name it was asked to remove, its probe
    reports :data:`_REPORTED`, and the scanner writes the recorded catalog and answers a
    labelled copy of the recorded scan."""
    binary = tmp_path / "bin" / "docker"
    binary.parent.mkdir()
    binary.write_text(_FAKE_DOCKER.replace("{inspect}", inspect).replace("{image}", _IMAGE),
                      encoding="utf-8")
    binary.chmod(0o755)
    answer, report = tmp_path / "answer.json", tmp_path / "report.json"
    answer.write_text(json.dumps(_labelled({scan.REVISION: _BUILT_FROM})), encoding="utf-8")
    report.write_text(json.dumps(_REPORTED), encoding="utf-8")
    monkeypatch.setenv("SCAN_TEST_REPORT", str(report))
    monkeypatch.setenv("PATH", f"{binary.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("SCAN_TEST_ANSWER", str(answer))
    monkeypatch.setenv("SCAN_TEST_CATALOG", str(CATALOGUED))
    monkeypatch.setenv("SCAN_TEST_LOG", str(tmp_path / "log"))
    monkeypatch.setenv("DOCKER_HOST", "unix:///an/inherited/daemon")
    monkeypatch.setenv("SCAN_IMAGE", "/an/inherited/file")
    return tmp_path / "log"


@pytest.mark.usefixtures("rootless")
def test_each_docker_command_runs_on_the_daemon_the_scan_names(tmp_path, monkeypatch):
    """The real docker runner: each command is handed its own daemon whatever ``DOCKER_HOST``
    this process holds, and only the compose commands, the probe's and the scanner's runs and
    the project's teardown, the saved file's path; the tag and the removal run on the
    rootless daemon too."""
    log = _on_path(tmp_path, monkeypatch, f"echo {_IMAGE}")
    done = scan.scanned(REPO, uv=_Uv())
    assert (done.image, done.revision, done.found) == (_IMAGE, _BUILT_FROM, (_CRITICAL,))
    inspect, save, load, tag, probe, remove, run, down = (
        log.read_text(encoding="utf-8").splitlines())
    assert inspect == save.replace("save", "inspect", 1) == (
        f"inspect {scan.PRODUCTION} /an/inherited/file")
    assert load == tag.replace("tag", "load", 1) == remove.replace("image", "load", 1) == (
        f"load {_ROOTLESS} /an/inherited/file")
    assert probe == run == down and run.startswith(f"compose {_ROOTLESS} /")
    assert run.endswith("/image.tar")


@pytest.mark.usefixtures("rootless")
@pytest.mark.parametrize("inspect, said", [
    ('echo "first line" >&2; echo "Error: No such object: shekel-prod-app" >&2; exit 3',
     "exited 3: Error: No such object: shekel-prod-app"),
    ("exit 1", "exited 1: it said nothing")])
def test_a_docker_command_that_fails_says_its_last_line_of_error(inspect, said, tmp_path,
                                                                 monkeypatch):
    """docker's exit status and the last line it wrote on its error stream are the failure's."""
    _on_path(tmp_path, monkeypatch, inspect)
    with pytest.raises(scan.ScanFailed, match=f"docker inspect on {scan.PRODUCTION} {said}$"):
        scan.scanned(REPO, uv=_Uv())


@pytest.mark.usefixtures("rootless")
def test_a_docker_command_that_does_not_finish_in_time_fails(tmp_path, monkeypatch):
    """A daemon that does not answer ends the scan as a failure, never a hang."""
    _on_path(tmp_path, monkeypatch, "exec sleep 5")
    monkeypatch.setattr(scan, "DOCKER_SECONDS", 1)
    with pytest.raises(scan.ScanFailed, match="did not finish within 1 s"):
        scan.scanned(REPO, uv=_Uv())


# -- the scan's uv, a real process -----------------------------------------------------------

#: A stand-in ``uv`` on the path: it records its arguments, one to a line, and each file of the
#: directory it runs in, then answers the recorded tree, or fails as uv does with no PyPy.
_FAKE_UV = """#!/bin/sh
printf '%s\\n' "$@" > "$UV_TEST_LOG"
ls -A >> "$UV_TEST_LOG"
case "$UV_TEST_FAILS" in
  yes) echo 'warning: a warning first' >&2; echo 'error: No interpreter found' >&2; exit 2 ;;
esac
cat "$UV_TEST_TREE"
"""


def _uv_on_path(tmp_path: Path, monkeypatch, fails: bool = False) -> Path:
    """A stand-in ``uv`` first on the path (:data:`_FAKE_UV`), failing where ``fails``; its
    log's path."""
    binary = tmp_path / "uv-bin" / "uv"
    binary.parent.mkdir()
    binary.write_text(_FAKE_UV, encoding="utf-8")
    binary.chmod(0o755)
    monkeypatch.setenv("PATH", f"{binary.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("UV_TEST_TREE", str(TREE))
    monkeypatch.setenv("UV_TEST_LOG", str(tmp_path / "uv-log"))
    monkeypatch.setenv("UV_TEST_FAILS", "yes" if fails else "no")
    return tmp_path / "uv-log"


@pytest.mark.usefixtures("rootless")
def test_the_scan_runs_the_developer_s_uv_in_a_directory_holding_the_lock_alone(tmp_path,
                                                                              monkeypatch):
    """The real uv runner, the scan's own: the first ``uv`` on the path, run in a directory
    holding the commit's project and lock and nothing else, with the tree's arguments."""
    log = _uv_on_path(tmp_path, monkeypatch)
    assert scan.scanned(REPO, _Docker()).found == (_CRITICAL,)
    assert log.read_text(encoding="utf-8").splitlines() == [*_TREE, "pyproject.toml", "uv.lock"]


@pytest.mark.usefixtures("rootless")
def test_a_uv_that_fails_says_its_last_line_of_error(tmp_path, monkeypatch):
    """uv's exit status and the last line it wrote on its error stream are the failure's."""
    _uv_on_path(tmp_path, monkeypatch, fails=True)
    with pytest.raises(scan.ScanFailed, match="^uv tree exited 2: error: No interpreter found$"):
        scan.scanned(REPO, _Docker())

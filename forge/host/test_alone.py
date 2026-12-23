"""The lock of what changes or reads the machine's packaged files (``alone.py``): held by an
install alone, so another may be made, and a deploy run, while Josh reads a diff (task#6014), and
by the program ``homelab-apply-hold`` becomes.

An apply is stopped at Josh's prompt by a stand-in for ``confirm``, which does what happens
meanwhile and then approves (``_reading``), so the terminal it opens is a file nothing is typed at.
"""

import dataclasses
import fcntl
import io
import os
import shlex
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest

import homelab_apply
from homelab_apply import Host, apply, install_production
from machine import Machine
from mirror import Mirror, installed
from refusal import Refusal
from sources import Source
from throwaway import NAMED, Repository, host

HERE = Path(__file__).resolve().parent

_HELD = ("an install, or a deploy or restore of production's, is running, holding {lock}: nothing "
         "was changed; run it again once that ends")

# Alpha's files alone.
_ALPHA = {path: text for path, text in NAMED.items()
          if path.startswith("packages/homelab-alpha/")}


def _terminal(tmp_path: Path) -> Path:
    """A file an apply opens as its terminal, and reads nothing from."""
    path = tmp_path / "terminal"
    path.touch()
    return path


def _free(lock: Path) -> bool:
    """Whether nothing holds ``lock``."""
    with lock.open("w", encoding="utf-8") as opened:
        try:
            fcntl.flock(opened, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
    return True


def _recorded(tmp_path: Path, name: str, branch: str) -> str:
    """The commit root's mirror of ``name`` records as installed from ``branch``: empty when none
    is."""
    mirror = Mirror.of(Source(name, "", ()), tmp_path / "mirrors")
    return mirror.output("for-each-ref", "--format=%(objectname)", installed(branch)).strip()


@pytest.fixture(name="reading")
def _reading(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Applies a commit whose prompt is answered once something else has been done."""
    def reading(commit: str, where: Host, meanwhile: Callable[[], object]) -> None:
        """Apply ``commit`` at ``where``; while Josh reads its diff, do ``meanwhile``, once."""
        once = [meanwhile]

        def confirm(*_: object) -> None:
            """Do what happens meanwhile, then approve.  An apply made meanwhile is approved."""
            if once:
                once.pop()()
        monkeypatch.setattr(homelab_apply, "confirm", confirm)
        apply(commit, where)
    return reading


@pytest.fixture(name="shared")
def _shared(shekel: Repository, write_sources: Callable[[str], Path], machine: Machine,
            tmp_path: Path) -> Host:
    """Where an apply of Shekel's runs: dev installs alpha, main beta, each as production's
    machine has its folders already."""
    for folder in ("etc", "usr/lib"):
        (machine.root / folder).mkdir(parents=True)
    return host(tmp_path, write_sources(
        f'[shekel]\nurl = "{shekel.path}"\n[shekel.branches.dev]\n'
        f'rule = "reachable from branch"\npackages = ["homelab-alpha"]\n[shekel.branches.main]\n'
        f'rule = "reachable from branch"\npackages = ["homelab-beta"]\n'),
        machine, _terminal(tmp_path))


def test_a_release_is_installed_while_a_prompt_waits(
        shekel: Repository, shared: Host, reading: Callable[..., None], tmp_path: Path) -> None:
    """Josh is asked about alpha and does not answer: the lock is free, so a deploy would run, and
    shekel-install installs beta.  He then approves alpha, whose diff that left as it was, and it
    is installed too."""
    released = shekel.commit("packages", NAMED)
    shekel.git("branch", "main")
    commit = shekel.commit("alpha", {"packages/homelab-alpha/run": "echo two\n"})

    def release() -> None:
        """The lock is free; then a session's release."""
        assert not shared.lock.exists() or _free(shared.lock)
        install_production(released, shared)
        assert shared.machine.installed() == {"homelab-beta"}
    reading(commit, shared, release)
    assert shared.machine.installed() == {"homelab-alpha", "homelab-beta"}
    assert (_recorded(tmp_path, "shekel", "dev"), _recorded(tmp_path, "shekel", "main")) == (
        commit, released)


def test_an_approval_of_a_diff_that_is_no_longer_true_installs_nothing(
        shekel: Repository, shared: Host, reading: Callable[..., None], tmp_path: Path) -> None:
    """While Josh reads the diff of an older commit, the newer one is applied: his approval would
    put the older alpha back, which he was not shown, so it is refused and the newer stays."""
    shekel.git("branch", "main")
    older = shekel.commit("packages", _ALPHA)
    newer = shekel.commit("alpha", {"packages/homelab-alpha/run": "echo two\n"})
    with pytest.raises(Refusal, match=(
            f"^since {older}'s diff was shown, the machine is not as it was, so the install would "
            f"not do what it shows: nothing is installed; run it again to see what it does now$")):
        reading(older, shared, lambda: apply(newer, shared))
    assert (shared.machine.root / "usr/lib/alpha/run").read_text(encoding="utf-8") == "echo two\n"
    assert _recorded(tmp_path, "shekel", "dev") == newer


def test_a_branch_that_no_longer_takes_the_commit_installs_nothing(
        homelab: Repository, write_sources: Callable[[str], Path], machine: Machine,
        reading: Callable[..., None], tmp_path: Path) -> None:
    """Two changes made side by side on the homelab's main.  While Josh reads the first's diff,
    the second, which adds a file the first's diff says nothing of, is installed: the first does
    not descend from it, so approving it would undo it, and is refused."""
    where = host(tmp_path, write_sources(
        f'[homelab]\nurl = "{homelab.path}"\n[homelab.branches.main]\n'
        f'rule = "descends from installed"\npackages = ["homelab-alpha", "homelab-gamma"]\n'),
        machine, _terminal(tmp_path))
    for folder in ("etc", "usr/lib"):
        (machine.root / folder).mkdir(parents=True)
    homelab.switch("first", create=True)
    first = homelab.commit("packages", _ALPHA)
    homelab.switch("main")
    homelab.switch("second", create=True)
    second = homelab.commit("packages", {
        "packages/homelab-gamma/PKGBUILD": NAMED["packages/homelab-beta/PKGBUILD"].replace(
            "beta", "gamma"),
        "packages/homelab-gamma/gamma.conf": "gamma = 1\n"})
    with pytest.raises(Refusal, match=(
            f"^since {first}'s diff was shown, main no longer takes it: it does not descend from "
            f"{second}, the one installed from main: installing it would undo what that one "
            f"installed: nothing is installed;")):
        reading(first, where, lambda: apply(second, where))
    assert machine.installed() == {"homelab-gamma"}
    assert _recorded(tmp_path, "homelab", "main") == second
    assert homelab.git("rev-parse", "main").strip() == second


def test_a_sources_file_changed_since_installs_nothing(
        shekel: Repository, shared: Host, reading: Callable[..., None]) -> None:
    """While Josh reads, root's sources file comes to let dev install nothing: refused."""
    shekel.git("branch", "main")
    commit = shekel.commit("packages", _ALPHA)

    def changed() -> None:
        """Another homelab-apply is installed, whose sources file gives alpha to no branch."""
        shared.sources.write_text(shared.sources.read_text(encoding="utf-8").replace(
            '"homelab-alpha"', ""), encoding="utf-8")
    with pytest.raises(Refusal, match=(
            f"^since {commit}'s diff was shown, the sources file no longer names shekel as it "
            f"did: nothing is installed;")):
        reading(commit, shared, changed)
    assert not shared.machine.installed()


@pytest.mark.parametrize("door", ["homelab-apply", "shekel-install"])
def test_an_install_while_the_lock_is_held_is_refused(
        shekel: Repository, shared: Host, reading: Callable[..., None], tmp_path: Path,
        door: str) -> None:
    """Another install, or production's deploy, holds the lock: by either name, nothing is
    installed or recorded, and the refusal says to run it again."""
    commit = shekel.commit("packages", NAMED)
    shekel.git("branch", "main")
    with shared.lock.open("w", encoding="utf-8") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        with pytest.raises(Refusal, match=f"^{_HELD.format(lock=shared.lock)}$"):
            if door == "shekel-install":
                install_production(commit, shared)
            else:
                reading(commit, shared, lambda: None)
    assert not shared.machine.installed()
    assert not _recorded(tmp_path, "shekel", "dev")
    assert not _recorded(tmp_path, "shekel", "main")


def test_nothing_is_printed_while_the_lock_is_held(
        shekel: Repository, shared: Host, monkeypatch: pytest.MonkeyPatch) -> None:
    """A terminal whose output is stopped keeps whoever writes to it, so each line, pacman's own
    among them, is written with the lock free."""
    commit = shekel.commit("packages", NAMED)
    shekel.git("branch", "main")
    held = []

    class Watched(io.StringIO):
        """Standard output that notes each text written while the lock is held."""

        def write(self, text: str, /) -> int:
            """Note ``text`` if the lock is held, and write it."""
            if shared.lock.exists() and not _free(shared.lock):
                held.append(text)
            return super().write(text)
    monkeypatch.setattr(sys, "stdout", watched := Watched())
    install_production(commit, shared)
    assert "installing homelab-beta" in watched.getvalue()
    assert not held


def test_an_interrupt_waits_until_the_install_is_recorded(
        shekel: Repository, shared: Host, tmp_path: Path) -> None:
    """Ctrl-C reaches homelab-apply and pacman in the middle of the install: both go on, the
    commit is recorded, and only then does it act."""
    commit = shekel.commit("packages", NAMED)
    shekel.git("branch", "main")
    interrupted = tmp_path / "interrupted-pacman"
    pacman = shlex.join(shared.machine.commands.pacman)
    # The install's own call, not the plan the diff asks for.
    interrupted.write_text(
        "#!/bin/bash\n"
        'if [ "$1 $2" = "-U --noconfirm" ]; then kill -INT "$PPID" $$; fi\n'
        f'exec {pacman} "$@"\n', encoding="utf-8")
    interrupted.chmod(0o755)
    machine = dataclasses.replace(shared.machine, commands=dataclasses.replace(
        shared.machine.commands, pacman=(str(interrupted),)))
    # In a process of its own, with the one thread and the handler homelab-apply starts with: a
    # test runner's other threads would take the signal in its place, or its workers ignore it.
    child = os.fork()
    if child == 0:
        ended = 1
        try:
            signal.signal(signal.SIGINT, signal.default_int_handler)
            install_production(commit, dataclasses.replace(shared, machine=machine))
            ended = 0
        except KeyboardInterrupt:
            ended = 130
        finally:
            os._exit(ended)
    assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == 130
    assert shared.machine.installed() == {"homelab-beta"}
    assert _recorded(tmp_path, "shekel", "main") == commit
    assert _free(shared.lock)


def _running(mark: str) -> list[str]:
    """The name of each process this account runs that was started with ``mark``, ``NAME=VALUE``,
    in its environment."""
    names = []
    for process in Path("/proc").glob("[0-9]*"):
        try:
            if mark.encode() in (process / "environ").read_bytes().split(b"\0"):
                names.append((process / "comm").read_text(encoding="utf-8").strip())
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            # It ended meanwhile, is still starting, or is another account's.
            continue
    return names


def test_an_install_leaves_nothing_running(
        shekel: Repository, shared: Host, tmp_path: Path) -> None:
    """The lock holds SIGTERM off all an install starts, and fakeroot, under which the throwaway
    machine's pacman runs, ends its helper by SIGTERM alone: the helper ends all the same.

    Each process this machine's pacman starts carries a mark of the test's own, so another run's
    helpers are not counted.  It can fail on this host alone, where fakeroot's shell is bash, which
    keeps a signal held off.  On CI it is Ubuntu's dash, which lets it through, so the helper ends
    there with or without ``throwaway._FAKEROOT``'s env (measured 2026-12-23)."""
    mark = f"THROWAWAY={tmp_path}"
    # The search finds a process that carries the mark, once it answers: until a program runs, its
    # environment may not be there to read.
    with subprocess.Popen(["/usr/bin/cat"], env=dict([mark.split("=", 1)]), bufsize=0,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as marked:
        marked.stdin.write(b"running\n")
        assert marked.stdout.readline() == b"running\n"
        assert _running(mark) == ["cat"]
    commit = shekel.commit("packages", NAMED)
    shekel.git("branch", "main")
    machine = dataclasses.replace(shared.machine, commands=dataclasses.replace(
        shared.machine.commands,
        pacman=("/usr/bin/env", mark, *shared.machine.commands.pacman)))
    install_production(commit, dataclasses.replace(shared, machine=machine))
    assert machine.installed() == {"homelab-beta"}
    # A helper told to end takes a moment to.
    patience = time.monotonic() + 10
    while (left := _running(mark)) and time.monotonic() < patience:
        time.sleep(0.05)
    assert not left


def _hold(lock: Path, *command: str) -> subprocess.CompletedProcess[str]:
    """Run this folder's ``homelab-apply-hold`` of ``command``, its lock ``lock``."""
    program = (f"import pathlib, sys; sys.path.insert(0, {str(HERE)!r}); import alone; "
               f"alone.LOCK = pathlib.Path({str(lock)!r}); alone.main(sys.argv[1:])")
    return subprocess.run([sys.executable, "-EsB", "-c", program, *command], check=False,
                          capture_output=True, text=True)


def test_hold_becomes_the_command_which_holds_the_lock_to_its_end(tmp_path: Path) -> None:
    """The command, its arguments as given, runs in the program's own process with the lock held,
    by a program it starts afresh too, and its exit status is the program's; then it is free."""
    lock = tmp_path / "made" / "lock"
    ran = _hold(lock, "/bin/bash", "-c",
                'printf "%s|" "$@"; '
                'env -i /usr/bin/flock --shared --nonblock "$0" true || echo held; exit 7',
                str(lock), "--help", "", "a b")
    assert (ran.returncode, ran.stdout, ran.stderr) == (7, "--help||a b|held\n", "")
    assert _free(lock)
    assert (os.stat(lock).st_mode & 0o777, os.stat(lock.parent).st_mode & 0o777) == (0o600, 0o700)


def test_hold_runs_nothing_while_the_lock_is_held(tmp_path: Path) -> None:
    """An install holds the lock: the command never starts, and the refusal says so, exit 1."""
    lock = tmp_path / "lock"
    with lock.open("w", encoding="utf-8") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        ran = _hold(lock, "/usr/bin/touch", str(tmp_path / "ran"))
    assert (ran.returncode, ran.stdout) == (1, "")
    assert ran.stderr == f"homelab-apply-hold: refused: {_HELD.format(lock=lock)}\n"
    assert not (tmp_path / "ran").exists()

"""homelab-apply's install: every package in one transaction, then the record, the restart and the
branch root keeps, each only once the install is done, and one apply at a time.

Each case runs the whole apply (``homelab_apply.apply``) at a terminal where Josh types the
commit's first characters, onto a throwaway machine whose systemctl only notes what it is told
(``throwaway.new_machine``).
"""

import fcntl
from collections.abc import Callable
from pathlib import Path

import pytest

from homelab_apply import apply
from machine import Machine
from mirror import Mirror, installed
from refusal import Refusal, Unfinished
from sources import Source
from throwaway import (BOTH, Repository, failing, host, make, pkgbuild, service, terminal, told,
                       units)

# alpha's unit, which the throwaway machine's systemctl says is not running.
_ALPHA_STATE = "is-active -- alpha.service"

# What the end of an apply prints when root-inputs-check finds nothing.
_CHECKED = "root-inputs-check finds no file root acts on that another account can write\n"

# alpha and beta, alpha also installing a timer that it enables, as homelab-apply's own package
# enables the check's.
_UNITS = "$pkgdir/usr/lib/systemd/system"
_TIMED = BOTH | {"packages/alpha/PKGBUILD": pkgbuild(
    "alpha", f'install -Dm755 "$startdir/run" "$pkgdir/usr/lib/alpha/run"\n'
             f'install -Dm644 "$startdir/alpha.service" "{_UNITS}/alpha.service"\n'
             f'install -Dm644 /dev/null "{_UNITS}/alpha.timer"\n'
             f'install -d "{_UNITS}/timers.target.wants"\n'
             f'ln -s ../alpha.timer "{_UNITS}/timers.target.wants/alpha.timer"')}

# alpha's two units, which the throwaway machine's systemctl says are not running.
_TIMED_STATE = "is-active -- alpha.service alpha.timer"


def _sources(name: str, repository: Repository, rule: str, branches: dict[str, str]) -> str:
    """A sources file's text naming the one source ``name`` at ``repository``, each of whose
    ``branches`` takes commits by ``rule`` and installs the packages its text lists."""
    return f'[{name}]\nurl = "{repository.path}"\n' + "".join(
        f'[{name}.branches.{branch}]\nrule = "{rule}"\npackages = [{packages}]\n'
        for branch, packages in branches.items())


def _apply(commit: str, tmp_path: Path, sources: Path, machine: Machine,
           typed: str | None = None) -> None:
    """Apply ``commit`` onto ``machine``, Josh typing its first seven characters, or ``typed``."""
    with terminal(f"{commit[:7] if typed is None else typed}\n") as path:
        apply(commit, host(tmp_path, sources, machine, path))


def _recorded(tmp_path: Path, name: str, branch: str) -> str:
    """The commit root's mirror of the source ``name`` records as installed from ``branch``: empty
    when none is."""
    mirror = Mirror.of(Source(name, "", ()), tmp_path / "mirrors")
    return mirror.output("for-each-ref", "--format=%(objectname)", installed(branch)).strip()


def _plant(machine: Machine) -> None:
    """Make the file beta installs on ``machine``, as no package's, so pacman refuses beta."""
    (machine.root / "etc").mkdir()
    (machine.root / "etc" / "beta.conf").write_text("by hand\n", encoding="utf-8")


def test_an_approved_apply_installs_records_and_restarts(
        shekel: Repository, write_sources: Callable[[str], Path], machine: Machine,
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Josh types the right characters: alpha and beta are installed, the commit is recorded as
    dev's, and systemd reloads, then restarts alpha's unit if it is running."""
    commit = shekel.commit("packages", BOTH)
    _apply(commit, tmp_path, write_sources(_sources(
        "shekel", shekel, "reachable from branch", {"dev": '"alpha", "beta"'})), machine)
    assert machine.installed() == {"alpha", "beta"}
    assert (machine.root / "usr/lib/alpha/run").read_text(encoding="utf-8") == "echo alpha\n"
    assert (machine.root / "etc/beta.conf").read_text(encoding="utf-8") == "beta = 1\n"
    assert _recorded(tmp_path, "shekel", "dev") == commit
    assert told(machine) == [_ALPHA_STATE, "daemon-reload", "try-restart -- alpha.service"]
    assert capsys.readouterr().out.endswith(
        f"{commit} is recorded as installed from dev\n"
        f"systemd reloaded its units; restarted if running: alpha.service\n{_CHECKED}")


def test_the_transaction_fails_whole(
        shekel: Repository, write_sources: Callable[[str], Path], machine: Machine,
        tmp_path: Path) -> None:
    """pacman refuses beta, whose file the machine holds already: alpha, which it could install,
    is not installed either, and nothing after the install happens."""
    _plant(machine)
    commit = shekel.commit("packages", BOTH)
    with pytest.raises(Refusal, match=r"(?s)^pacman cannot install the packages, exit 1: .*"
                                      r"beta: \S+/etc/beta\.conf exists in filesystem"):
        _apply(commit, tmp_path, write_sources(_sources(
            "shekel", shekel, "reachable from branch", {"dev": '"alpha", "beta"'})), machine)
    assert not machine.installed()
    assert sorted(path.relative_to(machine.root) for path in machine.root.rglob("*")) == [
        Path("etc"), Path("etc/beta.conf")]
    assert (machine.root / "etc/beta.conf").read_text(encoding="utf-8") == "by hand\n"
    assert not _recorded(tmp_path, "shekel", "dev")
    assert told(machine) == [_ALPHA_STATE]


def test_once_installed_root_moves_the_branch_it_keeps(
        homelab: Repository, write_sources: Callable[[str], Path], machine: Machine,
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A change made on a branch of the homelab's own is installed, recorded as main's, and main
    is moved to it at the source."""
    homelab.switch("change", create=True)
    commit = homelab.commit("packages", BOTH)
    _apply(commit, tmp_path, write_sources(_sources(
        "homelab", homelab, "descends from installed", {"main": '"alpha", "beta"'})), machine)
    assert machine.installed() == {"alpha", "beta"}
    assert _recorded(tmp_path, "homelab", "main") == commit
    assert homelab.git("rev-parse", "main").strip() == commit
    assert capsys.readouterr().out.endswith(f"homelab's main is moved to {commit}\n{_CHECKED}")


@pytest.mark.parametrize("stopped", ["wrong characters", "a failed install"])
def test_nothing_is_recorded_or_moved_unless_the_install_is_done(
        homelab: Repository, write_sources: Callable[[str], Path], machine: Machine,
        tmp_path: Path, stopped: str) -> None:
    """Josh types the wrong characters, or pacman refuses the install: no record is made, and the
    homelab's main stays where it was."""
    main = homelab.git("rev-parse", "main").strip()
    homelab.switch("change", create=True)
    commit = homelab.commit("packages", BOTH)
    if stopped == "a failed install":
        _plant(machine)
    with pytest.raises(Refusal, match={"wrong characters": "is not the first 7 or more",
                                       "a failed install": "pacman cannot install"}[stopped]):
        _apply(commit, tmp_path, write_sources(_sources(
            "homelab", homelab, "descends from installed", {"main": '"alpha", "beta"'})),
            machine, "0000000" if stopped == "wrong characters" else None)
    assert not machine.installed()
    assert not _recorded(tmp_path, "homelab", "main")
    assert homelab.git("rev-parse", "main").strip() == main


def test_each_step_after_the_install_runs_though_one_before_it_failed(
        homelab: Repository, write_sources: Callable[[str], Path], machine: Machine,
        tmp_path: Path) -> None:
    """systemd fails to reload, and main is checked out at the source, which refuses the push:
    the commit is still recorded, and both failures are reported, saying it is installed."""
    homelab.switch("change", create=True)
    commit = homelab.commit("packages", BOTH)
    homelab.switch("main")
    with pytest.raises(Unfinished, match=(
            rf"(?s)^{commit} is installed, but:\nsystemctl daemon-reload, exit 1: Job for "
            rf"daemon-reload failed\.\ngit push --quiet -- \S+ {commit}:refs/heads/main in "
            rf"homelab's mirror: .*refusing to update checked out branch")):
        _apply(commit, tmp_path, write_sources(_sources(
            "homelab", homelab, "descends from installed", {"main": '"alpha", "beta"'})),
            failing(machine))
    assert machine.installed() == {"alpha", "beta"}
    assert _recorded(tmp_path, "homelab", "main") == commit
    assert told(machine) == [_ALPHA_STATE, "daemon-reload"]


def test_a_package_that_changes_nothing_restarts_no_unit(
        shekel: Repository, write_sources: Callable[[str], Path], machine: Machine,
        tmp_path: Path) -> None:
    """A second commit changes only beta's file: systemd reloads, and alpha's unit, in a package
    the install leaves as it was, is not restarted."""
    sources = write_sources(_sources("shekel", shekel, "reachable from branch",
                                     {"dev": '"alpha", "beta"'}))
    _apply(shekel.commit("packages", BOTH), tmp_path, sources, machine)
    commit = shekel.commit("beta", {"packages/beta/beta.conf": "beta = 2\n"})
    _apply(commit, tmp_path, sources, machine)
    assert (machine.root / "etc/beta.conf").read_text(encoding="utf-8") == "beta = 2\n"
    assert told(machine)[3:] == ["daemon-reload"]
    assert _recorded(tmp_path, "shekel", "dev") == commit


def test_a_branch_that_does_not_take_the_commit_keeps_its_record(
        shekel: Repository, write_sources: Callable[[str], Path], machine: Machine,
        tmp_path: Path) -> None:
    """A commit main and dev both hold is recorded for both; a later one only dev holds moves
    dev's record alone, and installs only dev's package."""
    sources = write_sources(_sources("shekel", shekel, "reachable from branch",
                                     {"dev": '"alpha"', "main": '"beta"'}))
    released = shekel.commit("packages", BOTH)
    shekel.git("branch", "main")
    _apply(released, tmp_path, sources, machine)
    unreleased = shekel.commit("alpha", {"packages/alpha/run": "echo two\n"})
    _apply(unreleased, tmp_path, sources, machine)
    assert (_recorded(tmp_path, "shekel", "dev"), _recorded(tmp_path, "shekel", "main")) == (
        unreleased, released)
    assert (machine.root / "usr/lib/alpha/run").read_text(encoding="utf-8") == "echo two\n"


def test_a_second_apply_while_one_runs_is_refused(
        shekel: Repository, write_sources: Callable[[str], Path], machine: Machine,
        tmp_path: Path) -> None:
    """Another apply holds the lock: this one is refused before it opens a terminal, fetches or
    builds anything."""
    commit = shekel.commit("packages", BOTH)
    sources = write_sources(_sources("shekel", shekel, "reachable from branch",
                                     {"dev": '"alpha", "beta"'}))
    lock = tmp_path / "lock"
    with lock.open("w", encoding="utf-8") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        with pytest.raises(Refusal, match=f"^another apply is running, holding {lock}: one apply "
                                          f"runs at a time$"):
            apply(commit, host(tmp_path, sources, machine, tmp_path / "no terminal"))
    assert not (tmp_path / "mirrors").exists()
    assert not machine.installed()


def test_a_file_the_check_finds_is_reported_after_the_install(
        shekel: Repository, write_sources: Callable[[str], Path], machine: Machine,
        tmp_path: Path) -> None:
    """A unit run as root reads a file others can write: the install is done and recorded, and
    root-inputs-check's finding is reported, saying so."""
    make(machine, "/srv/open", "open\n", 0o666)
    units(machine, {"open.service": service(EnvironmentFiles=("a(sb)", [["/srv/open", False]]))})
    commit = shekel.commit("packages", BOTH)
    with pytest.raises(Unfinished, match=(
            rf"^{commit} is installed, but:\nroot-inputs-check finds 1:\nopen\.service "
            rf"EnvironmentFile: /srv/open: /srv/open has the mode 0666: its group and others "
            rf"can write it$")):
        _apply(commit, tmp_path, write_sources(_sources(
            "shekel", shekel, "reachable from branch", {"dev": '"alpha", "beta"'})), machine)
    assert machine.installed() == {"alpha", "beta"}
    assert _recorded(tmp_path, "shekel", "dev") == commit


def test_an_apply_starts_each_unit_a_package_enables(
        shekel: Repository, write_sources: Callable[[str], Path], machine: Machine,
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """alpha enables its timer: Josh is shown it is started if not running, and once systemd
    reloads and restarts alpha's units, the timer is started, before a boot would start it."""
    commit = shekel.commit("packages", _TIMED)
    _apply(commit, tmp_path, write_sources(_sources(
        "shekel", shekel, "reachable from branch", {"dev": '"alpha", "beta"'})), machine)
    assert told(machine) == [_TIMED_STATE, "daemon-reload",
                             "try-restart -- alpha.service alpha.timer", "start -- alpha.timer"]
    out = capsys.readouterr().out
    assert ("  the units it enables, started if not running: alpha.timer (now inactive)\n"
            in out)
    assert out.endswith("systemd reloaded its units; restarted if running: alpha.service, "
                        "alpha.timer\nsystemd started if not running: alpha.timer\n"
                        f"{_CHECKED}")


def test_an_apply_restarts_a_changed_templates_instances(
        shekel: Repository, write_sources: Callable[[str], Path], machine: Machine,
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """alpha installs a template, one of whose instances is running and one has ended: Josh is
    shown the one running, and systemd is told to restart them by the pattern it names them by,
    so one that starts while he reads is restarted too."""
    units(machine, {"alpha@one.service": service(),
                    "alpha@two.service": service(ActiveState=("s", "inactive"))})
    commit = shekel.commit("packages", {"packages/alpha/PKGBUILD": pkgbuild(
        "alpha", f'install -Dm644 /dev/null "{_UNITS}/alpha@.service"')})
    _apply(commit, tmp_path, write_sources(_sources(
        "shekel", shekel, "reachable from branch", {"dev": '"alpha"'})), machine)
    assert machine.installed() == {"alpha"}
    assert told(machine) == ["daemon-reload", "try-restart -- alpha@*.service"]
    out = capsys.readouterr().out
    assert ("  its units, restarted if running: alpha@*.service (now alpha@one.service active)\n"
            in out)
    assert out.endswith("systemd reloaded its units; restarted if running: alpha@*.service\n"
                        f"{_CHECKED}")


def test_a_package_that_changes_nothing_starts_no_unit(
        shekel: Repository, write_sources: Callable[[str], Path], machine: Machine,
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A second commit changes only beta's file: alpha, which enables its timer and is left as it
    was, has nothing started."""
    sources = write_sources(_sources("shekel", shekel, "reachable from branch",
                                     {"dev": '"alpha", "beta"'}))
    _apply(shekel.commit("packages", _TIMED), tmp_path, sources, machine)
    capsys.readouterr()
    _apply(shekel.commit("beta", {"packages/beta/beta.conf": "beta = 2\n"}), tmp_path, sources,
           machine)
    assert told(machine)[4:] == ["daemon-reload"]
    assert "started if not running" not in capsys.readouterr().out


def test_a_failed_start_is_reported_after_the_install(
        shekel: Repository, write_sources: Callable[[str], Path], machine: Machine,
        tmp_path: Path) -> None:
    """systemd fails to reload, and to start alpha's timer: the start is still tried, and both
    failures are reported, saying the commit is installed."""
    commit = shekel.commit("packages", _TIMED)
    with pytest.raises(Unfinished, match=(
            rf"^{commit} is installed, but:\nsystemctl daemon-reload, exit 1: Job for "
            rf"daemon-reload failed\.\nsystemctl start -- alpha\.timer, exit 1: Job for start -- "
            rf"alpha\.timer failed\.$")):
        _apply(commit, tmp_path, write_sources(_sources(
            "shekel", shekel, "reachable from branch", {"dev": '"alpha", "beta"'})),
            failing(machine))
    assert machine.installed() == {"alpha", "beta"}
    assert _recorded(tmp_path, "shekel", "dev") == commit
    assert told(machine) == [_TIMED_STATE, "daemon-reload", "start -- alpha.timer"]

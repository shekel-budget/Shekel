"""shekel-install: homelab-apply by a second name, installing what Shekel's ``main`` installs
from a commit ``main`` takes, with no typed characters and no terminal (ruling#5413,
ruling#5295).

Each case's sources name Shekel's ``dev``, installing alpha, and its ``main``, installing beta, as
the tree's own sources file names ``homelab-apply`` and ``homelab-shekel`` (``sources.toml``).  No
case gives the apply a terminal: its path is a file that does not exist, so any case that opened
one would be refused.
"""

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

import homelab_apply
from homelab_apply import SHEKEL_INSTALL, install_production
from machine import Machine
from mirror import Mirror, installed
from refusal import Refusal, Unfinished
from sources import Source
from throwaway import NAMED, Repository, host, not_ignoring, told

HERE = Path(__file__).resolve().parent

# What the end of an install prints when root-inputs-check finds nothing.
_CHECKED = "root-inputs-check finds no file root acts on that another account can write\n"

# Each of alpha's files alone: a commit holding no package main installs.
_ALPHA_ONLY = {path: text for path, text in NAMED.items()
               if path.startswith("packages/homelab-alpha/")}


def _sources(shekel: Repository, main: bool = True) -> str:
    """A sources file's text naming Shekel at ``shekel``: dev installs alpha, and, when ``main``,
    main installs beta."""
    text = (f'[shekel]\nurl = "{shekel.path}"\n[shekel.branches.dev]\n'
            f'rule = "reachable from branch"\npackages = ["homelab-alpha"]\n')
    return text + ('[shekel.branches.main]\nrule = "reachable from branch"\n'
                   'packages = ["homelab-beta"]\n' if main else "")


def _released(shekel: Repository, files: dict[str, str]) -> str:
    """Commit ``files`` on dev and make main that commit, as a release makes main hold what dev
    held; the commit's id."""
    commit = shekel.commit("packages", files)
    shekel.git("branch", "main", commit)
    return commit


def _recorded(tmp_path: Path, branch: str) -> str:
    """The commit root's mirror of Shekel records as installed from ``branch``: empty when none
    is."""
    mirror = Mirror.of(Source("shekel", "", ()), tmp_path / "mirrors")
    return mirror.output("for-each-ref", "--format=%(objectname)", installed(branch)).strip()


def _installed_production(commit: str, tmp_path: Path, sources: Path, machine: Machine) -> None:
    """Run shekel-install of ``commit`` onto ``machine``, with no terminal to type at."""
    install_production(commit, host(tmp_path, sources, machine, tmp_path / "no terminal"))


def test_it_installs_and_records_only_what_main_names_with_no_terminal(
        shekel: Repository, write_sources: Callable[[str], Path], machine: Machine,
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A commit main holds, and dev with it: beta, main's, is built and installed, and alpha,
    dev's, is left out and said so; the commit is recorded as main's alone; nothing is typed.
    Josh sees where it was fetched, why alpha is left out and every file beta adds."""
    commit = _released(shekel, NAMED)
    _installed_production(commit, tmp_path, write_sources(_sources(shekel)), machine)
    assert machine.installed() == {"homelab-beta"}
    assert (machine.root / "etc/beta.conf").read_text(encoding="utf-8") == "beta = 1\n"
    assert (_recorded(tmp_path, "main"), _recorded(tmp_path, "dev")) == (commit, "")
    assert told(machine) == ["daemon-reload"]
    # pacman's own output comes between the diff and what follows the install.
    out = capsys.readouterr().out
    assert out.startswith(
        f"{commit} is shekel's, fetched into {tmp_path / 'mirrors' / 'shekel.git'}\n"
        f"homelab-alpha: left out: only dev installs it, and {SHEKEL_INSTALL} installs from main "
        "alone\n"
        "homelab-beta:\n  /etc: a new folder, mode 0755\n  /etc/beta.conf: a new file, mode 0644\n"
        "    @@ -0,0 +1 @@\n    +beta = 1\npacman adds no other package\n"), out
    assert out.endswith(f"{commit} is recorded as installed from main\n"
                        f"systemd reloaded its units; restarted if running: no unit\n"
                        f"{_CHECKED}"), out


def _refused(commit: str, why: str, tmp_path: Path, sources: Path, machine: Machine) -> None:
    """shekel-install of ``commit`` is refused for ``why``, a pattern its whole message starts
    with, before anything is built, installed or recorded."""
    with pytest.raises(Refusal, match=f"^{why}"):
        _installed_production(commit, tmp_path, sources, machine)
    assert not (tmp_path / "builds").exists()
    assert not machine.installed()
    assert (_recorded(tmp_path, "main"), _recorded(tmp_path, "dev")) == ("", "")


@pytest.mark.parametrize("case", [(True, "main does not hold it"),
                                  (False, "the sources file names no branch main")],
                         ids=["only dev holds it", "the sources name no main"])
def test_a_commit_main_does_not_take_is_refused(
        shekel: Repository, write_sources: Callable[[str], Path], machine: Machine,
        tmp_path: Path, case: tuple[bool, str]) -> None:
    """A commit only dev holds, or one Shekel's sources name no main to take: refused."""
    main, why = case
    shekel.git("branch", "main")
    _refused(shekel.commit("packages", NAMED),
             f"{SHEKEL_INSTALL} installs only from shekel's main, and {why}$", tmp_path,
             write_sources(_sources(shekel, main)), machine)


def _with_homelab(shekel: Repository, homelab: Path) -> str:
    """A sources file's text naming Shekel at ``shekel``, and the homelab at ``homelab``."""
    return _sources(shekel) + (f'[homelab]\nurl = "{homelab}"\n[homelab.branches.main]\n'
                               f'rule = "descends from installed"\npackages = []\n')


def test_another_sources_commit_is_refused(
        shekel: Repository, homelab: Repository, write_sources: Callable[[str], Path],
        machine: Machine, tmp_path: Path) -> None:
    """A commit of the homelab's, which takes it: refused, since Shekel's repository, the only one
    asked, does not hold it."""
    shekel.git("branch", "main")
    homelab.switch("change", create=True)
    commit = homelab.commit("packages", NAMED)
    _refused(commit, f"no source holds the commit {commit}:\nshekel: ", tmp_path,
             write_sources(_with_homelab(shekel, homelab.path)), machine)


def test_another_source_out_of_reach_stops_nothing(
        shekel: Repository, write_sources: Callable[[str], Path], machine: Machine,
        tmp_path: Path) -> None:
    """A second source whose repository cannot be fetched: beta is installed all the same, and
    the other source is never asked, so root makes no mirror of it."""
    commit = _released(shekel, NAMED)
    _installed_production(commit, tmp_path, write_sources(
        _with_homelab(shekel, tmp_path / "no repository")), machine)
    assert machine.installed() == {"homelab-beta"}
    assert [mirror.name for mirror in (tmp_path / "mirrors").iterdir()] == ["shekel.git"]


def test_it_installs_without_the_line_an_apply_refuses_to_run_without(
        shekel: Repository, write_sources: Callable[[str], Path], machine: Machine,
        tmp_path: Path) -> None:
    """pacman.conf lacks the line that has an upgrade leave the homelab's packages alone: beta is
    installed and recorded all the same, so no release waits for the line, and the check that ends
    the install finds it missing."""
    not_ignoring(machine)
    commit = _released(shekel, NAMED)
    with pytest.raises(Unfinished, match=(
            rf"^{commit} is installed, but:\nroot-inputs-check finds 1:\n/etc/pacman\.conf has no "
            r"line IgnorePkg = homelab-\* under \[options\]: yay would replace a homelab package "
            r"with one of its name that anyone publishes in the AUR$")):
        _installed_production(commit, tmp_path, write_sources(_sources(shekel)), machine)
    assert machine.installed() == {"homelab-beta"}
    assert _recorded(tmp_path, "main") == commit


def test_a_commit_holding_none_of_mains_packages_is_refused(
        shekel: Repository, write_sources: Callable[[str], Path], machine: Machine,
        tmp_path: Path) -> None:
    """A commit main holds from before main's package was kept there: refused before the build,
    rather than installing nothing and recording the commit as main's."""
    commit = _released(shekel, _ALPHA_ONLY)
    with pytest.raises(Refusal, match=f"^{commit} holds none of the packages main installs, "
                                      f"homelab-beta: nothing is installed$"):
        _installed_production(commit, tmp_path, write_sources(_sources(shekel)), machine)
    assert not (tmp_path / "builds").exists()
    assert not machine.installed()
    assert _recorded(tmp_path, "main") == ""


def test_started_as_shekel_install_it_is_shekel_install(
        shekel: Repository, write_sources: Callable[[str], Path], machine: Machine,
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The program run as root by the name shekel-install, with no terminal: it installs beta,
    main's, and exits 0."""
    commit = _released(shekel, NAMED)
    monkeypatch.setattr(homelab_apply, "HOST", host(tmp_path, write_sources(_sources(shekel)),
                                                    machine, tmp_path / "no terminal"))
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    # The program moves to / and sets its umask: both are put back after.
    monkeypatch.chdir(tmp_path)
    umask = os.umask(0o022)
    try:
        assert homelab_apply.main(SHEKEL_INSTALL, [commit]) == 0
    finally:
        os.umask(umask)
    assert machine.installed() == {"homelab-beta"}


def test_started_as_shekel_install_it_names_itself(tmp_path: Path) -> None:
    """Started by a link of that name, as sudo starts it, by anyone but root: it refuses, naming
    itself and the command to run, before it reads or fetches anything."""
    assert os.geteuid() != 0, "this test proves the refusal of an account that is not root"
    link = tmp_path / SHEKEL_INSTALL
    link.symlink_to(HERE / "homelab_apply.py")
    ran = subprocess.run([sys.executable, "-EsB", link, "a" * 40], check=False,
                         capture_output=True, text=True, cwd=tmp_path)
    assert (ran.returncode, ran.stdout) == (1, "")
    assert ran.stderr == (f"{SHEKEL_INSTALL}: refused: it runs only as root: sudo "
                          f"{SHEKEL_INSTALL} COMMIT\n")

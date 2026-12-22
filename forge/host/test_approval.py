"""Josh's approval: the commit's first characters, typed at a terminal once the diff is shown.

Each terminal is a pseudo-terminal (``throwaway.terminal``) at which Josh answers once asked.
"""

import re
from collections.abc import Callable
from pathlib import Path

import pytest

from approval import confirm, open_terminal
from homelab_apply import Host, apply
from machine import Machine
from refusal import Refusal
from throwaway import Repository, directly, pkgbuild, terminal

COMMIT = "abcdef0123456789abcdef0123456789abcdef01"


def _confirmed(answer: str, before: str = "") -> None:
    """Ask for COMMIT's first characters at a terminal where Josh types ``before`` at once, and
    ``answer`` once asked."""
    with terminal(answer, before) as path, open_terminal(path) as opened:
        confirm(COMMIT, opened)


@pytest.mark.parametrize("answer", [COMMIT[:7], COMMIT[:12], COMMIT])
def test_the_commits_first_seven_or_more_characters_approve_it(answer: str) -> None:
    """Seven characters, twelve, or the whole id."""
    _confirmed(f"{answer}\n")


@pytest.mark.parametrize("answer", ["", COMMIT[:6], "abcdef1", f"{COMMIT}0",
                                    COMMIT[:7].upper(), f" {COMMIT[:7]}", f"{COMMIT[:7]} "])
def test_anything_else_is_refused(answer: str) -> None:
    """Too few characters, a wrong one, one too many, capitals, a space: refused."""
    with pytest.raises(Refusal, match=f"^{re.escape(repr(answer))} is not the first 7 or more "
                                      f"characters of {COMMIT}: nothing is installed$"):
        _confirmed(f"{answer}\n")


def test_no_answer_is_refused() -> None:
    """The terminal closed, with nothing typed: refused."""
    with pytest.raises(Refusal, match="^'' is not the first 7"):
        _confirmed("\x04")


def test_what_was_typed_before_the_question_is_discarded() -> None:
    """The right characters typed while the diff was still being written do not answer it."""
    with pytest.raises(Refusal, match="^'' is not the first 7"):
        _confirmed("\n", before=f"{COMMIT[:7]}\n")


def test_without_a_terminal_it_is_refused(tmp_path: Path) -> None:
    """Started with no terminal to ask at, as from a script, it asks nothing and installs
    nothing."""
    with pytest.raises(Refusal, match="there is no terminal to type the commit's characters at"):
        with open_terminal(tmp_path / "tty"):
            pass


def test_a_wrong_prefix_installs_nothing(
        shekel: Repository, write_sources: Callable[[str], Path], machine: Machine,
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The whole apply: Josh is shown the diff, types the wrong characters, and the machine is
    left as it was."""
    commit = shekel.commit("packages", {
        "packages/alpha/PKGBUILD": pkgbuild(
            "alpha", 'install -Dm644 "$startdir/alpha.conf" "$pkgdir/etc/alpha.conf"'),
        "packages/alpha/alpha.conf": "alpha = 1\n"})
    sources = write_sources(f'[shekel]\nurl = "{shekel.path}"\n[shekel.branches.dev]\n'
                            f'rule = "reachable from branch"\npackages = ["alpha"]\n')
    with terminal(f"{'0' * 7}\n") as path:
        with pytest.raises(Refusal, match=f"^'0000000' is not the first 7 or more characters of "
                                          f"{commit}: nothing is installed$"):
            apply(commit, Host(sources, tmp_path / "mirrors", tmp_path / "builds", directly,
                               machine, path))
    assert capsys.readouterr().out.endswith(
        "alpha:\n  /etc: a new folder, mode 0755\n  /etc/alpha.conf: a new file, mode 0644\n"
        "    @@ -0,0 +1 @@\n    +alpha = 1\npacman adds no other package\n")
    assert not machine.installed()
    assert not list(machine.root.iterdir())

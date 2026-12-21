"""How a tool on this computer tells the plan tracker (:mod:`tools.update.host_teller`): the
installed ``quill alert``, stood in for by a script first on the path."""
from __future__ import annotations

import json
import os

import pytest

from tools.update import host_teller
from tools.update.teller import Untaken


@pytest.fixture(name="quill")
def _quill(tmp_path, monkeypatch):
    """Write a ``quill`` running the shell ``lines``, first on the path."""
    def write(lines):
        """The script."""
        script = tmp_path / "quill"
        script.write_text(f"#!/bin/sh\n{lines}\n", encoding="utf-8")
        script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    return write


def test_the_plans_answer_is_returned(quill, tmp_path):
    """The inputs reach it as JSON, under the teller's name."""
    quill(f'echo "$@" > {tmp_path}/args; cat "$5" > {tmp_path}/inputs; echo filed plan#9')
    assert host_teller.told("update", {"kind": "told", "marks": ["a"]}) == "filed plan#9"
    assert (tmp_path / "args").read_text() == "alert --teller update --inputs-file /dev/stdin\n"
    assert json.loads((tmp_path / "inputs").read_text()) == {"kind": "told", "marks": ["a"]}


def test_a_refusal_is_untaken_saying_why(quill):
    """On one line, whatever lines it came in."""
    quill("cat > /dev/null; echo 'refused: its title' >&2; echo 'is long' >&2; exit 1")
    with pytest.raises(Untaken, match=r"^quill alert exited 1: refused: its title is long$"):
        host_teller.told("update", {})


def test_one_that_hangs_is_untaken(quill, monkeypatch):
    """Stopped once its time is up."""
    quill("exec sleep 60")
    monkeypatch.setattr(host_teller, "ALERT_SECONDS", 0.2)
    with pytest.raises(Untaken, match="did not finish within 0.2 s"):
        host_teller.told("update", {})


def test_none_installed_is_untaken(monkeypatch, tmp_path):
    """No ``quill`` on the path."""
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(Untaken, match="could not be run"):
        host_teller.told("update", {})

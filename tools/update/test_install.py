"""Whether uv installs a lock, and which moved package it refuses (:mod:`tools.update.install`,
step#4406).

uv is faked by a script first on ``PATH`` (:func:`_uv`), which records how it was run and
answers as the real one was measured to (2026-12-16, uv 0.13.8, on the lock that failed CI on
2026-12-14): the whole lock refused in the words of the first package it meets, each package
alone by its own.  That a real uv resolves a source package with static metadata unbuilt and
refuses its build tool only at the install, exit 1, is
``tests/test_deploy/test_uv_build_hashes.py``'s.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from tools.update.install import InstallError, installing, run_uv, words

#: A lock holding five packages, the project's own entry among them, as far as the module
#: reads one: their names.
_LOCK = "version = 1\n" + "".join(
    f'\n[[package]]\nname = "{name}"\nversion = "1.0"\n'
    for name in ("idna", "psycopg", "psycopg-c", "pylint-flask", "shekel"))
#: The other packages of :data:`_LOCK`, by the one installed alone.
_OTHERS = {"idna": ["psycopg", "psycopg-c", "pylint-flask", "shekel"],
           "psycopg-c": ["idna", "psycopg", "pylint-flask", "shekel"]}


def _uv(directory, monkeypatch, refuses=(), status=1):
    """A fake uv first on ``PATH``, refusing (exit ``status``) an install that holds a package
    of ``refuses``, in the words of the first (``status`` an expression that may read ``left``,
    the packages left out); and the record it keeps of each run: its arguments, the files it
    was run beside, and where it was told its cache and venv lie."""
    tools = directory / "bin"
    tools.mkdir()
    record = directory / "runs.jsonl"
    (tools / "uv").write_text(f"""#!/usr/bin/env python3
import json, os, sys
left = [sys.argv[at + 1] for at, word in enumerate(sys.argv) if word == "--no-install-package"]
with open({str(record)!r}, "a", encoding="utf-8") as runs:
    runs.write(json.dumps({{
        "arguments": [word for word in sys.argv[1:] if word not in left
                      and word != "--no-install-package"],
        "left": left, "cwd": os.getcwd(), "cache": os.environ["UV_CACHE_DIR"],
        "venv": os.environ["UV_PROJECT_ENVIRONMENT"],
        "files": {{name: open(name, encoding="utf-8").read() for name in os.listdir()}}}}) + "\\n")
print("Resolved 5 packages", file=sys.stderr)
for name in {list(refuses)!r}:
    if name not in left:
        print(f"error: Failed to build `{{name}}`", file=sys.stderr)
        sys.exit({status})
""", encoding="utf-8")
    (tools / "uv").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")
    return lambda: [json.loads(line) for line in record.read_text(encoding="utf-8").splitlines()]


@pytest.fixture(name="checkout")
def _checkout(tmp_path):
    """A checkout naming its Python, with a lock and a ``pyproject.toml`` of its own the module
    must neither read nor write."""
    root = tmp_path / "checkout"
    root.mkdir()
    for name, text in ((".python-version", "3.14\n"), ("uv.lock", "its own\n"),
                       ("pyproject.toml", "its own\n")):
        (root / name).write_text(text, encoding="utf-8")
    return root


def test_a_lock_uv_installs_is_asked_of_once_and_refuses_nothing(tmp_path, monkeypatch, checkout):
    """One run, every group, beside the project, the lock and the Python it was given, its venv
    and cache in a directory of their own, gone after; the checkout as it was."""
    runs = _uv(tmp_path, monkeypatch)
    assert not installing(checkout)("project\n", _LOCK, ("idna", "psycopg-c"))
    (run,) = runs()
    assert (run["arguments"], run["left"], run["files"]) == (
        ["sync", "--locked", "--all-groups"], [],
        {"pyproject.toml": "project\n", "uv.lock": _LOCK, ".python-version": "3.14\n"})
    places = [Path(run[key]) for key in ("cwd", "cache", "venv")]
    assert len({place.parent for place in places}) == 1 and len(set(places)) == 3
    assert not any(place.parent.exists() or place.is_relative_to(checkout) for place in places)
    assert sorted((path.name, path.read_text(encoding="utf-8"))
                  for path in checkout.iterdir()) == [
        (".python-version", "3.14\n"), ("pyproject.toml", "its own\n"), ("uv.lock", "its own\n")]


def test_each_moved_package_is_asked_of_alone_where_the_lock_is_refused(tmp_path, monkeypatch,
                                                                        checkout):
    """uv refuses the lock, then psycopg-c alone, and installs idna: psycopg-c is refused, in
    uv's words without its progress, each asked with every other package left out."""
    runs = _uv(tmp_path, monkeypatch, refuses=["psycopg-c"])
    assert installing(checkout)("project\n", _LOCK, ("idna", "psycopg-c")) == {
        "psycopg-c": "error: Failed to build `psycopg-c`"}
    assert [run["left"] for run in runs()] == [[], _OTHERS["idna"], _OTHERS["psycopg-c"]]


def test_every_refused_package_is_found_though_uv_names_the_first(tmp_path, monkeypatch,
                                                                  checkout):
    """uv names psycopg-c alone refusing a lock holding two packages it refuses: both are
    found, each in its own words."""
    _uv(tmp_path, monkeypatch, refuses=["psycopg-c", "idna"])
    assert installing(checkout)("project\n", _LOCK, ("idna", "psycopg", "psycopg-c")) == {
        "idna": "error: Failed to build `idna`",
        "psycopg-c": "error: Failed to build `psycopg-c`"}


def test_a_refusal_no_moved_package_explains_is_an_error(tmp_path, monkeypatch, checkout):
    """uv refuses pylint-flask, which did not move: no moved package is to blame, so it raises
    with uv's words."""
    _uv(tmp_path, monkeypatch, refuses=["pylint-flask"])
    with pytest.raises(InstallError, match="^error: Failed to build `pylint-flask`$"):
        installing(checkout)("project\n", _LOCK, ("idna", "psycopg-c"))


@pytest.mark.parametrize("status", ["2 if left else 1", "2"],
                         ids=["asked of one package", "asked of the lock"])
def test_uv_unable_to_answer_is_no_refusal(tmp_path, monkeypatch, checkout, status):
    """uv out of reach of the index (exit 2) raises with its words, asked of the whole lock or,
    the lock refused first, of one package."""
    _uv(tmp_path, monkeypatch, refuses=["psycopg-c"], status=status)
    with pytest.raises(subprocess.CalledProcessError) as failed:
        installing(checkout)("project\n", _LOCK, ("psycopg-c",))
    assert failed.value.returncode == 2
    assert "error: Failed to build `psycopg-c`" in failed.value.stderr


def test_uv_s_words_start_at_its_error_and_are_cut_in_the_middle():
    """uv's progress is dropped; a compile's long log keeps its first lines, which name the
    package, and its last, which say why; words with no error line are kept whole."""
    log = "\n".join(f"line {number}" for number in range(2000))
    said = words(f"Resolved\n   Building c\nerror: Failed to build `c`\n{log}\nfatal: pq.h\n")
    assert said.startswith("error: Failed to build `c`\nline 0\n")
    assert said.endswith("\nfatal: pq.h") and "\n[cut here: " in said
    assert len(said) < 4100
    assert words("Resolved\nkilled\n") == "Resolved\nkilled"


def test_uv_runs_on_this_environment_and_its_words_are_copied(tmp_path, monkeypatch, capsys):
    """``run_uv`` hands uv this process's environment with what it is given over it, and
    copies all it said to standard error."""
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "uv").write_text('#!/bin/sh\necho "$KEPT $GIVEN $1 $PWD" >&2\nexit 3\n',
                              encoding="utf-8")
    (tools / "uv").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("KEPT", "kept")
    monkeypatch.setenv("GIVEN", "old")
    done = run_uv(tmp_path, ["lock"], {"GIVEN": "given"})
    assert (done.returncode, done.stderr) == (3, f"kept given lock {tmp_path}\n")
    assert capsys.readouterr().err == done.stderr

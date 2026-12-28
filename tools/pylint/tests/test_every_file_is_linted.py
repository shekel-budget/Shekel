"""Every tracked Python file is read by a lint command of ci.yml, with no rule left out.

A file no command names is linted by nobody and nothing says so: ``run.py``, gunicorn's settings
and the checkers' own tests stood that way until step#7298.  So what each command reads is asked
of pylint itself, never judged from the folder it names, and a file left over fails here.  So
does an option that would excuse a rule or a name, which silences pylint with no comment to
find; the one command that has such an option is named, with it.  Only the commands' own words
are read: a setting pylint takes from its environment or from a file is not seen here.
"""
import glob
import shlex
import subprocess
from pathlib import Path

import pytest
import yaml
from pylint.lint.expand_modules import expand_modules

from _repo_root import REPO_ROOT

#: The programs of ours that lint a folder their own way, each with the folder it reads and the
#: part of it that it leaves to a pylint command.
_PROGRAMS = {
    "tools.ci.tests_lint": ("tests/", "tests/manual/"),
    "tools.pylint.lint_migrations": ("migrations/", None),
}

#: What every pylint command is told: any message fails it.  The list after ``E,F`` is
#: ``test_fail_on_gate_consistency.py``'s to hold.
_FLOOR = "--fail-under=10"
_ERRORS = "--fail-on=E,F"
_COLOUR = "--output-format=colorized"

#: The options that excuse something, by what the command reads.  Gunicorn, not this project,
#: chose the names of its settings, and it reads them from this file alone.
_EXCUSED = {
    "gunicorn.conf.py": [
        "--good-names=accesslog,errorlog,proc_name,limit_request_line,limit_request_fields,"
        "limit_request_field_size",
    ],
}


def _commands() -> list[list[str]]:
    """Return each command of ci.yml that lints, as its words.

    One with every rule off but ``duplicate-code`` compares two folders and lints neither.
    """
    workflow = yaml.safe_load((REPO_ROOT / ".github/workflows/ci.yml").read_text("utf-8"))
    lines = [
        shlex.split(line)
        for job in workflow["jobs"].values() for step in job["steps"]
        for line in step.get("run", "").replace("\\\n", " ").splitlines()
        if line.startswith(("pylint ", "python -m tools."))
    ]
    return [
        words for words in lines
        if (words[0] == "pylint" and "--disable=all" not in words)
        or (words[0] == "python" and words[2] in _PROGRAMS)
    ]


def _parts(words: list[str]) -> tuple[list[str], list[str]]:
    """Return what a pylint command reads, and its options."""
    named = [word for word in words[1:] if not word.startswith("-")]
    return named, [word for word in words[1:] if word.startswith("-")]


def _unread(root: Path, files: list[str], commands: list[list[str]]) -> list[str]:
    """Return those of *files* that no command reads.

    Args:
        root: The folder the commands run in.
        files: Python files, by their paths from *root*.
        commands: Each command's words.
    """
    read = set()
    for words in commands:
        if words[0] == "pylint":
            paths = []
            for name in _parts(words)[0]:
                found = glob.glob(name, root_dir=root)
                # ``|| true`` or ``| cat`` after a command hides its answer, and is read here
                # as more names.
                assert found, f"{name!r} is no file: {shlex.join(words)}"
                paths += [str(root / path) for path in found]
            modules, errors = expand_modules(paths, [], [], [], [])
            assert not errors, errors
            read |= {str(Path(m["path"]).relative_to(root)) for m in modules.values()}
        else:
            folder, left_out = _PROGRAMS[words[2]]
            read |= {
                path for path in files
                if path.startswith(folder) and not (left_out and path.startswith(left_out))
            }
    return sorted(set(files) - read)


def test_every_tracked_python_file_is_read():
    """A file no command reads fails here, whatever folder it is in."""
    files = subprocess.run(
        ["git", "ls-files", "-z", "*.py"],
        cwd=REPO_ROOT, check=True, capture_output=True, text=True,
    ).stdout.split("\0")[:-1]
    assert not _unread(REPO_ROOT, files, _commands()), (
        "no lint command of .github/workflows/ci.yml reads these: name each, or its folder, in "
        "one there and in the hook beside it in .pre-commit-config.yaml"
    )


@pytest.mark.parametrize("added", [
    "tools/a_new_folder/thing.py", "a_new_folder/thing.py", "thing.py",
    "tools/quill/a_folder_with_no_init/thing.py",
])
def test_a_file_in_an_unread_folder_is_named(tmp_path, added):
    """The last is under a folder a command names: pylint does not look into a folder with no
    ``__init__.py`` beneath a package."""
    files = [
        "app/__init__.py", "app/a.py", "tools/quill/__init__.py", "tools/quill/a.py",
        "tests/test_a.py", "migrations/versions/a.py", added,
    ]
    for path in files:
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).touch()
    commands = [
        ["pylint", "app/", _FLOOR], ["pylint", "tools/quill/", _FLOOR],
        ["python", "-m", "tools.ci.tests_lint"],
        ["python", "-m", "tools.pylint.lint_migrations"],
    ]
    assert _unread(tmp_path, files, commands) == [added]


def test_no_command_excuses_a_rule_or_a_name():
    """Each holds the floor and fails on an error, and nothing else is asked of it but what
    :data:`_EXCUSED` names."""
    excused = {}
    for words in _commands():
        if words[0] == "python":
            assert len(words) == 3, words
            continue
        named, options = _parts(words)
        assert _FLOOR in options, words
        assert any(f"{option},".startswith(f"{_ERRORS},") for option in options), words
        more = [
            option for option in options
            if option not in (_FLOOR, _COLOUR) and not option.startswith("--fail-on=")
        ]
        if more:
            excused[" ".join(named)] = more
    assert excused == _EXCUSED

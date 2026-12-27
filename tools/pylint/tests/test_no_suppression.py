"""No comment, and no line of ``.pylintrc``, silences the lint check in a file that is clean.

pylint obeys a comment that names it: ``disable=`` for a line or a block, ``disable-next=``,
and ``skip-file``, which stops it reading the file at all.  Josh asked for every one to go and
for the code beneath each to be put right (step#7270, 2026-12-27).  These tests keep a file
clean once it is.

They read every tracked Python file, ``migrations/`` and the tools included, where no pylint
command in CI reads them all.  A comment counts when pylint's own pattern matches it, so each
form pylint obeys is refused, one it would call malformed too, and a mention inside a string
is not.

``not_yet_clean.txt`` names what is left: a file by its path, or a folder by its path and a
closing slash.  An entry that holds none any more is refused, so a file leaves the list in the
commit that cleans it.
"""
import configparser
import subprocess
import tokenize

import pytest
from pylint.utils.pragma_parser import OPTION_PO

from _repo_root import REPO_ROOT

_LIST = REPO_ROOT / "tools/pylint/tests/not_yet_clean.txt"

#: The rules ``.pylintrc`` still turns off, each with the step that turns it on.
_RULES_STILL_OFF = {
    "too-few-public-methods",  # step#7306
    "missing-type-doc",  # step#7305
    "redundant-returns-doc",  # step#7299
}

#: Every option ``.pylintrc`` sets.  A limit raised, or a class excluded by name, would silence
#: a rule with no comment to find, so a new option here is a decision and not a passing edit.
_OPTIONS_SET = {
    "init-hook", "load-plugins", "max-line-length", "disable", "enable", "good-names",
    "no-docstring-rgx", "ignored-argument-names",
}


def _obeyed_comments(readline) -> list[str]:
    """Return each comment pylint obeys in one file's source, as ``line: comment``.

    Args:
        readline: The source's ``readline``, giving bytes, as :func:`tokenize.tokenize` asks.
    """
    return [
        f"{token.start[0]}: {token.string}"
        for token in tokenize.tokenize(readline)
        if token.type == tokenize.COMMENT and OPTION_PO.search(token.string)
    ]


@pytest.fixture(name="holding", scope="module")
def _holding() -> dict[str, list[str]]:
    """Return each tracked Python file that holds such a comment, with its comments."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--", "*.py"],
        cwd=REPO_ROOT, capture_output=True, text=True, check=True,
    ).stdout
    holding = {}
    for path in filter(None, listed.split("\0")):
        if not (REPO_ROOT / path).is_file():
            continue  # deleted in the working tree, and not yet in a commit
        with (REPO_ROOT / path).open("rb") as source:
            comments = _obeyed_comments(source.readline)
        if comments:
            holding[path] = comments
    return holding


@pytest.fixture(name="entries", scope="module")
def _entries() -> list[str]:
    """Return the list's entries, in its order."""
    return _LIST.read_text(encoding="utf-8").split()


def _covers(entry: str, path: str) -> bool:
    """Return whether *entry*, a file or a folder ending in a slash, covers *path*."""
    return path.startswith(entry) if entry.endswith("/") else path == entry


def test_no_clean_file_silences_the_lint_check(holding, entries):
    """A suppression in a file the list does not name is refused, with its line."""
    refused = {
        path: comments for path, comments in holding.items()
        if not any(_covers(entry, path) for entry in entries)
    }
    assert not refused, (
        "these comments silence pylint; put the code right and delete them: "
        + "; ".join(f"{path}:{comment}" for path, found in refused.items() for comment in found)
    )


def test_each_entry_of_the_list_still_holds_one(holding, entries):
    """An entry that is clean, or gone, leaves the list, so the list only shrinks."""
    done = [entry for entry in entries if not any(_covers(entry, path) for path in holding)]
    assert not done, f"{_LIST.name} names what holds no suppression; delete the lines: {done}"


def test_the_configuration_turns_off_only_the_rules_still_to_come_on():
    """``.pylintrc`` turns off no rule but those a later step turns on, and sets no new option."""
    parser = configparser.RawConfigParser()
    parser.read_string((REPO_ROOT / ".pylintrc").read_text(encoding="utf-8"))
    options = {}
    for section in parser.sections():
        options.update(parser[section])
    turned_off = {rule.strip() for rule in options["disable"].split(",")}
    assert turned_off == _RULES_STILL_OFF
    assert set(options) == _OPTIONS_SET


@pytest.mark.parametrize("comment", [
    "# pylint: disable=unused-import",
    "# pylint: disable = unused-import",
    "#pylint:disable=unused-import",
    "# noqa: F401  pylint: disable=unused-import",
    "# pylint: disable-next=unused-import",
    "# pylint: disable-msg=unused-import",
    "# pylint: disable=all",
    "# pylint: disable-all",
    "# pylint: skip-file",
    "# pylint: enable=unused-import",
    "# pylint: disable",
])
def test_each_written_form_is_seen(comment):
    """Every form pylint reads as an instruction is found, a malformed one too."""
    source = iter([f"import os  {comment}\n".encode()])
    assert _obeyed_comments(lambda: next(source, b"")) == [f"1: {comment}"]


@pytest.mark.parametrize("line", [
    'TEXT = "# pylint: disable=unused-import"',
    '"""A docstring that names ``# pylint: disable=unused-import``."""',
    "import os  # Pylint: ``unused-import`` -- a reason, which pylint does not read",
    "import os  # pylint runs over this file in CI",
])
def test_what_pylint_does_not_obey_is_let_through(line):
    """A string, a docstring, the old reason comments and plain prose are no instruction."""
    source = iter([f"{line}\n".encode()])
    assert not _obeyed_comments(lambda: next(source, b""))

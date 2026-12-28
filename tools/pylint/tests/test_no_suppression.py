"""No comment, and no line of ``.pylintrc``, silences the lint check in a file that is clean.

pylint obeys a comment that names it: ``disable=`` for a line or a block, ``disable-next=``,
and ``skip-file``, which stops it reading the file at all.  Josh asked for every one to go and
for the code beneath each to be put right (step#7270, 2026-12-27).  These tests keep a file
clean once it is.

They read every tracked Python file, and ``test_every_file_is_linted.py`` holds that a lint
command in CI reads each one too.  A comment counts when pylint's own pattern matches it, so each
form pylint obeys is refused, one it would call malformed too, and a mention inside a string
is not.

``not_yet_clean.txt`` names what is left: a file by its path, or a folder by its path and a
closing slash.  An entry that holds none any more is refused, so a file leaves the list in the
commit that cleans it.
"""
import configparser
import subprocess
import tokenize
from collections.abc import Callable

import pytest
from pylint.utils.pragma_parser import OPTION_PO

from _repo_root import REPO_ROOT

_LIST = REPO_ROOT / "tools/pylint/tests/not_yet_clean.txt"

#: Every setting ``.pylintrc`` holds, with its value.  A limit raised, a name excused or a rule
#: turned off there silences pylint with no comment to find, so each change to one is made here
#: too, where a review sees it.  ``disable`` names the rules still to come on: step#7306,
#: step#7305 and step#7299 take them off, in this order.
_SETTINGS = [
    ("disable", "too-few-public-methods, missing-type-doc, redundant-returns-doc"),
    ("enable", "useless-suppression"),
    ("good-names", "id,db,bp,app,fs,e,f,i,j,k,n,v,_initialized,"
                   "do_GET,do_POST,do_CONNECT"),
    ("ignored-argument-names", "_.*|^ignored_|^unused_|^kwargs$"),
    ("init-hook", (
        "'import sys, os; sys.path.insert(0, os.path.abspath(\"tools/pylint\")); "
        "sys.path.insert(0, os.path.abspath(\".\")); "
        "sys.path.append(os.path.abspath(\"forge/host\"))'"
    )),
    ("load-plugins", "pylint.extensions.docparams,shekel_checkers"),
    ("max-line-length", "99"),
    ("no-docstring-rgx", "^__repr__$"),
]


def _obeyed_comments(readline: Callable[[], bytes]) -> list[str]:
    """Return each comment pylint obeys in one file's source, as ``line: comment``.

    Args:
        readline: The source's ``readline``, giving bytes, as :func:`tokenize.tokenize` asks.
    """
    return [
        f"{token.start[0]}: {token.string}"
        for token in tokenize.tokenize(readline)
        if token.type == tokenize.COMMENT and OPTION_PO.search(token.string)
    ]


def _settings(text: str) -> list[tuple[str, str]]:
    """Return each setting of a pylint configuration, sorted, its value on one line.

    Args:
        text: The configuration's text.  A setting written in two sections is given twice,
            since pylint obeys both.
    """
    parser = configparser.RawConfigParser()
    parser.read_string(text)
    return sorted(
        (name, " ".join(value.split()))
        for section in parser.sections() for name, value in parser[section].items()
    )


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
            try:
                comments = _obeyed_comments(source.readline)
            except (SyntaxError, tokenize.TokenError) as fault:
                pytest.fail(f"{path} cannot be read as Python: {fault}")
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


def test_the_configuration_silences_no_more_than_it_does_today():
    """``.pylintrc`` holds these settings and no other, each once and at this value."""
    assert _settings((REPO_ROOT / ".pylintrc").read_text(encoding="utf-8")) == _SETTINGS


@pytest.mark.parametrize("written, instead", [
    ("max-line-length=99", "max-line-length=300"),
    ("[DESIGN]", "[DESIGN]\nmax-args=9"),
    ("[MAIN]", "[MAIN]\ndisable=too-many-instance-attributes"),
    ("|^kwargs$", "|^kwargs$|^data$"),
    ("    redundant-returns-doc", "    redundant-returns-doc,\n    unused-import"),
], ids=[
    "a limit raised", "a limit set", "a second disable", "a name excused", "a rule turned off",
])
def test_each_way_of_loosening_the_configuration_is_seen(written, instead):
    """A setting changed, added, or set a second time in another section is not today's."""
    text = (REPO_ROOT / ".pylintrc").read_text(encoding="utf-8")
    assert written in text
    assert _settings(text.replace(written, instead)) != _SETTINGS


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

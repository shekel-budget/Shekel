"""Only the files on a list may name the tables of money that moved, and the list only shrinks.

``budget.transaction_entries``, the statement-match tables and the settle day on a bill's row
are being replaced (step#6236, step#6237).  A test that names them breaks with them, so tests
say what moved through :mod:`tests._events`.  ``still_name_the_tables.txt`` holds the files that
stay, each with its reason, such as a test of the storage itself or a fact no word here says.
A new file is refused, and so are a line with no reason and one whose file no longer needs it.
**step#6237 deletes this module and the list.**

**What counts as naming them** (two Decisions on step#6463): a model, a table or a column that
a file imports, reads off something, passes by name, or spells in a string or in SQL, where a
table's name also counts inside a constraint's.  Five more names count only when read off
something, as in ``row.settled_on``, or in SQL that also names the bills' or the transfers'
table: a value the app works out can carry them too, and a file listed for that alone says so.
Comments, docstrings and a file's own variables do not count.

**What it cannot see**:

* a stored row a helper hands over, read by a name every table has, such as its id, amount or
  account, or copied whole.  Fourteen files did so on 2026-12-23, by a recorder on the mapped
  columns over the whole suite;
* one of the five passed by name, as in ``filter_by(settled_on=day)``, or in a string alone, as
  in ``getattr(row, "settled_on")``: a form's field and a helper's argument are spelled the same.
  On 2026-12-24 every file that did so was listed for another name;
* a line added to the list, from one that was always there: whoever reads the diff does.
"""

import ast
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests import _events, _test_helpers
from tests._repo_root import REPO_ROOT

_LIST = "tests/test_events/still_name_the_tables.txt"

_WHAT_MOVED = (
    "make it with bought(), paid(), transferred() or reopened(), "
    "and check it with events_of(), event_of(), purchases_of() or payment_of()"
)
_WHICH_DAY = (
    "give a door an_entered_day(), an_asserted_day() or an_observed_day(), "
    "and check the event's happened_on or its side_on()'s bank_day"
)
_WHOSE_FIGURE = "check event_of()'s amount, and its share_for()'s said_by"
_WHICH_BALANCE = "put it there with in_balance(), and check its side_on()'s in_balance_id"
_WHICH_LINE = "make it with matched(), and check it with match_on() or matches()"
_MADE_BY_A_MATCH = "check what a match created with made_by() or all_made()"

#: What to use in place of each name.  One written with a dot counts only where it is read off
#: something in code, or in SQL that names :data:`_THEIR_TABLES`.
_INSTEAD = {
    "TransactionEntry": _WHAT_MOVED,
    "transaction_entries": _WHAT_MOVED,
    ".entries": _WHAT_MOVED,
    ".purchases": _WHAT_MOVED,
    "covering_movements": _WHAT_MOVED,
    "covers_settlement": _WHAT_MOVED,
    "expense_movements": _WHAT_MOVED,
    "income_movements": _WHAT_MOVED,
    "expense_transfer_id": _WHAT_MOVED,
    "income_transfer_id": _WHAT_MOVED,
    ".settled_on": _WHICH_DAY,
    ".purchased_on": _WHICH_DAY,
    "settled_day_basis_id": _WHICH_DAY,
    "settled_day_bases": _WHICH_DAY,
    "SettledDayBasis": _WHICH_DAY,
    "SettledDayBasisEnum": _WHICH_DAY,
    "settle_day_columns": _WHICH_DAY,
    ".settled_figure": _WHOSE_FIGURE,
    "settled_figure_pair": _WHOSE_FIGURE,
    "settled_figure_source_id": _WHOSE_FIGURE,
    "figure_source_id": _WHOSE_FIGURE,
    "figure_source_columns": _WHOSE_FIGURE,
    "reconciled_by_id": _WHICH_BALANCE,
    "StatementMatch": _WHICH_LINE,
    "StatementMatchMember": _WHICH_LINE,
    "statement_matches": _WHICH_LINE,
    "statement_match_members": _WHICH_LINE,
    "transaction_entry_id": _WHICH_LINE,
    "StatementMatchCreation": _MADE_BY_A_MATCH,
    "statement_match_creations": _MADE_BY_A_MATCH,
}

#: A name inside a string or SQL, with no letter against it: ``StatementMatchSchema`` is another
#: name, and ``ck_transaction_entries_amount`` is this table's.
_IN_TEXT = re.compile(
    "(?<![A-Za-z])(?:"
    + "|".join(name for name in _INSTEAD if not name.startswith("."))
    + ")(?![A-Za-z])"
)

#: The tables that stay, whose SQL can read a name written with a dot in :data:`_INSTEAD`.
_THEIR_TABLES = re.compile(r"\bbudget\.(?:transactions|transfers)\b")
_IN_THEIR_SQL = re.compile(
    r"\b(?:" + "|".join(name[1:] for name in _INSTEAD if name.startswith(".")) + r")\b"
)

#: Any spelling at all, to pass over a file without parsing it.
_ANYWHERE = re.compile("|".join(name.lstrip(".") for name in _INSTEAD))


def _in_text(text: str, query: str) -> list[str]:
    """Each of the names *text* spells: a string, or a line of the SQL *query*."""
    spelled = _IN_TEXT.findall(text)
    if _THEIR_TABLES.search(query):
        spelled += [f".{name}" for name in _IN_THEIR_SQL.findall(text)]
    return spelled


def _in_python(source: str) -> Iterator[tuple[str, int]]:
    """Each of the names *source* spells in its code, with its line."""
    tree = ast.parse(source)
    prose = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}
    for node in ast.walk(tree):
        match node:
            case ast.Attribute(attr=name):
                spelled = [name, f".{name}"]
            case ast.alias(name=name) | ast.keyword(arg=name):
                spelled = [name]
            case ast.Constant(value=str() as text) if id(node) not in prose:
                spelled = _in_text(text, text)
            case _:
                continue
        for name in spelled:
            if name in _INSTEAD:
                yield name, node.lineno


def _in_sql(source: str) -> Iterator[tuple[str, int]]:
    """Each of the names *source* spells outside a comment, with its line."""
    lines = [line.partition("--")[0] for line in source.splitlines()]
    query = "\n".join(lines)
    for number, line in enumerate(lines, start=1):
        for name in _in_text(line, query):
            yield name, number


def _files_naming_them(root: Path) -> dict[str, dict[str, int]]:
    """Each file under *root*'s ``tests/`` that names them: name to the first line it is on."""
    found = {}
    for path in sorted((root / "tests").rglob("*")):
        if path.suffix not in (".py", ".sql"):
            continue
        source = path.read_text(encoding="utf-8")
        if not _ANYWHERE.search(source):
            continue
        spelled = _in_python(source) if path.suffix == ".py" else _in_sql(source)
        first: dict[str, int] = {}
        for name, line in spelled:
            first[name] = min(line, first.get(name, line))
        if first:
            found[path.relative_to(root).as_posix()] = first
    return found


def _listed(text: str) -> list[str]:
    """The files *text* lists, in its order: each line's path, less its reason."""
    lines = (line.strip() for line in text.splitlines())
    return [line.partition(":")[0] for line in lines if line and not line.startswith("#")]


def _with_no_reason(text: str) -> list[str]:
    """The files *text* lists without saying why."""
    return [
        path for path in _listed(text) if not re.search(rf"^{re.escape(path)}: \S", text, re.M)
    ]


def _refusals(naming: dict[str, dict[str, int]], listed: list[str]) -> list[str]:
    """What is wrong between the files that name the tables and the files that may."""
    refused = []
    for path in sorted(naming.keys() - set(listed)):
        refused.append(f"{path} names the tables of money that moved, which are going:")
        refused += [
            f"    line {line}: {name.lstrip('.')}. Instead, {_INSTEAD[name]}."
            for name, line in sorted(naming[path].items(), key=lambda found: found[1])
        ]
    if refused:
        refused.append(
            "  The words are in tests/_events/ and the day builders in tests/_test_helpers/. "
            f"{_LIST} only gets shorter. A line may be added for text split out of a listed "
            "file, for a test whose subject is the storage itself (a constraint, a trigger, a "
            "migration), for a fact the package has no word for (the day an envelope was closed), "
            "or for a value of the app's own that shares a name. Write which after the path and a "
            "colon."
        )
    refused += [
        f"{path} is on {_LIST} and names none of the tables: take its line off."
        for path in sorted(set(listed) - naming.keys())
    ]
    return refused


@pytest.fixture(name="naming", scope="module")
def _naming() -> dict[str, dict[str, int]]:
    """This tree's files that name the tables."""
    return _files_naming_them(REPO_ROOT)


@pytest.fixture(name="listed", scope="module")
def _listed_here() -> list[str]:
    """This tree's list."""
    return _listed((REPO_ROOT / _LIST).read_text(encoding="utf-8"))


def _planted(root: Path, name: str, source: str) -> dict[str, dict[str, int]]:
    """What the scan finds in a tree holding one file."""
    path = root / "tests" / name
    path.parent.mkdir(parents=True)
    path.write_text(source, encoding="utf-8")
    return _files_naming_them(root)


class TestThisTree:
    """The list and the tree agree."""

    def test_the_files_that_name_the_tables_are_the_files_listed(self, naming, listed):
        """No file names them unlisted, and no line outlives its file's need of it."""
        refused = _refusals(naming, listed)
        assert not refused, "\n" + "\n".join(refused)

    def test_the_list_is_in_order_and_holds_each_file_once(self, listed):
        """So taking one line off takes the file off."""
        assert listed == sorted(set(listed))

    def test_every_line_says_why_its_file_stays(self):
        """A line with no reason would be a file still to convert."""
        assert not _with_no_reason((REPO_ROOT / _LIST).read_text(encoding="utf-8"))


class TestItFires:
    """Each thing the list refuses is refused, and the refusal says what to use."""

    @pytest.mark.parametrize("source, name, instead", [
        ("from app.models.transaction_entry import TransactionEntry\n",
         "TransactionEntry", "bought()"),
        ("def test_it(row):\n    assert row.settled_on is None\n", "settled_on", "happened_on"),
        ("SQL = 'SELECT 1 FROM budget.transaction_entries'\n",
         "transaction_entries", "events_of()"),
        ("NAME = 'ck_transaction_entries_amount'\n", "transaction_entries", "events_of()"),
        ("ROW = make(covers_settlement=True)\n", "covers_settlement", "paid()"),
        ("def f(row):\n    return row.reconciled_by_id\nX = f(ROW.reconciled_by_id)\n",
         "reconciled_by_id", "in_balance()"),
        ("WHAT = f'{x} {row.settled_figure}'\n", "settled_figure", "share_for()"),
        ("from app.models import statement_match as m\nm.StatementMatch()\n",
         "StatementMatch", "matched()"),
        ("def test_it(row):\n    assert row.purchases[0].amount == 1\n",
         "purchases", "purchases_of()"),
        ("X = 1\nSQL = 'SELECT t.settled_on FROM budget.transactions t'\n",
         "settled_on", "happened_on"),
        ("SQL = f'SELECT settled_figure FROM budget.transfers WHERE id = {ID}'\n",
         "settled_figure", "share_for()"),
    ])
    def test_on_a_new_file(self, tmp_path, source, name, instead):
        """Each way a file can name them, at the first line that does."""
        naming = _planted(tmp_path, "test_new/test_it.py", source)

        refused = _refusals(naming, [])

        line = source.count("\n", 0, source.index(name)) + 1
        assert refused[0].startswith("tests/test_new/test_it.py names the tables")
        assert refused[1].startswith(f"    line {line}: {name}. Instead, ")
        assert instead in refused[1]
        assert _LIST in refused[-1]

    def test_on_a_new_file_of_sql(self, tmp_path):
        """And not on its comments."""
        naming = _planted(
            tmp_path, "counts/new.sql",
            "-- budget.transaction_entries\nselect 1 from budget.statement_matches;\n"
            "select settled_on -- purchased_on\n  from budget.transactions;\n",
        )

        assert naming == {
            "tests/counts/new.sql": {"statement_matches": 2, ".settled_on": 3},
        }

    def test_on_a_file_that_left_the_list(self, naming, listed):
        """A line taken off while its file still names them: each file here, one at a time."""
        for left in listed:
            refused = _refusals(naming, [path for path in listed if path != left])
            assert refused[0] == f"{left} names the tables of money that moved, which are going:"

    @pytest.mark.parametrize("gone", ["tests/test_events/__init__.py", "tests/no_such_file.py"])
    def test_on_a_line_whose_file_no_longer_needs_it(self, naming, listed, gone):
        """A file that names none of them, and one that is not there."""
        assert _refusals(naming, [*listed, gone]) == [
            f"{gone} is on {_LIST} and names none of the tables: take its line off."
        ]

    def test_on_a_line_with_no_reason(self):
        """The path alone, and the path with nothing after its colon."""
        text = "# why\ntests/a.py: tests a key\ntests/b.py\ntests/c.py: \ntests/d.py:\n"

        assert _with_no_reason(text) == ["tests/b.py", "tests/c.py", "tests/d.py"]


@pytest.mark.parametrize("source", [
    '"""About budget.transaction_entries."""\n',
    "X = 1  # TransactionEntry\n",
    'def f():\n    """row.settled_on"""\n',
    "from app.schemas.validation import StatementMatchSchema\n",
    "NAME = 'StatementMatchSchema'\n",
    "make(settled_on=None)\n",
    "FORM = {'settled_on': '2026-01-05', 'purchased_on': '2026-01-05'}\n",
    "SQL = 'SELECT entries, purchases FROM budget.another'\n",
    "reconciled_by_id = 1\ndef f(covers_settlement):\n    return covers_settlement\n",
    "ref_cache.movement_figure_source_id(1)\n",
], ids=[
    "module docstring", "comment", "docstring", "longer class", "longer class in a string",
    "argument", "form fields", "SQL of another table", "own variables",
    "an id of a table that stays",
])
def test_what_only_looks_like_one_is_not_refused(tmp_path, source):
    """Prose, a longer name, and the five shared names where nothing is read off a row."""
    assert not _planted(tmp_path, "test_new/test_it.py", source)


def test_every_function_a_refusal_names_is_there_to_use():
    """The refusal sends a reader to functions that exist."""
    offered = {name for advice in _INSTEAD.values() for name in re.findall(r"(\w+)\(\)", advice)}
    there = {*_events.__all__, *vars(_test_helpers)}

    assert offered and offered <= there

"""The figures (task#6260): two versions each read by its own reader on two days, compared by
name, and head's held to what it says it moves; and base's planted changes (task#6261), each read
as it says or nothing measured.

Every case but the last plants two trees whose reader gives the figures of a table written into
it, on a bench that is a stand-in: each process is real, run by the side probe under this
interpreter, and no cluster starts.  The last runs both readers of this tree's own ``HEAD`` on
the conftest's ``dump``.
"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from tools.ci import arcs
from tools.rehearsal import bench, figures

#: What a planted reader reads: a figure of each of four families.  ``cash`` holds the day.
_HELD = {"balance/1": "10.00", "page/grid": "1.00, 2.00", "plan/7": "5.00"}

#: It reads what a planted change made of its copy over what it holds.
_READER = """import datetime, json, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import app
from tests.figures.held import HELD, LATER
written, *words = sys.argv[1:]
but, named = words[0] == "--but", words
today = datetime.date.today()
held = {**HELD, "cash/today": str(today), **(LATER if today.month == 12 else {})}
changed = Path(os.environ["DATABASE_URL"].rpartition("/")[2] + ".json")
held |= json.loads(changed.read_text()) if changed.exists() else {}
Path(written).write_text(json.dumps({"owner/1": "held", **{
    name: value for name, value in held.items() if (name.partition("/")[0] in named) != but}}))
"""

_EXPECT = """import json, runpy, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
moves, reading, written = map(Path, sys.argv[1:])
expected = runpy.run_path(str(moves))["expected"]
written.write_text(json.dumps(expected(json.loads(reading.read_text()), None)))
"""

#: Its ``records`` are what the change makes of the copy, by the figure the reader then reads.
_PLANT = """import json, os, runpy, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
control, reading, written = map(Path, sys.argv[1:])
records = {}
must = runpy.run_path(str(control))["planted"](json.loads(reading.read_text()), records)
Path(os.environ["DATABASE_URL"].rpartition("/")[2] + ".json").write_text(json.dumps(records))
written.write_text(json.dumps(must))
"""

#: A planted change that moves every figure there is, and says so.
_EVERY_FIGURE = """
def planted(figures, records):
    records |= {name: "9.99" for name in figures if name != "owner/1"}
    return figures | records
"""

#: A module saying the plan's figure becomes 6.00, on each day.
_MOVES_THE_PLAN = "def expected(figures, records):\n    return {**figures, 'plan/7': '6.00'}\n"


def _tree(root: Path, held: dict[str, str], later: dict[str, str] | None = None) -> Path:
    """A planted version: its deploy, its ``app``, and a reader of ``held``, with ``later``
    over it on the later day (in December, 45 days past the planted dump's)."""
    for name, source in {
            "Dockerfile": "FROM python\nENV TZ=America/New_York\n",
            "deploy/docker-compose.prod.yml": "services:\n",
            "scripts/init_database.py": "", "app/__init__.py": "", "tests/__init__.py": "",
            "tests/figures/__init__.py": "", "tests/figures/read.py": _READER,
            "tests/figures/held.py": f"HELD = {held!r}\nLATER = {later or {}!r}\n",
            "tests/figures/expect.py": _EXPECT, "tests/figures/moves/__init__.py": "",
            "tests/figures/plant.py": _PLANT, "tests/figures/controls/__init__.py": "",
            "tests/figures/controls/every.py": _EVERY_FIGURE,
            "tests/figures/counts/shapes.sql": "SELECT 1;",
    }.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(source, encoding="utf-8")
    return root


def _moves(tree: Path, name: str, source: str) -> None:
    """Plant in ``tree`` a module of what a step means to move."""
    (tree / "tests" / "figures" / "moves" / name).write_text(source, encoding="utf-8")


def _controls(tree: Path, **sources: str) -> None:
    """Give ``tree`` these planted changes alone, each a module's source by its name."""
    (tree / "tests" / "figures" / "controls" / "every.py").unlink()
    for name, source in sources.items():
        (tree / "tests" / "figures" / "controls" / f"{name}.py").write_text(
            source, encoding="utf-8")


def _change(families: str, does: str, says: str | None = None) -> str:
    """The source of a change speaking for ``families``: what it ``does`` to the copy and what
    it ``says`` moves, the same unless given, each a dict of figures as written."""
    return (f"def planted(figures, records):\n    records |= {does}\n"
            "    return {name: value for name, value in figures.items()\n"
            f"            if name.partition('/')[0] in 'owner {families}'.split()"
            f"}} | {says or does}\n")


@pytest.fixture(name="planted")
def _planted(tmp_path: Path) -> SimpleNamespace:
    """Two versions that read alike, a stand-in for their bench, and a directory to write in."""
    trees = {side: _tree(tmp_path / side, _HELD) for side in ("base", "head")}
    out = tmp_path / "out"
    out.mkdir()
    made = SimpleNamespace(
        made={side: bench.State(side, side[0] * 40, tree, f"rehearsal_{side}",
                                f"postgresql:///rehearsal_{side}", Path(sys.executable))
              for side, tree in trees.items()},
        listing=bench.Listing(18, datetime(2026, 10, 20, 16, tzinfo=ZoneInfo("UTC"))),
        clones=[], asked=[])
    made.clone = lambda source, name: made.clones.append((source, name)) or f"postgresql:///{name}"
    made.ask = lambda *asked: made.asked.append(asked)
    return SimpleNamespace(**trees, made=made, out=out)


def test_two_versions_that_read_alike_exit_0_having_read_every_family_on_both_days(planted,
                                                                                    capsys):
    """The pinned day is the dump's, noon in New York, and the later 45 on, 4 December, which
    leaves out ``balance``.  Each process read a clone of its own side's copy, and the two of
    one day make one file.  The counts are printed, and no figure and no name."""
    assert figures.rehearse(planted.made, planted.out) == 0
    pinned = {"owner/1": "held", **_HELD, "cash/today": "2026-10-20"}
    later = {**pinned, "cash/today": "2026-12-04"}
    del later["balance/1"]
    assert {path.name: json.loads(path.read_text(encoding="utf-8"))
            for path in planted.out.glob("*.json") if not path.name.startswith("planted_")} == {
        "base_pinned.json": pinned, "base_later.json": later,
        "head_pinned.json": pinned, "head_later.json": later}
    assert sorted(planted.made.clones) == sorted([
        *((f"rehearsal_{side}", f"rehearsal_{side}_{day}_{share}") for side in ("base", "head")
          for day in ("pinned", "later") for share in ("pages", "rest")),
        ("rehearsal_base", "rehearsal_planted_every")])
    printed = capsys.readouterr().out
    assert "clock pinned at 2026-10-20T12:00:00-04:00, and read again 45 days on\n" in printed
    assert "head says nothing moves: every figure must be base's\n" in printed
    assert "files of the two readers that differ: none\n" in printed
    assert figures.NOT_MEASURED + "\n" in printed
    assert "pinned day: 0 of 5 figures differ\nlater day: 0 of 4 figures differ\n" in printed
    assert printed.endswith("planted every: read as it says, moving 1 of balance, 1 of cash, "
                            "1 of page, 1 of plan\n")
    assert "10.00" not in printed and "9.99" not in printed and "plan/7" not in printed


def test_base_s_deployed_copy_is_asked_the_counts_of_its_own_tree(planted, capsys):
    """Each question once, its answer a file of its own, before any copy of it is made."""
    (planted.head / "tests" / "figures" / "counts" / "new.sql").write_text("SELECT 2;")
    planted.made.ask = lambda *asked: planted.made.asked.append((asked, [*planted.made.clones]))
    assert figures.rehearse(planted.made, planted.out) == 0
    assert planted.made.asked == [(
        ("rehearsal_base", planted.base / "tests" / "figures" / "counts" / "shapes.sql",
         planted.out / "counts_shapes.txt"), [])]
    assert "counts asked of base's copy: 1\n" in capsys.readouterr().out


def test_a_version_that_asks_no_count_measures_nothing(planted):
    """A folder that moved would lose the counts without a word."""
    (planted.base / "tests" / "figures" / "counts" / "shapes.sql").unlink()
    with pytest.raises(bench.BenchError, match="^base .* holds no question in tests/fig"):
        figures.rehearse(planted.made, planted.out)


def test_how_many_addresses_answered_no_page_is_said(planted, capsys):
    """Two versions that both refuse a page read alike, so the run says it: one here of two.

    What a page opens on is a figure of the page, and no address was asked for it."""
    for tree in (planted.base, planted.head):
        _tree(tree, {**_HELD, "page/gone": "answered 404", "plan/8": "answered 404",
                     "page/grid/opens-on": "none of its windows"})
    assert figures.rehearse(planted.made, planted.out) == 0
    assert "base's addresses that answered no page: 1 of 2\n" in capsys.readouterr().out


def test_every_planted_change_is_base_s_and_each_moves_what_it_speaks_for(planted, capsys):
    """Between them they move every family, each on a copy of its own; one the dump cannot take
    is said and is not read, and head's are not planted."""
    _controls(planted.base,
              money=_change("balance cash", "{'balance/1': '10.01', 'cash/today': 'later'}"),
              page=_change("page", "{'page/grid': '1.00, 2.01'}"),
              plan=_change("plan", "{'plan/7': '5.01'}"),
              terms="def planted(figures, records):\n    return None\n")
    _controls(planted.head, broken="raise RuntimeError('head was asked')\n")
    assert figures.rehearse(planted.made, planted.out) == 0
    printed = capsys.readouterr().out
    assert printed.endswith(
        "planted money: read as it says, moving 1 of balance, 1 of cash\n"
        "planted page: read as it says, moving 1 of page\n"
        "planted plan: read as it says, moving 1 of plan\n"
        "planted terms: not planted, since the dump holds no record for it\n")
    assert json.loads((planted.out / "planted_page.json").read_text(encoding="utf-8")) == {
        "owner/1": "held", "page/grid": "1.00, 2.01"}
    assert not (planted.out / "planted_terms.json").exists()


@pytest.mark.parametrize("source, line", [
    (_change("plan page", "{'plan/7': '5.01', 'page/grid': '1.00, 2.01'}", "{'plan/7': '5.01'}"),
     "page/grid: [from 2 of 2] 2.00 -> 2.01"),
    (_change("plan page", "{'plan/7': '5.01'}", "{'plan/7': '5.01', 'page/grid': '1.00, 2.50'}"),
     "page/grid: [from 2 of 2] 2.50 -> 2.00"),
    (_change("plan", "{'plan/7': '5.02'}", "{'plan/7': '5.01'}"), "plan/7: 5.01 -> 5.02"),
    (_change("plan", "{'plan/8': '1.00'}", "{'plan/7': '5.01'}"),
     "plan/7: 5.01 -> 5.00\nplan/8: (no such figure) -> 1.00"),
], ids=["another moves beside it", "one it states does not move", "it moves otherwise",
        "a new one in its place"])
def test_a_planted_change_not_read_as_it_says_measures_nothing(planted, capsys, source, line):
    """Refused by name once every other was read, whatever the two versions' comparison said:
    the figures it missed are in its own file, and none is printed."""
    (planted.base / "tests" / "figures" / "controls" / "odd.py").write_text(source)
    with pytest.raises(bench.BenchError, match=r"not read as it says.*: odd$"):
        figures.rehearse(planted.made, planted.out)
    assert (planted.out / "planted_odd.txt").read_text(encoding="utf-8") == f"{line}\n"
    printed = capsys.readouterr().out
    assert "pinned day: 0 of 5 figures differ\n" in printed
    assert "planted every: read as it says" in printed
    assert f"planted odd: {line.count(chr(10)) + 1} figures NOT read as it says\n" in printed
    assert "5.01" not in printed and "2.01" not in printed


@pytest.mark.parametrize("sources, why", [
    ({"plan": _change("plan", "{'plan/7': '5.01'}")},
     r"^no planted change moved balance, cash, page, so nothing shows"),
    ({}, r"^no planted change moved balance, cash, page, plan, so nothing shows"),
    ({"every": _EVERY_FIGURE, "idle": _change("plan", "{'plan/7': '5.00'}")},
     r"controls/idle\.py changes no figure of base's, so it shows nothing$"),
    ({"asks": "import app\n" + _EVERY_FIGURE},
     r"controls/asks\.py imported app/__init__\.py, so it would agree"),
    ({"broken": "def planted(figures, records):\n    raise ValueError('planted')\n"},
     r"^base's tests/figures/plant\.py exited 1: \S+/out/planted_broken_must\.log says why$"),
], ids=["families none moves", "none at all", "one that changes nothing", "one that asks the app",
        "one that raises"])
def test_a_run_whose_families_are_not_all_shown_able_to_move_measures_nothing(
        planted, sources, why):
    """Every family of base's reading, by the changes of base's own tree."""
    _controls(planted.base, **sources)
    with pytest.raises(bench.BenchError, match=why):
        figures.rehearse(planted.made, planted.out)


@pytest.mark.parametrize("held, later, says", [
    ({**_HELD, "page/grid": "1.00, 2.01"}, {},
     {"pinned": ["page/grid: [from 2 of 2] 2.00 -> 2.01"],
      "later": ["page/grid: [from 2 of 2] 2.00 -> 2.01"]}),
    ({name: value for name, value in _HELD.items() if name != "balance/1"}, {},
     {"pinned": ["balance/1: 10.00 -> (no such figure)"]}),
    ({**_HELD, "debt/3": "0.00"}, {"debt/3": "0.00"},
     {"pinned": ["debt/3: (no such figure) -> 0.00"],
      "later": ["debt/3: (no such figure) -> 0.00"]}),
    (_HELD, {"plan/7": "5.01"}, {"later": ["plan/7: 5.00 -> 5.01"]}),
], ids=["changed", "gone from head's reader", "of a family only head reads",
        "on the later day alone"])
def test_a_figure_head_reads_otherwise_exits_1_a_line_each(planted, capsys, held, later, says):
    """One figure of head's own reader that is not base's, on either day, in the file of that
    day's differences; the count is printed and the figure is not."""
    _tree(planted.head, held, later)
    assert figures.rehearse(planted.made, planted.out) == 1
    assert {path.name: path.read_text(encoding="utf-8").splitlines()
            for path in planted.out.glob("*.txt")} == {
        f"differences_{day}.txt": lines for day, lines in says.items()}
    printed = capsys.readouterr().out
    assert "tests/figures/held.py\n" in printed
    for day in ("pinned", "later"):
        assert f"{day} day: {len(says.get(day, []))} of " in printed
    assert "2.01" not in printed and "5.01" not in printed


@pytest.mark.parametrize("held, status, says", [
    ({**_HELD, "plan/7": "6.00"}, 0, []),
    (_HELD, 1, ["plan/7: 6.00 -> 5.00"]),
    ({**_HELD, "plan/7": "6.01"}, 1, ["plan/7: 6.00 -> 6.01"]),
    ({**_HELD, "plan/7": "6.00", "page/grid": "1.00"}, 1,
     ["page/grid: [from 2 of 2] 2.00 -> nothing"]),
], ids=["it moved so", "it did not move", "it moved otherwise", "another moved beside it"])
def test_head_must_read_what_the_module_it_brings_says(planted, capsys, held, status, says):
    """A module only head holds says the plan becomes 6.00: head's reading must be exactly
    base's with that, on both days.  One both hold is an earlier step's, and says nothing."""
    _tree(planted.head, held)
    for tree in (planted.base, planted.head):
        _moves(tree, "earlier.py", "raise RuntimeError('an earlier step was asked')\n")
    _moves(planted.head, "this_one.py", _MOVES_THE_PLAN)
    assert figures.rehearse(planted.made, planted.out) == status
    assert "head says what moves in tests/figures/moves/this_one.py\n" in capsys.readouterr().out
    for day in ("pinned", "later"):
        written = planted.out / f"differences_{day}.txt"
        assert (written.read_text(encoding="utf-8").splitlines() if written.exists()
                else []) == says
        assert json.loads((planted.out / f"expected_{day}.json").read_text(encoding="utf-8")
                          )["plan/7"] == "6.00"


@pytest.mark.parametrize("modules, why", [
    ({"one.py": _MOVES_THE_PLAN, "two.py": _MOVES_THE_PLAN},
     r"head holds 2 new modules saying what moves \(one\.py, two\.py\)"),
    ({"idle.py": "def expected(figures, records):\n    return figures\n"},
     r"moves/idle\.py changes no figure of base's"),
    ({"asks.py": "import app\n" + _MOVES_THE_PLAN},
     r"moves/asks\.py imported app/__init__\.py, so it would agree"),
    ({"broken.py": "def expected(figures, records):\n    raise ValueError('planted')\n"},
     r"head's tests/figures/expect\.py exited 1: \S+/out/expected_pinned\.log says why$"),
], ids=["two of them", "one that changes nothing", "one that asks the app", "one that raises"])
def test_a_module_that_cannot_say_what_moves_measures_nothing(planted, modules, why):
    """Refused by name, whatever head reads."""
    _tree(planted.head, {**_HELD, "plan/7": "6.00"})
    for name, source in modules.items():
        _moves(planted.head, name, source)
    with pytest.raises(bench.BenchError, match=why):
        figures.rehearse(planted.made, planted.out)


@pytest.mark.parametrize("side", ["base", "head"])
@pytest.mark.parametrize("name, source, why", [
    ("tests/figures/read.py", None,
     r"\({commit}\) holds no figure reader \(tests/figures/read\.py\)"),
    ("scripts/init_database.py", "raise SystemExit('planted')",
     r"^{side}'s deploy refused the dump: \S+/out/deploy_{side}\.log says why$"),
    ("tests/figures/read.py", "raise SystemExit('planted')",
     r"^{side}'s tests/figures/read\.py exited 1: \S+/out/{side}_\w+\.log says why$"),
    ("tests/figures/read.py", _READER.replace("import app\n", ""),
     r"'s reader imported no app"),
    ("tests/figures/read.py", _READER.replace('"held"', "words[0]"),
     r"^two processes of one reading give a figure two values: \S+/{side}_pinned_pages\.json, "
     r"\S+/{side}_pinned_rest\.json$"),
], ids=["no reader", "its deploy refuses", "its reader fails", "its reader reads no app",
        "its two processes disagree"])
def test_a_version_that_cannot_be_read_measures_nothing(planted, side, name, source, why):
    """Whichever of the two it is, named, with the file that says why and none of its words,
    which can hold a figure."""
    path = planted.made.made[side].worktree / name
    if source is None:
        path.unlink()
    else:
        path.write_text(source, encoding="utf-8")
    with pytest.raises(bench.BenchError, match=why.format(commit=side[0] * 40, side=side)):
        figures.rehearse(planted.made, planted.out)


def test_readings_are_never_written_inside_a_git_tree(tmp_path, capsys):
    """A checkout holds a ``.git`` directory and a linked worktree a ``.git`` file: ``--out``
    in either, at any depth, is refused before it is made, exit 2."""
    (tmp_path / "checkout" / ".git").mkdir(parents=True)
    (tmp_path / "linked").mkdir()
    (tmp_path / "linked" / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
    for tree in ("checkout", "linked"):
        out = tmp_path / tree / "deep" / "out"
        assert figures.main(["--dump", "d", "--base", "b", "--out", str(out)]) == 2
        assert capsys.readouterr().err == (
            f"[rehearsal] {out} is inside the git tree {tmp_path / tree}, and what is written "
            "there is production's own figures\n")
        assert not out.parent.exists()


def test_the_command_brings_the_bench_up_and_exits_as_the_comparison_does(planted, tmp_path,
                                                                          monkeypatch, capsys):
    """``--head`` is ``HEAD`` unless given.  ``--out`` may be named from the directory the
    command runs in, though each reader runs in its own worktree."""
    asked = []

    class _Bench:
        """Stand in for :class:`bench.Bench`: the planted one."""

        def __init__(self, dump: Path, states: dict[str, str]) -> None:
            """Record what was asked for."""
            asked.append((dump, states))

        def __enter__(self) -> SimpleNamespace:
            """The planted bench, whole."""
            return planted.made

        def __exit__(self, *_given: object) -> None:
            """Nothing was made."""

    monkeypatch.setattr(bench, "Bench", _Bench)
    monkeypatch.chdir(tmp_path)
    _tree(planted.head, {**_HELD, "plan/7": "5.01"})
    assert figures.main(["--dump", "d", "--base", "b", "--out", "new/out"]) == 1
    assert asked == [(Path("d"), {"base": "b", "head": "HEAD"})]
    assert (tmp_path / "new" / "out" / "differences_pinned.txt").read_text(
        encoding="utf-8") == "plan/7: 5.00 -> 5.01\n"
    assert capsys.readouterr().out.splitlines()[-1].startswith("exit 1: ")
    assert figures.main(["--dump", "d", "--base", "b", "--out", "new/out"]) == 2


def test_an_import_that_fails_exits_2_never_the_1_that_says_figures_differ(tmp_path):
    """Python ends a crash with 1 (finding#2826): the status is armed before what can fail."""
    (tmp_path / "psycopg.py").write_text("raise ImportError('planted')\n", encoding="utf-8")
    done = subprocess.run([sys.executable, "-m", "tools.rehearsal.figures", "--help"],
                          cwd=arcs.REPO, env={"PYTHONPATH": str(tmp_path)}, check=False,
                          capture_output=True, text=True)
    assert done.returncode == 2 and "ImportError: planted" in done.stderr


@pytest.mark.cluster
def test_this_tree_s_own_reader_runs_on_a_bench_and_a_dump_of_no_owner_measures_nothing(
        dump, tmp_path, capsys):
    """Both sides deployed by production's step on real clones, and the reader of ``HEAD`` run
    by the side probe under production's own packages: it finds no owner on this dump and says
    so, exit 2, never the 0 of two readings that hold nothing."""
    out = tmp_path / "out"
    assert figures.main(["--dump", str(dump), "--base", "HEAD", "--out", str(out)]) == 2
    printed = capsys.readouterr()
    assert printed.out.count(": exit 0\n") == 2
    log = out / "base_pinned_pages.log"
    assert printed.err == f"[rehearsal] base's tests/figures/read.py exited 2: {log} says why\n"
    assert log.read_text(encoding="utf-8").endswith(
        "NothingMeasured: no user holds a scenario\n")
    assert not list(out.glob("*.json"))

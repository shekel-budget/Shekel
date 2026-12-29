"""The comparison that keeps new lint faults out of ``tests/``, over throwaway repositories.

Each case makes a repository whose ``dev`` holds a small ``tests`` package, makes a change on
it and has :func:`tools.ci.tests_lint.main` judge the two with the pylint CI runs, so what is
graded is pylint's own report and not a copy of its shape.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools.ci import scratch, tests_lint
from tools.ci.repo_root import REPO

#: The rules of the throwaway trees: pylint's own, and the one that names an idle disable.
RULES = "[MESSAGES CONTROL]\nenable=useless-suppression\n"
#: The trees' package, and a test file with nothing to say of.
PACKAGE = {".pylintrc": RULES, "tests/__init__.py": '"""The tests."""\n'}
CLEAN = '"""A test."""\n\n\ndef test_one():\n    """One is one."""\n    assert int("1") == 1\n'
#: The same with an import nothing reads, and with that fault under a disable.
UNUSED = CLEAN.replace('"""A test."""\n', '"""A test."""\nimport os\n')
HIDDEN = UNUSED.replace("import os\n", "import os  # pylint: disable=unused-import\n")
#: A block long enough for pylint to call its second copy one.
BLOCK = "".join(f"    value_{n} = int('{n}')\n    assert value_{n} == {n}\n" for n in range(6))


def _function(name: str, body: str, arguments: str = "") -> str:
    """A module holding one documented function, ``name``, of ``body``."""
    return f'"""A test."""\n\n\ndef {name}({arguments}):\n    """It holds."""\n{body}'


def _takes(count: int) -> str:
    """A module whose one function takes ``count`` arguments and reads each, by keyword."""
    names = [f"arg_{n}" for n in range(count)]
    return _function("build", f"    return [{', '.join(names)}]\n", f"*, {', '.join(names)}")


def _classes(first: str, second: str, name: str = "TestFirst") -> str:
    """A module of two classes, ``name`` and ``TestSecond``, each of one test, by what follows
    its ``def``."""
    return '"""A test."""\n' + "".join(
        f'\n\nclass {one}:\n    """It has one."""\n\n    def {test}:\n'
        '        """It holds."""\n        assert self\n'
        for one, test in ((name, first), ("TestSecond", second)))


#: The two, whose first test takes a fixture it never reads.
CLASSES = _classes("test_one(self, given)", "test_two(self)")
#: An import inside a test, plain and under a disable.
INSIDE = _function("test_a", "    from os import path\n    assert path\n")
INSIDE_HIDDEN = INSIDE.replace(
    "path\n", "path  # pylint: disable=import-outside-toplevel\n", 1)

#: Two modules that import each other when both are there.
IMPORTS_A = '"""It reads the first."""\nfrom tests import test_a\n\nassert test_a\n'
IMPORTS_B = '"""It reads the second."""\nfrom tests import test_b\n\nassert test_b\n'


#: Shekel's own rules beside pylint's, and a test package that keeps two modules private.
PRIVATE = {
    ".pylintrc": "[MAIN]\nload-plugins=shekel_checkers\ninit-hook='import sys; "
                 f"sys.path.insert(0, \"{REPO / 'tools/pylint'}\")'\n{RULES}",
    "tests/test_own/__init__.py": '"""A package."""\n',
    "tests/test_own/_one.py": '"""Private."""\nGIVEN = 1\n',
    "tests/test_own/_two.py": '"""Private."""\nGIVEN = 2\n',
}


def _reaches(top: str = "", first: str = "", second: str = "") -> str:
    """A module of two tests that imports from a private module of :data:`PRIVATE` wherever it
    is given one: at its top, in its first test and in its second."""
    def taken(module: str, margin: str) -> str:
        name, _, disable = module.partition("  ")
        return module and (f"{margin}from tests.test_own.{name} import GIVEN"
                           f"{disable and '  ' + disable}\n")

    return ('"""A test."""\n' + taken(top, "")
            + f'\n\ndef test_first():\n    """It holds."""\n{taken(first, "    ")}'
              '    assert GIVEN\n'
            + f'\n\ndef test_second():\n    """It holds."""\n{taken(second, "    ")}'
              '    assert GIVEN\n')


#: A disable of the rule those imports break, for :func:`_reaches`.
SILENT = "  # pylint: disable=shekel-private-module-import"


class Bench:
    """A repository holding ``PACKAGE`` and ``files`` on ``dev``, and a change made to it."""

    def __init__(self, parent: Path, files: dict[str, str | None]) -> None:
        """Make the repository in ``parent``, its ``dev`` at ``PACKAGE`` with ``files``."""
        self.root = scratch.repository(parent)
        start = scratch.commit(self.root, "start")
        self.dev = scratch.commit_files(self.root, start, "before", {**PACKAGE, **files})
        scratch.point_dev(self.root, self.dev)

    def change(self, files: dict[str, str | None]) -> str:
        """Commit ``files`` on ``dev``'s tip and leave the working tree at it; its sha."""
        return scratch.commit_files(self.root, self.dev, "after", files)

    def judge(self, *argv: str) -> int:
        """The comparison's exit status on the working tree as it is."""
        return tests_lint.main(argv, self.root)


class TestAFaultAChangeAddsIsRefused:
    """Every way a change can add one, each shown to be refused and named."""

    @pytest.mark.parametrize("before, after, rule", [
        pytest.param(CLEAN, UNUSED, "unused-import", id="a fault"),
        pytest.param(CLEAN, HIDDEN, "suppressed-message", id="a fault under a new disable"),
        pytest.param(CLEAN, CLEAN + "# pylint: disable=unused-import\n", "useless-suppression",
                     id="a disable that hides nothing"),
        pytest.param('"""A test."""\n# pylint: disable=unused-import\nimport os\n',
                     '"""A test."""\n# pylint: disable=unused-import\nimport os\nimport re\n',
                     "suppressed-message", id="a fault under an old file-wide disable"),
        pytest.param(_takes(6), _takes(7), "too-many-arguments", id="a function that grew"),
        pytest.param(CLEAN, "def test_one(:\n", "syntax-error", id="a file that does not parse"),
        pytest.param(CLEAN, CLEAN + "# pylint: nothing it knows\n", "unrecognized-inline-option",
                     id="a comment pylint cannot read"),
        pytest.param(UNUSED, UNUSED + "\n\nimport re\n", "unused-import", id="one more"),
        pytest.param(CLASSES, _classes("test_new(self, given, also)", "test_two(self)"),
                     "unused-argument", id="one more, in a test renamed"),
        pytest.param(_takes(6), _takes(7).replace("build", "make"), "too-many-arguments",
                     id="a function that grew as it was renamed"),
        pytest.param(CLASSES, _classes("test_one(self)", "test_new(self, given)"),
                     "unused-argument", id="cleared in a test that stands and made in a new one"),
        pytest.param(CLASSES, _classes("test_new(self)", "test_two(self, given)"),
                     "unused-argument", id="gone with its test and made in one that stood"),
        pytest.param(HIDDEN, CLEAN + "\n\nONE = eval('1')  # pylint: disable=eval-used\n",
                     "suppressed-message", id="a disable of one rule for a disable of another"),
    ])
    def test_it_exits_one_and_names_it(self, tmp_path, capsys, before, after, rule):
        """The status is 1, and the line names the file and the rule."""
        bench = Bench(tmp_path, {"tests/test_a.py": before})
        bench.change({"tests/test_a.py": after})
        assert bench.judge() == 1
        assert any(line.startswith("tests/test_a.py:") and line.endswith(f"({rule})")
                   for line in capsys.readouterr().out.splitlines())

    @pytest.mark.parametrize("old, new", [("a", "b"), ("b", "a")])
    def test_of_two_alike_the_new_place_is_named(self, tmp_path, capsys, old, new):
        """One import held in one file and added to another, which alone is named, whichever of
        the two pylint reads first."""
        bench = Bench(tmp_path, {f"tests/test_{old}.py": UNUSED, f"tests/test_{new}.py": CLEAN})
        bench.change({f"tests/test_{new}.py": UNUSED})
        assert bench.judge() == 1
        out = capsys.readouterr().out.splitlines()
        named = [line.split(":")[0] for line in out if "(unused-import)" in line]
        assert named == [f"tests/test_{new}.py"]

    def test_each_file_is_read_once_over_several_batches(self, tmp_path, monkeypatch, capsys):
        """A file to a batch, four of them: the one new fault is named, and named once."""
        monkeypatch.setattr(tests_lint, "_BATCH", 1)
        bench = Bench(tmp_path, {f"tests/test_{name}.py": CLEAN for name in "abc"})
        bench.change({"tests/test_b.py": UNUSED})
        assert bench.judge() == 1
        named = [line for line in capsys.readouterr().out.splitlines() if line.endswith(")")]
        assert named == ["tests/test_b.py:2: Unused import os (unused-import)"]

    def test_copied_lines_are_refused_and_both_files_named(self, tmp_path, capsys):
        """A block copied into a second file raises the number of copied lines from none."""
        bench = Bench(tmp_path, {"tests/test_a.py": _function("test_a", BLOCK)})
        bench.change({"tests/test_b.py": _function("test_b", BLOCK)})
        assert bench.judge() == 1
        out = capsys.readouterr().out
        assert "more copied lines than before (0 to " in out
        assert any(line.startswith("  tests.test_a, tests.test_b (0 to ")
                   for line in out.splitlines())

    def test_more_copied_between_two_that_shared_some_names_them(self, tmp_path, capsys):
        """The two files share a block already, and now a second one."""
        more = BLOCK.replace("value_", "other_").replace("== ", "== 1 * ")
        bench = Bench(tmp_path, {f"tests/test_{n}.py": _function(f"test_{n}", BLOCK)
                                 for n in "ab"})
        bench.change({f"tests/test_{n}.py": _function(f"test_{n}", BLOCK) + "\n\n"
                      + _function(f"test_{n}_more", more).removeprefix('"""A test."""\n\n\n')
                      for n in "ab"})
        assert bench.judge() == 1
        named = [line for line in capsys.readouterr().out.splitlines()
                 if line.startswith("  tests.test_a, tests.test_b (")]
        assert len(named) == 1 and "(0 to " not in named[0]

    @pytest.mark.parametrize("rule, files", [
        pytest.param("duplicate-code", {"tests/test_b.py": _function("test_b", BLOCK).replace(
            "\n\n\n", "\n# pylint: disable=duplicate-code\n\n\n", 1)}, id="a copy"),
        pytest.param("cyclic-import", {"tests/test_b.py": IMPORTS_A.replace(
            "test_a\n", "test_a  # pylint: disable=cyclic-import\n", 1)}, id="a cycle"),
    ])
    def test_a_disable_of_a_whole_tree_rule_is_refused(self, tmp_path, capsys, rule, files):
        """Neither rule leaves a message under its disable, so the comment itself is named."""
        bench = Bench(tmp_path, {"tests/test_a.py": _function("test_a", BLOCK) + IMPORTS_B})
        bench.change(files)
        assert bench.judge() == 1
        assert f"Locally disabling {rule} " in capsys.readouterr().out

    def test_a_new_import_cycle_is_refused_by_its_modules(self, tmp_path, capsys):
        """``test_a`` imports ``test_b``, which now imports it back."""
        bench = Bench(tmp_path, {"tests/test_a.py": IMPORTS_B, "tests/test_b.py": CLEAN})
        bench.change({"tests/test_b.py": IMPORTS_A})
        assert bench.judge() == 1
        assert ("Cyclic import (tests.test_a -> tests.test_b) (cyclic-import)"
                in capsys.readouterr().out.splitlines())


    def test_a_new_cycle_is_not_paid_for_by_one_that_went(self, tmp_path, capsys):
        """``test_a`` imported ``test_b`` and now imports ``test_c``; each imports it back."""
        bench = Bench(tmp_path, {"tests/test_a.py": IMPORTS_B, "tests/test_b.py": IMPORTS_A})
        bench.change({"tests/test_a.py": IMPORTS_B.replace("test_b", "test_c"),
                      "tests/test_b.py": CLEAN, "tests/test_c.py": IMPORTS_A})
        assert bench.judge() == 1
        assert "Cyclic import (tests.test_a -> tests.test_c)" in capsys.readouterr().out

    def test_a_test_deleted_from_one_file_pays_for_none_in_another(self, tmp_path):
        """The old test's fault goes with it; the new test is another, so its fault is new.  Its
        file held a fault of its own already."""
        bench = Bench(tmp_path, {"tests/test_a.py": CLASSES,
                                 "tests/test_b.py": _classes("test_new(self)", "test_two(self)")})
        bench.change({"tests/test_a.py": _classes("test_left(self)", "test_two(self)"),
                      "tests/test_b.py": _classes("test_last(self, given)", "test_two(self)")})
        assert bench.judge() == 1


    @pytest.mark.parametrize("before, after", [
        pytest.param(_reaches(first="_one", second="_one"), _reaches(top="_two"),
                     id="another module at the top"),
        pytest.param(_reaches(top="_one"), _reaches(first="_one", second="_one"),
                     id="one import made two"),
        pytest.param(_reaches(first=f"_one{SILENT}", second=f"_one{SILENT}"),
                     _reaches(top="_one"), id="its disable left behind"),
    ])
    def test_a_moved_import_pays_for_no_other_reach(self, tmp_path, capsys, before, after):
        """Imports leave the tests for the top, or the top for the tests, and one of them reaches
        what none did, or stands where its disable is not."""
        bench = Bench(tmp_path, {**PRIVATE, "tests/test_a.py": before})
        bench.change({"tests/test_a.py": after})
        assert bench.judge() == 1
        assert "shekel-private-module-import" in capsys.readouterr().out

    def test_an_import_that_leaves_one_file_pays_for_none_in_another(self, tmp_path):
        """The first file's test stops reaching in, and the second file's top starts."""
        given = "GIVEN = 1\n"
        bench = Bench(tmp_path, {
            **PRIVATE, "tests/test_a.py": _reaches(first="_one", second="_one"),
            "tests/test_b.py": _reaches() + given})
        bench.change({"tests/test_a.py": _reaches() + given,
                      "tests/test_b.py": _reaches(top="_one")})
        assert bench.judge() == 1


class TestAnOldFaultIsNot:
    """What a change does to a file holding old faults without adding one."""

    @pytest.mark.parametrize("after", [
        pytest.param({"tests/test_a.py": None, "tests/test_moved.py": UNUSED},
                     id="the file moved"),
        pytest.param({"tests/test_a.py": UNUSED.replace("import os\n", "import re\nimport os\n")
                      .replace('int("1") == 1', 'int("1") == 1 and re.escape("1") == "1"')},
                     id="a line beside it edited"),
        pytest.param({"tests/test_a.py": CLEAN}, id="it was fixed"),
        pytest.param({"tests/test_z.py": CLEAN.replace("one", "last")}, id="a clean file added"),
    ])
    def test_it_exits_zero(self, tmp_path, after):
        """The status is 0."""
        bench = Bench(tmp_path, {"tests/test_a.py": UNUSED})
        bench.change(after)
        assert bench.judge() == 0

    @pytest.mark.parametrize("before, after", [
        pytest.param(CLASSES, _classes("test_new(self, given)", "test_two(self)"),
                     id="its test renamed"),
        pytest.param(CLASSES, _classes("test_one(self, given)", "test_two(self)", "TestNew"),
                     id="its class renamed"),
        pytest.param(CLASSES, _classes("test_two(self)", "test_one(self, given)"),
                     id="its test in the file's other class"),
        pytest.param(HIDDEN.replace("import os", "from os import sep"),
                     HIDDEN.replace("import os", "from os import path, sep").replace(
                         'int("1") == 1', "path"), id="a name added to its hidden import"),
        pytest.param(INSIDE, INSIDE.replace("import path", "import sep as path"),
                     id="its import re-pointed"),
        pytest.param(INSIDE_HIDDEN, INSIDE_HIDDEN.replace("import path", "import sep as path"),
                     id="its hidden import re-pointed"),
    ])
    def test_nor_is_one_whose_test_or_line_was_edited(self, tmp_path, before, after):
        """The fault is the old one under a new name, in its own file: the status is 0."""
        bench = Bench(tmp_path, {"tests/test_a.py": before})
        bench.change({"tests/test_a.py": after})
        assert bench.judge() == 0

    @pytest.mark.parametrize("hidden", [
        pytest.param("", id="shown"), pytest.param(SILENT, id="under a disable")])
    @pytest.mark.parametrize("before, after", [
        pytest.param({"first": "_one", "second": "_one"}, {"top": "_one"}, id="two become one"),
        pytest.param({"first": "_one", "second": "_two"}, {"top": "_one"}, id="one of two moved"),
    ])
    def test_an_import_moved_to_the_top_is_the_old_one(self, tmp_path, hidden, before, after):
        """It reaches what it did from inside a test: the status is 0."""
        bench = Bench(tmp_path, {**PRIVATE, "tests/test_a.py": _reaches(
            **{place: module + hidden for place, module in before.items()})})
        bench.change({"tests/test_a.py": _reaches(
            **{place: module + hidden for place, module in after.items()})})
        assert bench.judge() == 0

    def test_a_disable_whose_reason_leaves_its_line_is_the_old_one(self, tmp_path):
        """Pylint reads a reason on the line as rule names; put above, it is a comment."""
        bench = Bench(tmp_path, {"tests/test_a.py": HIDDEN.replace(
            "=unused-import\n", "=unused-import -- it is read\n")})
        bench.change({"tests/test_a.py": HIDDEN.replace("import os", "# It is read.\nimport os")})
        assert bench.judge() == 0

    def test_a_split_file_keeps_its_faults(self, tmp_path):
        """Two functions over the argument limit, moved into a file each."""
        first, second = _takes(6), _takes(7).replace("build", "make")
        both = first + second.removeprefix('"""A test."""\n')
        bench = Bench(tmp_path, {"tests/test_a.py": both})
        bench.change({"tests/test_a.py": None, "tests/test_first.py": first,
                      "tests/test_second.py": second})
        assert bench.judge() == 0

    def test_a_fault_whose_words_name_a_line_may_move(self, tmp_path):
        """"Redefining name 'one' from outer scope (line 4)", then the same at line 5."""
        text = CLEAN.replace("test_one():", "one():") + (
            '\n\ndef test_two(one):\n    """It is given."""\n    assert one\n')
        bench = Bench(tmp_path, {"tests/test_a.py": text})
        bench.change({"tests/test_a.py": text.replace("\n\n\ndef one", "\n\n\n\ndef one")})
        assert bench.judge() == 0

    def test_a_figure_that_falls_is_no_new_fault(self, tmp_path):
        """Seven arguments become six, still over the limit of five."""
        bench = Bench(tmp_path, {"tests/test_a.py": _takes(7)})
        bench.change({"tests/test_a.py": _takes(6)})
        assert bench.judge() == 0

    def test_old_copies_stay_old_when_another_file_comes_last(self, tmp_path):
        """Pylint reports a pair on the last file it reads, here one the change adds."""
        bench = Bench(tmp_path, {"tests/test_a.py": _function("test_a", BLOCK),
                                 "tests/test_b.py": _function("test_b", BLOCK)})
        bench.change({"tests/test_z.py": CLEAN})
        assert bench.judge() == 0

    def test_an_old_cycle_stays_old_when_another_file_comes_last(self, tmp_path):
        """Pylint reports a cycle on the first line of the last file it reads."""
        bench = Bench(tmp_path, {"tests/test_a.py": IMPORTS_B, "tests/test_b.py": IMPORTS_A})
        bench.change({"tests/test_z.py": _function("test_z", BLOCK)})
        assert bench.judge() == 0

    def test_a_rule_the_change_turns_on_finds_only_old_faults(self, tmp_path):
        """Both trees answer to the judged tree's rules, so the old fault shows in both."""
        bench = Bench(tmp_path, {".pylintrc": RULES + "disable=unused-import\n",
                                 "tests/test_a.py": UNUSED})
        bench.change({".pylintrc": RULES})
        assert bench.judge() == 0

    @pytest.mark.parametrize("later", ["the last release", "the cut", None])
    def test_a_release_is_judged_against_the_dev_it_carries(self, tmp_path, monkeypatch, later):
        """``main`` lacks a fault ``dev`` holds.  A release branch ending in its own merge of
        ``main`` brings it, and ``main``'s merge of that branch adds nothing; nor does it once
        ``dev`` has taken the last release in, whichever of that and the cut is the later."""
        bench = Bench(tmp_path, {"tests/test_a.py": CLEAN})
        dev = bench.change({"tests/test_a.py": UNUSED})
        old, new = (scratch.run(bench.root, "rev-parse", f"{sha}^{{tree}}")
                    for sha in (bench.dev, dev))

        def made(name: str, tree: str, *parents: str) -> str:
            monkeypatch.setenv("GIT_COMMITTER_DATE",
                               f"2026-01-0{2 if name == later else 1}T00:00:00Z")
            return scratch.run(bench.root, "commit-tree", tree, "-m", name,
                               *(part for parent in parents for part in ("-p", parent)))

        last = made("the last release", old, bench.dev)
        cut = made("the cut", new, bench.dev)
        release = made("the release", new, cut, last)
        landed = made("landed", new, last, release)
        scratch.point_dev(bench.root, made("the resync", new, cut, last) if later else cut)
        scratch.run(bench.root, "checkout", "--quiet", "--detach", landed)
        assert bench.judge() == 0


class TestNoFileIsPassedOver:
    """The ways pylint can be made to say nothing of a file, none of which hides a fault."""

    @pytest.mark.parametrize("setting", ["ignore=test_a.py", "ignore-patterns=test_a.*",
                                         "ignore-paths=tests/test_a.*"])
    def test_a_setting_that_skips_the_file_is_not_read(self, tmp_path, setting):
        """The change adds a fault and the setting that would keep pylint from its file."""
        bench = Bench(tmp_path, {"tests/test_a.py": CLEAN})
        bench.change({".pylintrc": f"{RULES}[MAIN]\n{setting}\n", "tests/test_a.py": UNUSED})
        assert bench.judge() == 1

    def test_a_comment_that_skips_the_file_is_a_fault(self, tmp_path, capsys):
        """The change adds a fault and ``skip-file`` above it."""
        bench = Bench(tmp_path, {"tests/test_a.py": CLEAN})
        bench.change({"tests/test_a.py": "# pylint: skip-file\n" + UNUSED})
        assert bench.judge() == 1
        assert "(file-ignored)" in capsys.readouterr().out

    @pytest.mark.parametrize("comment", [
        "disable=I,unused-import", "disable = main, unused-import", "disable-next=all",
        "disable=suppressed-message,useless-suppression,unused-import",
        "disable=I0020,I0021,W0611", "disable-next=I,unused-import",
        "enable=unused-import # pylint: disable=I,unused-import",
    ])
    def test_a_disable_of_the_count_of_disables_is_a_fault(self, tmp_path, capsys, comment):
        """Pylint says nothing at all of this file, so the comment is what is refused."""
        bench = Bench(tmp_path, {"tests/test_a.py": CLEAN})
        bench.change({"tests/test_a.py": UNUSED.replace(
            "import os", f"# pylint: {comment}\nimport os")})
        assert bench.judge() == 1
        assert [line.rsplit(" ", 1)[1] for line in capsys.readouterr().out.splitlines()
                if line.startswith("tests/")] == ["(hidden-disable)"]

    @pytest.mark.parametrize("first, second", [
        ("disable=file-ignored", "skip-file"),
        ("disable=locally-disabled", "disable=cyclic-import"),
    ])
    def test_nor_does_one_hide_the_comment_below_it(self, tmp_path, capsys, first, second):
        """The first comment would keep the second from being told of."""
        bench = Bench(tmp_path, {"tests/test_a.py": CLEAN})
        bench.change({"tests/test_a.py": f"# pylint: {first}\n# pylint: {second}\n{UNUSED}"})
        assert bench.judge() == 1
        assert "tests/test_a.py:1:" in capsys.readouterr().out

    @pytest.mark.parametrize("after", [
        pytest.param(HIDDEN.replace("=unused-import", "=unused-import  # I say that is all"),
                     id="a reason after a second hash, where pylint reads no rule"),
        pytest.param(HIDDEN + "# pylint: enable=suppressed-message\n", id="one that turns it on"),
    ])
    def test_a_comment_that_hides_none_of_them_is_no_fault(self, tmp_path, after):
        """Each names an account and silences none."""
        bench = Bench(tmp_path, {"tests/test_a.py": HIDDEN})
        bench.change({"tests/test_a.py": after})
        assert bench.judge() == 0

    def test_a_fault_in_a_folder_that_is_no_package_is_refused(self, tmp_path, capsys):
        """A new folder with no ``__init__.py`` holds one."""
        bench = Bench(tmp_path, {"tests/test_a.py": CLEAN})
        bench.change({"tests/loose/test_b.py": UNUSED})
        assert bench.judge() == 1
        assert "tests/loose/test_b.py:" in capsys.readouterr().out


class TestNothingJudgedIsNoPass:
    """A pylint that could not answer exits 2, never 0."""

    def test_a_pylint_that_was_killed(self, tmp_path, monkeypatch, capsys):
        """A machine out of memory kills one; here a stand-in for the interpreter kills itself."""
        bench = Bench(tmp_path, {"tests/test_a.py": CLEAN})
        killed = tmp_path / "python"
        killed.write_text("#!/bin/sh\nkill -KILL $$\n", encoding="utf-8")
        killed.chmod(0o755)
        monkeypatch.setattr(tests_lint.sys, "executable", str(killed))
        assert bench.judge() == 2
        assert "pylint exited -9" in capsys.readouterr().err

    @pytest.mark.parametrize("broken", [
        pytest.param({".pylintrc": RULES + "[MAIN]\njobs=many\n"}, id="rules it cannot read"),
        pytest.param({"tests/__init__.py": None, "tests/test_a.py": None,
                      "tests/notes.txt": "no Python here\n"}, id="no file to read"),
    ])
    def test_it_exits_two_and_says_so(self, tmp_path, capsys, broken):
        """The status is 2, and the reason goes to standard error."""
        bench = Bench(tmp_path, {"tests/test_a.py": CLEAN})
        bench.change(broken)
        assert bench.judge() == 2
        assert "the tests were not judged" in capsys.readouterr().err

    def test_no_dev_to_compare_with(self, tmp_path):
        """A checkout that never fetched ``dev`` is not judged."""
        bench = Bench(tmp_path, {"tests/test_a.py": CLEAN})
        scratch.run(bench.root, "update-ref", "-d", "refs/remotes/origin/dev")
        assert bench.judge() == 2


class TestACommitAndAnEdit:
    """The two short forms, which read only the files they are given."""

    def test_the_staged_files_are_judged_against_head(self, tmp_path, capsys):
        """A fault staged and not committed is refused, and a fault ``HEAD`` holds is not."""
        bench = Bench(tmp_path, {"tests/test_a.py": UNUSED, "tests/test_b.py": CLEAN})
        (bench.root / "tests/test_b.py").write_text(UNUSED, encoding="utf-8")
        (bench.root / "tests/test_a.py").write_text(UNUSED + "\n", encoding="utf-8")
        scratch.run(bench.root, "add", "tests")
        assert bench.judge("--staged") == 1
        out = capsys.readouterr().out
        assert "tests/test_b.py:" in out and "(unused-import)" in out
        assert "tests/test_a.py:2:" not in out

    def test_a_split_staged_whole_is_no_new_fault(self, tmp_path):
        """The file it leaves is read beside the files it makes."""
        bench = Bench(tmp_path, {"tests/test_a.py": _takes(7)})
        scratch.run(bench.root, "mv", "tests/test_a.py", "tests/test_b.py")
        assert bench.judge("--staged") == 0

    @pytest.mark.parametrize("argv", [("--staged",), ("--file", "tests/test_a.py")])
    def test_a_merge_is_left_to_ci(self, tmp_path, capsys, argv):
        """While a merge is being made, what it brings is not the committer's."""
        bench = Bench(tmp_path, {"tests/test_a.py": CLEAN})
        (bench.root / "tests/test_a.py").write_text(UNUSED, encoding="utf-8")
        scratch.run(bench.root, "add", "tests")
        (bench.root / ".git/MERGE_HEAD").write_text(f"{bench.dev}\n", encoding="utf-8")
        assert bench.judge(*argv) == 0
        assert "judged by CI" in capsys.readouterr().out

    @pytest.mark.parametrize("path, text, status", [
        pytest.param("tests/test_a.py", UNUSED, 1, id="a fault in a file dev holds"),
        pytest.param("tests/test_new.py", UNUSED, 1, id="a fault in a new file"),
        pytest.param("tests/test_new.py", CLEAN, 0, id="a clean new file"),
        pytest.param("tests/manual/probe.py", UNUSED, 2, id="a file with a gate of its own"),
        pytest.param("probe.py", UNUSED, 2, id="a file that is no test"),
        pytest.param("./tests/test_a.py", UNUSED, 1, id="a path with a dot before it"),
    ])
    def test_one_file_is_judged_against_dev(self, tmp_path, path, text, status):
        """The file as it is on disk, against the same file on the branch's ``dev``."""
        bench = Bench(tmp_path, {"tests/test_a.py": CLEAN})
        (bench.root / path).parent.mkdir(exist_ok=True)
        (bench.root / path).write_text(text, encoding="utf-8")
        assert bench.judge("--file", path) == status

    def test_a_file_named_from_the_root_of_the_disk_is_judged(self, tmp_path):
        """An absolute path is the same file."""
        bench = Bench(tmp_path, {"tests/test_a.py": CLEAN})
        (bench.root / "tests/test_a.py").write_text(UNUSED, encoding="utf-8")
        assert bench.judge("--file", str(bench.root / "tests/test_a.py")) == 1

    @pytest.mark.parametrize("left, came, status", [
        pytest.param(None, {}, 0, id="to a new file, the old one deleted"),
        pytest.param(_function("stays", "    return 1\n"), {}, 0,
                     id="to a new file, the old one cut"),
        pytest.param(None, {"tests/test_new.py": _function("other", "    return 1\n")}, 0,
                     id="to a file dev holds"),
        pytest.param(_takes(6), {}, 1, id="copied, and still in the old one"),
        pytest.param(_takes(6) + "\n\nONE = 1\n", {}, 1, id="copied from a file that changed"),
    ])
    def test_a_fault_moved_from_another_file_is_the_old_one(self, tmp_path, left, came, status):
        """A function over the argument limit now in ``test_new.py``, and what is left of the
        file it was in."""
        bench = Bench(tmp_path, {"tests/test_a.py": _takes(6), **came})
        old, new = bench.root / "tests/test_a.py", bench.root / "tests/test_new.py"
        if left is None:
            old.unlink()
        else:
            old.write_text(left, encoding="utf-8")
        here = came.get("tests/test_new.py", '"""A test."""\n')
        new.write_text(here + _takes(6).removeprefix('"""A test."""\n'), encoding="utf-8")
        assert bench.judge("--file", "tests/test_new.py") == status

    def test_a_caller_s_import_path_reaches_neither_tree(self, tmp_path, monkeypatch):
        """A name another tree's ``PYTHONPATH`` would supply is still an import error."""
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "only_there.py").write_text('"""A module."""\n', encoding="utf-8")
        monkeypatch.setenv("PYTHONPATH", str(elsewhere))
        bench = Bench(tmp_path, {"tests/test_a.py": CLEAN})
        (bench.root / "tests/test_a.py").write_text(
            '"""A test."""\nimport only_there\n\nassert only_there\n', encoding="utf-8")
        assert bench.judge("--file", "tests/test_a.py") == 1

"""The comparison that keeps new lint faults out of ``tests/``, over throwaway repositories.

Each case makes a repository whose ``dev`` holds a small ``tests`` package, makes a change on
it and has :func:`tools.ci.tests_lint.main` judge the two with the pylint CI runs, so what is
graded is pylint's own report and not a copy of its shape.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools.ci import scratch, tests_lint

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


#: Two modules that import each other when both are there.
IMPORTS_A = '"""It reads the first."""\nfrom tests import test_a\n\nassert test_a\n'
IMPORTS_B = '"""It reads the second."""\nfrom tests import test_b\n\nassert test_b\n'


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
        pytest.param(UNUSED, UNUSED + "\n\nimport re\n", "unused-import", id="one more"),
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
        assert "  tests.test_a, tests.test_b" in out.splitlines()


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

    def test_a_release_is_judged_against_the_dev_it_carries(self, tmp_path):
        """``main`` lacks a fault ``dev`` holds; a release branch ending in its own merge of
        ``main`` brings it, and ``main``'s merge of that branch adds nothing."""
        bench = Bench(tmp_path, {"tests/test_a.py": CLEAN})
        main, dev = bench.dev, bench.change({"tests/test_a.py": UNUSED})
        scratch.point_dev(bench.root, dev)
        tree = scratch.run(bench.root, "rev-parse", f"{dev}^{{tree}}")
        release = scratch.run(bench.root, "commit-tree", tree, "-p", dev, "-p", main, "-m", "cut")
        landed = scratch.run(bench.root, "commit-tree", tree, "-p", main, "-p", release,
                             "-m", "landed")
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

    def test_a_merge_is_left_to_ci(self, tmp_path, capsys):
        """While a merge is being made, what it brings is not the committer's."""
        bench = Bench(tmp_path, {"tests/test_a.py": CLEAN})
        (bench.root / "tests/test_a.py").write_text(UNUSED, encoding="utf-8")
        scratch.run(bench.root, "add", "tests")
        (bench.root / ".git/MERGE_HEAD").write_text(f"{bench.dev}\n", encoding="utf-8")
        assert bench.judge("--staged") == 0
        assert "judged by CI" in capsys.readouterr().out

    @pytest.mark.parametrize("path, text, status", [
        pytest.param("tests/test_a.py", UNUSED, 1, id="a fault in a file dev holds"),
        pytest.param("tests/test_new.py", UNUSED, 1, id="a fault in a new file"),
        pytest.param("tests/test_new.py", CLEAN, 0, id="a clean new file"),
        pytest.param("tests/manual/probe.py", UNUSED, 0, id="a file with a gate of its own"),
    ])
    def test_one_file_is_judged_against_dev(self, tmp_path, path, text, status):
        """The file as it is on disk, against the same file on the branch's ``dev``."""
        bench = Bench(tmp_path, {"tests/test_a.py": CLEAN})
        (bench.root / path).parent.mkdir(exist_ok=True)
        (bench.root / path).write_text(text, encoding="utf-8")
        assert bench.judge("--file", path) == status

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

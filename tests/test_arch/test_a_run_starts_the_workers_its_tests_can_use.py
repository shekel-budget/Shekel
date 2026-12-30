"""Architecture test: a run starts as many workers as the tests it names can use (step#7589).

Twelve workers for every run made a file of seventy tests cost more to start than to run.
:mod:`tests._worker_count` counts the tests the command line names, and ``tests/conftest.py``
answers ``pytest.ini``'s ``-n auto`` with it.

Each file these cases count is made in ``tmp_path``.  The last class reads the wiring from
pytest itself, so an ini file or a hook that lost the other fails there.
"""

import configparser
from argparse import Namespace
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests import conftest
from tests._machine_slots import SLOTS
from tests._repo_root import REPO_ROOT
from tests._worker_count import MOST_WORKERS, workers_for


def _file_of(folder: Path, name: str, tests: int) -> None:
    """Write a test file *name* holding *tests* test functions and one helper."""
    folder.mkdir(parents=True, exist_ok=True)
    lines = ["def helper():\n    pass\n"]
    lines += [f"def test_{number}():\n    pass\n" for number in range(tests)]
    (folder / name).write_text("\n".join(lines), encoding="utf-8")


class TestTheCount:
    """One worker for each ten tests, none for ten or fewer, twelve at most."""

    @pytest.mark.parametrize(("tests", "workers"), [
        (0, 0), (1, 0), (10, 0), (11, 2), (20, 2), (21, 3), (71, 8), (119, 12), (120, 12),
        (900, 12),
    ])
    def test_a_files_tests_decide(self, tmp_path: Path, tests: int, workers: int) -> None:
        """71 tests are 7.1 tens, so 8 workers; ten or fewer run in the one process."""
        _file_of(tmp_path, "test_it.py", tests)

        assert workers_for(["test_it.py"], tmp_path) == workers

    def test_every_name_counts(self, tmp_path: Path) -> None:
        """A folder of 15 and 15, below one another, and a file of 5: 35 tests, 4 workers."""
        _file_of(tmp_path / "some", "test_a.py", 15)
        _file_of(tmp_path / "some" / "deeper", "test_b.py", 15)
        _file_of(tmp_path / "some", "helpers.py", 90)
        _file_of(tmp_path, "test_c.py", 5)

        assert workers_for(["some", "test_c.py"], tmp_path) == 4

    def test_a_folder_is_read_only_as_far_as_the_most(self, tmp_path: Path, monkeypatch) -> None:
        """130 tests in the first of two files decide it, and the second is never opened."""
        _file_of(tmp_path, "test_a.py", 130)
        _file_of(tmp_path, "test_b.py", 130)
        opened = []
        real = Path.read_bytes
        monkeypatch.setattr(
            Path, "read_bytes", lambda file: opened.append(file.name) or real(file),
        )

        assert workers_for(["."], tmp_path) == MOST_WORKERS
        assert opened == ["test_a.py"]

    def test_a_name_inside_a_file_counts_what_it_holds(self, tmp_path: Path) -> None:
        """A class of 12 among 40 tests is 12, a test is one, whatever its parameters say."""
        (tmp_path / "test_it.py").write_text(
            "class TestSome:\n"
            + "".join(f"    def test_{number}(self):\n        pass\n" for number in range(12))
            + "".join(f"def test_{number}():\n    pass\n" for number in range(28)),
            encoding="utf-8",
        )

        assert workers_for(["test_it.py"], tmp_path) == 4
        assert workers_for(["test_it.py::TestSome"], tmp_path) == 2
        assert workers_for(["test_it.py::TestSome::test_3"], tmp_path) == 0
        assert workers_for(["test_it.py::test_3[tests/a::b]"] * 11, tmp_path) == 2

    @pytest.mark.parametrize("named", ["test_gone.py", "test_broken.py", "test_ok.py::TestGone"])
    def test_what_pytest_will_refuse_counts_none(self, tmp_path: Path, named: str) -> None:
        """A file that is not there or does not parse, or a class it lacks: pytest says so."""
        (tmp_path / "test_broken.py").write_text("def test_it(:\n", encoding="utf-8")
        _file_of(tmp_path, "test_ok.py", 40)

        assert workers_for([named], tmp_path) == 0


class TestTheWiring:
    """``pytest.ini`` asks for ``auto``, and the suite's own hook answers it."""

    def test_the_suites_default_is_auto_and_never_past_the_slots(self) -> None:
        """A number there would start that many workers for one test, and with no limit a tools
        package's run by hand, whose ``auto`` counts processors, would start 24."""
        ini = configparser.ConfigParser()
        ini.read(REPO_ROOT / "pytest.ini", encoding="utf-8")

        assert ini["pytest"]["addopts"].endswith(f" --maxprocesses {SLOTS} -n auto")

    @pytest.mark.parametrize(("asked", "answer"), [("auto", 2), ("logical", None)])
    def test_the_hook_answers_auto_and_leaves_logical(
        self, tmp_path: Path, asked: str, answer: int | None,
    ) -> None:
        """Eleven tests are two workers; CI's ``logical`` stays the machine's processors."""
        _file_of(tmp_path, "test_it.py", 11)
        config = SimpleNamespace(
            option=Namespace(numprocesses=asked),
            args=["test_it.py"],
            invocation_params=SimpleNamespace(dir=tmp_path),
        )

        assert conftest.pytest_xdist_auto_num_workers(config) == answer

    def test_pytest_calls_the_hook(self, pytestconfig: pytest.Config) -> None:
        """This run's own pytest holds it as xdist's hook, by the name xdist asks."""
        hook = pytestconfig.hook.pytest_xdist_auto_num_workers

        assert conftest.pytest_xdist_auto_num_workers in [
            found.function for found in hook.get_hookimpls()
        ]

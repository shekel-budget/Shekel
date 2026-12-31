"""How many tests a run's command line names, and how many pytest-xdist workers that is worth.

``pytest.ini`` asks for ``-n auto``, and xdist asks :func:`workers_for` what that is
(``tests/conftest.py``, ``pytest_xdist_auto_num_workers``).  A worker costs about three
seconds of processor time before its first test, so twelve of them for a file of seventy
tests cost more than the tests.  A number typed after ``-n`` wins, and CI types its own.

The count is of what the files say, before anything is imported: a parametrized test counts
once, and ``-k`` and ``-m`` are not read.  A wrong count starts a worker the run did not need, or
makes it longer (nine seconds, for 51 of the slowest tests), and never changes a result.  The
measurements are in ``docs/testing-standards.md``, Test Run Guidelines.
"""

import ast
from collections.abc import Iterable, Iterator
from pathlib import Path

from tests._machine_slots import SLOTS

#: The most workers one run starts, however many tests it names: one for each slot of the
#: computer's, since a thirteenth could only wait for another of its own run.
MOST_WORKERS = SLOTS

#: How many tests make one more worker worth its start.
TESTS_A_WORKER = 10


def workers_for(named: Iterable[str], directory: Path) -> int:
    """Return how many workers a run of the tests *named* starts.

    Args:
        named: What the command line names (:func:`tests_named`).
        directory: The directory the names are relative to.

    Returns:
        One for each :data:`TESTS_A_WORKER` tests, at most :data:`MOST_WORKERS`; ``0``, the
        tests in the one process, where one worker would do.
    """
    tests = tests_named(named, directory, MOST_WORKERS * TESTS_A_WORKER)
    workers = min(-(-tests // TESTS_A_WORKER), MOST_WORKERS)
    return 0 if workers == 1 else workers


def tests_named(named: Iterable[str], directory: Path, enough: int) -> int:
    """Return how many tests a command line names, counted only until there are *enough*.

    Args:
        named: What the command line names, as pytest holds it: files, folders, and tests or
            classes within a file (``path::Class::test_name``).  Where it names nothing,
            pytest gives its ``testpaths``.
        directory: The directory the names are relative to.
        enough: The number past which a larger one would change nothing for the caller.

    Returns:
        The number of tests, or one of *enough* or more: the files after the one that reached
        it are not read.
    """
    tests = 0
    for count in _counts(named, directory):
        tests += count
        if tests >= enough:
            break
    return tests


def _counts(named: Iterable[str], directory: Path) -> Iterator[int]:
    """Yield the number of tests in each file of each name, one file at a time.

    A folder's files are read only as far as the caller asks.
    """
    for name in named:
        path, *inside = name.split("[", 1)[0].split("::")
        target = directory / path
        files = sorted(target.rglob("test_*.py")) if target.is_dir() else [target]
        for file in files:
            yield _tests_in(file, inside)


def _tests_in(file: Path, inside: list[str]) -> int:
    """Return how many test functions *file* holds under the names *inside* it.

    A file that is not there or does not parse counts none: pytest is about to say so, and
    says it better.
    """
    try:
        holder: ast.AST = ast.parse(file.read_bytes())
    except (OSError, SyntaxError):
        return 0
    for name in inside:
        holder = next(
            (node for node in ast.iter_child_nodes(holder) if getattr(node, "name", None) == name),
            ast.Module(body=[], type_ignores=[]),
        )
    return sum(
        isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
        for node in ast.walk(holder)
    )

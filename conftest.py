"""What every suite in this repository shares: pytest's assertion rewriting of the ``tests``
package, and which tests' temporary folders stay.  The application suite's own hooks live in
``tests/conftest.py``, which registers its fixtures.

**The rewriting.**  pytest rewrites the asserts of a test module (``python_files``), of a
``conftest.py``, of a module named on the command line and of a module registered for
rewriting (pytest registers its plugins itself; any other module is registered by
:func:`pytest.register_assert_rewrite`).  A helper module under ``tests``
(``tests/_test_helpers/_rows.py``, a split package's ``_helpers.py``) is none of the first three,
so unregistered its failing assert raises an ``AssertionError`` carrying only the assert's
own message, if it has one, and none of the values it compared; and a passing one never
reaches pytest's ``pytest_assertion_pass`` hook, which ``tools/testrecord`` records.

That registration lives HERE, at the repository root, because pytest imports this file before
it imports the ``tests`` package, and so before any module under it.  ``tests/`` is a
package, so pytest imports ``tests/__init__.py`` to reach ``tests/conftest.py``, and
registering ``tests`` from there finds it already imported: pytest then warns ``Module
already imported so cannot be rewritten; tests`` (``AssertionRewritingHook.mark_rewrite``,
``_pytest/assertion/rewrite.py:263-279``; measured 2026-10-16 on this tree, pytest 9.1.1,
CPython 3.14.8), and the helpers ``tests/conftest.py`` imports before the registration are
not rewritten either.

**The folders.**  A passed test's ``tmp_path`` goes as the test ends, and a failed one's stays
to be looked at: :func:`pytest_addoption`.

pytest loads this file in the suite's runs, and also in the tools' own suites
(``pytest tools/<name> -c /dev/null``, and those under ``forge/`` and ``packages/``): their
confcutdir is then ``/dev``, so pytest reads a ``conftest.py`` in every directory above the
tool but ``/``, this one's among them, and puts this directory on ``sys.path`` to import it.
That is why the folders' rule is here and not in ``pytest.ini``, which those suites never
read.  The rewriting changed no outcome there: measured 2026-10-16, tools/split,
tools/testrecord, tools/ci and tools/pylint/tests gave the same results with it and without
it, and tools/plan_gate (deleted since, at step X-cx's S3b), tools/quill and tools/release the
counts they gave before it.
"""
from typing import Literal

import pytest

pytest.register_assert_rewrite("tests")


def pytest_addoption(parser: pytest.Parser) -> None:
    """Keep only failed tests' temporary folders, in every suite that loads this file.

    pytest's own default for ``tmp_path_retention_policy`` is ``all``: every passed test's
    folder stays too, for the last three runs of any worktree, and a killed run's for three
    days.  One full run of the application's suite left about 82,000 files that way, and runs
    at once filled ``/tmp``, which may hold 1,048,576 (step#6327, measured 2026-12-24).

    This registers pytest's option again with the default ``failed``.  Only the default
    changes: ``-o tmp_path_retention_policy=all`` keeps everything for one run.  The later
    registration replaces pytest's own, which pytest does but does not document, so
    ``tests/test_arch/test_a_passed_tests_folder_goes_with_it.py`` looks at the folders a run
    leaves.  ``type`` is pytest's own for the option: without it a misspelled policy is
    accepted, and keeps everything.
    """
    parser.addini(
        "tmp_path_retention_policy",
        help="Which tests' tmp_path folders stay: all, only those of failed tests, or none.",
        type=Literal["all", "failed", "none"],
        default="failed",
    )

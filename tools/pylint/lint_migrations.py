"""Lint every migration by itself, and fail on any message at all.

Alembic runs each file of ``migrations/`` alone: the folder is no package, and no revision
imports another.  So each is linted alone, which one pylint command over the folder cannot do.

Pylint is told two things here and nowhere else, since both are true of these files only
(:data:`OPTIONS`).  ``alembic.op`` makes its functions as Alembic starts, so pylint reads what
they are from its stub file.  And Alembic, not this project, chose the names ``revision``,
``down_revision``, ``branch_labels`` and ``depends_on``, and a file's name that begins with its
revision's id.

Any message fails, a note included: a misspelt ``op.add_columns`` is only a note once the stub is
read, and pylint scores the file 10.00.

``python -m tools.pylint.lint_migrations``, run from the repository's root, lints every
migration; with files named, those alone.  It exits 0 when every file is clean, 1 when one is
not, and 2 when there is no file to lint.
"""
import argparse
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from pylint.lint import Run
from pylint.reporters import CollectingReporter

#: What pylint is told of a migration, beside what ``.pylintrc`` tells it of every file.
OPTIONS = (
    "--prefer-stubs=y",
    "--good-names-rgxs=^(revision|down_revision|branch_labels|depends_on)$,^[0-9a-f]{12}_",
)

#: The most files linted at once, on a machine that has the processors.
_MOST_AT_ONCE = 8


def messages_of(path: str) -> list[str]:
    """Lint one file by itself.

    Args:
        path: The file, from the repository's root.

    Returns:
        Each message, as ``path:line: symbol: what is wrong``.
    """
    reporter = CollectingReporter()
    Run([*OPTIONS, path], reporter=reporter, exit=False)
    return [
        f"{path}:{message.line}: {message.symbol}: {message.msg}"
        for message in reporter.messages
    ]


def main(arguments: list[str]) -> int:
    """Lint the files named, or every migration, and print what is found.

    Args:
        arguments: The command line's, its program's name left out.

    Returns:
        The exit status: 0 with no message, 1 with any, 2 with no file to lint.
    """
    parser = argparse.ArgumentParser(description="Lint every migration by itself.")
    parser.add_argument("files", nargs="*", help="the files to lint; every migration if none")
    files = parser.parse_args(arguments).files or sorted(
        str(path) for path in Path("migrations").rglob("*.py")
    )
    if not files:
        print("There is no migration here to lint: run this from the repository's root.",
              file=sys.stderr)
        return 2
    with ProcessPoolExecutor(min(_MOST_AT_ONCE, os.process_cpu_count() or 1)) as at_once:
        found = [message for messages in at_once.map(messages_of, files) for message in messages]
    for message in found:
        print(message)
    print(f"{len(files)} migration files linted, each by itself: {len(found)} messages.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

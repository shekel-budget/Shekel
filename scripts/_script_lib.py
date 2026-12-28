"""
Shekel Budget App -- Shared helpers for the operational scripts.

The single home for the CLI boilerplate every ``scripts/*.py`` entry
point repeated: the app-context execution of a session-taking runner,
on a database and under a configuration the script may choose, the
operator-facing logging setup and the ``--confirm`` gate.  Extracted
during the Phase 5 step 5 ``scripts/`` pylint cleanup to dissolve the
cross-file ``duplicate-code`` clusters at the root instead of disabling
them.

A script starts as a module, ``python -m scripts.<name>`` from the repo
root, which puts the root on Python's path, so ``app`` and
``scripts._script_lib`` both import (``scripts/`` is a namespace package;
the test suite imports script modules the same way).  In the image,
``PYTHONPATH`` names the root too, so ``python scripts/<name>.py``, as the
timer and the runbooks start one there, works as well.
"""

import argparse
import logging
import sys
from collections.abc import Callable

from sqlalchemy.orm import Session, scoped_session

from app import create_app
from app.extensions import db


def run_in_app_context[Answer](
    runner: Callable[[scoped_session[Session]], Answer],
    *,
    config_name: str | None = None,
    database_url: str | None = None,
) -> Answer:
    """Run ``runner(db.session)`` inside a freshly built app context.

    Args:
        runner: Callable taking the SQLAlchemy session
            (``db.session``); its return value is passed through.
        config_name: The configuration to build the app under, for a
            script that runs under one whatever the environment says.
            ``None`` builds the one the environment names.
        database_url: The database to run against, whatever address the
            environment names.  ``None`` uses the environment's.

    Returns:
        Whatever ``runner`` returns.
    """
    app = create_app(config_name, database_url=database_url)
    with app.app_context():
        return runner(db.session)


def setup_script_logging():
    """Configure the operator-facing log format shared by the scripts.

    One definition of the ``[timestamp] [LEVEL] message`` console shape
    the ``__main__`` blocks previously each hand-rolled.
    """
    logging.basicConfig(
        level=logging.INFO,
        format="[%(asctime)s] [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def parse_confirm_args(
    argv: list[str] | None,
    description: str,
    acknowledgment: str,
) -> argparse.Namespace:
    """Parse the command line of a mandatory-``--confirm`` script.

    The shared argparse skeleton of the destructive one-shot scripts
    (``rotate_sessions``, ``rotate_totp_key``): a script-specific
    description plus a single ``--confirm`` flag whose help text ends
    with the shared "Required" sentence.  ``--confirm`` is
    intentionally optional at the argparse level so the caller's
    ``main`` can refuse with its own exit code (via ``confirm_gate``)
    instead of argparse's ``SystemExit(2)``.

    Args:
        argv: Argument list (defaults to ``sys.argv[1:]`` when
            ``None``).
        description: The parser description shown by ``--help``.
        acknowledgment: Script-specific sentence describing the
            destructive effect the operator is acknowledging.

    Returns:
        ``argparse.Namespace`` with ``confirm`` (bool).
    """
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument(
        "--confirm",
        action="store_true",
        help=(
            f"{acknowledgment} Required: the script refuses to run "
            "without this flag."
        ),
    )
    return parser.parse_args(argv)


def confirm_gate(args: argparse.Namespace, script_name: str) -> int | None:
    """Refuse a run whose parsed args lack the ``--confirm`` flag.

    Owns only the shared half of the scripts' exit-code contracts:
    "no ``--confirm`` means exit code 1 and an untouched database."
    Success-path exit codes (e.g. ``rotate_totp_key``'s skipped-rows
    code 2) stay with each script's ``main``.

    Args:
        args: Parsed namespace carrying the ``confirm`` flag.
        script_name: The script's module name in ``scripts``, for the re-run hint.
            Started so, it runs in a checkout and in the image alike.

    Returns:
        ``None`` when ``--confirm`` was supplied (caller proceeds), or
        exit code ``1`` after printing the refusal hint to stderr.
    """
    if args.confirm:
        return None
    print(
        "Refusing to run without --confirm.  Re-run as:\n"
        f"    python -m scripts.{script_name} --confirm",
        file=sys.stderr,
    )
    return 1

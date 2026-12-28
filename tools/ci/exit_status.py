"""How a measurement on a production copy ends, so that no crash of one reads as a verdict.

THE KIT'S TWO COMPARISONS, ``tools/rehearsal/rows.py`` and ``figures.py``, end 0 when nothing
differs, :data:`DIFFERS` when something does and :data:`NOTHING_MEASURED` when nothing was
measured.  Python ends an uncaught exception with 1, which none of the three is, so a crash
needs no guard to be read as one, an import that fails included (step#7298).

ONE OLDER MEASUREMENT STILL SAYS 1 FOR "FIGURES PART", so it arms this module to keep a crash
off that number: the probe ``measure_worked_out_read.py`` in ``tests/manual/``.  It is 0 clean,
1 figures part (a difference it measured, a question for the developer), 2 nothing measured.
The figure reader's scripts (``read.py``, ``expect.py`` and ``plant.py`` in ``tests/figures/``)
compare nothing, so 1 is no verdict of theirs: each says 0 when its file is written, and needs
no guard (step#7324).  The statuses are in this layer because the kit may import nothing of
``tests`` (task#6260).  Two more runners and the harness one ran went with the stored ledger they
measured: ``run_worked_out_ledger_on_dump.py`` and ``verify_worked_out_ledger.py`` at
task#3077, and ``run_deploy_rewrites_on_dump.py``, which ran the probe on each copy it
deployed, at task#3080.  However carefully each chose its own statuses, unarmed it read every
crash as figures that moved: on a dump older than head's migrations
``measure_worked_out_read.py`` raised as the reference cache loaded, before it read a row, and
exited as if a count had moved (measured 2026-11-04, ``PRE_FICA_DEDUCTION``, finding#2826).

:func:`arm` takes that one status out of the interpreter's hands, before the script's other
imports, so it holds for an import that fails, an app that will not start, a report that cannot
be opened and a crash part way, whatever it raises: a list of what a run can raise is one
unlisted kind from reading as figures that moved.  Nothing is swallowed, the traceback printing
as it always does, and a ``sys.exit`` reaches no exception hook, so a status a script returns is
its own.

Its other end, ``measurement_status``, which turned a measurement's exit status into what a
runner taking the highest of its statuses may read (a signal's negative status as nothing
measured, never as clean), went at task#3080 with its one caller,
``run_deploy_rewrites_on_dump.py``.
"""

import os
import sys

#: The status every measurement here documents for "nothing was measured".
NOTHING_MEASURED = 2
#: The status the kit's two comparisons end with when what they compared differs: never 1,
#: which is Python's own for a crash.
DIFFERS = 3


def _print_and_end(kind, value, trace):
    """Print the traceback as Python would, then end with :data:`NOTHING_MEASURED`.

    ``os._exit``, because the interpreter exits 1 once an exception hook returns.  It flushes
    nothing and runs no ``atexit`` handler, so the streams are flushed here; each ``with`` the
    script held was released as the exception unwound to get here.
    """
    try:
        sys.__excepthook__(kind, value, trace)
        sys.stdout.flush()
        sys.stderr.flush()
    finally:
        os._exit(NOTHING_MEASURED)


def arm(name: str) -> None:
    """Make an uncaught exception exit :data:`NOTHING_MEASURED` in a script run as one.

    Args:
        name: The calling module's ``__name__``: only ``"__main__"`` arms, so a test or a
            sibling script importing the module leaves its process's hook alone.
    """
    if name == "__main__":
        sys.excepthook = _print_and_end

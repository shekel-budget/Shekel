"""What each step means to move, one module a step: ``<what the step is>.py``.

With no module here that is new, no figure may move at all.  A step that means to move some adds
one, and the runner (``tools/rehearsal/figures.py``) finds it as the one the later version has
and the earlier lacks.  It holds one function::

    def expected(figures: dict[str, str], records: psycopg.Connection) -> dict[str, str]:

* ``figures`` is the earlier version's reading of one day, by name, each amount written as
  :func:`tests.figures.names.figure_text` writes it.  The function is asked once for each day the
  runner reads, and the later day's reading holds no ``balance`` family.  The process's own date
  is the day read.
* ``records`` is a read-only connection to the copy that reading was taken from, so the
  earlier version's tables.
* It returns the WHOLE reading the later version must give, every figure that does not move
  included, and any other difference fails the run.

It is written from what the step is for, before anything is measured, and:

* names the ruling or Decision behind it in its docstring;
* works the new figures out by itself: a run refuses one that imports any of ``app``, which
  would agree with whatever the changed function answers;
* holds no figure of the owner's, since this repository is public;
* has a case in ``tests/test_figures/`` worked by hand on made-up data.
"""

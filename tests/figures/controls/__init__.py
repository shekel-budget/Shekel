"""The planted changes: one a module, each showing that the families it speaks for can move.

A run that finds nothing moved is worth what it could have found.  So on every run the runner
(``tools/rehearsal/planted.py``) makes each of these changes on a copy of the EARLIER version,
reads that copy with the same reader, and holds the reading to what the module says it must be:
one equality, so a figure that moves beside the stated ones fails, and so does a stated one that
stays.  Every family must be moved by at least one of them, so a family added with no planted
change ends the first run it is read in.

Each module holds one function::

    def planted(figures: dict[str, str], records: psycopg.Connection) -> dict[str, str] | None:

* ``figures`` is the earlier version's reading of the pinned day, every family of it.
* ``records`` is a connection to a fresh copy, on which it makes ONE change of a kind an owner or
  his bank could have made.  What the change did not mean to touch stays.
* It returns the whole reading of the families it speaks for
  (:func:`tests.figures.readings.of_families`) once the change is made, or None, having written
  nothing, where the copy holds no record the change can be made to.

It is held to what a statement of :mod:`tests.figures.moves` is held to: it works the new figures
out by itself, importing nothing of ``app``; it holds no figure of the owner's; and
``tests/test_figures/`` runs it on made-up data, so a step that moves a table changes the module
that writes to it here and sees it fail there first.

Every one of these copies also has each payment and purchase renumbered, their order kept
(``tests/figures/plant.py``), so no family can rest on a number a change of tables would give
again.
"""

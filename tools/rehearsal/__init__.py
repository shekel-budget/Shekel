"""The release rehearsal kit (step X-cx's K1, rulings balance:R-BAL314 and R-BAL315): what a
release changes on production's own data, measured on that morning's copy, base against cut.
:mod:`.rows` compares every row the two store, and :mod:`.figures` (task#6260) every figure the
two give, by the reader each version's own tree holds.

It has two halves, each with its own import rule, both held by :mod:`.test_imports`:

* **The orchestrator** is every module here but ``side/``.  It runs in the kit's own tree's
  venv and imports the standard library, ``psycopg`` (the one driver, which it reads rows
  with by SQL) and ``tools.ci``'s public modules.  It never imports ``app``, ``scripts`` or
  another tools package: the kit judges two versions of ``app``, and importing one into the
  judge would make the judge run a third.  What it needs from ``scripts`` (the private
  cluster, the test-db image) it runs as a subprocess.
* **The side probe** is ``side/``, a script run BY PATH under each side's own venv, with
  that side's worktree as its directory.  It imports the standard library, ``sqlalchemy`` and
  ``time_machine``, and never ``tools``: the side's tree holds a ``tools/`` of its own, which
  would shadow the kit's.  Nor does it import ``app``: it runs on both base and cut, and what
  it needs of either is a file of that version's own tree: its deploy step and its ``run.py``,
  run by path, and a script of its own, run as a module by ``side/script.py``.
"""

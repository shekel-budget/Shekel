"""The figure reader: every figure one version of the app gives, each under a name.

A step that changes where money is stored, or which function answers for it, has to show that
no figure moved but the ones it means to move, on a copy of production's data (step#6228).
This package is one version's half of that: it reads the database it is pointed at with the
``app`` of its own tree and writes one file of names and values.  The runner,
``tools/rehearsal/figures.py``, runs each version's own reader on a copy of one dump and
compares the two files by name.  A step that means to move figures says which in
:mod:`tests.figures.moves`, and any other that moves fails the run.  Each run also plants the
changes of :mod:`tests.figures.controls`, so every family is shown able to move, and asks the
questions of ``counts/``, how many records there are of each shape later steps rest on.

**A name is the contract between two versions**, so it is built only from what outlives a
change of tables: an account, a plan (a row of ``budget.transactions`` or
``budget.transfers``), anything else the owner set up (a template, a goal, a job, a pay stub, a
category, a category group by his own words), a civil day, a payday and a fixed word
(:func:`.names.figure_name`).  Never a movement's id, which such a change renumbers.  A name on
one side only is a difference, so a reader that loses a day or an account shows it.

**A value is exact.**  An amount is written with every digit it has and no other, so two texts
are equal exactly where two amounts are (:func:`.names.figure_text`).

**It stops rather than write less.**  A producer that raises ends the run, and so does a family
that finds nothing, before the file is written (:mod:`.families`): two broken runs would
otherwise read as equal.  Nothing here catches an error to record it as a value.

**The families**, one module each, listed once in :data:`.families.FAMILIES`:

* ``balance``: every account's balance on every civil day (:mod:`.balances`);
* ``cash``: that of each account the grid can show without interest or growth, on the days a
  screen asks each function that gives it (:mod:`.cash`);
* ``paycheck``: every figure of the grid's totals, by account and payday (:mod:`.paychecks`);
* ``cell``: what every cell of the grid says, by plan (:mod:`.grid_cells`);
* ``line``: every line of the worked-out ledger (:mod:`.lines`);
* ``income`` and ``sheet``: the income statement of every window and the balance sheet of
  every day, each line with the name it is shown under (:mod:`.statements`);
* ``loan``: how each loan payment was split (:mod:`.loan_payments`);
* ``plan``: what is spent and what is left on each plan (:mod:`.plans`);
* ``bank``: the books beside the bank's record, day by day (:mod:`.bank`);
* ``spending``: the spending report of every window, its names among them (:mod:`.spending`);
* ``past``: what each past day said of the days after it (:mod:`.past_days`);
* ``outstanding``: what has not reached the bank yet (:mod:`.outstanding`);
* ``card``: every figure of each credit card's page (:mod:`.cards`);
* ``page``: every amount on every page, in order, as it opens and in each of its windows, and
  which of them it opens on (:mod:`.pages`).

``owner/<user id>/scenario`` says of each user whether they hold a scenario.  One who does not
has no figures to read: the balance seam refuses them by design.

**It runs under production's own packages**, which hold no ``pytest``, so nothing here imports
it, nor :mod:`tests._test_helpers`, which does.  ``tests/test_figures/`` runs every family on
seeded data in the suite, so a step that breaks the reader fails there first.
"""

"""W9909's ruling for what an owner stated of an account's balance: every public name, classified.

``app.services.typed_balances`` (step#7250) took the typed balances, the opening record and the
rule for which balance holds which money out of ``app.services.cash_ledger``, which this
registry scopes whole.  Its names are ruled here on the grounds they were ruled there, so a
fenced package's contents do not leave the fence by changing address.  Kept beside
:mod:`._fence_rulings` rather than in it, as its two siblings are, because that module stands
near pylint's 1,000-line ceiling.
"""

from __future__ import annotations

#: The package's NON-producer names, each with the ruling that admits it.  Read by
#: :data:`._fence_rulings._FENCED_MODULE_RULINGS`.
TYPED_BALANCES_NON_PRODUCERS = frozenset({
    # LOADERS of the balances an owner typed, for one account and for many: returning a recorded
    # balance is not computing one.  Money that moved is no part of them
    # (``app.services.money_moved``), so none can say what an account holds at a time T.
    "cash_anchor_facts",
    "anchor_facts_by_account",
    # A balance typed and not saved, as a fact with no figure: a day and an id no row has.
    "unsaved",
    # LOADERS of the stored ``account_openings`` row (X-f3c-2a, R-GX), for one account and for
    # many, under two empty-state policies: ``None`` or absent for the write door, and a refusal
    # for a reader.  The FOLD seeds from the figure and none of these sums a movement.
    "account_opening_fact",
    "governing_account_opening",
    "governing_openings",
    "required_openings",
    # WHERE an account's typed balances start (step#7251), as a clause on the stored rows: the
    # balance its opening names.  It picks rows by day and id and reads no figure.
    "from_the_opening_on_clause",
    # WHICH STATEMENT showed a line (plan step X-f3a-1, ruling **R-FL**), the recorded fact that
    # replaced ``ReconciledThrough.covers``' date comparison on the cash side.  One question at
    # several surfaces:
    # ``named_anchor_id`` names the assertion ONE line's own link does, the whole
    # rule of a card's ticked purchase, which only its tick puts inside one (ruling#5060),
    # ``anchor_holding`` names the one that holds money that moved, a payment into a card
    # known to have come after one among it (task#5093, task#5130),
    # ``planned_anchor_holding`` for money a card counts from its date with no
    # record (step#6231), ``statement_coverage`` builds the rule from an account's
    # assertion facts, and ``coverage_for`` and ``coverage_by_account`` load it for a caller
    # holding no walk, for one account and for many.
    #
    # Each answers whether ONE event is inside ONE assertion, or which assertion it is inside.
    # None reads a figure -- an ``account_anchor_history`` id is not money -- and none folds,
    # dates, sums or samples anything.
    "anchor_holding",
    "coverage_by_account",
    "coverage_for",
    "named_anchor_id",
    "planned_anchor_holding",
    "statement_coverage",
    # The day of the assertion an id names, and the day an account counts a movement from
    # (step#6768): a day is not a balance.
    "counted_from",
    "day_of",
})

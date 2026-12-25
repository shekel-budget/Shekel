"""W9909's ruling for the reader of money that moved: every public name, classified.

``app.services.money_moved`` (step#6231) took the loads of money that moved, and
the figure of one movement, out of ``app.services.cash_ledger``, which this
registry scopes whole.  Its names are ruled here on the grounds they were ruled
there, so a fenced package's contents do not leave the fence by changing address.
Kept beside :mod:`._fence_rulings` rather than in it, as the cash ledger's are,
because that module stands near pylint's 1,000-line ceiling.
"""

from __future__ import annotations

#: The reader's NON-producer names, each with the ruling that admits it.  Read by
#: :data:`._fence_rulings._FENCED_MODULE_RULINGS`.
MONEY_MOVED_NON_PRODUCERS = frozenset({
    # What ONE movement moves through its own account, signed by its plan's type
    # (ruling **R-BAL35**), its inverse for the doors that write a figure from a
    # bank line's cash, and the sign rule both read.  Each answers for one
    # movement and never what an account HOLDS.
    "movement_cash_leg",
    "movement_figure_for",
    "signed_by_type",
    # LOADERS of what moved: one account's money, every account's of one owner,
    # that load filed by account, the payments into an account, and what the bank
    # has not been seen to take.
    # Each returns shares, one per movement, each with its own figure and days.
    # None sums, reads an assertion or answers at a time T: adding them up is the
    # fold's, inside ``balance_at``.
    "moved_on",
    "moved_for_owner",
    "by_account",
    "on_its_way",
    "reached_by_transfer",
    # One movement already in hand as the share it is, for a caller that holds the
    # row (the card's reconcile list).
    "share_of",
    # The day each payment into a card was sent, off its matched bank line
    # (step#6768): days, and no figure.
    "days_payments_were_made",
    # The first day a typed balance has one side's money (step#6768): a day off the
    # side's own facts, and no figure.
    "in_balances_from",
    # The same movements asked of ONE plan already in hand (step#6232): what was
    # spent on it, its purchases, its one payment, both together, and the option that loads
    # them.
    # ``spent_on`` sums, but one plan's own record on whatever accounts it moved
    # through and in no order of days, so it is no account's balance; it took over
    # ``row_valuation.purchases_total``, ruled a non-producer on that ground.
    "spent_on",
    "purchases_of",
    "payment_of",
    "recorded_for",
    "recorded_load",
    # Which plans hold any (step#6232), and which rows have a movement on an account
    # (ruling#4938): SQL clauses for a loader's filter, which answer no figure.
    "holds_money",
    "rows_moving_money_on",
})

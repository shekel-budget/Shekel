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
    # Everything recorded on some accounts, and a few records read again by id
    # (step#6233): the same loads for the match page, which offers each on its own.
    # And one record a page named, read only where its owner is the one asking (step#6235).
    "recorded_on",
    "transferred_on",
    "every_transfer_on",
    "shares_of",
    "share_owned_by",
    # Movements already in hand as the shares they are, for a caller that holds the
    # rows: one, several, and each with what it is for (step#6233), the door both and
    # every load go through.
    "share_of",
    "shares_in_hand",
    "shares_for",
    # One share as it is stored, on one account, with the plan it is for: what
    # ``shares_for`` takes.
    "for_leg",
    "for_row",
    # The day somebody gave a side: a bank line, its owner or a tick (step#7254).
    "day_given",
    "days_given",
    # The days its owner typed for a side itself, by id (step#7759): days, and no figure.
    "days_typed",
    # The account and the day each of some balances was typed for, by id: no figure of theirs.
    "what_typed_for",
    # The day of a transfer's side nobody gave one (step#7250), as the transfer is recorded
    # and as a save would leave it: a day off what the two sides and a card's typed
    # balances say, and no figure.  ``first_day_worked_out_on`` is the first such day on one
    # account, which bounds where its opening may stand.  ``balances_with`` is the ids of the
    # balances its sides were found in, and ``moved_by`` the day of an opening among them
    # (step#7251).  ``given_on`` is the day somebody gave one of its two accounts.
    "balances_with",
    "by_its_dates",
    "days_of",
    "each_as_recorded",
    "first_day_worked_out_on",
    "given_on",
    "keeps",
    "moved_by",
    "over",
    "paid_on",
    "own_date_on_a_card",
    "sides",
    "worked_out_day",
    # The two days of one record, a plan row's and a transfer's (step#6537): when its bank took
    # the money and when it was paid, and no figure.
    "days_of_a_rows",
    "days_of_legs",
    # The first day a typed balance has one side's money (step#6768): a day off the
    # side's own facts, and no figure.
    "in_balances_from",
    # The same movements asked of ONE plan already in hand (step#6232): what was
    # spent on it, its purchases, its payments (and a transfer side's one), both together (and
    # of each of several plans, step#6533), and the option that loads them.
    # ``spent_on`` sums, but one plan's own record on whatever accounts it moved
    # through and in no order of days, so it is no account's balance; it took over
    # ``row_valuation.purchases_total``, ruled a non-producer on that ground.
    # ``spent_from`` is the part of it on the accounts asked about (step#5116): one plan's
    # still, so no account's balance either.
    "spent_on",
    "spent_from",
    "purchases_of",
    "payment_of",
    "payments_of",
    "payments_of_each",
    "recorded_for",
    "recorded_for_each",
    "recorded_load",
    # What a tax return was expected to come to on the day its money was recorded (step#7648):
    # one stored figure of one payment, and no account's.
    "refund_estimated",
    # Which plans hold any (step#6232), which could hold money counted in a paycheck
    # (step#6533), and which rows have a movement on an account (ruling#4938): SQL clauses
    # for a loader's filter, which answer no figure.
    "holds_money",
    "may_count_in",
    "rows_moving_money_on",
    # Which paycheck one movement counts in (step#6533): a paycheck, and no figure.  What kind
    # of money one is, and which definitions are pay (step#6537), which it asks: ids and a
    # yes or no.
    "counted_in",
    "definitions_of_pay",
    "is_purchase",
    # Whether a bank line already explains a record, and which lines are taken
    # (step#6233): ids and a SQL clause, and no figure.
    "explained",
    "other_sides_explained",
    "lines_explaining_money_on",
    # Which match, and the line it explains (step#7253): the bank's own figures, for the page
    # that says why a matched record is locked.  Nothing sums them.
    "matches_of",
    # What is stored beneath the line (step#7253): one purchase as it was entered, and
    # whether anybody but the bank said a payment moved.
    "only_a_line_says_so",
    "put_down",
})

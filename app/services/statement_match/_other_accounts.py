"""The rows recorded on the owner's OTHER accounts, held apart from what a line may match.

step#5197.  Two questions are asked of the rows the owner wrote down, and they
are not one list:

* *what may this bank line MATCH?*  The statement's own account's rows
  (:func:`~._candidates.candidates_for`): a match names a movement on the
  account whose statement shows it;
* *do the books already hold this money?*  Every account's.  The account
  written on a row can be the thing that is wrong, as its amount can.  A
  $50.00 shop in Groceries is logged as paid from Checking, which the form
  opens on, and the card's file brings its $54.12: added too, Groceries shows
  $104.12 for one shop.

This module is the second question's other half.  **A type of its own, never a
marker on the candidates**, so MATCH, the suggestions and what the books say
against the bank have no list in which to meet one of these rows, and no
reader has to remember to leave them out.

**Which rows** is each other account's own page's answer, read through the same
two loads (:func:`app.services.money_moved.recorded_on`,
:func:`~._candidates.planned_rows`), and narrower in two ways:

* a side of a TRANSFER is not here.  One with this account has a side on it,
  which is where a line is asked about it.  One between two OTHER accounts has
  none, so nothing asks about it yet, though the owner may have recorded it
  from the wrong account (step#6032);
* a PLAN is here only where the statement being read could have shown it
  (:func:`~._covered.covered_paychecks`, ruling#4889).

**Archived accounts are read too.**  "Paid from" offers none, but a row
recorded before one was archived is still money the books hold.

**A planned envelope nothing was bought from is among them**, as it is among
its own page's rows: which rows could be a line is
:func:`~._already_held.already_held`'s test, and no filter here repeats it.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain
data in, frozen dataclasses out, no Flask import, no clock read.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.extensions import db
from app.models.account import Account
from app.services.money_moved import explained, recorded_on
from app.services.transfer_legs import TransferLeg

from ._candidates import planned_rows
from ._subjects import CandidateRow, RowKind
from ._valuation import recorded_rows

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from app.services.cash_ledger import AmountBasis
    from app.services.pay_calendar import PayCalendar

    from ._accounts import PassAccounts


@dataclass(frozen=True)
class RowOnAnotherAccount:
    """One row the owner recorded on an account this statement is not for.

    Attributes:
        row: The row, priced and dated as its own account's page has it.
        account_name: What the owner calls the account its money is on.
            **Beside the row and never in its** ``name``: the name is what
            the merchant is looked for in
            (:func:`~._near.names_the_merchant`), and an account is called
            after a bank as often as a merchant is.
    """

    row: CandidateRow
    account_name: str


@dataclass(frozen=True)
class RowsOnOtherAccounts:
    """Every row on the owner's other accounts that could be this statement's money.

    Attributes:
        rows: The rows no accepted match on their own account claims: the
            payments by recorded day, then the bills and deposits still
            planned by id, then the purchases by recorded day.  One whose own
            page only SUGGESTS a match is among them, since nobody has
            accepted it.
        unpriceable_count: How many planned rows there nothing could price,
            inside the same bound.  They are in no list, so a reader that finds
            nothing in :attr:`rows` has not looked at them
            (:func:`~._gaps.search_gap`).
    """

    rows: "tuple[RowOnAnotherAccount, ...]"
    unpriceable_count: int


def rows_on_other_accounts(
    accounts: "PassAccounts", calendar: "PayCalendar", basis: "AmountBasis",
    planned_in: "Collection[int]",
) -> RowsOnOtherAccounts:
    """Return what the owner recorded on every account but the statement's.

    **The accounts are read TOGETHER**, one query for each kind of row, so an
    owner's tenth account costs no more statements than the second.

    Args:
        accounts: The owner, and the account the statement is for.
        calendar: The owner's :class:`~app.services.pay_calendar.PayCalendar`.
        basis: The pass's :class:`~app.services.cash_ledger.AmountBasis`.
        planned_in: The ids of the paychecks the statement covers
            (:func:`~._covered.covered_paychecks`), the only ones whose plans
            are read.

    Returns:
        The :class:`RowsOnOtherAccounts`, empty for an owner with one account.
    """
    names = dict(
        db.session.query(Account.id, Account.name).filter(
            Account.user_id == accounts.owner_id,
            Account.id != accounts.statement_id,
        ).all()
    )
    if not names:
        return RowsOnOtherAccounts(rows=(), unpriceable_count=0)
    shares = [
        share for share in recorded_on(names.keys(), basis.scenario_id)
        if not isinstance(share.plan, TransferLeg)
    ]
    taken = explained([share.side.id for share in shares])
    account_of = {share.side.id: share.side.account_id for share in shares}
    recorded = [
        (account_of[row.row_id], row)
        for row in recorded_rows(
            (share for share in shares if share.side.id not in taken), calendar,
        )
    ]
    planned, unpriceable = planned_rows(
        names.keys(), planned_in, calendar, basis,
    )
    return RowsOnOtherAccounts(
        rows=tuple(
            RowOnAnotherAccount(row=row, account_name=names[account_id])
            for account_id, row in (
                *(at for at in recorded if at[1].kind is not RowKind.PURCHASE),
                *planned,
                *(at for at in recorded if at[1].kind is RowKind.PURCHASE),
            )
        ),
        unpriceable_count=len(unpriceable),
    )

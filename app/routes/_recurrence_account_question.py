"""
Shekel Budget App -- The account half of a definition's edit

**ruling#3230** (developer 2026-11-10), task#3237: a save that moves a
bill to another account stops before moving a row changed by hand, and asks.
Josh's words: "I don't think the hand edited bills should move without
alerting the end user first. A hand edit indicates something different about
that particular bill."  **A transfer asks the same of its two accounts**
(step#5216, its task#6540): one question for each row, whichever of the two the
save changed, because moved it is on both as saved.

An edit moves every unpaid row due from the "Amount effective from" date on, or every
unpaid one where that was left blank (**ruling#5375**), one overdue in a paycheck that has
ended included.  A row changed by hand
(``is_override``: a price typed over, a moved paycheck, a carry-forward) is the
regeneration's conflict and is left where it is, so this module states which
of those rows the conflict chooser asks about -- "Move to <the accounts its day has now>" or
"Keep on <its accounts>" -- and which of them the move can be offered for.  A
definition that does not repeat regenerates nothing and leaves the same rows
where they are (:func:`~app.services.use_the_template.changed_by_hand`), so it
asks of them too.
:mod:`app.routes._recurrence_conflict_chooser` renders the question and acts
on the answers; the move itself is the engine's
(``resolve_conflicts(..., "move", ...)``).

**Split from the chooser module when that reached the 1,000-line ceiling**, at
the seam the question draws: which rows are asked, and where a move would put
each, are read off the definition, its rows and the books, and need nothing of
the page.  So it takes plain values and imports nothing of the chooser's.

Route-layer module (leading underscore = route-internal) beside the chooser it
serves; it consumes no Flask global.
"""
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import NamedTuple

from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.balance_at import BalanceContext
from app.services.card_row_dates import RowDating
from app.services.cash_ledger import amounts_by_key
from app.services.definition_accounts import MoneyAccounts, accounts_of, accounts_on
from app.services.definition_unarchive import (
    books_named,
    rows_held_where_they_sit,
)
from app.services.recurrence_engine import RowAsLeft
from app.services.transfer_legs import cell_key, item_of
from app.services.use_the_template import (
    sits_off_its_definitions_accounts,
    takes_its_definitions_price,
)
from app.utils.by_day import ByDay


class AskedAccount(NamedTuple):
    """What an edit asks about one row's accounts (ruling#3230).

    Attributes:
        on_account: The account the row sits on now, a transfer's two, as the page
            names them (:func:`_named`) -- the "Keep on <this>" side.
        moves_to: The one the save gives its day, named alike: the "Move to <this>" side.
            Two rows of one transfer can differ, where another change was waiting.
        books_open_on: When the move cannot be offered: the day the
            new accounts' books open, the later of a transfer's two, on or after
            this row's own day, so moving it there would count it a second time
            (ruling **R-PC99**).  ``None`` when "Move to" is offered.
        books: Those books, in the possessive the books sentences use
            (:func:`~app.services.definition_unarchive.books_named`:
            ``Savings's``), or ``None`` when the move is offered.
        carried: The money waiting, where the row is the line money left over waits
            on beside a bill (step#6530).  Its account is all the page asks of it
            (:func:`~app.services.use_the_template.takes_its_definitions_price`).
            ``None`` for any other row.
    """

    on_account: str
    moves_to: str
    books_open_on: date | None
    books: str | None
    carried: Decimal | None = None


class RowOnAccounts(NamedTuple):
    """A row as a "Move to" would leave it: on its item's accounts, due on *due_date*.

    The rewrite :func:`~app.services.definition_unarchive.own_day_held`
    reads (its accounts, due day and paycheck), so the books question is asked of
    the row where the move puts it -- the shape a regeneration's own rewrite
    gives a row it moves (``RegenerationPreview.rewrites``).

    Attributes:
        account_id: A bill's new account; ``None`` for a transfer.
        from_account_id: The account a transfer's money leaves; ``None`` for a bill.
        to_account_id: The account it goes to; ``None`` for a bill.
        due_date: The row's own due date, which the move keeps unless it has
            passed and the money arrives on a card it was not on
            (:meth:`~app.services.card_row_dates.RowDating.of_a_row_put_here`, which
            the engine's move writes too).
        pay_period_id: The paycheck it sits in, which the move keeps.
    """

    account_id: int | None
    from_account_id: int | None
    to_account_id: int | None
    due_date: date
    pay_period_id: int


@dataclass(frozen=True)
class AccountQuestion:
    """What an edit asks about its rows changed by hand (ruling#3230).

    Attributes:
        moved_to: The account the edit moved the bill to, or the two it leaves a
            transfer between, once every change has started, as the page names them
            (:func:`_named`).
        asked: ``{row id: AskedAccount}`` for every live row changed by hand
            whose day the edit gave other accounts, and that is not on them already --
            possibly none, when the edit
            moved the definition over no such row (the page still names the move
            when it asks the price, and a deleted row it brings back returns
            on its definition's accounts).
    """

    moved_to: str
    asked: "dict[int, AskedAccount]"

    def movable(self) -> frozenset[int]:
        """Return the ids of the asked rows the page offers to move.

        Returns:
            Every asked row whose day the books of the accounts it would go to do not hold.
        """
        return frozenset(
            row_id for row_id, asked in self.asked.items()
            if asked.books_open_on is None
        )


def _named(accounts: Collection[int]) -> str:
    """Return *accounts* as the page names where money moves.

    A bill's one by its name; a transfer's two with the arrow the Recurring page's list
    puts between them, ``Checking → Savings``.

    Args:
        accounts: The ids, as :class:`~app.services.definition_accounts.MoneyAccounts` gives
            them.  Read by id: an edit sets the column, and a relationship loaded before may
            still name the account it left.
    """
    return " → ".join(db.session.get(Account, account_id).name for account_id in accounts)


def account_question(
    template: TransactionTemplate | TransferTemplate,
    accounts_before: ByDay[MoneyAccounts], overridden: Mapping[int, RowAsLeft | None],
    model: type[Transaction] | type[Transfer], ctx: BalanceContext,
) -> AccountQuestion | None:
    """Return what an edit asks about its rows' accounts, or ``None`` when it moved none.

    **The one statement of which rows the account question is asked of**,
    read by the page and by the Apply alike
    (``_recurrence_regenerate.regenerate_or_conflict_chooser``), so the
    rows offered and the rows moved cannot come to differ.  Asked when the
    edit changed the account a bill moves money in, or either of a transfer's two
    (*accounts_before* is not what the edit leaves), of every row held back
    because it was changed by hand (*overridden*), whichever paycheck it is in
    (**ruling#5375**), that is live, is due on a day the edit gave other accounts, and is
    not already on them
    (:func:`~app.services.use_the_template.sits_off_its_definitions_accounts`).  So one
    due before the date typed is not asked about, and nor is one an earlier save's "Keep"
    left where it is.
    A paid row is never a conflict, so it is never asked about and never
    moves; a soft-deleted row is on no balance, so it is not asked about
    either -- "use" brings one back on the definition's accounts, a row re-priced
    before it was deleted included (``recurrence_engine.apply_the_answers``).

    **Each row is asked the books question where the move would put it**
    (ruling **R-PC99**): on or before the new accounts' books the row would
    sit inside its opening and be counted a second time, so the page offers
    no move for it and says why.  The same loader and predicate every other
    door bounding a planned row asks
    (:func:`~app.services.definition_unarchive.rows_held_where_they_sit`),
    over the row as moved (:class:`RowOnAccounts`).  **And where the save's own
    pass leaves it** (ruling#5682): a row whose date the edit moves is due on
    its new day whichever account it is on.  The page is built after the pass,
    when the row holds that day; an Apply is read before it, so it hands the
    day in.  Asked of the day the row still held, the Apply found the new
    account's books over it and dropped a "Move to" the page had offered.

    Args:
        template: The edited definition, its fields applied.
        accounts_before: The accounts the definition gave each day before the edit
            (``PreEditTemplateState.accounts``).
        overridden: ``{row id: the row as the regeneration leaves it}`` for every
            row it holds back as changed by hand: its date moved
            (``RegenerationPreview.rewrites``), or ``None`` where the row reads as
            the pass leaves it, because the pass has run or does not move it.
        model: The row model the ids name (``RecurrenceConflictKind.model``).
        ctx: The edit's read pass, whose calendar the regeneration resolved
            against.

    Returns:
        The :class:`AccountQuestion` -- its ``asked`` empty when no row changed
        by hand is left to ask about -- or ``None`` when the edit left the
        definition's accounts as they were.
    """
    accounts = accounts_of(template)
    if accounts == accounts_before:
        return None
    dating = RowDating.of(template)
    rows, moved = [], {}
    for row_id, left in overridden.items():
        row = db.session.get(model, row_id)
        if row is None or row.is_deleted:
            continue
        due = (row if left is None else left).day_off_a_card
        if (
            accounts.on(due) == accounts_before.on(due)
            or not sits_off_its_definitions_accounts(row, due)
        ):
            continue
        rows.append(row)
        moved[row.id] = RowOnAccounts(
            *accounts.on(due),
            # A moved row's date is the definition's, stated for its new accounts.
            dating.of_a_row_put_here(row, due).due_date if left is None else left.due_date,
            row.pay_period_id if left is None else left.pay_period_id,
        )
    held = rows_held_where_they_sit(
        template, (model.id.in_(list(moved)),), ctx.calendar(), {},
        rewrites=moved,
    ) if rows else {}
    waiting = amounts_by_key(
        (item_of(row) for row in rows if not takes_its_definitions_price(row)),
        ctx.amounts(),
    )
    return AccountQuestion(
        moved_to=_named(accounts.newest.ids),
        asked={
            row.id: AskedAccount(
                on_account=_named(accounts_on(row).ids),
                moves_to=_named(accounts_on(moved[row.id]).ids),
                books_open_on=held[row.id][0].opened_on if row.id in held else None,
                books=(
                    books_named(accounts_on(moved[row.id]).ids, held[row.id][0].opened_on)
                    if row.id in held else None
                ),
                carried=waiting.get(cell_key(item_of(row))),
            )
            for row in rows
        },
    )


__all__ = [
    "AccountQuestion",
    "AskedAccount",
    "RowOnAccounts",
    "account_question",
]

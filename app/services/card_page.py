"""
Shekel Budget App -- the figures of a credit card's own page, as one value.

Step#1035, rulings #5541, #5542 and #5543: a card's page leads with what it
owes and the payday that pays it, and swaps checking's horizon figures and
paycheck chart for its statement's figures and a day-by-day path.  Every
figure here is read off the request's one read pass
(:class:`~app.services.balance_at.BalanceContext`) from the producer that
already answers it, so the page, the tile, the grid and the Recurring page
cannot disagree:

* **What it owes** is the tile's figure (ruling R-CC88,
  :func:`app.services.savings_dashboard_service.tile_reading_on`): the balance
  at the end of the paycheck holding the pass's day, which the grid's column
  shows too, and the day it is as of (:func:`card_owed`, which the hero's own
  redraw reads alone).
* **The payment lines** (ruling#5787 and ruling#5817,
  :func:`app.services.card_figures.payment_lines`): the payment that pays
  what it owes, the first the card takes in after the day that figure is as
  of, and each payment from the pass's day the figure is already net of, on a
  line of its own above.  They are read off the rows the Recurring page and
  the tile read the next payment off, so the first line falls on its day.
* **The latest statement** is the one that closed last before the pass's day,
  until the day after the next one closes, priced by its close
  (:func:`app.services.balance_at.statement_closed_on`) through the body the
  warnings' listing prices each due date by
  (:func:`app.services.balance_at.statements_to_fall_due`), so where the
  listing names it under its own due date the two are one figure; after that
  date the money in since its close says what is left, and what was left at
  the due date's end whether its minimum was met and grace kept
  (ruling#5785).
* **The open cycle** is the one holding the pass's day, from the day after the
  latest statement's close through the next close
  (:func:`app.services.card_statement.cycle_containing`).
* **This cycle's purchases** are the charges the card's balance takes in
  during that cycle (:func:`app.services.balance_at.card_charges_in`), each on
  the day the statement closing it dates it, recorded, planned and
  estimated past the last saved paycheck (:func:`cycle_purchases`, which the
  list's own redraw reads alone).
* **What its last balance leaves to ask** is the question about a payment that may have been
  sent early (:func:`app.services.transfer_service.still_asked`, step#7183): an import, or
  a tick saved on this page, can bring one up once the balance is saved.
* **Credit used** is :func:`app.services.card_figures.credit_used` of what it
  owes, on the day that is as of.
* **The day path** is what the card owes at the end of each day
  (:func:`app.services.balance_at.cash_daily_balance_series`), from the last
  day the latest statement covers to the next due date, with every close and
  due date in that span marked.  Its points are what the card held, which is
  not always a statement's balance (:class:`DayPath`).

Every figure is OWED (ruling#5542): positive when the owner owes, negative for
a card holding a credit, through the one flip
(:func:`app.services.liability_sign.owed`).

**What a card cannot answer is ``None``**: a dormant card (no terms) has no
statement, close, limit, path or cycle's purchases
(:attr:`CardPageFigures.statement`); and terms with no credit limit have no
credit used.  A card with no payment, or with none dated from the pass's day
on (an owner with no saved paycheck has no row), has no payment line.

Boundary discipline (``CLAUDE.md``): no Flask import.  All money is
:class:`~decimal.Decimal`.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import takewhile
from typing import TYPE_CHECKING

from app.models.account import Account
from app.services.balance_at import (
    BalanceContext,
    CardCharge,
    StatementToFallDue,
    card_charges_in,
    cash_daily_balance_series,
    statement_closed_on,
)
from app.services.card_figures import (
    CardPaymentLines,
    CreditUsed,
    credit_used,
    payment_lines,
)
from app.services.card_statement import (
    CycleWindow,
    cycle_containing,
    statement_sequence,
)
from app.services.card_terms import due_dates_of
from app.services.liability_sign import owed
from app.services.savings_dashboard_service import tile_reading_on
from app.services.transfer_service import (
    PaymentsAsked,
    WentDown,
    still_asked,
    went_down,
)

if TYPE_CHECKING:
    from app.models.credit_card_params import CreditCardParams


@dataclass(frozen=True)
class DayPath:
    """What the card owes at the end of each day, from its latest statement to a due date.

    Each point is what the card holds at the end of its day, and money into
    the card is held from the day it reaches it: a payment dated in the past
    and not marked paid no earlier than tomorrow (ruling R-G), whatever balance
    has been typed since.  A statement's balance counts
    money into the card by its date (ruling#2910,
    :func:`app.services.balance_at.statement_closed_on`), so the point of a
    close is its statement's balance only while no money dated by then is
    still to reach the card.  Closed Jan 5, $800 bought Jan 3 and $300 sent Jan
    4, unmarked, read Jan 8: the Jan 5 statement is $500.00, and Jan 5's point is
    $800.00, as is every point until the $300 reaches the card Jan 9.

    Attributes:
        owed_by_day: ``(day, owed at its end)`` for every day from the latest
            statement's close, the last day it covers, through its due date,
            or the next due date once that has passed, ascending
            (:func:`_day_path`).
        closes: Every close date inside that span, ascending, each the last
            day of the cycle it ends.  The latest statement's close is the
            first.
        due_dates: Every due date inside that span, ascending; the span's last
            day is the last.
    """

    owed_by_day: "tuple[tuple[date, Decimal], ...]"
    closes: "tuple[date, ...]"
    due_dates: "tuple[date, ...]"


@dataclass(frozen=True)
class CardOwed:
    """What a card owes as its page and its tile state it, and the day that is as of.

    Attributes:
        owed: The tile's figure (ruling R-CC88), positive when owed, negative
            for a card holding a credit.
        on: The day :attr:`owed` is as of: the last day of the paycheck
            holding the pass's day, or the pass's day itself when no saved
            paycheck holds it.
    """

    owed: Decimal
    on: date


@dataclass(frozen=True)
class CyclePurchases:
    """The cycle holding the pass's day, and the purchases of it (design 3.9).

    Attributes:
        cycle: The cycle: it opens the day after the latest statement's close
            and ends on the next close.
        charges: Every charge the card's balance takes in from its opening
            through its last day, recorded, planned and estimated, by day
            (:func:`app.services.balance_at.card_charges_in`).
    """

    cycle: CycleWindow
    charges: "tuple[CardCharge, ...]"


@dataclass(frozen=True)
class CardStatementFigures:
    """Every figure of the card's page that its terms decide.

    Attributes:
        latest: The statement that closed last before the pass's day, asked of
            its own due date
            (:func:`app.services.balance_at.statement_closed_on`): its close,
            balance, due date and minimum; what is still to pay of it by each
            amount (:attr:`~StatementToFallDue.still_to_pay`); whether its
            minimum was met and grace kept by its due date
            (:attr:`~StatementToFallDue.minimum_met`,
            :attr:`~StatementToFallDue.grace_kept`, ruling#5785); and what
            true-ups since its balance was taken lowered the card by
            (:attr:`~StatementToFallDue.lowered_by_true_ups`).
        due_date_passed: Whether the pass's day is after :attr:`latest`'s due
            date.  Its minimum's and grace's answers are then what was left at
            that date's end; until then they are the plan's
            (:attr:`~StatementToFallDue.left_by_due_date`), which the page
            says.
        purchases: The cycle holding the pass's day, which opens the day after
            :attr:`latest`'s close, and its purchases (:class:`CyclePurchases`).
        credit_used: What is owed against the credit limit, ``None`` for terms
            that state no limit.
        day_path: The :class:`DayPath`.
    """

    latest: StatementToFallDue
    due_date_passed: bool
    purchases: CyclePurchases
    credit_used: CreditUsed | None
    day_path: DayPath


@dataclass(frozen=True)
class CardPageFigures:
    """The figures of a card's own page, read off one read pass.

    Attributes:
        owed: What the card owes as its tile values it (ruling R-CC88),
            positive when owed.
        owed_on: The day :attr:`owed` is as of: the last day of the paycheck
            holding the pass's day, or the pass's day itself when no saved
            paycheck holds it.
        payments: The payments stated under :attr:`owed`: each it is
            already net of, and the one that pays it
            (:func:`app.services.card_figures.payment_lines`).
        unexplained: What its typed balances are lower by that its records do not explain,
            and the payments asked about for it; ``None`` with none to ask about.
        went_down: What the balances typed since its latest statement closed are lower by,
            where :attr:`unexplained` asks nothing (**ruling#5786**); ``None`` where the
            records explain them, once he has said no payment does, and with no statement.
        statement: The figures its terms decide; ``None`` for a dormant card,
            which has no statement, close, limit or path.
    """

    owed: Decimal
    owed_on: date
    payments: CardPaymentLines
    unexplained: PaymentsAsked | None
    went_down: WentDown | None
    statement: CardStatementFigures | None


def _day_path(
    card: Account,
    ctx: BalanceContext,
    versions: "list[CreditCardParams]",
    latest: StatementToFallDue,
) -> DayPath:
    """Return what *card* owes each day from the last day *latest* covers to a due date.

    The path ends on *latest*'s own due date, the one its figures are asked
    of, until that has passed, and then on the next due date, the first on or
    after the pass's day
    (:meth:`~app.services.card_statement.DueDateSchedule.on_or_after`): the
    later of the two.  They differ before *latest*'s due date only under a
    change of terms that cuts a cycle, where an earlier statement can fall due
    after *latest* closes (due the 27th, 22 days after the close, then the 15th,
    26 days, from Jan 10: read Jan 22, the Jan 20 statement falls due Feb 15 and
    the Jan 5 one Jan 27), and the path runs to *latest*'s with the earlier one
    marked.

    Args:
        card: The card.
        ctx: The read pass.
        versions: The card's terms versions, at least one.
        latest: The card's latest statement.

    Returns:
        The :class:`DayPath`.
    """
    schedule = due_dates_of(versions)
    first = latest.closes
    last = max(latest.due_on, next(schedule.on_or_after(ctx.as_of)))
    series = cash_daily_balance_series(card, ctx, first, last)
    return DayPath(
        owed_by_day=tuple((day, owed(held)) for day, held in series.items()),
        closes=tuple(
            window.closes for window in statement_sequence(versions, first, last)
        ),
        due_dates=tuple(
            takewhile(lambda due_on: due_on <= last, schedule.on_or_after(first))
        ),
    )


def card_owed(card: Account, ctx: BalanceContext) -> CardOwed:
    """Return what *card* owes as its page and its tile state it, off *ctx*.

    The tile's reading at the pass's day
    (:func:`app.services.savings_dashboard_service.tile_reading_on`, ruling
    R-CC88) through the one flip (:func:`app.services.liability_sign.owed`):
    the page's hero, its credit used and the hero's own redraw read it here, so
    the three cannot part.

    Args:
        card: A revolving account, owner-checked by the caller.
        ctx: The read pass.

    Returns:
        The :class:`CardOwed`.

    Raises:
        KeyError: A saved period with no column in the card's map, a seam
            defect (:func:`~app.services.savings_dashboard_service.tile_reading_on`).
        BaselineMissingError: The pass has no baseline scenario.
        PayCalendarError: The owner's paydays cannot define a calendar.
    """
    reading = tile_reading_on(card, ctx, ctx.as_of)
    return CardOwed(owed=owed(reading.held), on=reading.on)


def cycle_purchases(
    card: Account,
    ctx: BalanceContext,
    versions: "list[CreditCardParams]",
) -> CyclePurchases:
    """Return the cycle holding the pass's day and the charges of it, off *ctx*.

    The page's list and its own redraw read it here, so the two cannot part.

    Args:
        card: A revolving account, owner-checked by the caller.
        ctx: The read pass.
        versions: The card's terms versions, at least one
            (:func:`app.services.card_terms.load_card_term_versions`).

    Returns:
        The :class:`CyclePurchases`.

    Raises:
        ForeignAccountError: The card belongs to another owner.
        BaselineMissingError: The pass has no baseline scenario.
        AmountUnresolvable: Past the last saved paycheck, a definition on the
            card states no price for an occurrence the cycle holds (see
            :func:`app.services.balance_at.card_charges_in`).
    """
    cycle = cycle_containing(versions, ctx.as_of)
    return CyclePurchases(
        cycle=cycle, charges=tuple(card_charges_in(card, ctx, cycle)),
    )


def card_page_figures(
    card: Account,
    ctx: BalanceContext,
    versions: "list[CreditCardParams]",
) -> CardPageFigures:
    """Return the figures of *card*'s own page, off *ctx*.

    Args:
        card: A revolving account, owner-checked by the caller.
        ctx: The request's read pass.
        versions: The card's terms versions, read once by the request
            (:func:`app.services.card_terms.load_card_term_versions`): empty
            for a dormant card.

    Returns:
        The :class:`CardPageFigures`.

    Raises:
        ForeignAccountError: The card belongs to another owner.
        BaselineMissingError: The pass has no baseline scenario.
        AmountUnresolvable: Past the last saved paycheck, a definition on the
            card states no price for an occurrence a statement reads (see
            :func:`app.services.balance_at.statements_to_fall_due`).
    """
    owes = card_owed(card, ctx)
    unexplained = still_asked(card, ctx)
    statement = lower = None
    if versions:
        purchases = cycle_purchases(card, ctx, versions)
        latest = statement_closed_on(card, ctx, purchases.cycle.previous_close)
        statement = CardStatementFigures(
            latest=latest,
            due_date_passed=ctx.as_of > latest.due_on,
            purchases=purchases,
            credit_used=credit_used(versions, owes.owed, owes.on),
            day_path=_day_path(card, ctx, versions, latest),
        )
        if unexplained is None:
            lower = went_down(card, latest.closes, ctx)
    return CardPageFigures(
        owed=owes.owed,
        owed_on=owes.on,
        payments=payment_lines(card, ctx, owes.on),
        unexplained=unexplained,
        went_down=lower,
        statement=statement,
    )

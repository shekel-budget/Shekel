"""Balance-at-T seam -- the doors to a card's worked-out payment price.

Plan step ``credit_card:CC-6``.  :mod:`._card_payment` holds the rule, which
:mod:`._cash_fold` imports to assemble a card's fold; these read the answer off
the pass's fold, so they import that module and it imports nothing of them.
Their own module for that one arrow.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes.
"""

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from app.exceptions import AmountUnresolvable
from app.models.account import Account
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.account_projection import is_revolving

from ._card_credits import _Credit, _first_day_of, _payment_days
from ._cash_fold import assembled_fold
from ._statements_due import PaymentsThrough

if TYPE_CHECKING:
    from ._context import BalanceContext
    from ._statements_due import (
        NextCardPayment,
        StatementChoices,
        StatementToFallDue,
    )


def card_payment_price(xfer: Transfer, ctx: "BalanceContext") -> Decimal:
    """Return what the card works out for one of its payment rows.

    What :meth:`~._context.BalanceContext.amounts` hands the amount model, and
    the one answer every reader of the row reads.

    **The scenario is refused here as well as in the amount model**, because
    only this function knows which scenario the fold is.  The amount model's
    check compares the row with the BASIS, and carry-forward's basis names the
    scenario it carries within while holding this deriver: a row of that
    scenario passes the check, and this pass would answer from its own rows.

    Args:
        xfer: The row: a transfer into the card, on any status.
        ctx: The read pass whose fold of the card answers.

    Returns:
        The row's price.

    Raises:
        ForeignAccountError: The card belongs to another owner.
        BaselineMissingError: This pass has no baseline scenario.
        AmountUnresolvable: The row is in another scenario than this pass, or
            see :meth:`~._card_payment.CardPayments.price_of`.
    """
    if xfer.scenario_id != ctx.scenario_id:
        raise AmountUnresolvable(
            f"Transfer {xfer.id} is in scenario {xfer.scenario_id} and this "
            f"read pass folds scenario {ctx.scenario_id}. A card works out its "
            "payment from one scenario's rows, so answering here would price "
            "it from another's."
        )
    return assembled_fold(xfer.to_account, ctx).card_payments.price_of(xfer)


def next_card_payment(
    template: TransferTemplate, ctx: "BalanceContext",
) -> "NextCardPayment | None":
    """Return a card's worked-out payment's next payment: its day and its figure.

    What the Recurring page shows for the definition, its Next column and its
    Amount from this one answer (task#3700 and task#3894), and the
    figure the Archived drawer and the definition's edit form show.  **Its next
    rows, never a row imagined on the pass's day**: such a row reads ``0.00`` in
    statement mode from each due date until the next close, which says nothing
    about what the payment costs.  The next is the first day one of its rows
    still planned is dated on or after the pass's day
    (:meth:`~._card_payment.CardPayments.payment_rows`), so an earlier row still
    unmarked does not hold the figure, and what its rows dated that day ask
    together, each read as every reader reads it: a worked-out row at the
    card's figure, a row typed over at its own.  Two rows on one day are one
    payment that day (two scheduled payments moved into one paycheck are each
    dated its first day, or today once it has started: ruling#4823).

    **Where no saved row is left, the next is the estimate's** (step#4601,
    finding#5105, :func:`_payments_to_come`): read May 10 with the last saved
    paycheck ending May 21, the card is paid $800.00 on May 22 as the calendar
    draws it, where the Recurring page said $0.00 and no day.

    Args:
        template: The definition, carrying card-payment settings.
        ctx: The read pass, whose day the next row is dated on or after.

    Returns:
        The :class:`~._statements_due.NextCardPayment`, or ``None`` for a payment
        with none to come: an archived one, and one of an owner with no saved
        paycheck.

    Raises:
        ForeignAccountError: The card belongs to another owner.
        BaselineMissingError: This pass has no baseline scenario: a card's
            balance is folded over one scenario's rows.
        AmountUnresolvable: See
            :meth:`~._card_payment.CardPayments.price_of`.
    """
    return _first_day_of(_payments_to_come(template, ctx, ctx.as_of))


def card_payments_through(
    template: TransferTemplate, ctx: "BalanceContext", through: date,
) -> "PaymentsThrough":
    """Return a card payment's payments from the pass's day, split at the end of *through*.

    What a card's page states under what the card owes (ruling#5787 and
    ruling#5817): each payment the card has taken in by the end of the day
    that figure is as of, which the figure is already net of, and the first
    it takes in after, which pays it.  They are the Recurring page's
    (:func:`next_card_payment`), saved and then estimated, each split by the
    fold's own day the card takes it in, the day its running total steps by it
    (:class:`~._statements_due.PaymentsThrough`), and then read a day at a
    time.

    Args:
        template: The definition, carrying card-payment settings.
        ctx: The read pass, whose day the first payment is dated on or after.
        through: The day the figure is as of, on or after the pass's day.

    Returns:
        The :class:`~._statements_due.PaymentsThrough`.

    Raises:
        ForeignAccountError: The card belongs to another owner.
        BaselineMissingError: This pass has no baseline scenario: a card's
            balance is folded over one scenario's rows.
        AmountUnresolvable: See
            :meth:`~._card_payment.CardPayments.price_of`.
    """
    rows = _payments_to_come(template, ctx, through)
    return PaymentsThrough(
        held=tuple(_payment_days(row for row in rows if row.held_from <= through)),
        after=_first_day_of(row for row in rows if row.held_from > through),
    )


def _payments_to_come(
    template: TransferTemplate, ctx: "BalanceContext", past: date,
) -> "list[_Credit]":
    """Return the definition's payments from the pass's day, past the end of *past*.

    As far as the first its card takes in after that day, if not further: its
    saved rows, then the estimate's where they leave that first one open.  A
    saved row answers where it is dated by the last saved paycheck's end: one its
    owner dated later could follow an estimated payment, so both are read.

    Args:
        template: The definition, carrying card-payment settings.
        ctx: The read pass.
        past: The day, no earlier than the pass's.

    Returns:
        :meth:`~._card_payment.CardPayments.payment_rows` off the card's fold, with
        :meth:`~._card_estimate.CardEstimate.payments_to_come` after them, in no set
        order.
    """
    fold = assembled_fold(template.newest_to_account, ctx)
    saved = fold.card_payments.payment_rows(template.id, ctx.as_of)
    if any(
        row.held_from > past and row.dated_on <= ctx.calendar().horizon()
        for row in saved
    ):
        return saved
    return [*saved, *fold.card_estimate.payments_to_come(past)]


def statements_to_fall_due(
    card: Account, ctx: "BalanceContext",
) -> "list[StatementToFallDue]":
    """Return a card's statements still to fall due, each against the plan.

    What the card's page warns from (task#2681 and task#4119,
    ruling#4116, ruling#4117, ruling#4118 and ruling#4159): every statement falling due
    from the pass's day to the saved horizon, nearest first, with its balance,
    what is still to pay of it by its due date three ways, each the figure the
    card would work out for a payment dated that day, and what the true-ups
    since its balance was taken lowered the card by, added up
    (:class:`~._statements_due.TrueUpDrop`;
    :meth:`~._card_payment.CardPayments.statements_to_fall_due`).  Each
    names the first payment after its due date, saved or estimated
    (ruling#4546 and ruling#4556), the estimate read off the card's own fold
    (:meth:`~._card_estimate.CardEstimate.payments_after`, ruling#4547).
    What planning a payment toward one takes is :func:`statement_choices`'.

    **Only a revolving account has statements**, asked first, as every reader
    of a card's terms asks it: the terms rows outlive a re-type
    (:class:`~app.models.credit_card_params.CreditCardParams`), so an account
    re-typed from a card would otherwise list a card's statements.

    Args:
        card: The card.
        ctx: The read pass, whose day the first statement falls due on or after.

    Returns:
        The :class:`~._statements_due.StatementToFallDue` list, in due-date
        order; empty for a dormant card and for an account that is not a card.

    Raises:
        ForeignAccountError: The card belongs to another owner.
        BaselineMissingError: This pass has no baseline scenario: a card's
            balance is folded over one scenario's rows.
        AmountUnresolvable: Past the last saved paycheck, a definition on
            the card states no price for an occurrence its warning reads
            (:meth:`~._card_estimate.CardEstimate.payments_after`).
    """
    if not is_revolving(card):
        return []
    fold = assembled_fold(card, ctx)
    return fold.card_payments.statements_to_fall_due(
        ctx.as_of, fold.card_estimate.payments_after,
    )


def statement_closed_on(
    card: Account, ctx: "BalanceContext", closes: date,
) -> "StatementToFallDue":
    """Return the card's statement that closed on *closes*, asked of its own due date.

    What the card's page states of its latest statement, closed before the
    pass's day, until the next one has closed (ruling#5543, step#1035):
    :func:`statements_to_fall_due` lists a statement only until its due date,
    and only under the due date a payment that day pays, so this prices the
    one statement by its close, through the same body
    (:meth:`~._card_payment.CardPayments.statement_closed_on`), whether its
    due date has passed or not.

    Args:
        card: The card.
        ctx: The read pass.
        closes: One of the card's close dates.

    Returns:
        The :class:`~._statements_due.StatementToFallDue`.

    Raises:
        ValueError: *card* is not a revolving account: the terms rows outlive
            a re-type (:func:`statements_to_fall_due` asks it first too).
        ForeignAccountError: The card belongs to another owner.
        BaselineMissingError: This pass has no baseline scenario: a card's
            balance is folded over one scenario's rows.
        AmountUnresolvable: The card has no terms, so no statement; or see
            :func:`statements_to_fall_due`.
    """
    if not is_revolving(card):
        raise ValueError(
            f"Account {card.id} is not a credit card, so it has no statement "
            f"closing on {closes}."
        )
    fold = assembled_fold(card, ctx)
    return fold.card_payments.statement_closed_on(
        closes, ctx.as_of, fold.card_estimate.payments_after,
    )


def statement_choices(
    card: Account, ctx: "BalanceContext", statement: "StatementToFallDue",
) -> "StatementChoices":
    """Return what the owner can plan toward one of a card's statements.

    What the card's page offers beside a statement it warns of, and what the
    door plans from (task#4185, ruling#4195): each amount left to pay
    at what a one-time payment dated its due date must be for it to be paid in
    full by then, counting what the card's own payment then drops by
    (:meth:`~._card_payment.CardPayments.choices_toward`).  It takes the
    statement itself, which only :func:`statements_to_fall_due` makes, and
    only of a revolving account, so it is asked of a listed statement alone;
    from the same pass, so what is left of it is read once.

    Args:
        card: The card.
        ctx: The read pass *statement* was listed by.
        statement: The statement.

    Returns:
        The :class:`~._statements_due.StatementChoices`.

    Raises:
        ForeignAccountError: The card belongs to another owner.
        BaselineMissingError: This pass has no baseline scenario: a card's
            balance is folded over one scenario's rows.
    """
    return assembled_fold(card, ctx).card_payments.choices_toward(
        statement, ctx.as_of,
    )

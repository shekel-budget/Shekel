"""
Shekel Budget App -- Transfer Service: THE DATE A CARD KEEPS A PAYMENT ON

A payment into a card marked from the account that pays it -- ticked on that
account's reconcile panel, matched to its bank line, or pressed Paid -- says
when the money left THAT account, and nothing of when the card took it.  The
card dates the payment by the payment's own date (ruling#4823), so a card's side
with no day of its own keeps that date (**ruling#4906**, developer 2026-12-19),
and only a day a person types moves it.

**What it cost while the card's side copied the other side's day**
(task#4811; measured): $800 on the card Jan 3, $200 sent to it Jan 5, the card
trued up to $600 on Jan 6, the website already holding the $200.  Pressed Paid
on Jan 8, matched to checking's Jan 7 bank line, or ticked on checking's Jan 20
statement, the $200 was recorded after the true-up that held it, so the card
read $400 owed and its Jan 27 payment asked $400.

**Which balance a payment came after is stored, and read from then on**
(task#5093; :attr:`~app.models.transfer.Transfer.after_balance_id`).  Two days
cannot say it: a balance closes its own day, so $800 owed and typed Jan 17, and the
Jan 16 payoff marked paid that same day, read as already in the $800, and Jan 30
asked for the $800 a second time.  The plan knows the answer until the payment is
marked, so :func:`balance_it_came_after` writes it down in that act: the card's last
balance by the day the money left, where the plan had the payment outside it and its
dates alone would put it inside.  That is a payoff sent at the figure the card worked
out from the balance (ruling#4906's exception: "A payoff row you didn't type
over, when you trued up after its date: it still comes off the card on the day you
mark it"), and any payment dated after the balance and sent early, on its day.  Any
other payment dated by the balance could be either, so the person marking it paid is
asked and the key keeps the answer (ruling#5127, ruling#6698,
:mod:`._balance_question`); where nobody is asked, as for a bank line, its dates place
it.  *Until then the exception was decided again at every save, from who had written the
figure*, so correcting the amount put the payment back in.

This leaf READS those facts; the rule over the days is :mod:`._side_days`', which
stays pure.  Flask-isolated like the rest of the package, and it writes nothing.
"""

from dataclasses import dataclass
from datetime import date

from app.models.account import Account
from app.models.transfer import Transfer
from app.services.balance_at import card_books_open_on, tick_day_on_a_card
from app.services.cash_ledger import (
    AmountRule,
    CashAnchorFact,
    cash_anchor_facts,
    statement_coverage,
    transfer_amount_rule,
)
from app.services.payoff_row import is_payoff_row
from app.services.recurrence import cadence_of, follows_card_due_dates
from app.services.status_seam import Settlement
from app.services.transfer_legs import TransferLeg
from app.services.transfer_service._side_days import (
    CardDate,
    PairCardDates,
    PairDays,
)


def pair_card_dates(
    legs: "tuple[TransferLeg, TransferLeg]",
    accounts: "tuple[Account, Account]",
    after: CashAnchorFact | None,
) -> PairCardDates:
    """Return the date each side's card keeps this payment on, where the side is a card.

    Args:
        legs: The transfer's ``(expense, income)`` legs.
        accounts: The account each side is on once the act lands.  Passed beside
            the legs because an endpoint move asks before it assigns them.
        after: The last balance of the to-side's card the payment is not in, or
            ``None``.  A card takes payments and sends none, so the from-side has
            no such balance.

    Returns:
        Each side's :class:`~._side_days.CardDate`, ``None`` for a side on any
        other account.
    """
    expense, income = legs
    return PairCardDates(
        expense=_card_date(expense, accounts[0], None),
        income=_card_date(income, accounts[1], after),
    )


def _card_date(
    leg: TransferLeg, account: Account, after: CashAnchorFact | None,
) -> CardDate | None:
    """Return the date *account* keeps *leg*'s money on, or ``None`` off a card.

    Its own date is ``None`` for a payment with no date, and for one dated by the
    card's books' opening, which already holds it: the side then takes the other
    side's day, as on every other account.  The day itself is the one the card's
    own reconcile panel records (``balance_at.tick_day_on_a_card``).
    """
    opened_on = card_books_open_on(account)
    if opened_on is None:
        return None
    own = tick_day_on_a_card(leg, opened_on=opened_on)
    if after is None:
        return CardDate(own=own, after=None)
    return CardDate(
        own=own, after=after.observed_on.civil, held_on=_held_since(account, after, own),
    )


def _held_since(
    card: Account, after: CashAnchorFact, own: date | None,
) -> date | None:
    """Return the day of the first balance typed since *after* that holds a payment.

    Asked of the card's one clearing rule
    (:meth:`~app.services.cash_ledger.StatementCoverage.planned_anchor_holding`),
    the one the card's balances read for the payment once it is marked.

    Args:
        card: The card.
        after: The last balance the payment is not in.
        own: The payment's own date, or ``None``, which no balance holds it by.

    Returns:
        That balance's day, or ``None`` where none holds it.
    """
    if own is None:
        return None
    balances = statement_coverage(cash_anchor_facts(card.id))
    holder = balances.planned_anchor_holding(own, after.anchor_id)
    return None if holder is None else balances.day_of(holder).civil


def dated_from(transfer: Transfer) -> date:
    """Return the day *transfer* is planned for: its due date, else its paycheck's first.

    Args:
        transfer: The transfer.

    Returns:
        The day.
    """
    if transfer.due_date is None:
        return transfer.pay_period.start_date
    return transfer.due_date


def named_balance(transfer: Transfer) -> CashAnchorFact | None:
    """Return the balance *transfer* says its payment came after, or ``None``.

    Args:
        transfer: The transfer.

    Returns:
        The card's assertion its ``after_balance_id`` names.
    """
    if transfer.after_balance_id is None:
        return None
    return next(
        fact for fact in cash_anchor_facts(transfer.to_account_id)
        if fact.anchor_id == transfer.after_balance_id
    )


def balances_without_it(transfer: Transfer) -> frozenset[int]:
    """Return each balance of the card *transfer* says its payment is not in.

    The one its ``after_balance_id`` names and every one before it: money sent after Jan
    17's figure was read is not in Jan 10's either.

    Args:
        transfer: The transfer.

    Returns:
        The balances' ids, none where it names none.
    """
    if transfer.after_balance_id is None:
        return frozenset()
    ids = [fact.anchor_id for fact in cash_anchor_facts(transfer.to_account_id)]
    return frozenset(ids[:ids.index(transfer.after_balance_id) + 1])


@dataclass(frozen=True)
class DatedPayment:
    """An act that leaves a transfer settled, as :func:`balance_it_came_after` reads it.

    Attributes:
        transfer: The transfer, at its status before the act.
        settlement: What the act records, or ``None`` when it records no figure.
        by_date: Each side's day by the payment's dates alone.
        first_dated: Whether neither side holds a day yet: the payment is being
            marked paid, for the first time or again after a revert.
        said_on_card: Whether the act states a day for the card that is no bank
            line's: a person said its balance holds the payment, by answering Yes or
            by a tick on the card's own list.
    """

    transfer: Transfer
    settlement: Settlement | None
    by_date: PairDays
    first_dated: bool
    said_on_card: bool

    @property
    def left_on(self) -> date:
        """Return the day the money had left the paying account by.

        The day the card's own line says it was sent, where that line is what marks it
        paid; else the paying side's day.
        """
        return self.by_date.income.made_on or self.by_date.expense.day

    @property
    def in_balances_from(self) -> date:
        """Return the first day a balance typed for the card has the payment.

        The day the card's own line says it was sent: the card's website drops then, and
        the line posts later (ruling#6700, step#6768).  A payoff of the $1,000.00 typed
        for Jan 17, sent that day and posted Jan 18, would be in the $1,000.00 by that
        day alone, so it has to name the balance it came after.  Else the card side's
        day.
        """
        return self.by_date.income.made_on or self.by_date.income.day


def balance_it_came_after(payment: DatedPayment) -> CashAnchorFact | None:
    """Return the last balance typed for the card that *payment* is not in, or ``None``.

    What the act stores on the transfer (the module docstring).  Worked out as the
    payment is marked paid; where nothing says it came after a balance then, and at
    every later save, the transfer keeps what it says.  So a corrected amount and a
    bank line matched later move nothing, and a revert and a second Paid lose
    nothing.  What a person says in the act itself, an answer or a day, the transfer
    already holds by now (:func:`~._balance_question.balance_after_this_save`), so
    nothing is worked out where they said the balance holds it.

    ``None``, whatever the transfer says, for a close at ``$0.00``, which moved no
    money.

    Args:
        payment: The act.

    Returns:
        The assertion, or ``None``: off a card, and for a payment its dates place.
    """
    transfer = payment.transfer
    if card_books_open_on(transfer.to_account) is None:
        return None
    if payment.settlement is not None and payment.settlement.amount == 0:
        return None
    if payment.first_dated and not payment.said_on_card:
        latest = _last_by(transfer.to_account, payment.left_on)
        if (
            latest is not None
            and payment.in_balances_from <= latest.observed_on.civil
            and _planned_after(transfer, payment.settlement, latest)
        ):
            return latest
    return named_balance(transfer)


def _last_by(card: Account, day: date) -> CashAnchorFact | None:
    """Return the last balance typed for *card* dated *day* or before, or ``None``."""
    return next(
        (
            fact for fact in reversed(cash_anchor_facts(card.id))
            if fact.observed_on.civil <= day
        ),
        None,
    )


def _planned_after(
    transfer: Transfer, settlement: Settlement | None, balance: CashAnchorFact,
) -> bool:
    """Return whether the plan had *transfer*'s money still to leave after *balance*.

    True for one dated after it (:func:`dated_from`), and for a payoff sent by hand
    each payday (:func:`~app.services.payoff_row.is_payoff_row`) at the figure the
    card worked out from its last balance: not typed over on the row, which then owns
    its amount, and neither typed nor read off a bank line as it was marked
    (:attr:`~app.services.status_seam.Settlement.stated`).
    """
    if dated_from(transfer) > balance.observed_on.civil:
        return True
    return (
        transfer_amount_rule(transfer) is AmountRule.CARD_PAYMENT
        and is_payoff_row(transfer)
        and settlement is not None
        and not settlement.stated
    )


def repeats_on_due_dates(transfer: Transfer) -> bool:
    """Return whether *transfer*'s definition repeats on each statement's due date.

    Asked of the stored rule's unit through the one statement of which unit
    a card's terms date (``recurrence.follows_card_due_dates``).  A transfer
    with no rule -- a one-time transfer, or a cleared cadence's survivor --
    answers ``False``.

    Args:
        transfer: The transfer being written, its definition loaded or
            loadable.

    Returns:
        ``True`` for a transfer repeating on its card's due dates.

    Raises:
        RecurrenceResolutionError: When the stored rule names a unit this
            application does not model (``recurrence.cadence_of``).
    """
    if not transfer.recurs:
        return False
    return follows_card_due_dates(
        cadence_of(transfer.template.recurrence_rule).unit,
    )

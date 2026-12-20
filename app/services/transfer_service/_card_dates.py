"""
Shekel Budget App -- Transfer Service: THE DATE A CARD KEEPS A PAYMENT ON

A payment into a card marked from the account that pays it -- ticked on that
account's reconcile panel, matched to its bank line, or pressed Paid -- says
when the money left THAT account, and nothing of when the card took it.  The
card already counts the payment from the payment's own date (rulings plan#2963
and plan#4823), so a card's side with no day of its own keeps that date
(ruling **plan#4906**, developer 2026-12-19), and only a day a person types
moves it.

**What it cost while the card's side copied the other side's day** (task
plan#4811; measured): $800 on the card Jan 3, $200 sent to it Jan 5, the card
trued up to $600 on Jan 6, the website already holding the $200.  Pressed Paid
on Jan 8, matched to checking's Jan 7 bank line, or ticked on checking's Jan 20
statement, the $200 was recorded after the true-up that held it, so the card
read $400 owed and its Jan 27 payment asked $400.

**A payoff the card worked out after a true-up is the one exception**, in the
ruling's own words: "A payoff row you didn't type over, when you trued up after
its date: it still comes off the card on the day you mark it."  The card worked
that figure out FROM the true-up (``balance_at._card_payment``), so it is
money still to leave after it; dated before it, the true-up would swallow the
payment and the next payoff would ask for the same money again: $800 owed and
trued up Jan 17, the Jan 16 payoff pressed Paid Jan 18, and Jan 30 asks $800 a
second time.  A figure somebody stated, on the row or as it was marked, is money
the true-up held (ruling plan#2963, "A row you typed over behaves the same way"),
and a payment repeating on the card's due dates is one the card company takes on
the date (ruling plan#2889), so both keep their own date.

This leaf READS those facts; the rule over them is :mod:`._side_days`', which
stays pure.  Flask-isolated like the rest of the package, and it writes nothing.
"""

from datetime import date

from app.models.account import Account
from app.models.transfer import Transfer
from app.services.balance_at import card_books_open_on, tick_day_on_a_card
from app.services.cash_ledger import (
    AmountRule,
    cash_anchor_facts,
    transfer_amount_rule,
)
from app.services.payoff_row import is_payoff_row
from app.services.recurrence import cadence_of, follows_card_due_dates
from app.services.status_seam import Settlement, recorded_settlement
from app.services.transfer_legs import TransferLeg
from app.services.transfer_service._side_days import CardDate, PairCardDates


def pair_card_dates(
    legs: "tuple[TransferLeg, TransferLeg]",
    accounts: "tuple[Account, Account]",
    settlement: Settlement | None,
) -> PairCardDates:
    """Return the date each side's card keeps this payment on, where the side is a card.

    Args:
        legs: The transfer's ``(expense, income)`` legs.
        accounts: The account each side is on once the act lands.  Passed beside
            the legs because an endpoint move asks before it assigns them.
        settlement: What the act records, or ``None`` when it records no figure:
            the transfer then keeps the one it stores.

    Returns:
        Each side's :class:`~._side_days.CardDate`, ``None`` for a side on any
        other account.
    """
    expense, income = (
        _card_date(leg, account, settlement)
        for leg, account in zip(legs, accounts)
    )
    return PairCardDates(expense=expense, income=income)


def _card_date(
    leg: TransferLeg, account: Account, settlement: Settlement | None,
) -> CardDate | None:
    """Return the date *account* keeps *leg*'s money on, or ``None`` where it has none.

    ``None`` off a card, for a payment with no date, and for one dated by the
    card's books' opening, which already holds it: the side then takes the other
    side's day, as on every other account.  The day itself is the one the card's
    own reconcile panel records (``balance_at.tick_day_on_a_card``).
    """
    opened_on = card_books_open_on(account)
    if opened_on is None:
        return None
    own = tick_day_on_a_card(leg, opened_on=opened_on)
    if own is None:
        return None
    return CardDate(
        own=own,
        restated_on=(
            _first_stated_on_or_after(account, own)
            if _is_an_unstated_payoff(leg.transfer, settlement) else None
        ),
    )


def _is_an_unstated_payoff(
    transfer: Transfer, settlement: Settlement | None,
) -> bool:
    """Return whether *transfer* is a payoff booked at the figure the card worked out.

    The card's worked-out payment sent by hand each payday
    (:func:`~app.services.payoff_row.is_payoff_row`), its figure stated by
    nobody: not typed over on the row (the row then owns its amount), and neither
    typed nor read off a bank line as it was marked
    (:attr:`~app.services.status_seam.Settlement.stated`).
    """
    if transfer_amount_rule(transfer) is not AmountRule.CARD_PAYMENT:
        return False
    if not is_payoff_row(transfer):
        return False
    record = settlement if settlement is not None else recorded_settlement(transfer)
    return record is None or not record.stated


def _first_stated_on_or_after(card: Account, day: date) -> "date | None":
    """Return the first day from *day* on that *card*'s balance was stated for.

    A true-up closes its own day, so one dated *day* holds money dated *day*.

    Args:
        card: The card.
        day: The payment's own date.

    Returns:
        That day, or ``None`` with no true-up from *day* on.
    """
    return next(
        (
            fact.observed_on for fact in cash_anchor_facts(card.id)
            if fact.observed_on >= day
        ),
        None,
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

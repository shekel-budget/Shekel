"""
Shekel Budget App -- Transaction Service: the day money put on a CARD is dated

**One function says the day, and Credit and Paid both read it**
(task#3234, ruling#3225).  On a card the date decides the statement, the
due date and the interest (ruling#2910), and a dated bill on the card
counts from its date, marked or not (ruling#2926), so marking it must
not move it.  :func:`credit_day` is the day: the row's own date, or today
while that date is still ahead.  Credit puts a row on the card on it
(``._credit.mark_as_credit``), and a settle naming no day whose payment lands
on a card records it too (:func:`settle_day_on_a_card`, asked by the settle
verb, ``._settle._settle``), so Paid on a bill that lives on the card, with
its card picked, dates it as Credit would.  The example: an $800 bill dated
Jan 3 on a Visa closing the 5th, pressed Paid on Jan 6, is on the statement
due Jan 27, where today's date put it on the one due Feb 27.

It is a leaf of its own because both of its readers need it and one imports
the other: ``._credit`` enters the settle verb (``._settle.settle_onto_card``),
so the verb cannot reach a day that lived in ``._credit`` (rule 14: where a
layer puts the shared leaf out of reach, move the leaf).

**And why a row can't be dated by its card's opening** (finding#3037), for the
popover that dates one (:func:`kept_out_of_the_opening`) and the forms that add one
(:func:`reject_a_new_row_the_opening_holds`): the card would count the row nowhere,
and Paid would then be refused.

Architecture: no Flask imports; reads the row and the account its payment lands
on; writes nothing.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date

from app.enums import SettledDayBasisEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.account_projection import is_revolving
from app.services.balance_at import OwnDay, card_books_open_on, own_day_on_a_card
from app.services.settle_day import SettleDay
from app.services.status_seam import booked_tender_id
from app.utils.books_boundary import first_movement_day
from app.utils.dates import display_today


def credit_day(txn: Transaction) -> date:
    """Return the day money *txn* puts on a card is dated: by Credit, or Paid onto the card.

    The row's own date, because the date decides the statement, the due date
    and the interest (ruling#2910), and the owner presses Credit after
    the purchase: 20 of the 21 Credit rows on the 2026-11-04 production dump
    were pressed 4 to 22 days after their date.  A date that has not come is
    today, because a settle day cannot be in the future (ruling R-EJ; S10 of
    the trace).  A settle whose payment lands on a card reads it too
    (:func:`settle_day_on_a_card`, ruling#3225), and the popover shows it in
    its "Money moved on" box (task#3056).

    Args:
        txn: The row whose money is about to go on the card.

    Returns:
        The civil day.
    """
    return min(txn.due_date, display_today())


def credit_settle_day(txn: Transaction) -> SettleDay:
    """Return the :class:`~app.services.settle_day.SettleDay` money *txn* puts on a card records.

    :func:`credit_day` on the ``entered`` basis: the press is the owner's
    statement that the money went on the card.  The one producer of the pair
    for its two readers, a Credit press naming no day
    (``._credit.mark_as_credit``) and a settle naming none whose payment
    lands on a card (:func:`settle_day_on_a_card`).

    Args:
        txn: The row whose money is about to go on the card.

    Returns:
        The day and its basis.
    """
    return SettleDay(day=credit_day(txn), basis=SettledDayBasisEnum.ENTERED)


def settle_day_on_a_card(txn: Transaction, tender: int | None) -> SettleDay | None:
    """Return the day a settle naming none records where *txn*'s payment lands on a card.

    **Paid on a bill that lives on the card dates it like Credit**
    (task#3234, ruling#3225): with its card picked, or picked by default,
    the payment is a charge on the card, so it takes :func:`credit_settle_day`.
    Every Paid door reaches the settle verb naming no day -- the popover's
    Paid, the cell's check (which the keyboard and the palette click), the
    phone's Mark Paid, the Status dropdown, the companion page -- so the verb
    asks this once for all of them; the doors that state a day of their own
    (the reconcile tick, the statement matcher) never reach it.  With a cash
    account picked the payment leaves that account, and the seam's own rule
    stands (``status_seam.apply_status_change``: the owner's today), as for
    any row paid from checking.

    **Not an envelope's** (the review of task#3234): a row tracking its
    purchases settles here only while it holds none, booking its unspent
    budget, which has no date of its own on a card (``balance_at._cash_plan.
    _own_date`` answers ``None`` and the fold lands it by ruling R-G).  Dated
    by its due date, a $200.00 envelope dated Jan 2 on a Visa trued up to
    $0.00 on Jan 2 would be absorbed into that true-up and vanish from the
    card; it keeps the seam's today.  Credit refuses such a row outright.

    **Money coming in takes it too**, decided under R-BAL207 (an edge of a
    path not yet released): a refund living on the card counts there from
    its date whatever its kind (``balance_at._cash_plan``), so a mark dated
    today would move a $25.00 refund dated Jan 3 off the Jan 5 statement as
    it moved the bill; one planned on checking and Received into the card
    (ruling#3310) takes the same day, as Credit dates a bill it moves
    onto the card.

    The account the payment lands on is the one the seam books it on
    (``status_seam.booked_tender_id``: the tender the door named, already
    gated, else the row's own).  The day is
    bounded as Credit's is: not in the future (:func:`credit_day`), and not
    on or before the card's books open (``settle_day_writer.record_settle_day``,
    which refuses it in words: such a bill is inside the card's opening
    balance already).

    Args:
        txn: The row about to settle, entering the settled band, whose figure
            is its own (not its purchases', whose record writes no payment).
        tender: The account the door named and the verb admitted, or ``None``
            for the seam's default.

    Returns:
        The :class:`~app.services.settle_day.SettleDay` when the payment
        lands on a credit card and the row is not an envelope; ``None``
        otherwise, which leaves the seam's rule in force.

    Raises:
        ValueError: From ``status_seam.booked_tender_id``, on a row holding
            two covering movements.
    """
    if txn.tracks_purchases:
        return None
    if not is_revolving(db.session.get(Account, booked_tender_id(txn, tender))):
        return None
    return credit_settle_day(txn)


def past_the_opening(txn: Transaction, card: Account, *, act: str) -> str:
    """Return what an act dating *txn*'s money inside *card*'s opening balance can do instead.

    The card company leaves a pending charge out of the balance it shows, so the
    opening typed may not hold one bought by then (ruling#5060 and
    ruling#5061), and only the owner knows.  Dated the day after, it counts on top
    until it is ticked.  The act names that day itself, because the day it had
    is the one just refused, and on the opening day it waits for tomorrow, as a
    bill moved onto the card that day does (ruling#4879): money cannot have
    moved on a day that has not come (ruling **R-EJ**).

    Said by the two acts that put a payment on a card: a Credit press
    (``._credit.mark_as_credit``) and a "Paid from" correction
    (``._door._correction_for_status``).

    Args:
        txn: The row whose money goes on the card.
        card: The card it goes on.
        act: What the owner does again, in the words before the day.

    Returns:
        The refusal's last sentence.
    """
    first_day = first_movement_day(card_books_open_on(card))
    tomorrow = " tomorrow" if display_today() < first_day else ""
    return (
        f"If that balance left {txn.name} out, {act}{tomorrow} with "
        f'{first_day.isoformat()} or later under "Money moved on".'
    )


def _day_its_card_counts(txn: Transaction) -> OwnDay | None:
    """Return the day the card *txn* lives on counts it from, or ``None`` for no such day.

    The fold's own answer (``balance_at.own_day_on_a_card``), so what a door refuses
    is exactly what the balance would leave out.

    Args:
        txn: The row, on the account its ``account_id`` names now.

    Returns:
        The :class:`~app.services.balance_at.OwnDay`; ``None`` for a row on any other
        account and for an envelope, whose date no card counts from.
    """
    opened_on = card_books_open_on(db.session.get(Account, txn.account_id))
    return None if opened_on is None else own_day_on_a_card(txn, opened_on)


@contextmanager
def kept_out_of_the_opening(txn: Transaction) -> Iterator[None]:
    """Run a save's writes to *txn*, refusing a day its card's opening balance holds.

    A card counts a bill from its date and opens holding everything dated by the close
    of its opening day, so a bill dated by then is counted nowhere: the payoff drops it
    and checking reads too high.  ruling#4879 says that balance already includes it,
    and refuses moving a bill onto the card that day; this is the same answer for a bill
    dated there by hand.

    **It asks about the opening and never a later typed balance**: a bill dated by one
    of those is inside it on purpose (ruling#2926).  **Only of a save that changed the
    day**: a row an opening later passed over can still have its notes edited, or be
    cancelled and set back.

    **Whatever the save makes of the row** (step#4601's Decision): cancelled or paid
    beside the date, it is one press from unpaid on that day, and an undo can't be the
    one refused, since a paid row's date is locked until then.  A payment's own day is
    graded apart (``settle_day_writer.record_settle_day``).

    Args:
        txn: The row, before the save's first write to it.

    Yields:
        Nothing; the day is read again as the block leaves the row, not yet committed.

    Raises:
        ValidationError: Where the card's opening holds the day the save gave the row.
    """
    before = _day_its_card_counts(txn)
    yield
    now = _day_its_card_counts(txn)
    if now is None or now.moves or now == before:
        return
    opened_on = card_books_open_on(db.session.get(Account, txn.account_id))
    raise _held_by_the_opening(
        txn, f"date it {first_movement_day(opened_on):%b %-d, %Y} or later",
    )


def reject_a_new_row_the_opening_holds(txn: Transaction) -> None:
    """Refuse a row added to a card where the card's opening balance holds its day.

    :func:`kept_out_of_the_opening`'s answer for a row a form adds.  Neither form offers
    a date: a row on a card is due the day it is added (ruling#2965), so only one added
    the day the card is opened is refused, and it is told to come back tomorrow.

    Args:
        txn: The row as the save adds it, not yet committed.

    Raises:
        ValidationError: Where the card's opening holds the day it was given.
    """
    now = _day_its_card_counts(txn)
    if now is not None and not now.moves:
        raise _held_by_the_opening(txn, "add it tomorrow")


def _held_by_the_opening(txn: Transaction, way_out: str) -> ValidationError:
    """Return the refusal of a day *txn*'s card opened holding.

    Args:
        txn: The row, on a card.
        way_out: What its owner does if the balance typed left it out.

    Returns:
        The refusal, for its caller to raise.
    """
    card = db.session.get(Account, txn.account_id)
    return ValidationError(
        f"Nothing was saved. The balance you typed for {card.name} for "
        f"{card_books_open_on(card):%b %-d, %Y} already includes anything dated by "
        f"then. If it left {txn.name} out, {way_out}."
    )

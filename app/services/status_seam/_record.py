"""
Shekel Budget App -- Status Seam: the settlement RECORD

WHAT a settle records -- the figure that moved, who wrote it, and the reads
over it -- as a value type plus the three questions asked about one.  The
STATUS mechanics that write it are :mod:`._seam`'s; the invariants that refuse
a malformed one are :mod:`._refusals`'.

Split out of the single ``status_seam`` module at plan step **X-au-c3**, on the
ground ``transfer_service`` and ``cash_ledger`` were split on before it: the
module reached the 1000-line ceiling, and the split is BY RESPONSIBILITY rather
than by line count.  The record is a different subject from the status: a status
says where a row IS and a record says what its money DID.

**The act that records a settle knows whether somebody STATED its figure**
(:attr:`Settlement.stated`), and nothing stores it (step#7254): the one thing that asks is
that act itself.

**The record's third fact is the TENDER since plan step ``credit_card:CC-5-3``**
(rulings **R-CC15**, **R-CC42**): the account the payment books on,
a write-side field of :class:`Settlement` (:func:`booked_tender_id`) and, on a read, the
payment's own account (:func:`tender_account_id_of`).

**A bill can be paid in several payments** (step#6239), and each is corrected or taken back by
itself, so what is asked of a paid row's record is asked of one of them: :func:`payment_meant`
says which.

**Its fourth is the CARRY since plan step ``balance:X-ax``**
(**ruling#3973**): the row an envelope's unspent budget rolled into, a write-side
field the seam puts on the row as its link (``Transaction.rolled_into``).

**The record is read off a PARENT** (**ruling#1983**, "price the
parent, draw the side"): a plan row's off its payment, a
transfer's off what moved for it, both through :func:`recorded_settlement`,
the one branch on the parent's table.  A transfer leg asks its
``transfer_legs.parent_of``.

Pure: reads what is recorded for a row or a transfer, through the one reader of money that
moved, and constructs values.  No query of its own, no session, no mutation, no Flask.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Optional

from app.enums import SettledDayBasisEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.account_projection import is_revolving
from app.services.money_moved import Share, movement_figure_for, payments_of
from app.services.settle_day import (
    SettleDay,
    settle_day_of,
)
from app.utils.balance_predicates import is_done, settled_status_ids

if TYPE_CHECKING:
    from app.services.transfer_legs import PlanParent


@dataclass(frozen=True)
class Settlement:
    """WHAT a settle records: the figure that moved, whether it was told, the tender, the carry.

    The value a settle door hands the seam (:func:`apply_status_change` for a
    row, the Transfer arm's ``_side.sync_side_records`` for a transfer) so the
    whole record -- the day and the figure -- is written in ONE act
    (plan step **X-au-c3**).

    **The constructor is where the record's invariants are enforced**, and
    that placement is the point: a rule that cannot be a constraint should be
    a CONSTRUCTOR invariant rather than prose -- a settle door cannot build a
    malformed record to hand over, so no door can write one.  Three rules
    live here.  A record with no figure is the one whose purchases state it, an
    envelope's or a close of nothing, so nobody stated one for it and it names no
    account.  **A figure below zero is a bank line's alone** -- a settle verb takes a
    MAGNITUDE, and every form field that feeds one validates it non-negative, but
    money back under a bill's name is a payment below zero, which its line says moved
    (a Decision on step#6532).  For a row this is
    the one home of that rule: the share's own CHECK is ``amount <> 0``, because a
    merchant credit is a negative PURCHASE (ruling ``bank_import:R-II``).  And only a
    record whose purchases state the figure may carry one on.

    **The TENDER is the record's third fact** (plan step ``credit_card:CC-5-3``,
    rulings **R-CC15** and **R-CC42**): the account the money moved through,
    written as the payment's own account -- the card, for a
    bill the owner charged; the row's own account for every settle through
    ``CC-5-2``.  It is a WRITE-side field: ``None`` means the door named no
    tender and the seam books a new payment on its one default, the row's own
    account (:func:`booked_tender_id`).  A record READ back (:func:`recorded_settlement`) leaves it
    ``None``, because a read carries no instruction.  No transfer
    door names a tender: each side books on its end of the transfer
    (:mod:`._side`).

    **The CARRY is the record's fourth fact** (plan step ``balance:X-ax``,
    **ruling#3973** and **ruling#3976**): the row Carry Forward Unpaid
    rolled this envelope's unspent budget into.  It is stated in the act that
    closes the envelope because that act is what divides the budget, and the
    seam writes it beside the settle day it depends on
    (``fk_transactions_closed_is_settled``).  Like the tender it is a WRITE-side
    field: ``None`` writes no link
    and clears none, and a record READ back leaves it ``None``.  What clears
    the link is the REVERT, which carries no record: the seam drops it with
    the settle day (**ruling#3977**).

    **Its fifth says that it is ANOTHER payment** (step#8039): the bank took a bill in two
    charges, and the second is found once the bill is Paid.  A figure beside a paid row is
    otherwise a correction of a payment it holds, so the act says which it means.

    Attributes:
        amount: What moved.  ``None`` exactly when the row's own purchases
            state the figure -- an envelope closed from them, or a
            close of nothing (ruling **R-BAL82**) -- where a stored copy
            would need a reconciler.  Below zero only where a bank line says so.
        stated: Whether somebody told the act this figure, a person or the bank's line,
            rather than the settle pricing the plan itself.  A card asks it of the payment
            the act records (``transfer_service._card_dates``: an amount somebody stated is
            the real payment, never the app's payoff figure).  Not stored, so a record read
            back does not say it.
        account_id: The TENDER -- the ``budget.accounts.id`` the
            payment books on -- when the door named one, already gated
            against the row's owner: "Paid from"'s list for Paid
            (``movement_account.admitted_payment_account_id``), the card for
            Credit (``movement_account.the_card``); ``None``
            for the seam's default.  Never set on a record with no figure,
            which books no payment anywhere.
        rolled_into: The ROW this envelope's unspent budget rolled into, or
            ``None`` when the settle carried nothing.  The row rather than its
            id, because a carry may have created it moments ago and not
            flushed it, and because only the relationship puts the link on
            the target's loaded ``carried_from``.  Set only on a
            record with no figure.
        further: Whether this is a payment beside the ones a paid row holds, which stays
            paid and keeps the day it was closed, if it says one.  ``False`` corrects one of
            them.  A row settling now, and one that stays open, record a new payment either
            way.  Set only on a record of some money.
        by_a_line: Whether the record is of a row made for one bank line, whose figure is
            the line's own: money back is below zero.
    """

    amount: Optional[Decimal]
    stated: bool = False
    account_id: Optional[int] = None
    rolled_into: Optional[Transaction] = None
    further: bool = False
    by_a_line: bool = False

    def __post_init__(self) -> None:
        """Refuse a record whose figure, tender, carry and kind contradict each other.

        Raises:
            ValueError: When a figure is below zero, somebody is said to have stated a
                figure there is none of, a tender is on a record that
                books no payment, a carry is on a record that states a
                figure, or a further payment is of nothing.  A programming error at the call site
                rather than a user error, so it is not a ``ValidationError``:
                no form can express any of them (every ``settled_amount``
                field validates non-negative; the settle verb's purchases
                branch ignores a tender as it ignores a figure, and the
                edit door refuses one on such a row; only carry-forward
                names a row to roll into).
        """
        if self.amount is not None and self.amount < 0 and not self.by_a_line:
            raise ValueError(
                f"A settlement cannot record a negative figure ({self.amount}): "
                "a settle verb takes a magnitude, and the direction is the "
                "row's own (its transaction type).  A refund is a negative "
                "PURCHASE against the row, or the payment of a row made for its "
                "bank line (by_a_line)."
            )
        if self.amount is None and self.stated:
            raise ValueError(
                "A settlement with no figure is stated by the row's own purchases, "
                "so nobody told the settle one. Pass stated=False with amount=None."
            )
        if self.amount is None and self.account_id is not None:
            raise ValueError(
                "A settlement with no figure books no payment, so it "
                f"names no tender: account {self.account_id} here would have "
                "nothing to book on. Each purchase carries its own account."
            )
        if self.amount is not None and self.rolled_into is not None:
            raise ValueError(
                f"A settlement stating the figure {self.amount} carries "
                "nothing forward: a carry divides an envelope's budget at what "
                "its purchases came to, so only a record with no figure "
                "names a row its unspent budget rolled into."
            )
        if self.further and (self.amount is None or self.amount == 0):
            raise ValueError(
                f"A further payment is of some money, not {self.amount}: one of nothing "
                "would be no payment beside the others."
            )

    @classmethod
    def from_settle(
        cls,
        booked: Decimal,
        correction: Optional[Decimal],
        tender: Optional[int] = None,
    ) -> "Settlement":
        """Return the record a settle makes: the figure somebody stated, else the app's own.

        **A stated figure beats the app's, and the rule is stated ONCE here**
        because both settle verbs make the same choice -- the transaction's
        (``transaction_service._settle.settle_transaction``) and the transfer's
        (``transfer_service._settle.settle``).  Two spellings of one money rule
        is this arc's own root cause 1.  A figure somebody read off a statement is a
        FACT; what the app resolved is an inference, however good.

        *correction* is already the ECHO rule's answer: a submitted figure equal
        to what the row would book anyway is not a correction, and both callers
        resolve that through their own echo predicate before they
        get here (finding **N-231**).  So a ``None`` here means "nobody stated
        a different number", not "nobody stated one".

        **Nothing an earlier settle recorded is read** (step#6229): a row out
        of the settled band holds no payment, so a settle prices from the plan
        or records what is stated now.  A revert kept the figure and this
        honoured it from plan step X-au-c3 until then.

        Args:
            booked: What the app resolved this row to be worth at the moment of
                the settle.
            correction: The figure a door stated, when it
                differs from *booked*; ``None`` otherwise.
            tender: The account the door named for the payment,
                already gated (plan step ``credit_card:CC-5-3``), or ``None``
                for the seam's default.

        Returns:
            A record of the stated figure, else of *booked*; each carrying *tender*.
        """
        if correction is not None:
            return cls(amount=correction, stated=True, account_id=tender)
        return cls(amount=booked, account_id=tender)


def payment_meant(row: Transaction, named: Optional[int] = None) -> Optional[Share]:
    """Return which payment of *row* an act is about: the one it names, else its only one.

    A $120.00 bill paid $70.00 and then $50.00 holds two (step#6239).  Correcting or undoing
    one says which, and an act that does not is refused, since either would be a guess.  A page
    drawn while the bill held one payment names none, and means that one.

    **A row that names the day it was closed was finished by no payment**: an envelope closed on
    its purchases, or a bill with nothing left to pay.  An act that names no payment is then about
    the closing, and what the row holds stays.  Nor is an open row finished by what it holds.

    Args:
        row: The transaction, what moved for it loaded or loadable.
        named: The payment the act names (``money_moved.Side.id``), or ``None``.

    Returns:
        The payment; ``None`` where the act is about none.

    Raises:
        ValidationError: When *named* is no payment of *row*, or it is ``None`` and *row* was
            paid in several.  A 400.
    """
    payments = payments_of(row)
    if named is not None:
        meant = next((one for one in payments if one.side.id == named), None)
        if meant is None:
            raise ValidationError(
                f"{row.name} no longer holds that payment. Reload the page; nothing was "
                "changed."
            )
        return meant
    if row.status_id not in settled_status_ids() or row.closed_on is not None:
        return None
    if len(payments) > 1:
        raise which_payment_refusal(row)
    return payments[0] if payments else None


def payment_corrected(row: Transaction, named: Optional[int] = None) -> Optional[Share]:
    """Return which payment of *row* a figure or an account is stated for.

    :func:`payment_meant`, but that a figure is always one payment's.  So on a row that says the
    day it was closed and holds payments beside it, one that names none is refused, where a day
    would be the closing's.

    Args:
        row: As :func:`payment_meant` takes it.
        named: As :func:`payment_meant` takes it.

    Returns:
        The payment; ``None`` for a row holding none, whose first one the figure is.

    Raises:
        ValidationError: As :func:`payment_meant`, and where the row holds payments and none of
            them is meant.  A 400.
    """
    meant = payment_meant(row, named)
    if meant is None and row.payments:
        raise which_payment_refusal(row)
    return meant


def which_payment_refusal(row: Transaction) -> ValidationError:
    """Return the refusal of an act on one payment of *row* that does not say which.

    Args:
        row: A row holding several, or one closed on a day of its own beside those it holds.
    """
    several = len(row.payments)
    made = "deposit" if row.is_income else "payment"
    return ValidationError(
        f"{row.name} holds {several} {made}{'' if several == 1 else 's'}. Open it and pick "
        "the one to change; nothing was changed."
    )


def recorded_settlement(
    parent: "PlanParent", payment_id: Optional[int] = None,
) -> Optional[Settlement]:
    """Return the settlement *parent* already records, or ``None`` if it has none.

    The read half of the record, for ``transaction_service._door``'s correction, which
    compares a figure with it and re-points it whole.

    Three answers for a plan row, total over what one can hold:

    * the payment the act is about (:func:`payment_meant`) -- its own figure, by its bank line
      where one is matched, and never the row's total: a bill paid in part and made an
      envelope since can hold purchases as well;
    * none, and the row is SETTLED -- ``Settlement(None)``: the row's
      purchases ARE its record (or a close of nothing, ruling **R-BAL82**);
    * none, and the row is not settled -- ``None``: nothing finished it.

    And two for a transfer: what moved for it, ``0.00`` for a close of nothing (ruling
    **R-BAL365**), and ``None`` for one not settled.

    Args:
        parent: The plan row or the transfer to read, what moved for it loaded or
            loadable.
        payment_id: The payment the act names, for a row that can hold several.

    Returns:
        The recorded :class:`Settlement`, or ``None``.

    Raises:
        ValidationError: From :func:`payment_meant`.
    """
    if isinstance(parent, Transfer):
        moved = parent.settled_figure
        return None if moved is None else Settlement(moved)
    payment = payment_meant(parent, payment_id)
    if payment is not None:
        figure = movement_figure_for(parent, payment.amount)
        # Only a bank line records one below zero, and it may be read back with its match gone.
        return Settlement(figure, by_a_line=figure < 0)
    if parent.status_id in settled_status_ids():
        return Settlement(None)
    return None


def day_on_record(row: Transaction) -> Optional[SettleDay]:
    """Return the day *row* was settled on and how it is known, or ``None`` while it is open.

    **The one answer for "what day is this paid item's"**, whichever kind it is: the day it was
    closed, where no payment finished it (an envelope closed from its purchases, or anything
    closed with nothing left to pay), else the day its last payment moved, which is the day it
    was paid in full.  The popover's day box shows it, and a save compares what the box posted
    with it, so an untouched box is read as untouched.

    **A closed day is known as ENTERED**, the owner's own word: no bank line and no balance
    shows a plan being closed (step#6236).

    Args:
        row: The transaction, what moved for it loaded or loadable.

    Returns:
        The day the row was closed, else its last payment's own day, else ``None``: an open
        bill has no such day, whatever was paid toward it.
    """
    if row.status_id not in settled_status_ids():
        return None
    if row.closed_on is not None:
        return SettleDay(row.closed_on, SettledDayBasisEnum.ENTERED)
    return settle_day_of(payments_of(row)[-1].side.bank_day)


def closed_at_one_amount(row: Transaction) -> bool:
    """Return whether closed *row* says what it cost by an amount, with no purchase listed.

    What closing an envelope nobody listed anything in leaves: Gas, closed at the ``$80.00``
    it was planned at.  Its first purchase takes that amount's place
    (:func:`~._payment.give_way_to_purchases`), but where a bank line is matched to it.  So a
    bank line is added to no such envelope: undoing its match would leave the envelope closed
    at nothing (``statement_match._destinations``).

    Asked of a row that takes purchases.  A paid bill answers the same, and takes none.

    Args:
        row: The transaction, what moved for it loaded or loadable.

    Returns:
        ``True`` for a settled row holding a payment and no purchase, or several payments, as
        one that was a bill paid in parts does.
    """
    return (
        row.status_id in settled_status_ids()
        and bool(row.payments) and not row.purchases
    )


def _account_paid_from(row: Transaction) -> Optional[int]:
    """Return the account every payment of paid *row* moved on, or ``None``.

    None for a row holding no payment, and for one paid from two accounts, $70.00 from Checking
    and $50.00 on the Visa: that is a fact about each payment, and none about the row.

    Args:
        row: The transaction, what moved for it loaded or loadable.
    """
    if row.status_id not in settled_status_ids():
        return None
    accounts = {share.event.sides[0].account_id for share in row.payments}
    return accounts.pop() if len(accounts) == 1 else None


def tender_account_id_of(row: Transaction) -> int:
    """Return the account *row* says it is paid from, which "Paid from" opens on.

    **A paid row answers the account it was paid from and every other row its own**
    -- where it is EXPECTED to be paid from (ruling **R-CC16**).  Undoing a payment takes
    where it moved away with it (ruling#2030), so a bill planned on Savings,
    paid from Checking and then undone is on Savings again.  One paid from two accounts answers
    its own: each payment's account is read and changed on that payment.

    **An untouched picker names nothing**: what it posts equals this, and the door drops it
    as an ECHO (``_seam.tender_for_status``).  So what an open row's picker shows is what its
    next payment is booked on where no other is named (:func:`booked_tender_id`): its own
    account in both.

    Args:
        row: The transaction about to settle, be corrected or be drawn.

    Returns:
        A ``budget.accounts.id``: the one its payments moved on, else the row's own.
    """
    paid_from = _account_paid_from(row)
    return row.account_id if paid_from is None else paid_from


def booked_tender_id(row: Transaction, named: Optional[int]) -> int:
    """Return the account a NEW payment of *row* is booked on: the one named, else its own.

    **The one spelling of "where does this settle's money land"** (
    task#3234), asked by the seam's writer (``_payment._record``, with
    its :class:`Settlement`'s ``account_id``) and by the settle verb's card
    day (``transaction_service._card_day.settle_day_on_a_card``, with the
    tender its door named), so the day a payment is dated by and the account
    it is booked on cannot be read off two different accounts.

    **It reads nothing the row was paid before** (step#6239): $70.00 of a $120.00 bill on
    Checking paid from Savings leaves $50.00 to come out of Checking, so that is where the rest
    is booked.  The seam asks once the row is Paid, when :func:`tender_account_id_of` answers
    where the first part came from.

    Args:
        row: The transaction a payment of is about to be recorded.
        named: The tender a door named, already gated, or ``None``.

    Returns:
        *named* when it is not ``None``, else the row's own account.
    """
    return row.account_id if named is None else named


def card_paid_on(row: Transaction) -> Optional[Account]:
    """Return the credit card *row* is Paid on, or ``None``.

    **What Credit IS since task#2929** (ruling#2887,
    ruling#2888): a row put on the card is stored as Paid with its payment
    on the card, and drawn as Credit
    (``grid_view_service.drawn_status``), so the payment's account is the
    fact's one home and this asks it there.  One paid partly on the card and partly
    from checking is Paid and not Credit (step#6239): each payment says where it moved.
    The analytics calendar draws
    the row on the day this card counts it from, whatever account it is filed
    on (``calendar_items._drawn_days``, task#5095); a Credit press naming
    another card or day is refused by it (``transaction_service._credit``);
    and :func:`settled_on_a_card` asks whether there is one.

    **Paid, not the settled band** (task#3054).  Credit is an
    expense's (the press refuses income), and Paid is the one settled status
    an expense takes (``transaction_service.settled_status_id``), so a refund
    Received onto the card is Received and is not drawn as Credit.  Read
    through the band, it was.

    **The account is found by its id**, which is all a payment names: a payment
    the seam has written and not yet saved has no account object to read, and a
    settle and a revert in one transaction once raised here for reading it.

    Args:
        row: The transaction, what moved for it loaded or loadable.

    Returns:
        The revolving :class:`~app.models.account.Account` every payment of it is on
        when *row* is Paid, else ``None``.
    """
    paid_from = _account_paid_from(row) if is_done(row) else None
    if paid_from is None:
        return None
    account = db.session.get(Account, paid_from)
    return account if is_revolving(account) else None


def settled_on_a_card(row: Transaction) -> bool:
    """Return whether *row* is Paid with its money moved on a credit card.

    :func:`card_paid_on` as a yes or no: what draws a row Credit
    (``grid_view_service.drawn_status``), Credit being no status a row holds
    (ruling#5810); what tells a Credit press it was already made
    (``transaction_service._credit``); and what words the refusal of a Status
    pick such a row cannot take (``transaction_service
    .verify_requested_status``).

    Args:
        row: The transaction, what moved for it loaded or loadable.

    Returns:
        ``True`` when *row* is Paid and every payment of it is on one revolving account.
    """
    return card_paid_on(row) is not None


def card_it_is_on(payment: Share) -> Optional[Account]:
    """Return the credit card *payment* moved on, or ``None``.

    :func:`card_paid_on` asked of one payment, open bill or paid.

    Args:
        payment: A row's payment.
    """
    account = db.session.get(Account, payment.side.account_id)
    return account if is_revolving(account) else None


def card_put_on(row: Transaction, payment: Share) -> Optional[Account]:
    """Return the card *payment* of *row* went on from another account, or ``None``.

    What taking it back logs, why it cannot be corrected to ``$0.00``, and whether its undo
    leaves the card without it: a bill that lives on the card is its again.  An expense's
    alone, as Credit is: a refund received onto a card was never put there.

    Args:
        row: The transaction.
        payment: One of its payments.
    """
    if row.is_income or payment.side.account_id == row.account_id:
        return None
    return card_it_is_on(payment)


def correction_record(
    recorded: Optional[Decimal], submitted: Decimal,
) -> Optional[Settlement]:
    """Return the record a stated CORRECTION makes, or ``None`` for an echo.

    **The Actual box's rule, stated once for both tables** (developer ruling,
    2026-08-17): the estimate and the actual are two different facts about a
    row, so they get two boxes, and editing the actual states what the bank
    really took.  ``transaction_service._door`` asks it with a plain row's
    record and ``transfer_service._update`` with what moved for a transfer; a second
    spelling of the echo comparison is how the two tables would come to disagree about
    what counts as a correction.  It takes the RECORDED FIGURE rather than the row since
    leaf ``balance:X-bi-6-4d-1``, so each table reads its own record its own
    way (:func:`~app.services.row_valuation.settled_figure` asks each its own,
    **ruling#1983**) -- and the rule stays one.

    **An ECHO writes nothing.**  Both popovers PREFILL the box with what the row
    already records, so an untouched Save posts the same figure back, and nobody
    corrected anything.

    **The comparison is against what the row RECORDS, not its plan**
    (:func:`app.services.row_valuation.settled_figure`: what its money came to
    -- the same map the box was PREFILLED from).  The two differ
    whenever a correction stands, so comparing against the plan would read
    every re-save of a corrected row as a fresh correction of the same
    figure.  A settled row holding nothing is the ``$0.00`` record (ruling **R-BAL82**), so
    the box shows ``0.00`` for it and any other figure typed there is a
    correction.

    Args:
        recorded: What the settled row or leg being corrected already records
            (the caller's
            :func:`~app.services.row_valuation.settled_figure`).  The
            CALLER establishes that it is settled;
            :func:`reject_figure_without_settled_status` is that check.
        submitted: The figure the door stated.

    Returns:
        A stated :class:`Settlement`, or ``None`` when *submitted*
        equals what the row already records.
    """
    if recorded == submitted:
        return None
    return Settlement(submitted, stated=True)

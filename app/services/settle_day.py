"""
Shekel Budget App -- The settle DAY and how it is known

WHEN a row's money moved and HOW that day is known, as ONE value (plan step
**X-az**, finding **N-332**).  ``settled_on`` alone carried three different
kinds of fact -- a day the bank showed, a day a balance was asserted for, and a
day the owner typed -- and nothing on the row said which, so the statement
matcher told them apart by testing whether a balance was named.

**It is a VALUE TYPE rather than a second parameter, and that placement is the
whole structural half of this step.**  :class:`~app.services.status_seam.Settlement`
is its twin one column over: the figure and its basis are one fact, so they
travel as one value and a door cannot build a malformed pair to hand over.  A
loose ``basis`` parameter beside the day would be two facts
with a default between them -- and a default is exactly how a caller silently
records the wrong provenance.  With one value there is no default to get wrong:
a door that knows a day states how it knows it, or it passes nothing at all.

**Why a shared leaf rather than a home in either door's package.**  A payment's
day is stated by ``status_seam`` and a purchase's by ``entry_service``, so a value
type living in either would make the other import a package it has no other
business with.

**It writes nothing, and that is what lets everything read it** (step#6231).  The day is stored
by ``money_writer`` and read back by ``money_moved``, both above this.

Pure: a frozen value and functions over it.  No query, no session of its own, no commit, no
Flask.
"""

from dataclasses import dataclass
from datetime import date

from app.enums import SettledDayBasisEnum
from app.models.mixins import reject_settle_instant
from app.utils.kinds_of_day import MovedOn


@dataclass(frozen=True)
class SettleDay:
    """WHEN a row's money moved and HOW that day is known.

    Attributes:
        day: The civil day the money moved.  Never ``None`` -- a row with no
            day carries no :class:`SettleDay` at all, which is what the
            ``| None`` on every parameter typed with it means.
        basis: How that day is known
            (:class:`app.enums.SettledDayBasisEnum`).
        made_on: The day the bank says the money was sent, where a door states
            :attr:`day` from a matched bank line, whatever row it is matched to;
            ``None`` everywhere else, a stored day included.  Read for a transfer alone, as a
            line is matched to it: for the card's own line, which typed balance the payment
            came after (``transfer_service._card_dates.balance_it_came_after``) and whether to
            ask (``_matched_line.line_asks``); for the paying account's, the day it was paid
            (``money_moved.SaidOfATransfer.paid_on``).  Never stored: the matched line keeps
            it (step#6768).
        balance_id: The typed balance :attr:`day` is read from, where a tick in it is what
            says so; ``None`` for a day somebody said outright.  An act that ticks states it,
            and the tick alone is stored: the day is read from the balance again each time
            (step#7254).
        filled_in: Whether the app filled :attr:`day` in, a card item's own date, where
            the press or the tick named none (``transaction_service._card_day``,
            ``reconcile_service._rows``).  The card counts the money from it, and it is no word
            of his on when he paid (step#6537).

    **The ``datetime`` refusal is in the constructor**, which is one layer
    earlier than it used to be reachable.  ``datetime`` subclasses ``date``, so
    the annotation above catches nothing and PostgreSQL truncates the instant on
    the UTC session clock -- filing an 8pm-Eastern settle under tomorrow
    (finding **N-179**).  The rule itself is
    :func:`app.models.mixins.reject_settle_instant`, stated once on the
    column and reused here rather than restated: refusing at construction means
    a wrong-typed day cannot even be packaged for a door, while the ORM
    validator stays the backstop for a direct column assignment.
    """

    day: date
    basis: SettledDayBasisEnum
    made_on: date | None = None
    balance_id: int | None = None
    filled_in: bool = False

    @property
    def is_his(self) -> bool:
        """Return whether its owner said this day: not a bank line, a tick, or the app."""
        return (
            self.basis is SettledDayBasisEnum.ENTERED
            and self.balance_id is None and not self.filled_in
        )

    def __post_init__(self) -> None:
        """Refuse a value that is not a civil day.

        **Two refusals, and both are the class's own documented invariant made
        a predicate** -- a value type that states a rule and does not enforce it
        is the shape this project deletes.

        Raises:
            TypeError: When :attr:`day` is a ``datetime`` (from
                :func:`app.models.mixins.reject_settle_instant`).  A
                programming error at the call site -- no form can submit an
                instant -- so it is not a ``ValidationError``.
            ValueError: When :attr:`day` is ``None``.  A row with no settle day
                carries no :class:`SettleDay` at all -- that is what the
                ``| None`` on every parameter typed with this means -- so a
                ``None`` here is a caller that meant to pass no value and wrapped
                one instead.
        """
        if self.day is None:
            raise ValueError(
                "A SettleDay states a day that HAPPENED, so it cannot wrap "
                "None. A row with no settle day carries no SettleDay at all: "
                "pass None in place of the whole value, which is what every "
                "door typed 'SettleDay | None' means by it."
            )
        reject_settle_instant(self.day)


def submitted_settle_day(
    submitted_day: date, recorded: "SettleDay | None",
) -> "SettleDay":
    """Return the pair a FORM submission means -- and refuse to launder a basis.

    **The ECHO rule for the settle DAY, stated once for all three form doors**
    (the transaction PATCH, the transfer PATCH and the entry PATCH), and it is
    :func:`app.services.status_seam.figure_for_status`' own rule one column
    over: both full-edit forms and the purchase popover submit the row's WHOLE
    state on Save, so a day that arrives EQUAL to the day the row already
    records is the control coming back untouched.  It asserts nothing.

    **Without it the step re-opens the defect it closes, and the cost is
    measured.**  A submitted day was wrapped as ``entered`` unconditionally, so
    an untouched Save on a purchase the reconcile panel had ticked rewrote its
    ``asserted`` bound as the owner's own typing -- with the day unchanged, so
    nothing released the clearing link and nothing signalled the change.
    ``CandidateRow.expected_window`` then collapsed that purchase from the span
    ``(purchased_on, settled_on)`` to a POINT at the assertion day, putting it
    out of reach of its own bank line, which the merchant policy offers to
    RECORD: the ``$3,590.00`` / 50-duplicate mechanism finding **N-332** is made
    of, arriving through a different door.  Measured on production 2026-08-22:
    **59 of 66 linked purchases, ``$4,173.07``**, one innocuous save each.
    Found by two independent adversarial reviews.

    **It is not a confidence ranking.**  The members are separated by
    PROVENANCE and not by strength (:class:`app.enums.SettledDayBasisEnum`), so
    "a stronger basis wins" would be a rule the enum does not support.  What
    this says is narrower and true: a day that did not move carries no new
    evidence, so whatever evidence the row already recorded still stands.  A day
    that DID move is a fresh assertion by the person who typed it, and
    ``entered`` is exactly what that is.

    **A door with real EVIDENCE does not come through here.**  The statement
    matcher confirms a day it has a bank line for and states ``observed``
    directly (``statement_match._moving._apply_day``), which is how an
    ``asserted`` bound the bank agrees with is raised rather than frozen.  The
    difference is not the day, it is that one caller read a document and the
    other re-posted a form.

    Args:
        submitted_day: The civil day the form submitted.  Never ``None`` -- a
            submission with no day is not a statement about one, and each door
            answers that case before it gets here.
        recorded: What the row already says
            (:func:`app.services.money_moved.day_given`), or ``None`` when it says no day.

    Returns:
        *recorded* unchanged when *submitted_day* is an echo of it; otherwise a
        new :class:`SettleDay` on the ``entered`` basis.
    """
    if recorded is not None and recorded.day == submitted_day:
        return recorded
    return SettleDay(day=submitted_day, basis=SettledDayBasisEnum.ENTERED)


def settle_day_of(bank_day: MovedOn | None) -> "SettleDay | None":
    """Return the day the reader says the bank took money, as a door states one.

    For a door that carries a recorded day forward, or compares one with what a form
    posted: the reader answers in :class:`~app.utils.kinds_of_day.MovedOn`, which no
    typed balance's day compares with, and a door states a :class:`SettleDay`.

    Args:
        bank_day: The side's day (``money_moved.Side.bank_day``), or ``None``.

    Returns:
        The same day, known the same way; ``None`` for one worked out, which nobody stated.
    """
    if bank_day is None or bank_day.basis is None:
        return None
    return SettleDay(bank_day.civil, bank_day.basis)

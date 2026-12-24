"""
Shekel Budget App -- Card route package: the payments follow the card's corrected terms.

Plan step **credit_card:CC-6** (**ruling#2671**: "When you change the card's terms, the
unpaid payments move to the new dates") and step#5216 (**ruling#5682**).  A payment that
repeats on each statement's due date keeps its statement when a closing or due day is
corrected.  Both terms doors, the save and the remove, call :func:`follow_the_terms` with
their write pending, commit, and then say what moved (:func:`flash_what_followed`).

**It asks nothing** (step#5216's record on task#5692, departing from ruling#2671's second
sentence, "If you had typed over one of them, the app asks you first").  The question stood
while moving a payment dropped its typed amount and keeping it left a second one on the new
date.  Now either answer is one payment for the amount typed, so the notice after the save
names each payment the owner had changed and what became of it.

What happens to the payments is :mod:`app.services.card_payment_lines`'s; the words are
here.  Route-layer module (leading underscore = route-internal) because it consumes
``flash``.
"""

from datetime import date

from flask import Response, flash

from app.exceptions import (
    NotFoundError,
    ValidationError as ShekelValidationError,
)
from app.extensions import db
from app.models.account import Account
from app.routes._form_errors import FormRefusal
from app.routes._retained_notice import flash_retained_notice
from app.services import card_payment_lines
from app.services.balance_at import BalanceContext
from app.services.card_payment_lines import (
    DeletedPayment,
    DueDateMove,
    FollowedPayment,
    KeptPayment,
    StaysBecause,
)
from app.services.card_statement import DueDateSchedule

#: Why a payment kept its day, as the end of a sentence naming that day.
_BECAUSE = {
    StaysBecause.ITS_OWNER_PUT_IT_THERE: "where you put it",
    StaysBecause.ITS_NEW_DATE_HAS_PASSED: "because its new date, {day}, has passed",
    StaysBecause.ITS_NEW_DATE_HAS_NO_PAYCHECK: (
        "because its new date, {day}, is after your last saved paycheck"
    ),
    StaysBecause.THE_OPENING_BALANCE_COVERS_IT: (
        "because its new date, {day}, is already counted in an opening balance"
    ),
}


def follow_the_terms(
    account: Account, before: DueDateSchedule | None, after: DueDateSchedule,
    refuse: FormRefusal,
) -> Response | tuple[FollowedPayment, ...]:
    """Move the card's unpaid payments to the due dates the door's write leaves.

    Called by both terms doors with their write made and uncommitted, so a refusal rolls
    the change of terms back with everything else and nothing has moved.

    Args:
        account: The card the door has gated.
        before: The card's due dates before the write
            (:func:`app.services.card_terms.due_dates_of`); ``None`` for a dormant card,
            which no repeat can follow (its doors refuse one, task#2788).
        after: Its due dates with the write made, which the door reads once and the save
            says the next statement from; both doors leave the card a version, so there
            always are some.
        refuse: The door's answer to a payment that cannot be moved, handed the sentence
            once the write is rolled back: the save draws its form again as it was sent,
            and the remove flashes and goes back to the card.

    Returns:
        The door's refusal, the write rolled back; else what became of each payment, for
        :func:`flash_what_followed` once the caller has committed.  Empty for a save that
        moved no due date (a new credit limit), which runs no pass.
    """
    if before is None or after == before:
        return ()
    try:
        # The read pass is built here, after the door's write: it reads the card's due
        # dates once, and one built before would walk the old terms.
        return card_payment_lines.follow_the_terms(
            account.id, DueDateMove(before, after),
            BalanceContext.build(account.user_id),
        )
    except (NotFoundError, ShekelValidationError) as exc:
        db.session.rollback()
        return refuse(f"Could not move this card's payments: {exc}")


def flash_what_followed(followed: tuple[FollowedPayment, ...]) -> None:
    """Tell the owner what a change of the card's terms did to each payment into it.

    One notice for each payment, naming those its owner had changed, those that did not
    move, and the next one due.

    Args:
        followed: What :func:`follow_the_terms` answered, the change committed.
    """
    for payment in followed:
        flash(f"{payment.name}: {' '.join(_sentences(payment))}", "info")
    flash_retained_notice([
        row_id for payment in followed for row_id in payment.retained_ids
    ])


def _sentences(payment: FollowedPayment) -> list[str]:
    """Return what to say of one payment, each a whole sentence.

    Args:
        payment: What the change did to it.

    Returns:
        The sentences, the next payment due last.
    """
    return [
        *(
            f"Your ${typed.amount:,.2f} payment is now due {_worded(typed.day)}."
            for typed in payment.typed
        ),
        *(_of_a_deleted_one(deleted) for deleted in payment.deleted),
        *(_of_one_that_stays(kept) for kept in payment.kept),
        "No payment is planned from today on." if payment.next_due is None
        else f"The next payment is due {_worded(payment.next_due)}.",
    ]


def _of_a_deleted_one(deleted: DeletedPayment) -> str:
    """Return the sentence for a payment the owner had deleted."""
    said = f"The {_worded(deleted.was_due)} payment you deleted stays deleted"
    if deleted.new_day is None:
        return f"{said}."
    return f"{said}, so none is due {_worded(deleted.new_day)}."


def _of_one_that_stays(kept: KeptPayment) -> str:
    """Return the sentence for an unpaid payment that kept its day, saying why."""
    because = _BECAUSE[kept.because].format(day=_worded(kept.new_day))
    return f"The payment due {_worded(kept.day)} stays {because}."


def _worded(day: date) -> str:
    """Return *day* as the app's notices write one, "Feb 20, 2026"."""
    return day.strftime("%b %-d, %Y")

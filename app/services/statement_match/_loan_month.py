"""Which month a payment into a loan pays: what TRANSFER asks, and the due date the answer writes.

ruling#5265 (task#5272 of step#5047).  A loan payment has two dates: the
paycheck holding the day the money moved, and its DUE DATE, which is the
installment it pays (:func:`~app.services.installment_calendar.installment_of`,
ruling **R-R89**).  Which installment decides how much of it is interest, so
a bank line cannot say it: the owner does.  Made-up figures, the ruling's: a
$20,000.00 loan at 6%, due the 22nd, November paid.  $400.00 leaves Checking
for the lender on December 19.  As December's payment it is due December 22,
pays December's $100.00 interest, and the loan owes $19,700.00.  As extra
toward principal it is due on the bank's day, December 19, inside November's
interval, whose interest November's payment already paid, so all of it comes
off: $19,600.00, and December's payment is still owed.

**The month offered is the one the loan's record has not reached**
(:func:`~app.services.installment_calendar.installment_after` its latest
recorded fact, :func:`~app.services.loan_ledger.latest_recorded_on`): the
installment the contract line starts billing at (ruling#3382,
:func:`~app.services.loan_ledger.contract_projections`), so the month the
button calls unpaid is the month the forward plan still estimates, by one
statement.  Its record is the loan's whole one, every settled payment and
every stated balance, since which months it has reached does not depend on
the day the page is read.

**Extra toward principal is the bank's day, and it is offered only while
that day comes BEFORE the unpaid month's installment.**  A payment pays what
stands when the loan's walk reaches it, oldest first
(:func:`~app.services.loan_ledger.replay_loan_events`), so on or after the
unpaid month's due day the money pays that month whatever it is called: on
December 22 or later, with December unpaid, a "principal only" $400.00 would
still pay December's $100.00 interest.  There the month is the one answer the
door takes.  (A record with a gap, a month skipped behind a later recorded
payment, still leaves the skipped month's charge for whichever payment walks
first; the walk's arrears-first rule, not this question's.)

**The answer names the month the owner was SHOWN**
(:attr:`~._creations.LoanMonthAnswer.installment`), and the door asks the
question again before it writes (:func:`loan_due_date`): a payment recorded on
the loan since the page was drawn moves the unpaid month, and the press is
refused rather than answered for a month nobody saw.

A payment before the loan's origination stays refused, by the books the door
already asks about (``_transfer._reject_before_the_other_books``): a loan's
books open on its origination (ruling#3954), and every installment falls
after it.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, a
frozen dataclass out, no Flask import, no clock read.  It READS and never
writes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from app.exceptions import ValidationError
from app.services.installment_calendar import installment_after
from app.services.loan_ledger import LoanCalendars, latest_recorded_on

from ._creations import LoanMonthAnswer

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from app.models.account import Account


@dataclass(frozen=True)
class LoanMonthQuestion:
    """Which month a payment into a loan pays, as TRANSFER asks it.

    Attributes:
        loan_name: The loan's name, for the question and its refusals.
        unpaid: The due date of the installment the loan's record has not
            reached: the month offered, and suggested.
        extra_offered: Whether extra toward principal is offered: only while
            the bank's day comes before :attr:`unpaid`.
    """

    loan_name: str
    unpaid: date
    extra_offered: bool

    @property
    def answers(self) -> "tuple[LoanMonthAnswer, ...]":
        """Return the answers the Transfer pane offers, the suggested one first.

        Returns:
            The unpaid month, which the pane draws chosen (ruling#5265), then
            extra toward principal where :attr:`extra_offered`.
        """
        month = LoanMonthAnswer(installment=self.unpaid)
        if not self.extra_offered:
            return (month,)
        return (month, LoanMonthAnswer(installment=None))

    def chosen(
        self, answered: "LoanMonthAnswer | None",
    ) -> "LoanMonthAnswer | None":
        """Return the answer the Transfer pane draws chosen.

        Args:
            answered: What the owner answered, on a card the last press
                refused (task#5524), or ``None`` where they answered nothing:
                the pane is drawn fresh, or it was never drawn for them, since
                with scripting off it arrives only on a card that came back.

        Returns:
            The unpaid month where nothing was answered, the suggestion
            ruling#5265 makes; the owner's answer where it is still offered;
            else ``None``, so nothing is chosen and they answer again
            (ruling **bank_import:R-BI3**, as a refused ADD's destination does
            when it is no longer offered): the month they named was paid
            since, or extra toward principal is offered no longer.
        """
        if answered is None:
            return self.answers[0]
        return answered if answered in self.answers else None


def loan_month_question(
    destination: "Account", bank_day: date, scenario_id: int,
) -> LoanMonthQuestion | None:
    """Return what a transfer into *destination* asks, or ``None`` when it is no loan.

    The one statement of the question, for the door and for the Transfer pane
    that draws it (task#5274).  A loan here is a CONFIGURED one, an account
    holding loan terms: its installments are what the answer names.

    Args:
        destination: The account the money arrived in, proved the owner's.
        bank_day: The day the bank posted the line.
        scenario_id: The baseline scenario, whose settled payments are the
            loan's record.

    Returns:
        The :class:`LoanMonthQuestion`, or ``None`` when *destination* holds
        no loan terms.
    """
    record = LoanCalendars().recorded_stream_of(destination.id, scenario_id)
    terms = record.calendar
    if terms is None:
        return None
    # A configured loan's record always holds its opening, synthesized from
    # its terms, so the latest recorded fact is never missing.
    unpaid = installment_after(
        terms.origination_date, terms.payment_day, latest_recorded_on(record),
    )
    return LoanMonthQuestion(
        loan_name=destination.name, unpaid=unpaid,
        extra_offered=bank_day < unpaid,
    )


def _unanswered(question: LoanMonthQuestion) -> ValidationError:
    """Return the refusal of a payment into a loan that says no month, naming the choices.

    Args:
        question: The question the press did not answer.

    Returns:
        The :class:`~app.exceptions.ValidationError` to raise.
    """
    unpaid = question.unpaid.isoformat()
    choices = (
        f"its payment due {unpaid}, which is unpaid, or extra toward "
        "principal" if question.extra_offered
        else f"its payment due {unpaid}, which is unpaid"
    )
    return ValidationError(
        f"{question.loan_name} is a loan, so this payment has to say which "
        f"month it pays: {choices}.  Press Transfer again and choose.  "
        "Nothing was changed."
    )


def _extra_not_offered(
    question: LoanMonthQuestion, bank_day: date,
) -> ValidationError:
    """Return the refusal of extra toward principal on or after the unpaid month's due day.

    Args:
        question: The question, whose unpaid month the money pays.
        bank_day: The day the bank posted the line.

    Returns:
        The :class:`~app.exceptions.ValidationError` to raise.
    """
    unpaid = question.unpaid.isoformat()
    return ValidationError(
        f"{question.loan_name}'s payment due {unpaid} is still unpaid, and "
        f"this money moved on {bank_day.isoformat()}, so it pays that month "
        "first and cannot go to principal alone.  Press Transfer again and "
        f"choose the payment due {unpaid}.  Nothing was changed."
    )


def loan_due_date(
    question: LoanMonthQuestion | None,
    destination: "Account",
    bank_day: date,
    answer: "LoanMonthAnswer | None",
) -> date:
    """Return the due date a transfer is made with, refusing an answer the question does not take.

    Into an account that is no loan the transfer is due on the bank's day,
    and no month may be answered.  Into a loan it is due on the unpaid
    month's installment, or on the bank's day for extra toward principal,
    and the answer must name the month the question offers NOW (the module
    docstring says why).

    Args:
        question: :func:`loan_month_question`'s answer for the transfer's
            destination, asked under the door's lock.
        destination: The account the money arrived in, for the refusal of a
            month answered for an account that is no loan.
        bank_day: The day the bank posted the line, the one *question* was
            asked of.
        answer: What the owner submitted, or ``None`` where they answered
            nothing.

    Returns:
        The transfer's due date.

    Raises:
        ValidationError: A month answered for an account that is no loan; no
            answer for a loan; extra toward principal where it is not
            offered; or a month that is not the unpaid one.
    """
    if question is None:
        if answer is not None:
            raise ValidationError(
                f"{destination.name} is not a loan, so this transfer pays no "
                "month of one.  Press Transfer again.  Nothing was changed."
            )
        return bank_day
    if answer is None:
        raise _unanswered(question)
    if answer.installment is None:
        if not question.extra_offered:
            raise _extra_not_offered(question, bank_day)
        return bank_day
    if answer.installment != question.unpaid:
        raise ValidationError(
            f"{question.loan_name}'s unpaid payment is the one due "
            f"{question.unpaid.isoformat()}, not "
            f"{answer.installment.isoformat()}: a payment or a balance was "
            "recorded on it since this page was drawn.  Press Transfer again "
            "and choose.  Nothing was changed."
        )
    return question.unpaid

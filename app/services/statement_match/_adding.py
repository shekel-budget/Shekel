"""What every ADD in one pass is checked against, before any of them writes.

Card step#4856, ruling#5151 and ruling#5150.  ADD writes a row for money the
bank moved, so adding a line the owner had already written down counts that
money twice.  The page asks first: it lists the rows a line could be and takes a
tick saying it is none of them.  This module is where the answer is held to.

**One refusal and every ADD door calls it** (:meth:`AddPass.reject_unreviewed`).
:func:`~._create.create_purchase_from_line`,
:func:`~._income.record_income_from_line` and
:func:`~._bill_charge.add_charge_to_bill` write different rows, and what the
owner was asked is the same for each.  **TRANSFER asks it too** (step#5047,
ruling#5461): a transfer made of a line records the money as surely as a
row added for it, so the TRANSFER door holds its answer to the same two
refusals (:func:`reject_suggested_line`, :func:`reject_unanswered_rows`),
each sentence naming the act it stopped (:class:`Act`).

**The review is run again, not carried from the page.**  The page may have been
drawn an hour ago, and a purchase logged since is exactly the row that could be
this line.  It is the review the screen runs (:func:`~._reads.review_set`), the
suggestions included, because a purchase logged at the bank's own amount becomes
this line's suggestion and leaves the list of rows it could be: a check of the
list alone would let that one through.

**A line whose suggestion its owner turned down is recorded, once they have said
so of it as it stands now** (step#7759, a recorded Decision).  Until then a
suggested line was refused whatever they answered.  *Not that one* does not say
*none of them*: with two $50.00 purchases written down and one $50.00 line, the
second is asked about too, one suggested for another line included
(:meth:`~._already_held.HeldRows.at_exactly`).  An import has nobody to say it, so
it still records no line the app suggests a row for.

**It runs once for a whole pass, after its matches have landed and before its
first ADD** (:func:`~._batch.apply_reviewed`).  A row this press matched to
another line can no longer be this one, and a row whose match was refused still
can.  What the pass's own ADDs write is matched to its line as it is written, so
no ADD can be the row the next one is asked about.  Nor does the envelope one ADD
makes hold anything else to ask the next about.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, no
Flask import.  It READS and never writes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.exceptions import ValidationError
from app.utils.dates import day_with_year_if_not_this

from ._aiming import reject_two_of_one_name
from ._offers import merchant_label
from ._reads import ReviewSet, review_set
from ._same_name import bills_of_its_name
from ._scope import ReviewScope
from ._submission import as_reviewed

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from app.models.statement_import import BankStatementLine

    from ._already_held import AlreadyHeld
    from ._creations import LineToAdd, PurchaseCreation
    from ._reads import CardSubject
    from ._submission import ReviewedRow


@dataclass(frozen=True)
class AddPass:
    """One pass's reads, as every ADD door takes them.

    Attributes:
        scope: The pass: whose account it is, and its derived offer set.
        review: The review as it stands once this pass's matches have landed.
            The doors also file by its :attr:`~._reads.ReviewSet.answers`, so
            the rules are read once for the pass.
        filed_at_import: Whether an IMPORT performed these acts with no press
            rather than a person ticking them (ruling **R-GT**).  **No
            default**: the two values are *the owner agreed to this* and *the
            app did it on their behalf*, and a default would let a caller claim
            one by omission.  The doors record it on the match, and it decides whether
            there was a page to hold the answer to.
    """

    scope: ReviewScope
    review: ReviewSet
    filed_at_import: bool

    @classmethod
    def after_the_matches(
        cls, scope: ReviewScope, *, filed_at_import: bool,
        review: "ReviewSet | None" = None,
    ) -> "AddPass":
        """Read the review as it stands now, for the ADDs about to run.

        Args:
            scope: The pass's derived offer set.
            filed_at_import: See :attr:`filed_at_import`.
            review: The review as it stands now, where the caller has just read
                it; ``None`` to read it here.

        Returns:
            The :class:`AddPass`.
        """
        return cls(
            scope=scope,
            review=review_set(scope) if review is None else review,
            filed_at_import=filed_at_import,
        )

    def aimed(self, creation: "PurchaseCreation") -> "PurchaseCreation":
        """Return a purchase's ADD naming where it goes now (:mod:`._aiming`).

        Args:
            creation: The ADD, as submitted.

        Returns:
            It, or the same with the envelope this paycheck now has for its destination.

        Raises:
            ValidationError: When it asks for a new envelope of a name this paycheck already
                has two of.
        """
        item = self.review.creatable_line(creation.line_id)
        if item is not None:
            reject_two_of_one_name(creation, item, self.review.answers.accounts)
        return self.review.aimed(creation)

    def reject_unreviewed(
        self,
        creation: "LineToAdd",
        line: "BankStatementLine",
    ) -> None:
        """Refuse to add a line the owner has not answered for as it now stands.

        A door calls it after what it refuses the LINE for, so one that is
        already matched, barred or outside the books says so, and before it
        writes anything.  The purchase door still refuses after it where the
        pass does not offer the destination
        (:func:`~._container.resolve_destination`).

        Args:
            creation: What was submitted: the line, the day the page showed for
                it, and the rows the owner said it is not.
            line: The same line as it stands now, under the door's lock.

        Raises:
            ValidationError: When the page's day is not the bank's day now, or
                the page stated none; or when a row the app suggests for this
                line, or another that could be it, was not answered for, or has
                changed since it was.
            RuntimeError: When the review holds no card for a line its own door
                let through.  There would be nothing to check it against, and a
                check that finds nothing reads as a pass.
        """
        if not self.filed_at_import:
            _reject_another_day(creation, line)
        reject_suggested_line(self.review, line, creation.separate_from, ADDING)
        reject_unanswered_rows(
            self.review.held_if_added(creation),
            creation.separate_from, line, ADDING,
        )


    def reject_a_paid_bills_name(
        self, creation: "PurchaseCreation", line: "BankStatementLine",
    ) -> None:
        """Refuse a new item under a paid bill's name until its owner says what it is.

        The purchase door calls it last of what it asks the owner, before it writes anything
        (step#8039, a recorded Decision).

        Args:
            creation: The ADD, **as submitted** (:func:`~._same_name.bills_of_its_name`).
            line: The line as it stands now, under the door's lock.

        Raises:
            ValidationError: When a bill of that name could be what the charge is part of, and
                the owner has not said it is no part of it.
        """
        bills = bills_of_its_name(creation, line, self.scope, self.review.answers.view)
        if not bills:
            return
        name = bills[0].bill.name
        one = len(bills) == 1
        raise ValidationError(_refused(
            line, ADDING,
            f"{name} is also the name of {'a bill' if one else f'{len(bills)} bills'} your "
            f"bank took",
            f"Say first whether this is more of {'that bill' if one else 'one of them'}.",
        ))


@dataclass(frozen=True)
class Act:
    """How a refusal about one line names the act it stopped.

    The refusals here are asked by two acts, and the owner is told which one
    was stopped and how to press it again.

    Attributes:
        name: The door's name, for an invariant's message.
        done: What the line was not: ``added``.
        doing: The act as the subject of a clause: ``adding it``.
        again: What to do once it is answered: ``add it again``.
    """

    name: str
    done: str
    doing: str
    again: str


#: ADD, any door: a purchase, a deposit or a bill's charge recorded from a line.
ADDING = Act(
    name="ADD", done="added", doing="adding it", again="add it again",
)


def reject_suggested_line(
    review: ReviewSet, line: "BankStatementLine",
    separate_from: "frozenset[ReviewedRow]", act: Act,
) -> "CardSubject":
    """Refuse to record a line the app now suggests a row for, and return its card.

    A suggestion names rows the books already hold at the line's figure, so
    recording the line beside them counts the money twice: matching it is
    the answer, or saying it is not those.

    Args:
        review: The review as it stands once the pass's matches have landed.
        line: The line as it stands now, under the door's lock.
        separate_from: The rows the owner said the line is not, each as the
            page showed it.
        act: The act being refused.

    Returns:
        The line's :class:`~._reads.CardSubject`, for the act's own question.

    Raises:
        ValidationError: When the app now suggests a row for this line that
            was not turned down, or that has changed since it was.
        RuntimeError: When the review holds no card for a line the act's own
            door let through.  There would be nothing to check it against,
            and a check that finds nothing reads as a pass.
    """
    subject = review.card_subject(line.id)
    if subject is None:
        raise RuntimeError(
            f"Bank line {line.id} passed every refusal of its own "
            f"{act.name} door and the review of account {line.account_id} "
            f"holds no card for it."
        )
    if subject.proposal is not None and not all(
        as_reviewed(row) in separate_from for row in subject.proposal.rows
    ):
        suggested = " and ".join(
            row.label_and_figure for row in subject.proposal.rows
        )
        raise ValidationError(_refused(
            line, act,
            f"the app now suggests this line is {suggested}, which your "
            f"records already hold, so {act.doing} could count the same "
            f"money twice",
            f"Match it to that instead.  If it is not that, say No to it, "
            f"then {act.again}.",
        ))
    return subject


def reject_unanswered_rows(
    held: "AlreadyHeld | None",
    separate_from: "frozenset[ReviewedRow]",
    line: "BankStatementLine",
    act: Act,
) -> None:
    """Refuse to record a line the owner has not answered for as it now stands.

    Args:
        held: The rows the line could already be, or ``None`` where none
            could.
        separate_from: The rows the owner said the line is not, each as the
            page showed it.
        line: The line as it stands now, under the door's lock.
        act: The act being refused.

    Raises:
        ValidationError: When a row that could be the line was not answered
            for, or has changed since it was.
    """
    if held is None or held.is_answered_by(separate_from):
        return
    raise ValidationError(_refused(
        line, act, _could_be_held(held),
        f"Say first whether it is {'that item' if len(held.rows) == 1 else 'one of them'}.",
    ))


def _could_be_held(held: "AlreadyHeld") -> str:
    """Return why a line that could be money already recorded was not recorded again.

    **It names none of the items and says nothing of what to do about each** (step#7759, a
    recorded Decision).  The line comes back asking about them by name, with what each can be
    answered with, and that question stands under this sentence.

    **Nor whether he had answered already** (a recorded Decision).  A No to the suggested match
    says nothing of what the envelope he then presses holds, so this can be the first time he is
    asked; and where what he was shown has changed, the question is the same.

    Args:
        held: The items the line could be.

    Returns:
        The clause.
    """
    count, figure = len(held.rows), f"${abs(held.total):,.2f}"
    return (
        f"it could be the {figure} item you already have" if count == 1
        else f"it could be one of {count} items you already have, {figure} in all"
    )


def _reject_another_day(
    creation: "LineToAdd",
    line: "BankStatementLine",
) -> None:
    """Refuse a line whose day is not the one the page showed (**R-BI14**).

    A purchase is dated by the day the bank says it was made, and that day picks
    the paycheck whose envelope it goes in, so a later import that restates it
    moves both away from what the owner was looking at.

    **A page that states no day for this line is refused too**: one drawn before
    this check existed says nothing about it, and one naming some other line's
    day has said nothing about this one's.

    Args:
        creation: What was submitted.
        line: The line as it stands now.

    Raises:
        ValidationError: On either.
    """
    reviewed = creation.reviewed_line
    if reviewed is None or reviewed.line_id != line.id:
        raise ValidationError(_refused(
            line, ADDING, "the page did not say which day it showed you for it",
            "Reload the page and add it again.",
        ))
    moved = reviewed.disagrees_with(line)
    if moved is not None:
        raise ValidationError(_refused(
            line, ADDING, moved,
            "Check the day it has now, then add it again.",
        ))


def _refused(
    line: "BankStatementLine", act: Act, why: str, then: str,
) -> str:
    """Return one refusal's sentence, naming the line as its card heads it.

    An import's own message can quote several refusals at once, away from the lines they are
    about, so each names its own.

    Args:
        line: The line.
        act: The act it stopped.
        why: What stopped it, as a clause.
        then: What to do about it, as a sentence.

    Returns:
        The sentences.
    """
    merchant = merchant_label(line.merchant_name, line.description)
    return (
        f"{merchant}, ${abs(line.amount):,.2f} on "
        f"{day_with_year_if_not_this(line.posted_on)}, was not {act.done}: {why}.  "
        f"Nothing was changed.  {then}"
    )

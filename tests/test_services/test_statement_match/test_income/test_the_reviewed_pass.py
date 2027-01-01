"""The reviewed pass: what it counts a deposit as, every unexplained line reaches exactly one
list, and a press files a deposit under the answer the line states.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models.transaction import Transaction
from app.services.statement_match import (
    review_set,
)

from tests._empty import EMPTY_TUPLE
from tests._review_pass import a_scope
from tests._statement_rows import a_rule

from ._helpers import _a_deposit, _record_ticked


class TestWhatThePassCountsItAs:
    """One deposit recorded, and nothing of the owner's moved."""

    def test_it_is_not_counted_as_a_purchase(self, seed_user):
        """``recorded_count`` counts purchases, and it is not one."""
        line = _a_deposit(seed_user)

        outcome = _record_ticked(seed_user, line)

        assert outcome.deposited_count == 1
        assert outcome.recorded_count == 0
        assert outcome.envelopes_created == 0

    def test_it_is_not_counted_as_a_row_marked_as_having_happened(self, seed_user):
        """The pass may not claim the bank confirmed a record the owner had.

        This row goes through ``record_match`` in ``content.rows``, so it
        reaches ``_apply_day`` like any other member -- and it is ALREADY
        settled on the bank's own day by the time it gets there, so that door
        reports ``unchanged``.  Were it born Projected and settled by the
        match instead, it would count one row as marked paid that this act is
        the only reason exists, which is
        exactly why a minted RESIDUAL is kept out of ``_apply_day``.
        """
        line = _a_deposit(seed_user)

        outcome = _record_ticked(seed_user, line)

        assert (outcome.settled_count, outcome.corrected_count) == (0, 0)
        assert outcome.redated_count == 0

    def test_only_a_deposit_no_rule_answers_for_is_still_to_file(self, seed_user):
        """finding#5658: the count said *no category* of a row the owner's rule had filed.

        Two deposits, one the rule answers for: 2 recorded, 1 still to file.
        """
        a_rule(
            seed_user, "Dividend Earned",
            income_category_id=seed_user["categories"]["Salary"].id,
        )
        filed = _a_deposit(seed_user, amount="0.15")
        unfiled = _a_deposit(seed_user, amount="0.22", merchant="Someone New")
        db.session.commit()

        outcome = _record_ticked(seed_user, filed, unfiled)

        assert (outcome.deposited_count, outcome.uncategorized_count) == (2, 1)

    def test_it_is_reported_in_the_banks_direction(self, seed_user):
        """POSITIVE, because the bank paid it in.

        The purchase arm negates its own figure onto this convention; doing
        the same here would report a deposit as a withdrawal.
        """
        line = _a_deposit(seed_user, amount="0.15")

        outcome = _record_ticked(seed_user, line)

        assert outcome.applied[0].amount == Decimal("0.15")

    def test_a_refused_deposit_does_not_cost_the_others(self, seed_user):
        """The ruled failure policy, over this door's own refusals."""
        good = _a_deposit(seed_user, amount="0.15")
        bad = _a_deposit(seed_user, amount="-180.00")

        outcome = _record_ticked(seed_user, bad, good)

        assert (outcome.deposited_count, outcome.refused_count) == (1, 1)
        assert "money ARRIVING" in outcome.refused[0].reason


class TestWhichLinesGetAnActAndWhichSTILLDoNot:
    """Every unexplained line reaches exactly one list -- measured both ways.

    ``ck_bank_statement_lines_amount_real_nonzero`` declares ``amount <> 0``,
    and :func:`~._rules.pipeline_for` is total over both directions and every
    answer -- so every line is a candidate for exactly one ACT.  (It was the
    two lists reading the SIGN directly, ``amount < 0`` here and ``amount > 0``
    there, until plan step ``bank_import:X-gj-2b-2`` made the dispatcher the
    partition; the totality argument is the same one, moved.)

    **The LISTS were not total either, and plan step ``bank_import:X-gm``
    is what made them so.**  A first draft of this class asserted totality and
    was wrong: ``_creatable_lines`` dropped an outflow the bank dates MADE
    after it POSTED before the split (finding **N-325**), and that line reached
    none of the lists while still being counted by ``awaiting_review_count``.
    Named by this step's own adversarial review 2026-08-27, and closed by
    deleting the drop rather than the claim -- the class name is kept because
    the second case below is still the one that grades it.
    """

    @pytest.mark.parametrize("amount", ["-180.00", "0.15"])
    def test_every_ordinary_unexplained_line_is_offered_some_act(self, seed_user, amount):
        """One list or the other, and never neither.

        Before this step ``creatable`` took the outflows and NOTHING took the
        other side, so an inflow appeared in ``unmatched`` -- and therefore in
        the awaiting count -- with no control anywhere that could dispose of
        it.  This is that hole as a test: whichever direction the line runs,
        exactly one of the two lists holds it.

        **No app row is staged**, deliberately: a `$180.00` envelope beside a
        `-$180.00` line is an exact match, so the proposer would claim the line
        and this case would pass while measuring the proposer instead.
        """
        line = _a_deposit(seed_user, amount=amount)

        review = review_set(a_scope(seed_user))

        offered = (
            [item.line.line_id for item in review.creatable]
            + [item.line.line_id for item in review.recordable_inflows]
        )
        assert offered == [line.id]

    def test_an_impossible_day_outflow_now_reaches_a_list(self, seed_user):
        """The class bank_import:R-GW did not close, closed by X-gm.

        An outflow the bank dates as MADE after it POSTED has no day a
        purchase could happen on -- finding **N-325**, ruled 2026-08-19 -- and
        ``_creatable_lines`` used to answer that by declining the line and
        counting it on ``ReviewBounds``, which left it in ``unmatched`` and in
        the grid's awaiting count with no control anywhere.  *This case was
        written to fail if a later step gave the class an act, and plan step
        ``bank_import:X-gm`` is that step.*

        The line is in ``creatable`` now, carrying the create door's own
        refusal and no placement, so it reaches the page while the control that
        could never succeed is still withheld.  Exactly one list holds it,
        which is the same claim the deposit case above makes.
        """
        day = seed_user["bootstrap_period"].start_date
        line = _a_deposit(
            seed_user, amount="-42.00",
            posted_on=day, transaction_on=day + timedelta(days=1),
        )

        review = review_set(a_scope(seed_user))

        # **All four lists are enumerated**, because "exactly one holds it" is
        # a claim about every one of them: the other three are SUBSETS of
        # ``unmatched``, so an enumeration missing one is a claim about three.
        assert [item.line.line_id for item in review.creatable] == [line.id]
        assert review.parked == EMPTY_TUPLE
        assert review.add_shut == EMPTY_TUPLE
        assert review.recordable_inflows == EMPTY_TUPLE
        assert [item.line_id for item in review.unmatched] == [line.id]
        assert review.creatable[0].withheld is not None
        assert review.creatable[0].placement is None

    def test_a_zero_line_cannot_exist(self, seed_user):
        """The constraint the two doors' totality rests on, graded directly.

        A FIRING control on a database guarantee rather than on app code: drop
        ``amount <> 0`` and this fails, which is the warning that
        :func:`~._sign.is_inflow` -- the one place the two doors' partition is
        spelled since plan step ``bank_import:X-gj-2b`` -- has a third arm that
        no case covers, because *not arriving* would stop meaning *leaving*.
        """
        with pytest.raises(IntegrityError, match="amount_real_nonzero"):
            _a_deposit(seed_user, amount="0.00")

        db.session.rollback()


class TestAPressFilesUnderTheAnswerTheLineStates:
    """The automatic door and the press are ONE derivation (**R-HT(a)**).

    **This class exists because they were two** (adversarial code review
    2026-08-31).  The category rode on :class:`IncomeCreation`, set only by
    :meth:`~._placement.InflowPlacement.creation_for`, which the import-time
    rule pass reaches and no route does -- so the page said *Add as Interest
    income*, the owner pressed it, and an UNCATEGORIZED row was written.  The
    figure, the day and the period were right; what was wrong is that the page
    asserted something the door did not do.

    **It is reachable on the ordinary sequence**, not a corner: import, then
    state the rule on the merchants page, then return to Reconcile.  The line
    was never `fresh` by then, so the page is what the owner acts on.
    """

    def test_a_pressed_deposit_is_filed_under_the_rule_the_line_names(self, seed_user):
        """The whole point: what the line says and what the door writes agree.

        Driven through ``apply_reviewed`` with ``Consent.TICKED`` -- the door
        a press reaches -- rather than through the rule pass, because
        the rule pass was never the broken half.
        """
        category = seed_user["categories"]["Salary"]
        a_rule(
            seed_user, "Dividend Earned", income_category_id=category.id,
        )
        line = _a_deposit(seed_user, merchant="Dividend Earned")
        db.session.commit()

        outcome = _record_ticked(seed_user, line)
        db.session.flush()

        assert outcome.deposited_count == 1, outcome.refused
        recorded = (
            db.session.query(Transaction)
            .filter(Transaction.account_id == seed_user["account"].id)
            .order_by(Transaction.id.desc())
            .first()
        )
        assert recorded.category_id == category.id

    def test_a_pressed_deposit_with_no_rule_is_still_uncategorized(self, seed_user):
        """The pairing, so the case above cannot pass by always categorising.

        A deposit no rule answers is what this door has always written and
        must keep writing: the app does not know what it is, and inventing an
        answer is the misfiling ruling **R-FN** refused.
        """
        line = _a_deposit(seed_user, merchant="Someone New")
        db.session.commit()

        outcome = _record_ticked(seed_user, line)
        db.session.flush()

        assert outcome.deposited_count == 1, outcome.refused
        recorded = (
            db.session.query(Transaction)
            .filter(Transaction.account_id == seed_user["account"].id)
            .order_by(Transaction.id.desc())
            .first()
        )
        assert recorded.category_id is None

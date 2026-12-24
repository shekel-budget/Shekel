"""What an undo takes away, a replayed settle, and where the retained map answers."""

from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import MovementFigureSourceEnum, StatusEnum, TxnTypeEnum
from app.exceptions import ValidationError
from app.models.account import AccountAnchorHistory
from app.services import status_seam, transaction_service
from app.services.row_valuation import settled_contribution, settled_figure
from tests._test_helpers import (
    amount_basis_for,
    generate_row_of,
    priced_alone,
    settlement_if_settling,
    typed,
)
from app.services.amount_ownership import state_own_amount

from ._helpers import _make_entry, _make_template


class TestAnUndoTakesWhatMovedWithTheAssertion:
    """Pay, undo, pay again, end to end through the real verbs.

    step#6229's first Decision, under ruling#2030: a payment is stored only
    while its row is paid, so leaving the band takes the figure away with the
    day and the link, and the next settle prices from the plan.  From plan step
    X-au-c3 until then a revert kept what moved, because the full-edit popover
    told the owner to revert in order to edit, and a re-settle booked a stated
    figure again; each changed value below says what it was.

    Every case below drives ``status_seam.apply_status_change`` and
    ``transaction_service.settle_transaction`` -- the doors -- rather than
    assigning columns, because the claim under test is what those doors do.
    """

    @staticmethod
    def _settle(txn, *, submitted=None):
        """Settle *txn* through the verb, returning whether it booked a human's figure."""
        return transaction_service.settle_transaction(txn, submitted=submitted)

    @staticmethod
    def _revert(txn):
        """Put *txn* back to Projected through the ONE status door."""
        status_seam.apply_status_change(
            txn, ref_cache.status_id(StatusEnum.PROJECTED),
        )

    def test_an_undo_takes_the_figure_the_day_and_the_link(
        self, app, db, seed_user, seed_periods,
    ):
        """A typed ``$245.32`` on a statement's day: nothing of it is left."""
        with app.app_context():
            template = _make_template(seed_user)
            txn = generate_row_of(template, seed_periods[0])
            self._settle(txn, submitted=typed(Decimal("245.32")))
            db.session.flush()
            assert txn.settled_on is not None
            assert status_seam.recorded_settlement(txn) == status_seam.Settlement(
                Decimal("245.32"), MovementFigureSourceEnum.TYPED,
            )
            # A statement is recorded as having SHOWN this money, so the
            # release below has something to release.  Asserting
            # ``reconciled_by_id is None`` after a revert without this is
            # vacuous -- it passes on a build that never clears the link (found
            # by adversarial review, 2026-08-17).
            anchor = (
                db.session.query(AccountAnchorHistory)
                .filter_by(account_id=txn.account_id)
                .order_by(AccountAnchorHistory.id.desc())
                .first()
            )
            assert anchor is not None, "the fixture account carries no anchor"
            txn.reconciled_by_id = anchor.id
            db.session.flush()
            assert txn.reconciled_by_id is not None

            self._revert(txn)
            db.session.flush()

            assert txn.settled_on is None
            assert txn.reconciled_by_id is None
            assert txn.entries == []
            assert status_seam.recorded_settlement(txn) is None
            assert settled_figure(txn) is None

    def test_undo_edit_the_plan_and_pay_again_books_the_plan(
        self, app, db, seed_user, seed_periods,
    ):
        """Typed ``$245.32``, undone, re-planned at ``$610.00``, paid: ``$610.00``.

        The undo said the ``$245.32`` never happened, so nothing books it again
        (it was booked again, as typed, until step#6229).
        """
        with app.app_context():
            template = _make_template(seed_user)
            txn = generate_row_of(template, seed_periods[0])
            self._settle(txn, submitted=typed(Decimal("245.32")))
            db.session.flush()

            self._revert(txn)
            state_own_amount(txn, Decimal("610.00"))
            db.session.flush()

            booked_a_human_figure = self._settle(txn)
            db.session.flush()

            assert status_seam.recorded_settlement(txn) == status_seam.Settlement(
                Decimal("610.00"), MovementFigureSourceEnum.RESOLVED,
            )
            assert settled_figure(txn) == Decimal("610.00")
            assert txn.estimated_amount == Decimal("610.00")
            # Nobody typed anything at THIS tick, so the reconcile writer's
            # correction count does not count it (finding N-231).
            assert booked_a_human_figure is False

    def test_the_panel_OFFERS_exactly_what_the_re_settle_BOOKS(
        self, app, db, seed_user, seed_periods,
    ):
        """Finding C1, pinned: the offer and the booking are one expression.

        Both are the ``$500.00`` plan after an undo.  Measured at X-au-c3, the
        panel offered the ``$500.00`` and the tick booked the ``$245.32`` the
        revert had kept; from then until step#6229 both said ``$245.32``.
        """
        with app.app_context():
            template = _make_template(seed_user)
            txn = generate_row_of(template, seed_periods[0])
            self._settle(txn, submitted=typed(Decimal("245.32")))
            db.session.flush()
            self._revert(txn)
            db.session.flush()

            offered = priced_alone(
                transaction_service.settle_amounts_by_key, txn, amount_basis_for(txn),
            )
            assert offered == Decimal("500.00")

            self._settle(txn)
            db.session.flush()
            assert settled_figure(txn) == offered

    def test_a_figure_the_app_worked_out_is_worked_out_again(
        self, app, db, seed_user, seed_periods,
    ):
        """Paid at the plan's ``$500.00``, undone, re-planned: offered, booked at ``$610.00``."""
        with app.app_context():
            template = _make_template(seed_user)
            txn = generate_row_of(template, seed_periods[0])
            self._settle(txn)
            db.session.flush()
            assert status_seam.recorded_settlement(txn) == status_seam.Settlement(
                Decimal("500.00"), MovementFigureSourceEnum.RESOLVED,
            )

            self._revert(txn)
            state_own_amount(txn, Decimal("610.00"))
            db.session.flush()
            assert priced_alone(
                transaction_service.settle_amounts_by_key, txn, amount_basis_for(txn),
            ) == Decimal("610.00")

            self._settle(txn)
            db.session.flush()

            assert status_seam.recorded_settlement(txn) == status_seam.Settlement(
                Decimal("610.00"), MovementFigureSourceEnum.RESOLVED,
            )

    def test_a_reverted_PURCHASES_row_re_sums_its_entries(
        self, app, db, seed_user, seed_periods,
    ):
        """An undo leaves an envelope its purchases, and the next close sums them.

        ``$40.00`` bought and closed, undone, ``$12.50`` more bought: it closes
        at 40.00 + 12.50 = ``$52.50``.
        """
        with app.app_context():
            template = _make_template(seed_user)
            txn = generate_row_of(template, seed_periods[0])
            _make_entry(txn.id, seed_user["user"].id, "40.00", "Store A")
            db.session.flush()

            self._settle(txn)
            db.session.flush()
            assert status_seam.recorded_settlement(txn) == status_seam.Settlement(
                None, None,
            )
            assert txn.covering_movements == []
            assert settled_figure(txn) == Decimal("40.00")

            self._revert(txn)
            db.session.flush()
            # The row has no payment of its own to take: its purchases are the
            # record, and they stand (rulings **R-BAL82**, **R-BAL375**).
            assert status_seam.recorded_settlement(txn) is None
            assert txn.covering_movements == []
            assert settled_figure(txn) is None

            _make_entry(txn.id, seed_user["user"].id, "12.50", "Store B")
            db.session.flush()
            # ``_make_entry`` inserts by parent ID rather than through the
            # relationship, so ``txn.entries`` is still the collection the
            # FIRST settle loaded.  Expiring it is what a second REQUEST does
            # for free, and the re-sum is the thing under test.
            db.session.expire(txn, ["entries"])
            self._settle(txn)
            db.session.flush()

            assert settled_figure(txn) == Decimal("52.50")
            assert status_seam.recorded_settlement(txn) == status_seam.Settlement(
                None, None,
            )

    def test_a_reverted_row_that_is_then_CANCELLED_counts_nothing(
        self, app, db, seed_user, seed_periods,
    ):
        """Undone, then cancelled: the row holds no payment and is worth ``0``."""
        with app.app_context():
            template = _make_template(seed_user)
            txn = generate_row_of(template, seed_periods[0])
            self._settle(txn, submitted=typed(Decimal("245.32")))
            db.session.flush()
            self._revert(txn)
            status_seam.apply_status_change(
                txn, ref_cache.status_id(StatusEnum.CANCELLED),
            )
            db.session.flush()

            assert status_seam.recorded_settlement(txn) is None
            assert settled_figure(txn) is None
            assert settled_contribution(txn) == Decimal("0")


class TestAReplayedSettleIsANoOp:
    """``is_identity_move``'s firing control -- the guard the suite could not see.

    **Measured 2026-08-17: the FULL suite (9,611 tests) passed with this guard
    disabled.**  A guard whose removal no test can see is not a guard, and this
    class is what makes it one.

    It was written for a replayed manual settle, which re-derived the row and
    destroyed who wrote its figure.  It protects the ENVELOPE replay too: ``settle_from_entries``
    has preconditions a settled row fails, so without the early return a
    double-clicked Mark Paid on an already-Paid envelope answers 400 where the
    user has done nothing wrong and nothing needs doing.
    """

    def test_a_replayed_close_on_an_ENVELOPE_is_a_no_op_not_a_400(
        self, app, db, seed_user, seed_periods,
    ):
        """The identity move this guard exists for, and the only one that needs it.

        Shown to FIRE: disabling the early return in ``settle_transaction``
        raises ``ValidationError`` here instead of answering ``False``.
        """
        with app.app_context():
            template = _make_template(seed_user)
            txn = generate_row_of(template, seed_periods[0])
            _make_entry(txn.id, seed_user["user"].id, "40.00", "Store A")
            db.session.flush()

            transaction_service.settle_transaction(txn)
            db.session.flush()
            recorded = settled_figure(txn)
            day = txn.settled_on

            # The double click / stale tab / re-POST.
            assert transaction_service.settle_transaction(txn) is False
            db.session.flush()

            assert settled_figure(txn) == recorded
            assert txn.settled_on == day

    def test_it_is_NARROWER_than_the_settled_band(
        self, app, db, seed_user, seed_periods,
    ):
        """``Paid -> Received`` still owes the state machine an answer.

        A first version of this guard asked ``status_id in settled_status_ids()``
        and thereby swallowed an ILLEGAL transition, turning a designed 400 into
        a silent 200.  Only the IDENTITY move is nothing to do.

        The specimen was ``Settled -> Paid`` until plan step **balance:X-am**
        deleted the archive.  ``Paid -> Received`` is now the ONLY non-identity
        move inside the settled band -- the band is exactly those two -- so it
        is the one case that can still tell a band test from an identity test.
        Without it this guard's narrowness would be unfalsifiable.
        """
        with app.app_context():
            template = _make_template(seed_user)
            txn = generate_row_of(template, seed_periods[0])
            _make_entry(txn.id, seed_user["user"].id, "40.00", "Store A")
            db.session.flush()
            # An INCOME row, so its type-correct settle target is Received and
            # the Paid it holds is the other member of the band.
            txn.transaction_type_id = ref_cache.txn_type_id(TxnTypeEnum.INCOME)
            status_seam.apply_status_change(
                txn, ref_cache.status_id(StatusEnum.DONE),
                settlement=settlement_if_settling(
                    txn, ref_cache.status_id(StatusEnum.DONE),
                ),
            )
            db.session.flush()

            # The row holds Paid; its TYPE settles as Received, which is not
            # the status it holds -- so this is a transition, not a re-submit,
            # and the state machine refuses it.
            with pytest.raises(ValidationError):
                transaction_service.settle_transaction(txn)


class TestTheRetainedMapAnswersOnlyWhereTheGapIsREAL:
    """``retained_amounts_by_key``'s status gate, which nothing graded.

    The map's contract is narrow and its whole value is the narrowness: a
    non-``None`` entry means "this row will book something other than what you
    can SEE", so a template draws a marker without deciding anything.  A settled
    row is already showing its recorded figure
    (``row_valuation.settled_amounts_by_key``), so a marker there would tell the
    user a settled row is about to book something -- which it is not.

    **Measured 2026-08-17 by an adversarial mutation pass**: dropping the
    settled-status gate left the whole suite green, so the badge would have
    appeared on every settled envelope and every settled corrected row with
    nothing to say so.
    """

    def test_a_SETTLED_row_is_not_in_the_map(
        self, app, db, seed_user, seed_periods,
    ):
        """Settled at a typed ``$245.32``: no entry, and none after an undo either.

        The undone row's entry was the ``$245.32`` a revert kept, until
        step#6229 left it nothing to keep.
        """
        with app.app_context():
            template = _make_template(seed_user)
            txn = generate_row_of(template, seed_periods[0])
            transaction_service.settle_transaction(
                txn, submitted=typed(Decimal("245.32")),
            )
            db.session.flush()

            settled_map = transaction_service.retained_amounts_by_key(
                [txn],
            )
            assert settled_map[txn.id] is None, (
                "a settled row shows its recorded figure already; a 'will "
                "book' marker on one is a second answer to a settled question"
            )

            status_seam.apply_status_change(
                txn, ref_cache.status_id(StatusEnum.PROJECTED),
            )
            db.session.flush()

            reverted_map = transaction_service.retained_amounts_by_key(
                [txn],
            )
            assert reverted_map[txn.id] is None


class TestTheRetainedMapAnswersOnlyARetainedCORRECTION:
    """``retained_amounts_by_key`` draws the re-book badge, and it lied.

    The badge's caption is *"the figure recorded before this row was set back to
    Projected"*, so a non-``None`` value must mean exactly that.  The map
    delegated to ``fixed_settle_amount``, whose FIRST arm is the purchases sum
    -- so every unsettled ENVELOPE carrying a purchase came back with a figure
    and got the badge, on a row that has never settled and records nothing
    (neutral review, 2026-08-18).  The function's own docstring already said
    such a row must answer ``None``.
    """

    def test_a_never_settled_envelope_with_a_purchase_gets_no_badge(
        self, app, db, seed_user, seed_periods,
    ):
        """The defect, stated as the row that produced it.

        A `$400.00` envelope with one `$25.00` purchase, never settled.  The
        cell already renders `25 / 400`; the badge would append `$25.00` again
        under a sentence that is false for this row.
        """
        with app.app_context():
            template = _make_template(seed_user, amount="400.00")
            txn = generate_row_of(template, seed_periods[0])
            _make_entry(txn.id, seed_user["user"].id, "25.00", "Milk")
            db.session.flush()

            assert status_seam.recorded_settlement(txn) is None, "fixture: nothing recorded"
            assert transaction_service.retained_amounts_by_key(
                [txn],
            ) == {txn.id: None}

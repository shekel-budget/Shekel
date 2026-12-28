"""An envelope closed by hand and undone reads, everywhere, as one never paid (step#6229); and
ruling R-BAL68: a close standing on a paid envelope is not a purchase.
"""

from decimal import Decimal

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.services import (
    carry_forward_service,
    cash_ledger,
    entry_service,
    status_seam,
    transaction_service,
    transfer_service,
)
from app.services.movement_account import owner_accounts
from app.services.balance_at import BalanceContext
from app.services.cash_ledger._amounts import _entry_aware_amount
from app.services.dashboard_service._bills import _entry_progress_fields
from app.services.dashboard_service._pulse import _row_still_due
from app.services.entry_service import (
    EntryDetails,
    build_entry_lists_dict,
    build_entry_sums_dict,
)
from app.services.pay_calendar import FiledRow, calendar_for
from tests._empty import EMPTY_DICT, EMPTY_LIST
from tests._events import event_of, events_of, payment_of
from tests._paid_on import paid_on
from tests._test_helpers import (
    create_savings_account,
    generate_row_of,
    planted_basis,
    priced_alone,
    typed,
)

from ._helpers import _bill, _settle, _revert, _settled_pair


def _undone_manual_close(seed_user, period, *, budget="100.00", close="120.00"):
    """A purchase-tracked envelope, no purchases, paid at a typed figure and undone.

    Returns the envelope, which holds nothing.
    """
    envelope = _bill(seed_user, period, budget, is_envelope=True)
    _settle(envelope, submitted=typed(Decimal(close)))
    db.session.flush()
    assert payment_of(envelope).amount == Decimal(close)
    _revert(envelope)
    db.session.flush()
    assert not events_of(envelope)
    return envelope


class TestAnUndoneCloseReadsAsNeverPaid:
    """Every reader of an envelope's purchases or budget, on one worked row.

    A `$100.00` envelope with no purchases, paid at a typed `$120.00` and
    undone (step#6229's first Decision): the `$120.00` is gone, so each reader
    answers the `$100.00` plan and no purchase.  Until then the payment stayed on
    the row un-dated, and these cases held each reader to ``purchases`` rather
    than ``entries`` (ruling **R-BAL68**), whose live subject now is a close
    that stands: :meth:`test_a_settled_manual_close_envelope_lists_no_purchase`.
    The two cases on the kept payment's own day and its own tick went with it.
    """

    def test_the_fold_holds_the_plan_not_the_undone_close(
        self, app, seed_user, seed_periods,
    ):
        """An undone row is worth its PLAN: ``$100.00``, never the ``$120.00``."""
        with app.app_context():
            envelope = _undone_manual_close(seed_user, seed_periods[0])
            basis = planted_basis(envelope)
            assert _entry_aware_amount(envelope, basis) == Decimal("100.00")

    def test_carry_forward_rolls_the_whole_budget(
        self, app, seed_user, seed_periods,
    ):
        """Carry forward finds ``$0.00`` spent and ``$100.00`` left over."""
        with app.app_context():
            envelope = _undone_manual_close(seed_user, seed_periods[0])
            preview = carry_forward_service.preview_carry_forward(
                seed_periods[0].id, seed_periods[1].id, seed_user["scenario"].id,
                balance_ctx=BalanceContext.build(seed_user["user"].id),
            )
            plan = next(p for p in preview.plans if p.item.id == envelope.id)
            assert plan.kind == carry_forward_service.PLAN_KIND_ENVELOPE
            assert plan.entries_sum == Decimal("0.00")
            assert plan.leftover == Decimal("100.00")

    def test_carry_forward_executes_the_whole_budget(
        self, app, seed_user, seed_periods,
    ):
        """The execute arm reads the same purchases the preview did."""
        with app.app_context():
            envelope = _undone_manual_close(seed_user, seed_periods[0])
            target = generate_row_of(envelope.template, seed_periods[1])
            db.session.flush()
            basis = planted_basis(envelope, target)
            assert priced_alone(cash_ledger.amounts_by_key, target, basis) == Decimal("100.00")

            count = carry_forward_service.carry_forward_unpaid(
                seed_periods[0].id, seed_periods[1].id, seed_user["scenario"].id,
                balance_ctx=BalanceContext.build(seed_user["user"].id),
            )
            db.session.flush()

            assert count == 1
            assert priced_alone(
                cash_ledger.amounts_by_key, target, planted_basis(envelope, target),
            ) == Decimal("200.00"), "the whole `$100.00` rolled"
            assert envelope.status.is_settled
            assert status_seam.recorded_settlement(envelope) == status_seam.Settlement(
                None, None,
            )
            assert not events_of(envelope)

    def test_the_dashboards_still_due_reads_the_whole_budget(
        self, app, seed_user, seed_periods,
    ):
        """The dashboard still counts the whole ``$100.00`` as due."""
        with app.app_context():
            envelope = _undone_manual_close(seed_user, seed_periods[0])
            assert _row_still_due(
                envelope, Decimal("100.00"), Decimal("100.00"),
            ) == Decimal("100.00")

    def test_the_grids_sums_list_and_refresh_read_no_purchases(
        self, app, seed_user, seed_periods,
    ):
        """The grid adds up no purchases for it and lists none, before a refresh and after."""
        with app.app_context():
            envelope = _undone_manual_close(seed_user, seed_periods[0])
            budgets = {envelope.id: Decimal("100.00")}
            assert build_entry_sums_dict(
                [envelope], budgets, owner_accounts(envelope.user_id),
            ) == EMPTY_DICT
            periods = {
                envelope.pay_period_id: calendar_for(
                    seed_user["user"].id,
                ).require_period(FiledRow.for_row(envelope)),
            }
            listed = build_entry_lists_dict(
                [envelope], budgets, periods,
                owner_accounts(envelope.user_id),
                envelope.user_id,
            )
            assert listed[envelope.id].lines == EMPTY_LIST
            assert entry_service.get_entries_for_transaction(
                envelope.id, seed_user["user"].id,
            ) == EMPTY_LIST

    def test_the_dashboards_progress_reads_no_purchases(
        self, app, seed_user, seed_periods,
    ):
        """The dashboard shows it as tracked, with no total spent."""
        with app.app_context():
            envelope = _undone_manual_close(seed_user, seed_periods[0])
            progress = _entry_progress_fields(envelope, Decimal("100.00"))
            assert progress["is_tracked"] is True
            assert progress["entry_total"] is None

    def test_a_re_settle_after_one_real_purchase_offers_and_books_the_purchase(
        self, app, seed_user, seed_periods,
    ):
        """The offer equals the booking: the `$30.00` bought, nothing of the `$120.00`."""
        with app.app_context():
            envelope = _undone_manual_close(seed_user, seed_periods[0])
            entry_service.create_entry(
                envelope.id, seed_user["user"].id,
                EntryDetails(
                    figure=typed(Decimal("30.00")), description="Kroger",
                    purchased_on=seed_periods[0].start_date,
                ),
            )
            db.session.flush()
            assert sum(one.amount for one in events_of(envelope)) == Decimal("30.00")
            basis = planted_basis(envelope)
            assert priced_alone(
                transaction_service.settle_amounts_by_key, envelope, basis,
            ) == Decimal("30.00")

            _settle(envelope)
            db.session.flush()

            assert status_seam.recorded_settlement(envelope) == status_seam.Settlement(
                None, None,
            )
            # The purchase carries the `$30.00`; the row, closed from its
            # purchases, has no covering movement and is worth nothing of its
            # own (ruling R-BAL81).
            assert envelope.covering_movements == EMPTY_LIST
            assert paid_on(envelope, envelope.account_id) == Decimal("0")
            assert [
                cash_ledger.movement_cash_leg(envelope, entry)
                for entry in envelope.entries
            ] == [Decimal("-30.00")]

    def test_a_settled_manual_close_envelope_lists_no_purchase(
        self, app, seed_user, seed_periods,
    ):
        """The live class: 8 production envelopes (`$794.79`) read their own close as a
        purchase.
        """
        with app.app_context():
            envelope = _bill(seed_user, seed_periods[0], "100.00", is_envelope=True)
            _settle(envelope)
            db.session.flush()
            assert payment_of(envelope).amount == Decimal("100.00")
            budgets = {envelope.id: Decimal("100.00")}
            assert build_entry_sums_dict(
                [envelope], budgets, owner_accounts(envelope.user_id),
            ) == EMPTY_DICT
            assert _entry_progress_fields(envelope, Decimal("100.00"))["entry_total"] is None
            assert entry_service.get_entries_for_transaction(
                envelope.id, seed_user["user"].id,
            ) == EMPTY_LIST

    def test_an_undone_transfer_moved_to_another_account_is_paid_there(
        self, app, seed_user, seed_periods,
    ):
        """Paid to Savings, undone, moved to Other Savings, paid: recorded there alone.

        The undo leaves neither side a record, so the move carries none, and the
        next settle records the to-side on the account the transfer is on.
        """
        with app.app_context():
            savings = create_savings_account(
                seed_user, db.session, "Savings", Decimal("0.00"),
            )
            other = create_savings_account(
                seed_user, db.session, "Other Savings", Decimal("0.00"),
            )
            xfer, _, _ = _settled_pair(
                seed_user, seed_periods[0], to_account=savings,
            )
            transfer_service.update_transfer(
                xfer.id, seed_user["user"].id,
                status_id=ref_cache.status_id(StatusEnum.PROJECTED),
            )
            db.session.flush()
            assert not events_of(xfer)
            transfer_service.update_transfer(
                xfer.id, seed_user["user"].id, to_account_id=other.id,
            )
            db.session.flush()
            assert not events_of(xfer)
            transfer_service.settle_transfer(xfer.id, seed_user["user"].id)
            db.session.flush()
            assert [side.account_id for side in event_of(xfer).sides] == [
                seed_user["account"].id, other.id,
            ]

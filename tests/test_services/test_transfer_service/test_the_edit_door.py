"""The edit door, transfer_service.update_transfer: what each edit writes on the transfer's row
(amount, paid, period, category, notes, override, settle day), the figure an unsettled transfer
refuses and a revert clears, and the edits it refuses (another user's, a missing or a hidden
transfer, a bad amount, another user's period).
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.models.ref import Status
from app.services import transfer_service
from app.utils.dates import display_today
from app.exceptions import NotFoundError, ValidationError
from app.extensions import db
from app.models.amount_ownership import AmountOwnership
from tests._events import event_of, events_of, side_on
from tests._test_helpers import (
    an_entered_day,
    create_transfer,
    on_both_sides,
    record_paydays_across_a_hole,
    rhythm_of,
    transfer_amount,
)

from ._helpers import _create_basic_transfer, _reread


# ── Update Tests ───────────────────────────────────────────────────


class TestUpdateTransfer:
    """Tests for transfer_service.update_transfer."""

    def test_an_amount_edit_writes_the_transfers_amount(self, app, transfer_data):
        """An amount edit writes the new amount on the transfer's row.

        What the edit wrote, re-read from the database (ruling R-BAL290
        part 1).  It also priced both legs until plan step
        ``balance:X-bi-6-4d-2``'s checkpoint 2e-2b-1b-1; what a side shows of
        the row's amount is ``test_transfer_legs/test_what_a_side_shows.py``'s
        ``TestBothSidesShowTheTransfer`` now.  The one copy of a pair: the
        invariant group's ``test_amounts_always_match_after_update`` made the
        same edit at $777.77 and was deleted there.  Renamed from
        ``test_an_amount_edit_reprices_both_legs``, and before that
        ``test_amount_syncs_shadows``.
        """
        with app.app_context():
            td = transfer_data
            xfer_id = _create_basic_transfer(td).id

            transfer_service.update_transfer(
                xfer_id, td["user"].id,
                amount_ownership=AmountOwnership.own(Decimal("400.00")),
            )

            assert _reread(xfer_id).amount == Decimal("400.00")

    def test_a_paid_edit_settles_the_transfer_and_dates_both_sides_records(
        self, app, transfer_data,
    ):
        """Marking Paid writes Paid on the transfer's row and a dated record on each side.

        The transfer's status is the one status; the day is the one thing
        still held per side (:func:`tests._events.side_on`), where each
        shadow said Paid until plan step ``balance:X-bi-6-4d-2`` (ruling
        R-BAL167 class 1).  The row is re-read from the database since that
        step's checkpoint 2e-2b-1b-1 (ruling R-BAL290 part 1).  The one copy
        of a pair: the invariant group's line-for-line twin,
        ``test_statuses_always_match_after_update``, was deleted there.
        Renamed from ``test_status_syncs_shadows``.
        """
        with app.app_context():
            td = transfer_data
            xfer = _create_basic_transfer(td)
            xfer_id = xfer.id
            sides = (xfer.from_account_id, xfer.to_account_id)
            paid_id = ref_cache.status_id(StatusEnum.DONE)

            transfer_service.update_transfer(
                xfer_id, td["user"].id, status_id=paid_id,
            )

            row = _reread(xfer_id)
            assert row.status_id == paid_id
            moved = event_of(row)
            for account_id in sides:
                assert side_on(moved, account_id).bank_day is not None

    def test_a_period_edit_writes_the_transfers_period(self, app, transfer_data):
        """A period edit writes the new period on the transfer's row.

        What the edit wrote, re-read from the database (ruling R-BAL290
        part 1).  It also read both legs' periods until plan step
        ``balance:X-bi-6-4d-2``'s checkpoint 2e-2b-1b-1; what a side shows of
        the row's period is ``test_transfer_legs/test_what_a_side_shows.py``'s
        ``TestBothSidesShowTheTransfer`` now.  The one copy of a pair: the
        invariant group's ``test_periods_always_match_after_update`` made the
        same edit to the fourth period and was deleted there.  Renamed from
        ``test_a_period_edit_moves_both_legs``, and before that
        ``test_period_syncs_shadows``.
        """
        with app.app_context():
            td = transfer_data
            xfer_id = _create_basic_transfer(td).id
            new_period = td["periods"][2]

            transfer_service.update_transfer(
                xfer_id, td["user"].id, pay_period_id=new_period.id,
            )

            assert _reread(xfer_id).pay_period_id == new_period.id

    def test_a_category_edit_files_the_transfer_under_it(self, app, transfer_data):
        """A category edit writes the new category on the transfer's row.

        It read the two shadow rows' categories until plan step
        ``balance:X-bi-6-4d-2``, whose create door stopped writing them
        (ruling R-BAL167 class 1).  **Its edit moved nothing**: the transfer
        is created under Rent and the edit named Rent, a no-op in the shadow
        version too; re-pointed onto the transfer and its legs, it PASSED with
        the edit's category arm deleted (measured at checkpoint 2e-2a-2).  The edit
        names Groceries now, a category the transfer is not under (the
        coordinator's ruling, 2026-10-13).  It also read both legs'
        categories until that step's checkpoint 2e-2b-1b-1, which re-reads
        the row from the database instead (ruling R-BAL290 part 1); what a
        side shows of the row's category is ``test_transfer_legs/test_what_a_side_shows.py``'s
        ``TestBothSidesShowTheTransfer``.  Renamed from
        ``test_a_category_edit_files_the_transfer_and_both_legs_under_it``,
        and before that ``test_category_updates_both_shadows``.
        """
        with app.app_context():
            td = transfer_data
            xfer = _create_basic_transfer(td)
            groceries_id = td["categories"]["Groceries"].id
            # A guard on the INPUT, not a read: the edit must move the
            # category, or the case grades nothing it names.
            assert xfer.category_id != groceries_id

            transfer_service.update_transfer(
                xfer.id, td["user"].id, category_id=groceries_id,
            )

            assert _reread(xfer.id).category_id == groceries_id

    def test_a_notes_edit_writes_the_notes_and_leaves_the_amount(
        self, app, transfer_data,
    ):
        """A notes edit writes the transfer's notes and leaves its amount as it was.

        It compared the two shadow rows' amounts before and after the edit
        until plan step ``balance:X-bi-6-4d-2``, and from that step's create
        door on both reads ran over none (a vacuous read, measured at its
        checkpoint 2e-2a-2).  It then priced both legs before and after the
        edit until that step's checkpoint 2e-2b-1b-1, which reads the row's
        amount, re-read from the database (ruling R-BAL290 part 1): a side's
        price is the row's amount, which ``test_transfer_legs/test_what_a_side_shows.py``'s
        ``TestBothSidesShowTheTransfer`` grades.  Renamed from
        ``test_a_notes_edit_leaves_both_legs_priced_as_they_were``, and
        before that ``test_notes_does_not_touch_shadows``.
        """
        with app.app_context():
            td = transfer_data
            xfer_id = _create_basic_transfer(td).id

            transfer_service.update_transfer(
                xfer_id, td["user"].id, notes="Updated notes",
            )

            row = _reread(xfer_id)
            assert (row.notes, transfer_amount(row)) == ("Updated notes", Decimal("250.00"))

    def test_a_figure_on_an_unsettled_transfer_is_refused(self, app, transfer_data):
        """A figure records a settle, so an unsettled pair cannot be handed one.

        **This asserted the opposite until plan step X-au-c3** -- an
        ``actual_amount`` handed to ``update_transfer`` was written onto both
        shadows whatever their status.  A figure now RECORDS what moved, and
        the seam keeps one off a row whose money has not
        (``reject_settlement_without_settled_status``); the service refuses
        the request with a designed 400 before any write.

        No form can produce it: the correction box renders only on a settled
        row.  To record a figure, settle the transfer -- the same act that
        records one.  Stated here rather than quietly rewritten, because it is a
        BEHAVIOUR change and belongs in the commit message.

        "Before any write" is read off each SIDE's payment record since plan
        step ``balance:X-bi-6-4d-2``, where it asked each of the two shadow
        rows, which that step's create door no longer writes (ruling R-BAL167
        class 1).
        """
        with app.app_context():
            td = transfer_data
            xfer = _create_basic_transfer(td)

            with pytest.raises(ValidationError, match="is not settling"):
                transfer_service.update_transfer(
                    xfer.id, td["user"].id, figure=Decimal("245.00")
                )

            assert not events_of(xfer)

    def test_an_override_edit_flags_the_transfer(self, app, transfer_data):
        """An override edit writes the flag on the transfer's row.

        What the edit wrote, re-read from the database (ruling R-BAL290
        part 1).  It also read both legs' flags until plan step
        ``balance:X-bi-6-4d-2``'s checkpoint 2e-2b-1b-1; what a side shows of
        the row's flag is ``test_transfer_legs/test_what_a_side_shows.py``'s
        ``TestBothSidesShowTheTransfer`` now.  Renamed from
        ``test_an_override_edit_reaches_the_transfer_and_both_legs``, and
        before that ``test_is_override_syncs_shadows``.
        """
        with app.app_context():
            td = transfer_data
            xfer_id = _create_basic_transfer(td).id

            transfer_service.update_transfer(
                xfer_id, td["user"].id, is_override=True,
            )

            assert _reread(xfer_id).is_override is True

    def test_wrong_user_rejected(self, app, transfer_data, second_user):
        """Update by non-owner raises NotFoundError."""
        with app.app_context():
            td = transfer_data
            xfer = _create_basic_transfer(td)

            with pytest.raises(NotFoundError):
                transfer_service.update_transfer(
                    xfer.id, second_user["user"].id,
                    amount_ownership=AmountOwnership.own(Decimal("100")),
                )

    def test_nonexistent_rejected(self, app, transfer_data):
        """Update of non-existent transfer raises NotFoundError."""
        with app.app_context():
            with pytest.raises(NotFoundError):
                transfer_service.update_transfer(
                    99999, transfer_data["user"].id,
                    amount_ownership=AmountOwnership.own(Decimal("100")),
                )

    def test_update_soft_deleted_transfer_raises_not_found(self, app, transfer_data):
        """Verify that calling update_transfer on a soft-deleted transfer
        raises NotFoundError, not a misleading data integrity ValidationError.
        The transfer service treats soft-deleted transfers as non-existent to
        prevent confusing error messages during debugging.

        An EDIT refusal, moved here from ``TestSoftDeleteHandling`` at plan
        step ``balance:X-bi-6-4d-2``'s checkpoint 2e-2b-2a, which merged that
        group's delete cases into :class:`TestDeleteTransfer` (ruling
        R-BAL290 part 2).
        """
        with app.app_context():
            td = transfer_data
            xfer = _create_basic_transfer(td)
            xfer_id = xfer.id

            transfer_service.hide_transfer(xfer_id, td["user"].id)
            db.session.flush()

            with pytest.raises(NotFoundError, match="not found"):
                transfer_service.update_transfer(
                    xfer_id, td["user"].id,
                    amount_ownership=AmountOwnership.own(Decimal("500.00")),
                )

    @pytest.mark.parametrize("amount, said", [
        (Decimal("0"), "Transfer amount must be positive."),
        (Decimal("-100"), "Transfer amount must be positive."),
        ("not-a-number", "Invalid amount: 'not-a-number'.  Must be a positive number."),
    ])
    def test_validates_positive_amount(self, app, transfer_data, amount, said):
        """An amount that is zero, negative or no number is refused."""
        with app.app_context():
            td = transfer_data
            xfer = _create_basic_transfer(td)

            with pytest.raises(ValidationError) as refused:
                transfer_service.update_transfer(
                    xfer.id, td["user"].id, amount_ownership=AmountOwnership.own(amount),
                )
            assert str(refused.value) == said

    def test_validates_period_ownership(self, app, transfer_data, second_user):
        """Update with period belonging to another user raises NotFoundError."""
        with app.app_context():
            td = transfer_data
            xfer = _create_basic_transfer(td)

            other_periods = record_paydays_across_a_hole(
                user_id=second_user["user"].id,
                first_payday=date(2026, 6, 1),
                num_periods=2,
                rhythm=rhythm_of(14),
            )
            db.session.flush()

            with pytest.raises(NotFoundError):
                transfer_service.update_transfer(
                    xfer.id, td["user"].id, pay_period_id=other_periods[0].id
                )

    def test_a_category_cleared_to_none_leaves_the_transfer_under_none(
        self, app, transfer_data,
    ):
        """Clearing the category leaves the row under none.

        What the edit wrote, re-read from the database (ruling R-BAL290
        part 1).  It also read both legs' categories, as PROJECTION reads,
        until plan step ``balance:X-bi-6-4d-2``'s checkpoint 2e-2b-1b-2: both
        rows of ``test_transfer_legs/test_what_a_side_shows.py``'s ``TestBothSidesShowTheTransfer``
        carried a category until then, so a side that answered some category
        for a transfer filed under NONE failed only those reads (measured at
        checkpoint 2e-2b-1b-1, by a mutant answering ``-1`` for a missing
        category).  That table holds a transfer filed under no category
        since checkpoint 2e-2b-1b-2, and grades what a side shows of it.
        Renamed from ``test_a_category_cleared_to_none_clears_both_legs``,
        and before that ``test_category_set_to_none_propagates_none``.
        """
        with app.app_context():
            td = transfer_data

            xfer = create_transfer(
                td, td["account"], td["savings_account"], td["periods"][0],
                amount=Decimal("100"),
            )
            transfer_service.update_transfer(
                xfer.id, td["user"].id, category_id=td["categories"]["Rent"].id,
            )
            # A guard on the INPUT, not a read: the clear must have a category to clear.
            assert _reread(xfer.id).category_id == td["categories"]["Rent"].id

            transfer_service.update_transfer(
                xfer.id, td["user"].id, category_id=None,
            )

            assert _reread(xfer.id).category_id is None

    def test_an_undo_is_what_clears_a_settled_transfers_figure(self, app, transfer_data):
        """Paid at a typed ``$100.00`` and undone: both records and the one figure go.

        step#6229's first Decision, under ruling#2030: the payment is stored
        only while the transfer is paid.  It returns the draft of plan step
        X-au-c3 the developer's 2026-08-17 ruling had reversed, when the
        full-edit popover told the user to revert in order to edit and a
        revert that cleared the figure lost what they had read off a statement.
        """
        with app.app_context():
            td = transfer_data
            xfer = _create_basic_transfer(td)

            transfer_service.update_transfer(
                xfer.id, td["user"].id,
                status_id=ref_cache.status_id(StatusEnum.DONE),
                figure=Decimal("100"),
            )
            assert event_of(xfer).amount == Decimal("100")

            transfer_service.update_transfer(
                xfer.id, td["user"].id,
                status_id=ref_cache.status_id(StatusEnum.PROJECTED),
            )

            db.session.expire_all()
            assert not events_of(xfer)
            assert xfer.settled_figure is None

    def test_settle_day_defaults_to_today_when_omitted(self, app, transfer_data):
        """F-048 / C-22: settling with no explicit day defaults to the user's today.

        Defense-in-depth for the route layer: any caller that
        forgets to pass a settle day when transitioning to a settled
        status (Paid/Received/Settled) still produces side records with
        a recorded ``settled_on`` day -- the Spending page's "Bills
        on time" relies on it.  Each side's day is its payment RECORD's
        since plan step ``balance:X-bi-6-4d-2``; the shadows carried it until
        then (ruling R-BAL167 class 1, plan step balance:X-bi-6-4d-2).
        """
        with app.app_context():
            td = transfer_data
            xfer = _create_basic_transfer(td)
            done_status = db.session.query(Status).filter_by(name="Paid").one()
            assert done_status.is_settled is True

            transfer_service.update_transfer(
                xfer.id, td["user"].id, status_id=done_status.id
            )
            db.session.flush()

            moved = event_of(xfer)
            for account_id in (xfer.from_account_id, xfer.to_account_id):
                assert side_on(moved, account_id).bank_day is not None, (
                    f"The side on account {account_id} has no day "
                    f"after settle without explicit kwarg; defense-in-depth "
                    f"failed."
                )

    def test_an_explicit_day_wins_over_the_default_on_a_settle(self, app, transfer_data):
        """F-048 / C-22: an explicit settle DAY takes precedence over today.

        **This test asserted that ``settled_on=None`` could settle a transfer
        with NO day, and it pinned the defect** (finding **N-183**).  That is
        precisely the row the balance walk refused then -- a
        settled row whose money moved on no recorded day -- so the assertion
        was defending a 500 on every balance surface that folds the pair.  The
        caller it named is gone too: ``_apply_shadow_update`` passed an explicit
        ``None`` on a revert until plan step X-f1b0, and that was a second
        statement of the seam's own clear-on-leaving-the-band rule (finding
        **N-178**'s other half), not a value anything needed.

        What the rule really is, and what is pinned here: an explicit day wins
        over the default, and the default is the user's today.  Each side's day
        is read off its payment RECORD since plan step ``balance:X-bi-6-4d-2``
        (ruling R-BAL167 class 1, plan step balance:X-bi-6-4d-2).
        """
        with app.app_context():
            td = transfer_data
            xfer = _create_basic_transfer(td)
            done_status = db.session.query(Status).filter_by(name="Paid").one()

            # Settle and correct in one call: the explicit day must survive
            # the seam's "stamp today on first entry" default.
            explicit = display_today() - timedelta(days=5)
            transfer_service.update_transfer(
                xfer.id, td["user"].id,
                status_id=done_status.id,
                side_days=on_both_sides(
                    xfer.from_account_id, xfer.to_account_id,
                    an_entered_day(explicit),
                ),
            )
            db.session.flush()
            moved = event_of(xfer)
            for account_id in (xfer.from_account_id, xfer.to_account_id):
                day = side_on(moved, account_id).bank_day.day
                assert day == explicit, (
                    f"The side on account {account_id} took the default day "
                    f"{day} instead of the explicit {explicit}."
                )

    def test_settle_day_cleared_on_revert_to_non_settled(self, app, transfer_data):
        """F-048 / C-22: reverting to non-settled clears the stale settle day.

        Maintains the settled-iff-dated invariant: a Paid
        transfer reverted to Projected must have its sides'
        settle day cleared, otherwise a
        future settle would silently inherit the stale timestamp.  Each
        side's day is its payment RECORD's since plan step
        ``balance:X-bi-6-4d-2``; the shadows carried it until then (ruling
        R-BAL167 class 1, plan step balance:X-bi-6-4d-2).
        """
        with app.app_context():
            td = transfer_data
            xfer = _create_basic_transfer(td)
            done_status = db.session.query(Status).filter_by(name="Paid").one()
            projected_status = (
                db.session.query(Status).filter_by(name="Projected").one()
            )
            sides = (xfer.from_account_id, xfer.to_account_id)

            # Settle (the seam records the user's today).
            transfer_service.update_transfer(
                xfer.id, td["user"].id, status_id=done_status.id,
            )
            db.session.flush()
            moved = event_of(xfer)
            for account_id in sides:
                assert side_on(moved, account_id).bank_day is not None

            # Revert to Projected with no explicit day.
            transfer_service.update_transfer(
                xfer.id, td["user"].id, status_id=projected_status.id,
            )
            db.session.flush()
            assert not events_of(xfer), (
                "A side retained a stale settle day after revert to "
                "Projected; the F-048 invariant is violated."
            )

    def test_a_combined_edit_writes_every_field_it_names(
        self, app, transfer_data,
    ):
        """An amount, Paid and a period in ONE edit land on the row; the settle stores the amount.

        The settle runs after the amount is written (``_update`` applies a
        stated amount before its settle dispatch; the period this edit also
        moves is written after the settle), so the transfer stores the
        $999.99 the same edit wrote as its settled figure, with each side's
        record dated, where the $250.00 the transfer was created at would be
        a settle that ran first.  The figure is the TRANSFER's, its one home
        since plan step ``balance:X-bi-6-4d-2``'s 4d-4 half (rulings
        **R-BAL365**, **R-BAL366**), where each side's record carried a copy
        until then.  The row is re-read from the database and each side's
        day is the bank's on that account (:func:`tests._events.side_on`).
        Moved here from
        the invariant group as ``test_multiple_updates_maintain_invariants``
        at plan step ``balance:X-bi-6-4d-2``'s checkpoint 2e-2b-1b-1 (ruling
        R-BAL290 part 1), where it read both legs' periods and, after the
        settle, their prices, and not the records' amounts.  A side's period
        is ``test_transfer_legs/test_what_a_side_shows.py``'s ``TestBothSidesShowTheTransfer``; a
        SETTLED side's price is not, since that table holds no settled row,
        but ``test_transfer_legs/test_the_grids_legs.py``'s
        ``TestTheLegMapProducers``'
        ``test_both_legs_of_a_settled_transfer_record_its_figure_beside_the_plan``
        and ``TestALegIsValuedAsItsParent``'
        ``test_a_settled_from_side_leg_is_worth_the_transfers_figure_and_not_its_plan``
        (the review of that checkpoint measured both failing under a mutant
        pricing a settled side at $0).
        """
        with app.app_context():
            td = transfer_data
            xfer = _create_basic_transfer(td)
            xfer_id = xfer.id
            sides = (xfer.from_account_id, xfer.to_account_id)
            paid_id = ref_cache.status_id(StatusEnum.DONE)
            period_id = td["periods"][4].id

            transfer_service.update_transfer(
                xfer_id, td["user"].id,
                amount_ownership=AmountOwnership.own(Decimal("999.99")),
                status_id=paid_id,
                pay_period_id=period_id,
            )

            row = _reread(xfer_id)
            assert (row.amount, row.status_id, row.pay_period_id) == (
                Decimal("999.99"), paid_id, period_id,
            )
            moved = event_of(row)
            assert moved.amount == Decimal("999.99")
            for account_id in sides:
                assert side_on(moved, account_id).bank_day is not None

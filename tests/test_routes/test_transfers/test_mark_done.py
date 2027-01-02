"""Transfer route tests: mark-done, and the day each side's money moved."""

from datetime import timedelta

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.services import transfer_service
from app.utils.dates import display_today
from tests._events import event_of, side_on
from tests._ledger_reads import net_booked_by_day
from tests._test_helpers import an_entered_day, on_both_sides

from ._helpers import _create_savings_account, _create_transfer


class TestMarkDone:
    """Tests for POST /transfers/instance/<id>/mark-done."""

    def test_mark_done_transfer_sets_the_settle_day_on_both_sides(
        self, app, auth_client, seed_user, seed_periods_today
    ):
        """POST /transfers/instance/<id>/mark-done dates both sides.

        F-048 / C-22: parity with ``transactions.mark_done``.
        Settling a transfer must record when it was settled so
        the Spending page's "Bills on time" and any other
        report that reads the settle day work.  Both sides are
        checked because a transfer has no one day of its own: each
        side's money moves on its own day since plan step
        ``balance:X-bi-6-4d-2``, and the transfer's status is the one
        status (ruling R-BAL167 class 1, plan step balance:X-bi-6-4d-2).
        Named ``..._on_both_shadows`` until plan step
        ``balance:X-bi-6-4d-2``, which births no shadow; its count of two
        went too (ruling R-BAL167 class 1, plan step balance:X-bi-6-4d-2).
        """
        with app.app_context():
            savings = _create_savings_account(seed_user)
            xfer = _create_transfer(seed_user, seed_periods_today, savings)

            response = auth_client.post(
                f"/transfers/instance/{xfer.id}/mark-done"
            )
            assert response.status_code == 200

            db.session.expire_all()
            assert db.session.get(Transfer, xfer.id).status_id == (
                ref_cache.status_id(StatusEnum.DONE)
            )
            paid = event_of(xfer)
            for account_id in (xfer.from_account_id, xfer.to_account_id):
                assert side_on(paid, account_id).bank_day is not None, (
                    f"The side on account {account_id} has no bank day "
                    f"after mark-done; the F-048 parity gap is back."
                )

    def test_re_marking_a_settled_transfer_does_not_re_date_it(
        self, app, auth_client, seed_user, seed_periods_today
    ):
        """A replayed mark-done leaves a settled transfer's money where it is.

        Finding **N-178**, reproduced before it was fixed: ``done -> done`` is a
        legal transition and neither mark-done route gates on status, so a stale
        page, a second tab or a replayed POST re-submits the settle.  The route
        used to pass ``settled_on=db.func.now()`` explicitly, and
        ``update_transfer``'s explicit-day branch wrote both shadows
        VERBATIM after the status seam has already preserved the existing
        instant -- so the re-submit moved the money to today.  Since plan step
        E1a a settle's civil day IS the posted ``entry_date``, which is why this
        asserts the LEDGER and not only the column: measured at the defective
        commit, a transfer settled 7 days earlier gained a reversal at its real
        settle day plus a fresh posting at today.

        This is finding N-146 through a second door.  N-146's fix was in the
        seam; nothing stopped a caller overriding the seam, and that is what
        both mark-done routes did.

        Each side's day is asked on that side; the twins keep no
        day (ruling R-BAL167 class 1, plan step balance:X-bi-6-4d-2).
        """
        with app.app_context():
            savings = _create_savings_account(seed_user)
            xfer = _create_transfer(seed_user, seed_periods_today, savings)
            sides = (xfer.from_account_id, xfer.to_account_id)

            assert auth_client.post(
                f"/transfers/instance/{xfer.id}/mark-done"
            ).status_code == 200

            # Back-date THROUGH the service, so the posted ledger follows the
            # column.  Setting the attribute directly would leave the ledger at
            # today and the assertion below could pass on a stale ledger rather
            # than on a preserved one -- the control has to start from the state
            # a genuinely week-old settle is really in.
            settled_a_week_ago = display_today() - timedelta(days=7)
            transfer_service.update_transfer(
                xfer.id, seed_user["user"].id,
                side_days=on_both_sides(
                    xfer.from_account_id, xfer.to_account_id,
                    an_entered_day(settled_a_week_ago),
                ),
            )
            db.session.commit()

            def _ledger_days():
                return sorted(net_booked_by_day(db.session, xfer.scenario_id))

            days_before = _ledger_days()
            assert days_before == [settled_a_week_ago]
            side_days_before = {
                account_id: side_on(event_of(xfer), account_id).bank_day
                for account_id in sides
            }
            assert None not in side_days_before.values(), (
                "fixture left a side undated"
            )

            # The replay.
            assert auth_client.post(
                f"/transfers/instance/{xfer.id}/mark-done"
            ).status_code == 200

            db.session.expire_all()
            for account_id in sides:
                moved = (
                    side_on(event_of(xfer), account_id).bank_day.day
                    - side_days_before[account_id].day
                ).days
                assert moved == 0, (
                    f"The side on account {account_id} was re-dated by "
                    f"{moved} days by a replayed mark-done (N-178)."
                )
            assert _ledger_days() == days_before, (
                "The replayed mark-done moved the posted ledger: "
                f"{days_before} -> {_ledger_days()} (N-178)."
            )

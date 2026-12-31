"""The popover's Actual box (ruling R-FF): rendered exactly where the settle honours a typed
figure, and what a re-settle books is what the offer showed.
"""

import re
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import status_seam, transaction_service
from app.services.cash_ledger import amounts_by_key
from app.services.row_valuation import settled_figure
from app.utils.dates import display_today
from tests._events import bought, paid, payment_of, reopened
from tests._test_helpers import (
    amount_basis_for,
    create_envelope_txn,
    priced_alone,
    leftover_answer_for,
)
from tests.test_routes._undo_button import said

from ._helpers import _gas_envelope, _full_edit_save


class TestTheActualBoxExistsOnlyWhereTheSettleHonoursIt:
    """Ruling **R-FF** on the popover: correctable iff the MANUAL branch."""

    def test_an_envelope_with_purchases_renders_no_actual_input(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The box the settle would ignore is not drawn.

        The reconcile panel already obeys this rule (``is_correctable``); this
        is the second door that offers an amount box.  A box whose figure the
        verb discards takes the user's typed number and drops it, silently, on
        a screen whose whole job is entering the true one.
        """
        with app.app_context():
            txn = _gas_envelope(seed_user, seed_periods_today[3])

            resp = auth_client.get(f"/transactions/{txn.id}/full-edit")

            assert resp.status_code == 200
            assert b'name="settled_amount"' not in resp.data
            assert "Close it now $31.02 goes back to Checking." in said(
                resp.get_data(as_text=True),
            ), "what the close records is the $48.98 bought"

    def test_the_box_appears_only_once_there_is_a_figure_to_correct(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Before the settle there is nothing to state; after it, there is.

        **This asserted the box was absent in BOTH states until the developer's
        2026-08-17 ruling**, and the reasoning behind that was backwards.  A
        draft of plan step X-au-c3 drew the box gated on ``locked`` -- and since
        every ``is_settled`` status is also ``is_immutable`` (``ref_seeds``:
        Paid and Received) it rendered ``disabled`` on 100% of the rows it
        appeared on, so the box was deleted as unreachable.  But being disabled
        WAS the defect: the estimate and the actual are two different facts, a
        lock protects BUDGET DECISIONS from being rewritten, and what the bank
        took is an OBSERVED FACT -- the same argument the "Money moved on" date
        beside it has always made for not being disabled.

        Both states are asserted because a box that renders where nothing has
        moved and a box missing where something has fail the same user in
        opposite directions.
        """
        with app.app_context():
            txn = create_envelope_txn(
                seed_user, db.session, seed_periods_today[3],
                "Kayla's Spending Money", Decimal("100.00"),
            )
            db.session.commit()
            txn_id = txn.id

            # Projected: no money has moved, so there is nothing to state.
            resp = auth_client.get(f"/transactions/{txn_id}/full-edit")
            assert resp.status_code == 200
            assert b'name="settled_amount"' not in resp.data

            assert auth_client.post(
                f"/transactions/{txn_id}/mark-done",
            ).status_code == 200
            db.session.expire_all()

            # Settled through the MANUAL branch: the figure exists, so the box
            # does -- and it is NOT disabled, which is the whole point.  A
            # disabled input is not submitted, so a box that rendered locked
            # would be the dead control this ruling removed.
            resp = auth_client.get(f"/transactions/{txn_id}/full-edit")
            assert resp.status_code == 200
            assert b'name="settled_amount"' in resp.data
            body = resp.data.decode()
            box = body[body.index('name="settled_amount"'):]
            box = box[:box.index(">")]
            assert "disabled" not in box, (
                "the Actual box rendered disabled, which is the defect that "
                "got the box deleted the first time"
            )

    def test_the_box_holds_the_payment_where_the_bill_holds_a_purchase_too(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """$20.00 bought of $120.00, then $100.00 paid: the box says $100.00, not $120.00.

        The figure in the box is the one it corrects.  Prefilled with $120.00, a save that
        touched nothing would have raised the payment to $120.00 and the cost to $140.00
        (step#6239).  No page makes such a bill: it is staged as an envelope made a bill past
        the doors.
        """
        with app.app_context():
            txn = create_envelope_txn(
                seed_user, db.session, seed_periods_today[3],
                "Kayla's Spending Money", Decimal("120.00"),
            )
            bought(txn, Decimal("20.00"), display_today())
            txn.template.leftover_answer_id = leftover_answer_for(is_envelope=False)
            db.session.commit()
            paid(txn)
            db.session.commit()
            assert settled_figure(txn) == Decimal("120.00")

            page = auth_client.get(f"/transactions/{txn.id}/full-edit").get_data(as_text=True)
            [box] = re.findall(r'<input[^>]*name="settled_amount"[^>]*value="([^"]*)"', page)
            assert box == "100.00"

            assert auth_client.patch(f"/transactions/{txn.id}", data={
                "version_id": txn.version_id, "status_id": str(txn.status_id),
                "settled_amount": box,
            }).status_code == 200
            db.session.expire_all()
            assert payment_of(txn).amount == Decimal("100.00")
            assert settled_figure(txn) == Decimal("120.00")

    def test_the_settle_day_box_appears_only_once_the_money_has_moved(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """"Money moved on" renders exactly when there is a day to state.

        **The twin of the Actual box's gate above, and it went unpinned while
        that one was asserted in both directions.**  The template states the
        rule -- ``{% if txn.status and txn.status.is_settled %}`` -- and the
        schema's ``settled_on`` is deliberately not ``allow_none``, so a
        Projected row has no day and no box to state one in.

        **What rests on it is a procedure rather than a screen.**  Plan step
        ``balance:X-f3c-2b-2c``'s runbook tells an operator to record a
        dividend in THREE saves -- create, settle, then reopen the settled card
        and correct the day -- and the third save exists only because this box
        is absent on the second.  A template change that rendered it earlier
        would make those instructions wrong while every other test stayed
        green, which is a document going stale against code nothing compares it
        to.

        Asserted in both directions for the reason the Actual box is: a box
        that renders where nothing has moved and a box missing where something
        has fail the same user in opposite directions.
        """
        with app.app_context():
            txn = create_envelope_txn(
                seed_user, db.session, seed_periods_today[3],
                "Kayla's Spending Money", Decimal("100.00"),
            )
            db.session.commit()
            txn_id = txn.id

            # Projected: the money has not moved, so there is no day to state.
            resp = auth_client.get(f"/transactions/{txn_id}/full-edit")
            assert resp.status_code == 200
            assert b'name="settled_on"' not in resp.data

            assert auth_client.post(
                f"/transactions/{txn_id}/mark-done",
            ).status_code == 200
            db.session.expire_all()

            # Settled: the day exists, so the box does -- and it is NOT
            # disabled.  The #26 lock protects budget decisions; the day the
            # bank moved money is an observed fact and is corrected in place.
            resp = auth_client.get(f"/transactions/{txn_id}/full-edit")
            assert resp.status_code == 200
            assert b'name="settled_on"' in resp.data
            body = resp.data.decode()
            box = body[body.index('name="settled_on"'):]
            box = box[:box.index(">")]
            assert "disabled" not in box, (
                "the settle-day box rendered disabled, so the day could not be "
                "corrected in place and the runbook's third save would fail"
            )

    def test_correcting_the_actual_records_it_without_reverting(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The ruling's whole point: no revert needed to fix what moved.

        A bill settled at its ``$500.00`` plan, then corrected to ``$245.32``
        through the popover alone.  The row stays Paid throughout -- the user
        never touches the Status dropdown -- and the record says a HUMAN
        supplied the figure.

        **The estimate is NOT touched by this**, which is the half the developer
        named: the two boxes are two facts, and editing one may not move the
        other.  The plan is asked of ``amounts_by_key`` with the row a set of
        one since step#4093 (ruling#4123: callers price a set).
        """
        with app.app_context():
            txn = create_envelope_txn(
                seed_user, db.session, seed_periods_today[3],
                "Electricity", Decimal("500.00"),
            )
            # A plain BILL, not an envelope: an envelope's actual is the sum of
            # its purchases and is not correctable (ruling R-FF).
            txn.template.leftover_answer_id = leftover_answer_for()
            db.session.commit()
            txn_id = txn.id
            assert auth_client.post(
                f"/transactions/{txn_id}/mark-done",
            ).status_code == 200
            db.session.commit()
            db.session.expire_all()

            paid_status = db.session.get(Transaction, txn_id).status_id
            resp = auth_client.patch(
                f"/transactions/{txn_id}",
                data={
                    "version_id": db.session.get(Transaction, txn_id).version_id,
                    "status_id": str(paid_status),
                    "settled_amount": "245.32",
                },
            )
            assert resp.status_code == 200

            db.session.expire_all()
            reloaded = db.session.get(Transaction, txn_id)
            assert settled_figure(reloaded) == Decimal("245.32")
            # Still Paid: correcting an observation is not a status change.
            assert reloaded.status_id == paid_status
            payment = payment_of(reloaded)
            assert payment.happened_on == display_today()
            # And the PLAN is untouched -- two boxes, two facts.  Resolved,
            # because the row is generated and stores no figure of its own.
            assert priced_alone(
                amounts_by_key, reloaded, amount_basis_for(reloaded),
            ) == Decimal("500.00")
            assert payment.amount == Decimal("245.32")

    def test_a_submitted_actual_on_a_derived_row_is_refused(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The stale-form and crafted-request backstop, and it books nothing.

        A form rendered before a purchase was added still carries the input.
        Submitting $60.00 against a row whose purchases sum to $48.98 must not
        be written and then silently overwritten by the settle.
        """
        with app.app_context():
            txn = _gas_envelope(seed_user, seed_periods_today[3])
            txn_id = txn.id

            resp = _full_edit_save(
                auth_client, txn, ref_cache.status_id(StatusEnum.DONE),
                settled_amount="60.00",
            )

            assert resp.status_code == 400
            assert b"comes from the purchases" in resp.data
            db.session.expire_all()
            reloaded = db.session.get(Transaction, txn_id)
            assert reloaded.status_id == ref_cache.status_id(
                StatusEnum.PROJECTED,
            )
            assert status_seam.recorded_settlement(reloaded) is None

    def test_an_empty_actual_box_is_not_a_figure(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """An empty input states no amount, so it is not refused.

        ``actual_amount`` is ``allow_none``, so an empty box loads as an
        explicit ``None`` rather than being dropped.  Refusing that would break
        every save from a legacy form on an envelope row.
        """
        with app.app_context():
            txn = _gas_envelope(seed_user, seed_periods_today[3])
            txn_id = txn.id

            resp = _full_edit_save(
                auth_client, txn, ref_cache.status_id(StatusEnum.DONE),
                settled_amount="",
            )

            assert resp.status_code == 200
            db.session.expire_all()
            assert settled_figure(
                db.session.get(Transaction, txn_id),
            ) == Decimal("48.98")


class TestWhatAReSettleBooksIsWhatTheOfferSHOWED:
    """The panel's offer and the verb's booking are ONE expression.

    **Both cases here are regressions a first draft of the retention rule
    shipped, and an adversarial review found them** (2026-08-17).
    ``Settlement.from_settle`` honoured a retained ``corrected`` record while
    ``settle_amount`` -- what the reconcile panel PREFILLS from -- went on
    pricing the row's PLAN.  Measured end to end: a ``$500.00`` bill corrected
    to ``$245.32`` and then reverted was OFFERED at ``$500.00`` and BOOKED at
    ``$245.32``.

    That broke two things at once, and the second is worse than the drift.  The
    figure a tick booked was one the screen had never shown; and because a
    submitted figure counts as a correction only when it DIFFERS from the offer
    (``transaction_service.is_correction``), no input the user could
    give meant "book the plan".  ``status_seam.honoured_correction`` answered
    both sides from then on, so the offer equalled the booking.

    **An undo takes the correction with the payment** (step#6229, ruling#2030):
    the offer and the booking are both the plan's ``$500.00`` now, and a figure
    typed again is a correction again.
    """

    def _reverted_bill(self, seed_user, period):
        """A $500.00 bill corrected to $245.32, then reverted to Projected."""
        txn = create_envelope_txn(
            seed_user, db.session, period, "Electricity", Decimal("500.00"),
        )
        txn.template.leftover_answer_id = leftover_answer_for()
        db.session.commit()
        transaction_service.settle_transaction(
            txn, submitted=Decimal("245.32"),
        )
        db.session.commit()
        reopened(txn)
        db.session.commit()
        return txn

    def test_an_untouched_tick_books_the_figure_the_panel_offered(
        self, app, seed_user, seed_periods_today,
    ):
        """The drift control: offer and booking must be the same number.

        The reconcile panel offers a PROJECTED row, prefills its box from
        ``settle_amounts_by_key``, and an untouched tick posts exactly that
        figure back.  Asserting the two are equal is the claim the settle
        composition's docstring makes -- *"there is no shape in which the
        displayed figure and the booked one can drift"* -- which was false for
        a reverted row.  Undone, the bill is offered and booked at its
        ``$500.00`` plan (step#6229; ``$245.32`` until then).

        The offer is asked of the settle's set door,
        ``settle_amounts_by_key``, with the row a set of one since
        step#4093 (ruling#4123: callers price a set); it asked
        ``settle_amount`` until then.
        """
        with app.app_context():
            txn = self._reverted_bill(seed_user, seed_periods_today[3])
            txn_id = txn.id

            offered = priced_alone(
                transaction_service.settle_amounts_by_key, txn,
                amount_basis_for(txn),
            )
            transaction_service.settle_transaction(txn, submitted=offered)
            db.session.commit()

            booked = settled_figure(db.session.get(Transaction, txn_id))
            assert offered == booked
            # And the offer is the PLAN: the $245.32 went with the undo.
            assert booked == Decimal("500.00")

    @pytest.mark.parametrize(("figure", "is_a_correction"), [
        ("500.00", False), ("245.32", True),
    ])
    def test_a_figure_typed_after_the_undo_is_measured_against_the_plan(
        self, app, seed_user, seed_periods_today, figure, is_a_correction,
    ):
        """The plan's $500.00 is an echo of the offer; the $245.32 typed again a correction.

        Until step#6229 the undone bill was offered at $245.32, so typing the
        plan was the correction.
        """
        with app.app_context():
            txn = self._reverted_bill(seed_user, seed_periods_today[3])
            txn_id = txn.id

            assert transaction_service.settle_transaction(
                txn, submitted=Decimal(figure),
            ).corrected is is_a_correction
            db.session.commit()

            reloaded = db.session.get(Transaction, txn_id)
            assert status_seam.recorded_settlement(reloaded) == (
                status_seam.Settlement(Decimal(figure))
            )

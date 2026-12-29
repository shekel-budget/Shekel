"""A one-time transfer's doors: a typed figure, which restates its definition's price."""

from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import AmountSourceEnum, StatusEnum
from app.extensions import db
from app.models.amount_ownership import AmountOwnership
from app.models.template_amount_version import TemplateAmountVersion
from app.models.transfer import Transfer
from app.services import transfer_service
from app.services.amount_ownership import state_own_amount
from app.services.template_amount_service import amount_versions
from tests._events import event_of
from tests._test_helpers import transfer_amount
from tests._definition_price import newest_price
from tests.test_routes._row_cards import one_time_transfer, submit_transfer_card

from ._helpers import _savings, _survivors, _recurring, _future, _rename_definition


class TestTheOverrideFlip:
    """``mutations.update_transfer``: the flip keys on ``recurs`` (R-BAL93)."""

    def test_a_period_move_does_not_flip_a_one_time_transfer(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Moved to the next paycheck, it is there and not marked as changed by hand."""
        with app.app_context():
            savings = _savings(seed_user)
            future = _future(seed_periods_today)
            xfer = one_time_transfer(auth_client, seed_user, savings, future[0])
            resp = submit_transfer_card(auth_client, xfer, pay_period_id=str(future[1].id))
            assert resp.status_code == 200, resp.data
            assert resp.headers["HX-Trigger"] == "gridRefresh"
            db.session.refresh(xfer)
            assert xfer.pay_period_id == future[1].id
            assert xfer.is_override is False

    def test_a_period_move_still_flips_a_recurring_transfer(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """THE CONTROL: the flip the regeneration relies on is untouched."""
        with app.app_context():
            savings = _savings(seed_user)
            future = _future(seed_periods_today)
            xfer = _recurring(seed_user, savings, future[0])
            resp = submit_transfer_card(auth_client, xfer, pay_period_id=str(future[1].id))
            assert resp.status_code == 200, resp.data
            db.session.refresh(xfer)
            assert xfer.pay_period_id == future[1].id
            assert xfer.is_override is True

    def test_a_typed_figure_does_not_flip_a_one_time_transfer(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Its ``$500.00`` retyped as ``$525.00`` leaves it not marked as changed by hand."""
        with app.app_context():
            savings = _savings(seed_user)
            xfer = one_time_transfer(
                auth_client, seed_user, savings, _future(seed_periods_today)[0],
            )
            resp = submit_transfer_card(auth_client, xfer, amount="525.00")
            assert resp.status_code == 200, resp.data
            db.session.refresh(xfer)
            assert xfer.is_override is False

    def test_a_typed_figure_still_flips_and_detaches_a_recurring_transfer(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """THE CONTROL: one occurrence among many becomes the owner's."""
        with app.app_context():
            savings = _savings(seed_user)
            xfer = _recurring(seed_user, savings, _future(seed_periods_today)[0])
            resp = submit_transfer_card(auth_client, xfer, amount="525.00")
            assert resp.status_code == 200, resp.data
            db.session.refresh(xfer)
            assert xfer.is_override is True
            assert xfer.amount_source_id is None
            assert xfer.amount == Decimal("525.00")
            assert newest_price(xfer.template) == Decimal("200.00")


class TestTheRestate:
    """R-BAL92 at the popover: the definition's price is corrected in place."""

    def test_a_typed_figure_restates_the_definition_and_re_attaches_nothing(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """`$500.00` on the definition, `$525.00` typed: ONE version, both read it."""
        with app.app_context():
            savings = _savings(seed_user)
            xfer = one_time_transfer(
                auth_client, seed_user, savings, _future(seed_periods_today)[0],
            )
            resp = submit_transfer_card(auth_client, xfer, amount="525.00")
            assert resp.status_code == 200, resp.data
            db.session.refresh(xfer)
            assert xfer.amount is None
            assert xfer.amount_source_id == ref_cache.amount_source_id(
                AmountSourceEnum.TEMPLATE,
            )
            assert xfer.is_override is False
            assert transfer_amount(xfer) == Decimal("525.00")
            assert [v.amount for v in amount_versions(xfer.template)] == [
                Decimal("525.00"),
            ]
            assert newest_price(xfer.template) == Decimal("525.00")

    def test_a_typed_zero_is_refused_and_the_price_stands(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """`$0.00` typed over the `$500.00` definition: 422, and the price is still `$500.00`.

        task#3699: on this arm the door's refusal is the only one the app
        has, as ``routes/transfers/_gates._reject_a_typed_amount_of_nothing``
        says; the restate would meet a CHECK, which nothing on this path
        catches.
        """
        with app.app_context():
            savings = _savings(seed_user)
            xfer = one_time_transfer(
                auth_client, seed_user, savings, _future(seed_periods_today)[0],
            )
            resp = submit_transfer_card(auth_client, xfer, amount="0.00")
            assert resp.status_code == 422, resp.data
            assert "amount: Must be greater than 0." in resp.data.decode()
            db.session.expire_all()
            assert [v.amount for v in amount_versions(xfer.template)] == [
                Decimal("500.00"),
            ]
            assert newest_price(xfer.template) == Decimal("500.00")

    def test_a_transfer_the_old_flip_detached_is_re_attached_by_its_next_figure(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Transfer 409's state -- OWN `$2,000.00`, flagged -- heals on a typed figure."""
        with app.app_context():
            savings = _savings(seed_user)
            xfer = one_time_transfer(
                auth_client, seed_user, savings, _future(seed_periods_today)[0],
            )
            state_own_amount(xfer, Decimal("2000.00"))
            xfer.is_override = True
            db.session.commit()
            assert xfer.amount_source_id is None
            resp = submit_transfer_card(auth_client, xfer, amount="2100.00")
            assert resp.status_code == 200, resp.data
            db.session.refresh(xfer)
            assert xfer.amount is None
            assert xfer.is_override is False
            assert transfer_amount(xfer) == Decimal("2100.00")
            assert newest_price(xfer.template) == Decimal("2100.00")

    def test_the_definitions_rename_reaches_the_transfer_after_a_typed_figure(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """BAL-493's whole point: the definition still speaks to the row."""
        with app.app_context():
            savings = _savings(seed_user)
            xfer = one_time_transfer(
                auth_client, seed_user, savings, _future(seed_periods_today)[0],
            )
            resp = submit_transfer_card(auth_client, xfer, amount="525.00")
            assert resp.status_code == 200, resp.data
            db.session.expire_all()
            xfer = db.session.get(Transfer, xfer.id)
            resp = _rename_definition(auth_client, xfer, "Once Payment (renamed)")
            assert resp.status_code == 200, resp.data
            db.session.expire_all()
            xfer = db.session.get(Transfer, xfer.id)
            assert xfer.name == "Once Payment (renamed)"
            assert transfer_amount(xfer) == Decimal("525.00")

    def test_a_figure_typed_beside_status_paid_is_what_the_legs_book(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The reimbursement came in at `$525.00`: type it, mark Paid, one save.

        Found by X-ci-1's adversarial review and reproduced: as first built
        the popover restated the definition AFTER the door, and the settle
        inside the door booked the pre-restate `$500.00` on both legs while
        the plan read `$525.00`.  The restate is the door's own act now
        (``definition_price``, R-BAL96 as amended), ordered before the settle.
        What each leg books is its side's payment RECORD since plan step
        ``balance:X-bi-6-4d-2``; the shadows held it until then (ruling
        R-BAL167 class 1, plan step balance:X-bi-6-4d-2).  Its count of two
        shadows went at ``balance:X-bi-6-4d-2``, which births none; the two
        side records read below are one per endpoint (ruling R-BAL167 class
        1, plan step balance:X-bi-6-4d-2).
        """
        with app.app_context():
            savings = _savings(seed_user)
            xfer = one_time_transfer(
                auth_client, seed_user, savings, _future(seed_periods_today)[0],
            )
            resp = submit_transfer_card(
                auth_client, xfer, amount="525.00",
                status_id=str(ref_cache.status_id(StatusEnum.DONE)),
            )
            assert resp.status_code == 200, resp.data
            db.session.expire_all()
            xfer = db.session.get(Transfer, xfer.id)
            assert xfer.status_id == ref_cache.status_id(StatusEnum.DONE)
            assert transfer_amount(xfer) == Decimal("525.00")
            assert newest_price(xfer.template) == Decimal("525.00")
            assert xfer.is_override is False
            assert event_of(xfer).amount == Decimal("525.00")

    def test_the_service_refuses_the_act_on_a_recurring_transfer(
        self, app, seed_user, seed_periods_today,
    ):
        """A recurring definition's transfer is one occurrence among many."""
        with app.app_context():
            savings = _savings(seed_user)
            xfer = _recurring(seed_user, savings, _future(seed_periods_today)[0])
            with pytest.raises(ValueError, match="one occurrence among many"):
                transfer_service.update_transfer(
                    xfer.id, seed_user["user"].id,
                    definition_price=Decimal("525.00"),
                )

    def test_the_service_refuses_the_act_beside_an_ownership(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Two statements of what prices the pair are refused as one call."""
        with app.app_context():
            savings = _savings(seed_user)
            xfer = one_time_transfer(
                auth_client, seed_user, savings, _future(seed_periods_today)[0],
            )
            with pytest.raises(ValueError, match="beside amount_ownership"):
                transfer_service.update_transfer(
                    xfer.id, seed_user["user"].id,
                    definition_price=Decimal("525.00"),
                    amount_ownership=AmountOwnership.own(Decimal("525.00")),
                )

    def test_a_figure_typed_beside_a_move_restates_at_the_moved_date(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Act 2 before act 3: the version the NEW date reads is corrected.

        A cleared cadence's survivor whose series holds two versions: one
        before the target paycheck, one on it.  Moved and re-priced in one
        save, the version the day it is then due reads takes the figure; the
        other is untouched.
        """
        with app.app_context():
            savings = _savings(seed_user)
            future = _future(seed_periods_today)
            (xfer,) = _survivors(seed_user, savings, [future[0]])
            xfer.template.amount_versions.append(TemplateAmountVersion(
                series_number=1, effective_date=future[1].start_date, amount=Decimal("300.00"),
            ))
            db.session.commit()
            resp = submit_transfer_card(
                auth_client, xfer,
                pay_period_id=str(future[1].id), amount="325.00",
            )
            assert resp.status_code == 200, resp.data
            db.session.expire_all()
            xfer = db.session.get(Transfer, xfer.id)
            assert xfer.due_date == future[1].start_date
            assert transfer_amount(xfer) == Decimal("325.00")
            assert [
                (v.effective_date, v.amount) for v in amount_versions(xfer.template)
            ] == [
                (None, Decimal("200.00")),
                (future[1].start_date, Decimal("325.00")),
            ]

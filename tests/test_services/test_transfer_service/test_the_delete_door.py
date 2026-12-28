"""The delete door, transfer_service.delete_transfer, and the hide an item's archive makes,
transfer_service.hide_transfer: what each leaves behind, and the ownership refusal on a live or
an already hidden transfer.
"""

from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.models.transfer import Transfer
from app.services import transfer_service
from app.services.transfer_legs import planned_transfer_legs
from app.exceptions import NotFoundError
from app.extensions import db
from tests._empty import EMPTY_LIST
from tests._test_helpers import transfer_amount

from ._helpers import _create_basic_transfer, _reread


# ── Delete Tests ───────────────────────────────────────────────────


class TestDeleteTransfer:
    """``transfer_service.delete_transfer`` removes a transfer for good.

    A PLANNED one (:meth:`test_hard_removes_the_transfer`) and one its item's archive hid
    (:meth:`test_a_hidden_transfer_is_removed`): an un-archive removes those not owed.
    A PAID one is graded in two other files: ``test_transfer_posting_lifecycle.py``'s
    ``TestDeleteAndRestore::test_hard_delete_settled_reverses_and_pairs_survive_null_links``
    (the row is gone, and its effect with it) and ``test_cc5_4a3_movement_removal.py``'s
    ``TestEveryDoorWithdrawsTheActItself`` case
    ``test_a_hard_transfer_delete_withdraws_the_act_naming_its_leg`` (the statement match
    its payment was in is withdrawn).

    Someone else's transfer, live or hidden, is not found, and re-read after a COMMIT
    it is still there as it was (:meth:`test_wrong_user_rejected`,
    :meth:`test_someone_elses_hidden_transfer_is_not_found`).

    The kind that hid a transfer, and a paid one's return to a plan with it, went at
    step#5217: a month its owner deletes leaves a record on the item and no row
    (``test_routes/test_a_deleted_month_stays_deleted.py``), and an archive's hide is
    :class:`TestHideTransfer`'s.
    """

    def test_hard_removes_the_transfer(self, app, transfer_data):
        """Hard delete removes the transfer row.

        It also collected the transfer's two shadow rows and asserted each
        was gone, until plan step ``balance:X-bi-6-4d-2``; from that step's
        create door on the transfer holds none, so the collection was empty
        and the loop over it ran over none (a vacuous read, measured at its
        checkpoint 2e-2a-2), and it is dropped.  Renamed from
        ``test_hard_removes_shadows``.
        """
        with app.app_context():
            td = transfer_data
            xfer = _create_basic_transfer(td)
            xfer_id = xfer.id
            db.session.commit()

            transfer_service.delete_transfer(xfer_id, td["user"].id)
            db.session.commit()
            db.session.expire_all()

            assert db.session.get(Transfer, xfer_id) is None

    def test_a_hidden_transfer_is_removed(self, app, transfer_data):
        """One its item's archive hid is gone, as a live one is."""
        with app.app_context():
            td = transfer_data
            xfer = _create_basic_transfer(td)
            xfer_id = xfer.id
            db.session.commit()

            transfer_service.hide_transfer(xfer_id, td["user"].id)
            db.session.commit()

            transfer_service.delete_transfer(xfer_id, td["user"].id)
            db.session.commit()
            db.session.expire_all()

            assert db.session.get(Transfer, xfer_id) is None

    def test_wrong_user_rejected(self, app, transfer_data, second_user):
        """A non-owner's delete of the owner's LIVE transfer is not found and leaves it live.

        The service refuses someone else's transfer itself, whether or not any caller
        reaches the door with one today (the defense in depth the door's ``user_id`` is
        for).  The refused delete is read off the row re-read after a COMMIT, which
        writes whatever it staged.  The owner's same delete then lands on the same id, so
        the refusal is the ownership check's and not a wrong id's.
        """
        with app.app_context():
            td = transfer_data
            xfer_id = _create_basic_transfer(td).id
            db.session.commit()

            with pytest.raises(NotFoundError, match="not found"):
                transfer_service.delete_transfer(xfer_id, second_user["user"].id)

            row = _reread(xfer_id)
            assert row is not None and row.is_deleted is False, (
                "the refused delete removed or hid the owner's transfer"
            )

            transfer_service.delete_transfer(xfer_id, td["user"].id)
            assert _reread(xfer_id) is None

    def test_someone_elses_hidden_transfer_is_not_found(self, app, transfer_data, second_user):
        """A non-owner's delete of the owner's HIDDEN transfer is not found and leaves it hidden.

        The delete reaches a hidden transfer on purpose (``allow_deleted``), so its
        ownership check must hold for one as it does for a live one
        (:meth:`test_wrong_user_rejected`, read the same way).
        """
        with app.app_context():
            td = transfer_data
            xfer_id = _create_basic_transfer(td).id
            transfer_service.hide_transfer(xfer_id, td["user"].id)
            db.session.commit()

            with pytest.raises(NotFoundError, match="not found"):
                transfer_service.delete_transfer(xfer_id, second_user["user"].id)

            row = _reread(xfer_id)
            assert row is not None and row.is_deleted is True, (
                "the refused delete removed or un-hid the owner's transfer"
            )

            transfer_service.delete_transfer(xfer_id, td["user"].id)
            assert _reread(xfer_id) is None

    def test_nonexistent_rejected(self, app, transfer_data):
        """Delete of non-existent transfer raises NotFoundError."""
        with app.app_context():
            with pytest.raises(NotFoundError):
                transfer_service.delete_transfer(99999, transfer_data["user"].id)


class TestHideTransfer:
    """``transfer_service.hide_transfer``: an unpaid transfer goes from view with its item.

    The shape production hides is a transfer of a definition, which its item's archive
    hides (``test_routes/test_transfers/test_templates.py``).  The restore is
    ``test_the_restore_door.py``'s.
    """

    def test_it_is_hidden_and_still_a_plan(self, app, transfer_data):
        """The flag alone moves: still Projected at $250.00, and in neither account's plan.

        The door returns the session's own row, the one it hid, by identity.  Each
        endpoint's plan loader holds a leg of the transfer before the hide, a guard on
        the input, and none after.
        """
        with app.app_context():
            td = transfer_data
            xfer = _create_basic_transfer(td)
            xfer_id = xfer.id
            endpoints = (xfer.from_account_id, xfer.to_account_id)
            for account_id in endpoints:
                assert [
                    leg.transfer.id for leg in planned_transfer_legs(
                        account_id, td["scenario"].id, options=(),
                    )
                ] == [xfer_id], "precondition: each endpoint plans its leg"

            hidden = transfer_service.hide_transfer(xfer_id, td["user"].id)

            row = _reread(xfer_id)
            assert hidden is row, "the door returns the session's row, the one it hid"
            assert (row.is_deleted, row.status_id, transfer_amount(row)) == (
                True, ref_cache.status_id(StatusEnum.PROJECTED), Decimal("250.00"),
            )
            for account_id in endpoints:
                assert planned_transfer_legs(
                    account_id, td["scenario"].id, options=(),
                ) == EMPTY_LIST

    def test_one_hidden_already_is_not_found(self, app, transfer_data):
        """A hidden transfer is absent to this door, as to an edit, and stays hidden."""
        with app.app_context():
            td = transfer_data
            xfer_id = _create_basic_transfer(td).id
            transfer_service.hide_transfer(xfer_id, td["user"].id)

            with pytest.raises(NotFoundError, match="not found"):
                transfer_service.hide_transfer(xfer_id, td["user"].id)

            assert _reread(xfer_id).is_deleted is True

    def test_someone_elses_is_not_found(self, app, transfer_data, second_user):
        """A non-owner's hide leaves the owner's transfer showing, read after a COMMIT."""
        with app.app_context():
            td = transfer_data
            xfer_id = _create_basic_transfer(td).id
            db.session.commit()

            with pytest.raises(NotFoundError, match="not found"):
                transfer_service.hide_transfer(xfer_id, second_user["user"].id)

            assert _reread(xfer_id).is_deleted is False, (
                "the refused hide hid the owner's transfer"
            )

            transfer_service.hide_transfer(xfer_id, td["user"].id)
            assert _reread(xfer_id).is_deleted is True

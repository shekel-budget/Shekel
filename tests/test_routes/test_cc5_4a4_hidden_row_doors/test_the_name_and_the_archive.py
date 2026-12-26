"""Only a row the requester could reach is ever named (R-CC104), and a hidden row whose recurring
item is archived is told it was archived (R-CC107, R-CC108).
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.exceptions import ValidationError
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services import transaction_service
from app.services.transaction_service import settle_transaction
from app.utils.error_fragments import ROW_NO_LONGER_EXISTS_MSG
from tests._test_helpers import (
    a_deleted_occurrence,
    generate_row_of,
    make_every_period_rule,
    make_salary_profile,
    typed,
    leftover_answer_for,
)
from tests.test_routes.test_cc5_4a5_popover_presses import dialog_delete_values

from ._helpers import (
    _occurrence,
    _settle,
    _holds_nothing_and_locks_nothing,
    _is_the_deleted_cell,
    _a_purchase_form,
    _SURFACES,
    _press,
    _is_the_gone_answer,
)


#: What each door says about the made-up $120.00 Gym envelope's occurrence
#: once Gym is ARCHIVED (ruling R-CC107), keyed by the surface pressed.
_GYM_ARCHIVED = {
    "cell": "Gym was archived: a payment cannot be recorded under it.  "
            "Reload the page.",
    "card": "Gym was archived: a payment cannot be recorded under it.  "
            "Reload the page.",
    "save": "Gym was archived: this change cannot be saved.  Reload the page.",
    "list": "Gym was archived: a purchase cannot be recorded under it.  "
            "Reload the page.",
    "list_tp": "Gym was archived: a purchase cannot be recorded under it.  "
               "Reload the page.",
}


def _is_the_nameless_answer(response, surface, row_id, name):
    """Assert *surface*'s gone-row answer, in the words that name no row, never *name*."""
    assert name not in response.get_data(as_text=True)
    _is_the_gone_answer(response, surface, row_id, ROW_NO_LONGER_EXISTS_MSG)


class TestNothingLeaksThroughTheName:
    """R-CC104: only a row the requester could reach is ever named.

    Review 6's M2: the uniform answer was graded for another user's LIVE row
    alone, so three reorderings of
    ``auth_helpers.get_accessible_transaction_or_deleted`` passed every test
    -- naming a deleted row before the access check, naming a companion's
    hidden deleted row, and calling a live transfer shadow "deleted".  Each
    case below is the one row a reordering would name, at every surface.
    The third's cases, and review 6's L2 beside them, were deleted at plan
    step ``balance:X-bi-6-4d-2`` (ruling **R-BAL300**): no shadow can be
    stored, so no request reaches that reordering.
    """

    @pytest.mark.parametrize("surface", _SURFACES)
    def test_another_users_deleted_row_is_not_named(
        self, app, db, auth_client, seed_user, seed_second_user, surface,
    ):
        """Another user's made-up $81.00 Gym, deleted by them: its name never reaches you."""
        with app.app_context():
            theirs = a_deleted_occurrence(
                db.session, seed_second_user, seed_second_user["bootstrap_period"],
                amount="81.00", name="Gym", category_key="Groceries",
            )
            theirs_id = theirs.id
            assert db.session.get(Transaction, theirs_id).is_deleted is True

            response = _press(auth_client, surface, theirs_id)

            _is_the_nameless_answer(response, surface, theirs_id, "Gym")

    @pytest.mark.parametrize("surface", ("card", "list", "list_tp"))
    def test_a_companions_hidden_deleted_row_is_not_named(
        self, app, db, companion_client, seed_user, seed_periods_today, surface,
    ):
        """The owner's deleted Spa, never shown to the companion: the companion's controls.

        The phone card and both purchase lists are what a companion's page
        posts; the desktop cell and the Save are the owner's alone.
        """
        with app.app_context():
            row = a_deleted_occurrence(
                db.session, seed_user, seed_periods_today[3],
                amount="60.00", name="Spa", category_key="Groceries",
                companion_visible=False,
            )
            row_id = row.id

            response = _press(companion_client, surface, row_id)

            _is_the_nameless_answer(response, surface, row_id, "Spa")


    # ``test_a_live_transfer_leg_is_never_called_deleted`` and
    # ``test_a_deleted_transfer_leg_is_not_named`` stood here, five surfaces
    # each, until plan step balance:X-bi-6-4d-2 (ruling **R-BAL300**,
    # developer 2026-10-15: "Delete all 27").  They pressed each surface on a
    # transfer SHADOW row's crafted id -- live, and after its transfer's soft
    # delete (review 6's L2) -- and asserted the nameless answer: the shadow
    # fence met before the deleted-row arm.  No shadow can exist now: no
    # transaction has a transfer column since plan step X-bi-6-5, and
    # ``ck_transactions_names_no_transfer`` refused a row naming one until
    # then (ruling R-BAL258, pinned once, below that drop, by
    # ``TestTheUpgrade::test_the_database_refuses_a_twin`` in
    # ``tests/test_models/test_a_transfer_is_one_row/test_the_upgrade.py``).
    # No request reached that order, and the fence went at that step.  The
    # reordering the class exists for -- naming a row before the access check
    # -- is still graded:
    # :meth:`test_another_users_deleted_row_is_not_named` fails on it (the
    # stranger is told "Gym was deleted", measured at that step).


class TestAnArchivedItemsRowSaysArchived:
    """R-CC107 and R-CC108: a hidden row whose recurring item is archived is told "was archived".

    Review 6's L1, measured: archiving the made-up $120.00 Gym and then
    pressing Mark Paid on its hidden occurrence said "Gym was deleted: a
    payment cannot be recorded under it." -- but the owner archived Gym, and
    Unarchive can bring the row back (ruling R-CC86).  A row deleted while
    its item stays active keeps "was deleted"
    (:class:`TestAStaleTabIsToldTheRowWasDeleted`).  The answer reads the
    item's state, not which act hid the row: a row deleted before or after
    its item's archive says archived too.
    """

    @staticmethod
    def _gym(seed_user, period):
        """The made-up $120.00 Gym envelope and its occurrence in *period*."""
        return _occurrence(
            seed_user, period, name="Gym", amount="120.00", is_envelope=True,
        )

    @pytest.mark.parametrize("surface", _SURFACES)
    def test_a_stale_tab_is_told_the_item_was_archived(
        self, app, db, auth_client, seed_user, seed_periods_today, surface,
    ):
        """Gym is archived, then a stale page presses each door on its hidden occurrence."""
        with app.app_context():
            period = seed_periods_today[3]
            template, row = self._gym(seed_user, period)
            row_id, user_id = row.id, seed_user["user"].id
            assert auth_client.post(
                f"/templates/{template.id}/archive",
            ).status_code == 302
            db.session.expire_all()
            assert db.session.get(Transaction, row_id).is_deleted is True

            response = _press(auth_client, surface, row_id)

            _is_the_gone_answer(
                response, surface, row_id, _GYM_ARCHIVED[surface],
                word="Archived",
            )
            _holds_nothing_and_locks_nothing(row_id, period, user_id)

    def test_a_row_deleted_and_then_archived_says_archived(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """R-CC107's last sentence: one Gym row deleted, and later the whole item archived.

        *"If you deleted one row and later archived the whole item, it says
        'archived', which is also true."*
        """
        with app.app_context():
            period = seed_periods_today[3]
            template, row = self._gym(seed_user, period)
            row_id, user_id = row.id, seed_user["user"].id
            assert auth_client.delete(f"/transactions/{row_id}").status_code == 200
            assert auth_client.post(
                f"/templates/{template.id}/archive",
            ).status_code == 302

            response = auth_client.post(f"/transactions/{row_id}/mark-done")

            _is_the_deleted_cell(response, _GYM_ARCHIVED["cell"], "Archived")
            _holds_nothing_and_locks_nothing(row_id, period, user_id)

    def test_a_row_deleted_after_the_archive_says_archived(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """Gym archived first, and its row deleted by the owner afterwards.

        The archive keeps a row holding a purchase (ruling R-CC63), so the
        made-up $12.34 purchase keeps Gym's occurrence visible through it;
        the owner's own delete is what hides the row.  Gym is archived, so
        the sentence says archived (review 7, L2: the rule is the item's
        state; :meth:`test_a_deactivated_salary_profiles_row_says_archived`
        is the same rule reached through the salary door).  A PIN: the
        delete empties the row, so the end state is the deleted-then-archived
        test's, and only an implementation that read history would separate
        the two.
        """
        with app.app_context():
            period = seed_periods_today[3]
            template, row = self._gym(seed_user, period)
            row_id, user_id = row.id, seed_user["user"].id
            assert auth_client.post(
                f"/transactions/{row_id}/entries", data=_a_purchase_form(),
            ).status_code == 200
            assert auth_client.post(
                f"/templates/{template.id}/archive",
            ).status_code == 302
            db.session.expire_all()
            assert db.session.get(Transaction, row_id).is_deleted is False
            # Pressed as the card's Delete sends it: the $12.34 purchase its
            # dialog names (plan step credit_card:CC-5-4a-5, ruling R-CC131).
            assert auth_client.delete(
                f"/transactions/{row_id}",
                query_string=dialog_delete_values(auth_client, row_id),
            ).status_code == 200

            response = auth_client.post(f"/transactions/{row_id}/mark-done")

            _is_the_deleted_cell(response, _GYM_ARCHIVED["cell"], "Archived")
            _holds_nothing_and_locks_nothing(row_id, period, user_id)

    def test_a_deactivated_salary_profiles_row_says_archived(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """A made-up salary profile deactivated, then its Day Job row deleted.

        Deactivating a profile archives its item
        (``routes/salary/profiles.delete_profile``) and hides no row, so the
        owner's delete is what hides this one; the item is archived, so the
        sentence says archived (review 8, L4: measured by probe, now read by
        a test).
        """
        with app.app_context():
            template = TransactionTemplate(
                user_id=seed_user["user"].id,
                newest_account_id=seed_user["account"].id,
                category_id=next(iter(seed_user["categories"].values())).id,
                transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.INCOME),
                leftover_answer_id=leftover_answer_for(),
                name="Day Job",
            )
            db.session.add(template)
            db.session.flush()
            make_every_period_rule(db.session, template)
            # Through the shared builder, which gives the profile the dated pay
            # list plan step salary:X-av-3a replaced ``annual_salary`` with;
            # the figure is made up and nothing here reads it.
            profile = make_salary_profile(
                seed_user, db.session, name="Made-up salary",
            )
            profile.template_id = template.id
            db.session.flush()
            assert profile.is_active
            period = seed_periods_today[3]
            row = generate_row_of(template, period)
            db.session.commit()
            row_id, template_id = row.id, template.id
            user_id = seed_user["user"].id
            assert auth_client.post(
                f"/salary/{profile.id}/delete",
            ).status_code == 302
            db.session.expire_all()
            assert db.session.get(TransactionTemplate, template_id).is_active is False
            assert db.session.get(Transaction, row_id).is_deleted is False
            assert auth_client.delete(f"/transactions/{row_id}").status_code == 200

            response = auth_client.post(f"/transactions/{row_id}/mark-done")

            _is_the_deleted_cell(
                response,
                "Day Job was archived: a payment cannot be recorded under "
                "it.  Reload the page.",
                "Archived",
            )
            _holds_nothing_and_locks_nothing(row_id, period, user_id)

    def test_the_settle_verb_says_archived(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """A service caller that skipped the door settles Gym's hidden occurrence.

        The words a SERVICE caller reads (``reject_unsettleable``); the
        routes' own answer is the door's, graded above.
        """
        with app.app_context():
            period = seed_periods_today[3]
            template, row = self._gym(seed_user, period)
            row_id, user_id = row.id, seed_user["user"].id
            assert auth_client.post(
                f"/templates/{template.id}/archive",
            ).status_code == 302
            db.session.expire_all()

            with pytest.raises(ValidationError, match=(
                "Gym was archived: a payment cannot be recorded under it"
            )):
                settle_transaction(db.session.get(Transaction, row_id))
            db.session.rollback()
            _holds_nothing_and_locks_nothing(row_id, period, user_id)

    def test_the_seam_says_archived(
        self, app, db, auth_client, seed_user, seed_periods_today,
    ):
        """The correction arm on a Paid Hotel deleted, then its item archived.

        :class:`TestTheSeamRefusesADeletedRow`'s case with the archive after
        the delete: the status seam's own refusal says "was archived".
        """
        with app.app_context():
            period = seed_periods_today[3]
            template, row = _occurrence(
                seed_user, period, name="Hotel", amount="120.00",
                is_envelope=False,
            )
            _settle(row, period.start_date)
            row_id, user_id = row.id, seed_user["user"].id
            paid = row.status_id
            assert auth_client.delete(f"/transactions/{row_id}").status_code == 200
            assert auth_client.post(
                f"/templates/{template.id}/archive",
            ).status_code == 302
            db.session.expire_all()

            with pytest.raises(ValidationError, match=(
                "Hotel was archived: a payment cannot be recorded under it"
            )):
                transaction_service.apply_requested_status(
                    db.session.get(Transaction, row_id), paid,
                    stated=transaction_service.StatedRecord(figure=typed(Decimal("125.00"))),
                )
            db.session.rollback()
            _holds_nothing_and_locks_nothing(row_id, period, user_id)

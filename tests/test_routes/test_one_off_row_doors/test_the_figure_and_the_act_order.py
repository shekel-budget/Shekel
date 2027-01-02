"""A figure typed on a purchase is that purchase's own (step#6532), and the PATCH handler's act
order: a figure after the propagation (R-BAL43) and unlock, edit, lock (R-BAL58).
"""

from datetime import timedelta
from decimal import Decimal

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services.one_off import place_row_of
from app.services.template_amount_service import states_no_price
from app.services.row_valuation import settled_figure
from tests._test_helpers import (
    derived_span,
    resolved_amount,
    leftover_answer_for,
    is_an_envelope,
    row_to_place,
)
from tests._definition_price import newest_price
from tests.test_routes._row_cards import (
    placed_one_off,
    submit_row_card,
    submit_whole_row,
)

from ._helpers import _recurring, _rendered_companion


class TestTheFigureTyped:
    """It is the row's own, and nothing of its item or of another purchase changes."""

    def test_it_stays_the_rows_wherever_the_row_is_moved(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Three days on, `$170.00` typed over `$162.25`, and back again: `$170.00`."""
        with app.app_context():
            row = placed_one_off(seed_user, seed_periods_today[0])
            born_on = row.due_date
            moved_to = born_on + timedelta(days=3)
            resp = submit_row_card(auth_client, row, due_date=moved_to.isoformat())
            assert resp.status_code == 200, resp.data
            db.session.refresh(row)
            assert row.due_date == moved_to

            resp = submit_row_card(auth_client, row, estimated_amount="170.00")
            assert resp.status_code == 200, resp.data
            db.session.refresh(row)
            assert row.estimated_amount == Decimal("170.00")
            assert row.is_override is False
            assert states_no_price(row.template)

            resp = submit_row_card(auth_client, row, due_date=born_on.isoformat())
            assert resp.status_code == 200, resp.data
            db.session.refresh(row)
            assert resolved_amount(row) == Decimal("170.00")

    def test_one_save_of_a_figure_and_a_category_counts_as_one_change_of_the_item(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """`$180.00` and a new category on the only purchase: the item's counter moves by one."""
        with app.app_context():
            row = placed_one_off(seed_user, seed_periods_today[0])
            other = next(
                cat for key, cat in seed_user["categories"].items()
                if key != "Groceries"
            )
            definition_version = row.template.version_id

            resp = submit_row_card(
                auth_client, row,
                estimated_amount="180.00", category_id=str(other.id),
            )
            assert resp.status_code == 200, resp.data
            db.session.expire_all()
            row = db.session.get(Transaction, row.id)
            assert row.is_override is False
            assert row.category_id == other.id
            assert row.template.category_id == other.id
            assert resolved_amount(row) == Decimal("180.00")
            assert row.template.version_id == definition_version + 1

    def test_it_leaves_the_items_other_purchase_alone(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """R-BAL43: one purchase among many of its item.

        A bank-born envelope holds one row per paycheck, and a budget typed on
        one paycheck's card is that row's: the other reads `$0.00` still.  It is
        not marked as changed from its item, which never said what it costs
        (step#6532).
        """
        with app.app_context():
            row = placed_one_off(
                seed_user, seed_periods_today[0], amount="0.00", name="Amazon",
            )
            sibling = place_row_of(
                row.template, derived_span(seed_periods_today[1]), row_to_place("0.00"),
                scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()
            assert sibling.template_id == row.template_id

            resp = submit_row_card(auth_client, sibling, estimated_amount="100.00")
            assert resp.status_code == 200, resp.data
            db.session.expire_all()
            row = db.session.get(Transaction, row.id)
            sibling = db.session.get(Transaction, sibling.id)
            assert str(sibling.estimated_amount) == "100.00"
            assert sibling.amount_source_id is None
            assert sibling.is_override is False
            assert resolved_amount(sibling) == Decimal("100.00")
            assert resolved_amount(row) == Decimal("0.00")
            assert states_no_price(row.template)

    def test_a_recurring_rows_typed_figure_still_detaches_it(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """THE CONTROL: one occurrence among many owns its figure (R-BAL21)."""
        with app.app_context():
            recurring = _recurring(seed_user, seed_periods_today)
            companion = _rendered_companion(auth_client, recurring)
            assert companion == "100.00"
            resp = submit_row_card(auth_client, recurring, estimated_amount="120.00")
            assert resp.status_code == 200, resp.data
            db.session.refresh(recurring)
            assert str(recurring.estimated_amount) == "120.00"
            assert recurring.amount_source_id is None
            assert recurring.is_override is True
            assert newest_price(recurring.template) == Decimal("100.00")


class TestAFigureAndACategoryOnASiblingsCard:
    """One save states both, of the purchase it was typed on and no other (step#6532)."""

    def test_both_land_on_that_one_alone(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """$100.00 and a new category on one of two: the other keeps its $0.00 and its row."""
        with app.app_context():
            row = placed_one_off(
                seed_user, seed_periods_today[0], amount="0.00", name="Amazon",
            )
            sibling = place_row_of(
                row.template, derived_span(seed_periods_today[1]), row_to_place("0.00"),
                scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()
            other = next(
                cat for key, cat in seed_user["categories"].items()
                if key != "Groceries"
            )
            resp = submit_row_card(
                auth_client, sibling,
                estimated_amount="100.00", category_id=str(other.id),
            )
            assert resp.status_code == 200, resp.data
            db.session.expire_all()
            row = db.session.get(Transaction, row.id)
            sibling = db.session.get(Transaction, sibling.id)
            groceries = seed_user["categories"]["Groceries"].id
            assert (sibling.category_id, sibling.template.category_id) == (other.id, other.id)
            assert sibling.is_override is False
            assert resolved_amount(sibling) == Decimal("100.00")
            assert (row.category_id, row.template.category_id) == (groceries, groceries)
            assert resolved_amount(row) == Decimal("0.00")

    def test_one_with_a_figure_of_its_own_follows_the_whole_row_and_keeps_it(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """An OWN sibling's $100.00 is its own; its category is the item's (step#6229).

        It kept the old category until its own next edit, which the leaf
        reported, and the grid drew one item as two lines until then.
        """
        with app.app_context():
            row = placed_one_off(
                seed_user, seed_periods_today[0], amount="0.00", name="Amazon",
            )
            sibling = place_row_of(
                row.template, derived_span(seed_periods_today[1]), row_to_place("0.00"),
                scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()
            resp = submit_row_card(auth_client, sibling, estimated_amount="100.00")
            assert resp.status_code == 200, resp.data
            other = next(
                cat for key, cat in seed_user["categories"].items()
                if key != "Groceries"
            )
            resp = submit_whole_row(
                auth_client, row.template_id, category_id=str(other.id),
            )
            assert resp.status_code == 302, resp.data
            db.session.expire_all()
            row = db.session.get(Transaction, row.id)
            sibling = db.session.get(Transaction, sibling.id)
            assert row.category_id == other.id
            assert row.template.category_id == other.id
            assert sibling.category_id == other.id
            assert sibling.is_override is False
            assert resolved_amount(sibling) == Decimal("100.00")


class TestUnlockEditLock:
    """The PATCH handler's act order across the LOCK (plan step X-bi-7c).

    A finalised row's item fields are locked and the definition's propagation
    rewrites Projected rows only, so a request that LIFTS the lock and edits
    in one PATCH applies the transition first, one that SETTLES and edits
    applies the edit first (ruling **R-BAL58**: *unlock, edit, lock*).  Found
    by moving the suite's one-off fixtures onto the producer: the
    posting-lifecycle cases post revert + re-category in one request, and on a
    placed row the definition took Rent while the row kept Groceries, so the
    next settle posted to Groceries.  The cancelled and credit arms are 7c-1's
    adversarial review's: a first build unlocked on the settled band alone.
    """

    def test_a_revert_and_a_re_category_in_one_request_reach_the_row(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The crafted pair (the card disables the select on a locked row)."""
        with app.app_context():
            row = placed_one_off(seed_user, seed_periods_today[0])
            resp = auth_client.post(f"/transactions/{row.id}/mark-done")
            assert resp.status_code == 200, resp.data
            db.session.refresh(row)
            assert row.status.is_settled is True
            other = next(
                cat for key, cat in seed_user["categories"].items()
                if key != "Groceries"
            )
            resp = submit_row_card(
                auth_client, row,
                status_id=str(ref_cache.status_id(StatusEnum.PROJECTED)),
                category_id=str(other.id),
            )
            assert resp.status_code == 200, resp.data
            db.session.expire_all()
            row = db.session.get(Transaction, row.id)
            assert row.status.is_settled is False
            assert row.template.category_id == other.id
            assert row.category_id == other.id, (
                "the definition took the category and the row did not: the "
                "next settle would post to the OLD category"
            )
            assert row.is_override is False

    def test_un_cancelling_and_a_re_category_reach_the_row(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The lock is ``is_immutable``, not the settled band: un-cancelling unlocks.

        Un-crediting an old Credit row was the second lift graded here, until
        step#1034 left no row stored in Credit (ruling#5552).
        """
        with app.app_context():
            row = placed_one_off(seed_user, seed_periods_today[0])
            resp = auth_client.post(f"/transactions/{row.id}/cancel")
            assert resp.status_code == 200, resp.data
            db.session.refresh(row)
            assert row.status.is_immutable is True
            assert row.status.is_settled is False
            other = next(
                cat for key, cat in seed_user["categories"].items()
                if key != "Groceries"
            )
            resp = submit_row_card(
                auth_client, row,
                status_id=str(ref_cache.status_id(StatusEnum.PROJECTED)),
                category_id=str(other.id),
            )
            assert resp.status_code == 200, resp.data
            db.session.expire_all()
            row = db.session.get(Transaction, row.id)
            assert row.status_id == ref_cache.status_id(StatusEnum.PROJECTED)
            assert row.template.category_id == other.id
            assert row.category_id == other.id

    def test_a_settle_and_an_untick_in_one_request_settle_on_the_rows_figure(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """THE CONTROL on the other order: the edit precedes the lock.

        Picking "Unpaid until paid" beside Status = Paid needs the
        definition's flag written BEFORE the settle, else the settle asks the
        envelope's purchases (none) and books `$0.00`.
        """
        with app.app_context():
            row = placed_one_off(seed_user, seed_periods_today[0], is_envelope=True)
            assert row.tracks_purchases is True
            resp = submit_row_card(
                auth_client, row,
                status_id=str(ref_cache.status_id(StatusEnum.DONE)),
                leftover_answer_id=leftover_answer_for(),
            )
            assert resp.status_code == 200, resp.data
            db.session.expire_all()
            row = db.session.get(Transaction, row.id)
            assert row.status.is_settled is True
            assert is_an_envelope(row.template) is False
            assert settled_figure(row) == Decimal("162.25")

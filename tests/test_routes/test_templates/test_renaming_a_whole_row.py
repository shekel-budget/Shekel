"""The page that renames a whole row of one-time purchases (step#6532).

A name typed on one purchase moves that one alone, so the row is renamed here: every purchase in
it, paid ones too, and whatever is added to it later.

**The example**: a Beach row of two, $40.00 paid and $25.00 to pay, under Groceries on checking.
"""

from decimal import Decimal

import pytest

from app.extensions import db
from app.models.category import Category
from app.models.transaction_template import TransactionTemplate
from app.services import transaction_service
from app.services.one_off import place_row_of
from tests._definition_edits import as_flashed
from tests._events import event_of
from tests._every_balance import every_balance
from tests._form_controls import enabled_form_controls
from tests._test_helpers import (
    derived_span,
    make_expense_template,
    resolved_amount,
    row_to_place,
)
from tests.test_routes._row_cards import placed_one_off, submit_whole_row


@pytest.fixture(name="beach")
def _beach(seed_user, seed_periods_today):
    """The two Beach purchases, the paid one first."""
    paid = placed_one_off(seed_user, seed_periods_today[4], name="Beach", amount="40.00")
    transaction_service.settle_transaction(paid)
    waiting = place_row_of(
        paid.template, derived_span(seed_periods_today[5]), row_to_place("25.00"),
        scenario_id=seed_user["scenario"].id,
    )
    db.session.commit()
    return [paid, waiting]


def _page(client, item_id):
    """The page as it opens."""
    response = client.get(f"/templates/{item_id}/rename")
    assert response.status_code == 200
    return response.get_data(as_text=True)


class TestTheWholeRow:
    """Its name and category, and every purchase in it."""

    def test_every_purchase_takes_the_name(
        self, auth_client, seed_user, seed_periods_today, beach,
    ):
        """Both read Outer Banks; what was paid, each amount and every balance stand."""
        item_id = beach[0].template_id
        payment = event_of(beach[0])
        balances = every_balance(seed_user, seed_periods_today)

        response = submit_whole_row(auth_client, item_id, name="Outer Banks")

        assert response.status_code == 302
        assert response.headers["Location"] == "/grid"
        assert every_balance(seed_user, seed_periods_today) == balances
        assert [(row.name, row.template_id) for row in beach] == [("Outer Banks", item_id)] * 2
        assert [resolved_amount(row) for row in beach] == [Decimal("40.00"), Decimal("25.00")]
        assert event_of(beach[0]) == payment

    def test_and_the_category(self, auth_client, seed_user, beach):
        """Filed under Rent, both of them."""
        rent = seed_user["categories"]["Rent"].id

        submit_whole_row(auth_client, beach[0].template_id, category_id=str(rent))

        db.session.expire_all()
        assert [row.category_id for row in beach] == [rent, rent]
        assert beach[0].template.category_id == rent

    def test_it_says_how_many_it_changes(self, auth_client, beach):
        """Two, the paid one among them, and how one alone is moved."""
        page = _page(auth_client, beach[0].template_id)

        assert "Changes all 2 purchases in this row, paid ones too." in page
        assert "To move one purchase to another row, change the name on that purchase." in page

    def test_an_item_with_no_category_keeps_none(self, auth_client, beach):
        """Renamed with none picked, it has none still: no category is made up for it."""
        item = beach[0].template
        item.category_id = None
        for row in beach:
            row.category_id = None
        db.session.commit()
        assert "(no category yet)" in _page(auth_client, item.id)

        submit_whole_row(auth_client, item.id, name="Outer Banks")

        db.session.expire_all()
        assert (item.name, item.category_id) == ("Outer Banks", None)
        assert [row.category_id for row in beach] == [None, None]


class TestWhatItRefuses:
    """Nothing of the row changes, and the page says why."""

    @staticmethod
    def _stands(client, item, **typed):
        """Save *typed*; what the page then says, *item* as it was."""
        was = (item.name, item.category_id, item.version_id)
        response = submit_whole_row(client, item.id, **typed)
        assert response.status_code == 302
        assert response.headers["Location"] == f"/templates/{item.id}/rename"
        db.session.expire_all()
        assert (item.name, item.category_id, item.version_id) == was
        return client.get(response.headers["Location"]).data

    def test_a_name_another_item_has(self, auth_client, seed_user, beach):
        """Books is one of his bills already, in the same category."""
        make_expense_template(
            db.session, seed_user, name="Books", amount="9.00", category_key="Groceries",
        )
        db.session.commit()

        said = self._stands(auth_client, beach[0].template, name="books")

        assert as_flashed(
            f"You already have Books on {seed_user['account'].name}. Use another name.",
        ) in said

    def test_its_own_name_in_other_letters_is_its_own(self, auth_client, beach):
        """BEACH over Beach is saved."""
        submit_whole_row(auth_client, beach[0].template_id, name="BEACH")

        db.session.expire_all()
        assert [row.name for row in beach] == ["BEACH", "BEACH"]

    def test_no_name(self, auth_client, beach):
        """An empty box states nothing to call it."""
        self._stands(auth_client, beach[0].template, name="")

    def test_a_page_drawn_before_another_change(self, auth_client, beach):
        """Two tabs: the second's save does not put back what the first changed."""
        item = beach[0].template
        path = f"/templates/{item.id}/rename"
        drawn = enabled_form_controls(_page(auth_client, item.id), path)
        submit_whole_row(auth_client, item.id, name="Outer Banks")

        response = auth_client.post(path, data={**drawn, "name": ["Seaside"]})

        assert response.status_code == 302
        db.session.expire_all()
        assert {row.name for row in beach} == {"Outer Banks"}

    def test_another_owners_category(self, auth_client, second_user, beach):
        """Not found, as a category there is none of."""
        theirs = Category(
            user_id=second_user["user"].id, group_name="Theirs", item_name="Private",
        )
        db.session.add(theirs)
        db.session.commit()

        response = submit_whole_row(
            auth_client, beach[0].template_id, category_id=str(theirs.id),
        )

        assert response.status_code == 404
        db.session.expire_all()
        assert beach[0].category_id != theirs.id

    def test_another_owners_row(self, auth_client, seed_second_user):
        """Neither its page nor its save is found, where the owner's own is."""
        theirs = make_expense_template(
            db.session, seed_second_user, name="Theirs", amount="5.00", category_key="Groceries",
        )
        db.session.commit()
        path = f"/templates/{theirs.id}/rename"

        assert auth_client.get(path).status_code == 404
        assert auth_client.post(
            path, data={"name": "Mine", "version_id": "1"},
        ).status_code == 404
        assert db.session.query(TransactionTemplate).filter_by(name="Mine").count() == 0


@pytest.mark.parametrize("method", ["get", "post"])
def test_a_row_that_repeats_is_renamed_on_its_own_page(auth_client, seed_user, method):
    """Its edit form holds its name, so this sends there and changes nothing."""
    water = make_expense_template(
        db.session, seed_user, name="Water", amount="60.00", category_key="Groceries",
    )
    db.session.commit()

    response = getattr(auth_client, method)(
        f"/templates/{water.id}/rename", data={"name": "Well", "version_id": "1"},
    )

    assert response.status_code == 302
    assert response.headers["Location"] == f"/templates/{water.id}/edit"
    assert db.session.query(TransactionTemplate).filter_by(name="Well").count() == 0

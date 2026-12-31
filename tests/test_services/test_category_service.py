"""
Unit tests for ``app.services.category_service``.

Pins which categories a picker is given, and the one an act files under without asking.  A
picker is given them in no order: what draws them sorts them, which
``tests/test_routes/test_every_dropdown_reads_a_to_z.py`` reads off the pages.
"""

from app.extensions import db
from app.models.category import Category
from app.services.category_service import (
    category_named,
    list_active_categories,
    list_categories_for_edit,
)


def _items(categories: list[Category]) -> list[str]:
    """Return the item of each of *categories*, sorted: they are given in no order."""
    return sorted(category.item_name for category in categories)


def test_the_active_list_leaves_out_the_archived(seed_user):
    """Archived (is_active=False) categories are not returned."""
    user_id = seed_user["user"].id
    db.session.add(Category(
        user_id=user_id, group_name="Archived",
        item_name="Gone", is_active=False,
    ))
    db.session.flush()

    groups = {c.group_name for c in list_active_categories(user_id)}
    assert "Archived" not in groups


class TestListCategoriesForEdit:
    """``list_categories_for_edit``: the active list, plus the record's own if archived."""

    def test_an_archived_own_category_is_given_with_the_active_ones(self, seed_user):
        """The record's archived category is offered to it alone.

        task#3267: an edit form's select needs the stored value among
        its options, or a browser submits the first one.
        """
        user_id = seed_user["user"].id
        rent = seed_user["categories"]["Rent"]
        rent.is_active = False
        db.session.flush()

        offered = list_categories_for_edit(user_id, rent)
        assert _items(offered) == ["Car Payment", "Groceries", "Payback", "Rent", "Salary"]
        assert _items(list_active_categories(user_id)) == [
            "Car Payment", "Groceries", "Payback", "Salary",
        ]

    def test_an_active_own_category_is_not_offered_twice(self, seed_user):
        """An active category is already in the list, so nothing is appended."""
        user_id = seed_user["user"].id
        rent = seed_user["categories"]["Rent"]

        offered = list_categories_for_edit(user_id, rent)
        assert _items(offered) == ["Car Payment", "Groceries", "Payback", "Rent", "Salary"]

    def test_no_own_category_is_the_active_list(self, seed_user):
        """A record with no category yet is offered the active list alone."""
        user_id = seed_user["user"].id
        db.session.add(Category(
            user_id=user_id, group_name="Archived",
            item_name="Gone", is_active=False,
        ))
        db.session.flush()

        assert _items(list_categories_for_edit(user_id, None)) == [
            "Car Payment", "Groceries", "Payback", "Rent", "Salary",
        ]


class TestCategoryNamed:
    """``category_named``: the owner's own by that name, or a new one."""

    def test_one_they_have_is_given_back(self, seed_user):
        """Nothing is made beside it, and an archived one stays archived."""
        user_id = seed_user["user"].id
        rent = seed_user["categories"]["Rent"]
        rent.is_active = False
        db.session.flush()

        assert category_named(user_id, rent.group_name, rent.item_name) is rent
        assert not rent.is_active

    def test_one_they_have_not_is_made(self, seed_user, second_user):
        """Under both its names, for them alone, with an id to file under."""
        user_id = seed_user["user"].id
        theirs = category_named(second_user["user"].id, "Income", "Tax Refund")
        made = category_named(user_id, "Income", "Tax Refund")

        assert made.id is not None
        assert made.id != theirs.id
        assert (made.user_id, made.display_name, made.is_active) == (
            user_id, "Income: Tax Refund", True,
        )
        assert category_named(user_id, "Income", "Tax Refund") is made

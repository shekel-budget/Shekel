"""One name is one item, and which one that is (step#6532, :mod:`app.services.item_of_a_name`).

An owner's item is found by its account, direction, category and name, letter case and outer
spaces aside.  The doors that ask have cases of their own; these are what only the lookup itself
says: which of several stored before step#6532 it is, and what makes an item another one.
"""

from datetime import timedelta

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.services.definition_accounts import accounts_of
from app.services.item_of_a_name import ItemName, item_named, name_in_use
from app.utils.dates import display_today
from tests._recurring_items import moved_to
from tests._test_helpers import (
    create_account_of_type,
    leftover_answer_for,
    make_expense_template,
)


def _one_time(owner, name="Amazon", *, category="Groceries", **says):
    """A one-time expense item of *owner*'s as stored, *says* written over its columns."""
    item = TransactionTemplate(**{
        "user_id": owner["user"].id,
        "newest_account_id": owner["account"].id,
        "category_id": None if category is None else owner["categories"][category].id,
        "transaction_type_id": ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        "name": name,
        "leftover_answer_id": leftover_answer_for(),
        "companion_visible": False,
        **says,
    })
    db.session.add(item)
    db.session.flush()
    return item


def _repeating(owner, name="Amazon"):
    """An expense item that repeats, in the same category."""
    item = make_expense_template(db.session, owner, name=name, category_key="Groceries")
    db.session.flush()
    return item


class TestOfSeveralOneIsTheItem:
    """Stored before step#6532, when a second item could take a name in use."""

    @pytest.mark.parametrize("repeats_first", [True, False])
    def test_the_one_that_repeats(self, seed_user, repeats_first):
        """Whichever was made first: a schedule's bills cannot move to another item."""
        made = [_repeating, _one_time] if repeats_first else [_one_time, _repeating]
        items = {make: make(seed_user) for make in made}

        assert item_named(ItemName.of(items[_one_time])) is items[_repeating]

    def test_else_the_newest(self, seed_user):
        """Three Amazon purchases, each in an item of its own: the third's."""
        items = [_one_time(seed_user) for _ in range(3)]

        assert item_named(ItemName.of(items[0])) is items[2]

    def test_an_archived_one_counts_as_any_other(self, seed_user):
        """The newest, though an older one is not archived: joined, the newest stays."""
        older, newest = _one_time(seed_user), _one_time(seed_user)
        newest.archived_on = display_today()
        db.session.flush()

        assert item_named(ItemName.of(older)) is newest


class TestWhatMakesItAnother:
    """Each of the five parts."""

    @pytest.mark.parametrize("name", ["amazon", "  AMAZON ", "Amazon"])
    def test_letter_case_and_outer_spaces_do_not(self, seed_user, name):
        """Typed on a phone, or as the bank writes it."""
        item = _one_time(seed_user, name=" Amazon")

        assert item_named(ItemName.of(_unsaved(item, name=name))) is item

    def test_a_space_inside_does(self, seed_user):
        """"Ama zon" is another word."""
        item = _one_time(seed_user)

        assert item_named(ItemName.of(_unsaved(item, name="Ama zon"))) is None

    def test_no_category_is_one_of_its_own(self, seed_user):
        """An item with none is found by asking for none, and never in place of another."""
        filed, bare = _one_time(seed_user), _one_time(seed_user, category=None)

        assert item_named(ItemName.of(filed)) is filed
        assert item_named(ItemName.of(bare)) is bare

    def test_money_received_is_no_money_spent(self, seed_user):
        """An Amazon refund planned as income is not the Amazon row."""
        item = _one_time(seed_user)

        assert item_named(ItemName.of(_unsaved(
            item, transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.INCOME),
        ))) is None

    def test_another_owners_is_never_found(self, seed_user, seed_second_user):
        """Theirs is asked for by their own account and category: no one else has it."""
        theirs = _one_time(seed_second_user)

        assert item_named(ItemName.of(theirs)) is theirs
        assert item_named(ItemName.of(
            _unsaved(theirs, user_id=seed_user["user"].id),
        )) is None

    def test_one_that_changed_account_is_of_the_one_it_is_on_now(self, seed_user):
        """On checking until yesterday and on savings from today: savings' Amazon."""
        item = _repeating(seed_user)
        savings = create_account_of_type(seed_user, db.session, "Savings", "Put by")
        moved_to(item, savings, since=display_today())
        assert accounts_of(item).on(
            display_today() - timedelta(days=1),
        ).account_id == seed_user["account"].id

        assert item_named(ItemName.of(item)) is item
        assert item_named(ItemName.of(
            _unsaved(item, newest_account_id=seed_user["account"].id),
        )) is None


def _unsaved(item, **says):
    """An item never stored, *item* but for what it *says*."""
    return TransactionTemplate(**{
        "user_id": item.user_id,
        "newest_account_id": item.newest_account_id,
        "category_id": item.category_id,
        "transaction_type_id": item.transaction_type_id,
        "name": item.name,
        **says,
    })


class TestANameInUse:
    """The sentence a door that makes or renames an item refuses by."""

    def test_a_free_one_and_its_own_are_no_refusal(self, seed_user):
        """None holds it, or the one being renamed does, in whatever letters."""
        item = _one_time(seed_user)

        assert name_in_use(
            ItemName.of(_unsaved(item, name="Books")), typed=True,
        ) is None
        assert name_in_use(
            ItemName.of(_unsaved(item, name="AMAZON")), typed=True, besides=item,
        ) is None

    @pytest.mark.parametrize(("archived", "typed", "says"), [
        (False, True, "You already have Amazon on Checking. Use another name."),
        (
            False, False,
            "You already have Amazon on Checking. Rename it, then try again.",
        ),
        (
            True, True,
            "You already have Amazon in the Archived list on the Recurring page. Use "
            "another name.",
        ),
        (
            True, False,
            "You already have Amazon in the Archived list on the Recurring page. Bring it "
            "back or delete it there, then try again.",
        ),
    ])
    def test_it_says_where_it_is_and_what_to_do(self, seed_user, archived, typed, says):
        """Nobody can type another name for an item Shekel names itself."""
        item = _one_time(seed_user)
        item.archived_on = display_today() if archived else None
        db.session.flush()

        assert name_in_use(ItemName.of(item), typed=typed) == says

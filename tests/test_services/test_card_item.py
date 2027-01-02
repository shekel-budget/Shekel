"""
Shekel Budget App -- a card's own items, each made where a write needs it (step#1038, step#1247)

:func:`app.services.card_item.card_item_for` is the one producer of the three
items a card owns: its Cash back (ruling#5568), its Interest and its Fees
(ruling#6719).  For each of the three:

* the first call makes the item, a spending envelope on the card with no
  repeat, no category, under its own name, stating no price, since each of its
  rows budgets nothing (ruling#5812; step#6532), and the link naming it;
* every later call answers the same definition and writes nothing;
* an account that is not a card is refused before anything is written;
* the questions the doors ask answer for the item, its kind, and only for it.

And a card holds the three side by side, each found by its own kind.
"""

import pytest

from app import ref_cache
from app.enums import CardItemKindEnum, TxnTypeEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.card_item import CardItem
from app.models.transaction_template import TransactionTemplate
from app.services.card_item import (
    NO_PRICE,
    card_item_for,
    held_item,
    item_category_id,
    item_kind_held_by,
    item_kind_of,
    item_kind_of_row,
    item_kinds_of_rows,
    item_rows_on,
)
from app.services.one_off import OneOffToPlace, item_for, place_row_of
from app.services.one_time_answer import NOT_ASKED
from app.services.template_amount_service import states_no_price
from app.utils.dates import display_today
from tests._test_helpers import (
    create_account_of_type,
    derived_span,
    is_an_envelope,
    leftover_answer_for,
    row_to_place,
)

#: Each kind, what its item is called when it is made, and what a door says no
#: other account holds.  Written out here: they are what the owner reads.
_KINDS = (
    (CardItemKindEnum.CASH_BACK, "Cash back", "cash back"),
    (CardItemKindEnum.INTEREST, "Interest", "interest it has charged"),
    (CardItemKindEnum.FEE, "Fees", "fees it has charged"),
)
_each_kind = pytest.mark.parametrize(
    "kind", [kind for kind, _name, _holds in _KINDS],
    ids=[kind.value for kind, _name, _holds in _KINDS],
)


def test_every_kind_is_graded_here():
    """A fourth kind joins the table above, or its item is graded by nothing."""
    assert {kind for kind, _name, _holds in _KINDS} == set(CardItemKindEnum)


def _card(seed_user, name="Visa"):
    """A Credit Card account of *seed_user*'s."""
    return create_account_of_type(seed_user, db.session, "Credit Card", name)


def _definitions_on(account_id):
    """Every transaction definition on *account_id*."""
    return db.session.query(TransactionTemplate).filter(
        TransactionTemplate.newest_account_id == account_id,
    ).all()


class TestTheFirstCallMakesTheItem:
    """What the item is when it is made."""

    @pytest.mark.parametrize(
        ("kind", "name"), [(kind, name) for kind, name, _holds in _KINDS],
    )
    def test_the_item_and_its_link(self, app, seed_user, kind, name):
        """A spending envelope on the card, uncategorized, with no price, and its link."""
        with app.app_context():
            card = _card(seed_user)
            db.session.commit()

            item = card_item_for(card, kind)
            db.session.commit()

            assert item.newest_account_id == card.id
            assert item.user_id == card.user_id
            assert item.name == name
            assert item.category_id is None
            assert item.transaction_type_id == ref_cache.txn_type_id(TxnTypeEnum.EXPENSE)
            assert item.recurs is False
            assert is_an_envelope(item) is True
            assert item.companion_visible is False
            assert states_no_price(item)
            link = db.session.query(CardItem).one()
            assert (
                link.card_account_id, link.kind_id,
                link.transaction_template_id, link.user_id,
            ) == (
                card.id, ref_cache.card_item_kind_id(kind), item.id,
                card.user_id,
            )


class TestLaterCallsAnswerTheSameItem:
    """The item is made once."""

    @_each_kind
    def test_a_second_call_writes_nothing(self, app, seed_user, kind):
        """The same definition, one link, one definition on the card."""
        with app.app_context():
            card = _card(seed_user)
            first = card_item_for(card, kind)
            db.session.commit()

            again = card_item_for(card, kind)
            db.session.commit()

            assert again.id == first.id
            assert db.session.query(CardItem).count() == 1
            assert [t.id for t in _definitions_on(card.id)] == [first.id]
            assert states_no_price(again)

    @_each_kind
    def test_a_renamed_item_is_still_found(self, app, seed_user, kind):
        """The item is found by its link, never by its name."""
        with app.app_context():
            card = _card(seed_user)
            first = card_item_for(card, kind)
            first.name = "Venture rewards"
            db.session.commit()

            assert card_item_for(card, kind).id == first.id


class TestOnlyACardHoldsOne:
    """Refused before anything is written."""

    @pytest.mark.parametrize(
        ("kind", "holds"), [(kind, holds) for kind, _name, holds in _KINDS],
    )
    def test_checking_is_refused(self, app, seed_user, kind, holds):
        """The checking account: refused by name, no definition, no link."""
        with app.app_context():
            checking = seed_user["account"]
            before = len(_definitions_on(checking.id))
            with pytest.raises(ValidationError, match=(
                f"Only a credit card holds {holds}, and {checking.name} is not one"
            )):
                card_item_for(checking, kind)
            assert len(_definitions_on(checking.id)) == before
            assert db.session.query(CardItem).count() == 0


@pytest.mark.parametrize("archived", [False, True])
@pytest.mark.parametrize(
    ("kind", "name"), [(kind, name) for kind, name, _holds in _KINDS],
)
def test_a_name_its_owner_has_given_an_item_is_refused(seed_user, kind, name, archived):
    """One name is one item (step#6532): theirs, on the card and in no category, is in the way."""
    card = _card(seed_user)
    theirs = item_for(OneOffToPlace(
        user_id=seed_user["user"].id, account_id=card.id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        name=name.lower(), category_id=None,
        leftover_answer_id=leftover_answer_for(is_envelope=True),
    ), display_today())
    theirs.archived_on = display_today() if archived else None
    db.session.commit()

    with pytest.raises(ValidationError) as said:
        card_item_for(card, kind)

    assert str(said.value) == (
        f"You already have {name.lower()} in the Archived list on the Recurring page. "
        "Bring it back or delete it there, then try again." if archived
        else f"You already have {name.lower()} on Visa. Rename it, then try again."
    )
    assert _definitions_on(card.id) == [theirs]
    assert db.session.query(CardItem).count() == 0


class TestTheDoorsQuestions:
    """Which item a definition is, which a row is of, and what an account holds."""

    @_each_kind
    def test_each_answers_for_the_item_alone(self, app, seed_user, kind):
        """The kind for the item and its card; none for another definition and account."""
        with app.app_context():
            card = _card(seed_user)
            other_card = _card(seed_user, name="Amex")
            item = card_item_for(card, kind)
            other = TransactionTemplate(
                user_id=card.user_id, newest_account_id=card.id, category_id=None,
                transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.INCOME),
                leftover_answer_id=leftover_answer_for(),
                name="Statement credit",
            )
            db.session.add(other)
            db.session.commit()

            assert item_kind_of(item.id) is kind
            assert item_kind_of(other.id) is None
            assert item_kind_held_by(card.id) is kind
            assert item_kind_held_by(other_card.id) is None


class TestOneCardHoldsAllThree:
    """One table and one set of rules: the kind alone tells the three apart."""

    def test_each_is_found_by_its_own_kind(
        self, app, seed_user, seed_periods_today,
    ):
        """Three items on one card, a row of each beside an ordinary envelope's row."""
        with app.app_context():
            card = _card(seed_user)
            items = {kind: card_item_for(card, kind) for kind in CardItemKindEnum}
            items[CardItemKindEnum.INTEREST].category_id = (
                seed_user["categories"]["Groceries"].id
            )
            ordinary = TransactionTemplate(
                user_id=card.user_id, newest_account_id=card.id, category_id=None,
                transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
                name="Interest",
                leftover_answer_id=leftover_answer_for(is_envelope=True),
            )
            db.session.add(ordinary)
            db.session.flush()
            db.session.commit()
            period = derived_span(seed_periods_today[0])
            rows = {
                kind: place_row_of(
                    item, period,
                    row_to_place(NO_PRICE, terms=NOT_ASKED),
                    scenario_id=seed_user["scenario"].id,
                )
                for kind, item in items.items()
            }
            bystander = place_row_of(
                ordinary, period,
                row_to_place("5.00", terms=NOT_ASKED), scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()

            assert len({item.id for item in items.values()}) == 3
            for kind, item in items.items():
                assert held_item(card.id, kind).id == item.id
                assert item_kind_of_row(rows[kind]) is kind
            by_id = {row.id: kind for kind, row in rows.items()}
            assert item_kinds_of_rows([*rows.values(), bystander]) == by_id
            assert item_rows_on(card.id, card.user_id) == by_id
            # An envelope the owner called Interest is not the card's Interest.
            assert item_kind_of_row(bystander) is None
            # Each books under the category its own item was given, or none.
            assert {
                kind: item_category_id(card, kind) for kind in CardItemKindEnum
            } == {
                CardItemKindEnum.CASH_BACK: None,
                CardItemKindEnum.INTEREST: seed_user["categories"]["Groceries"].id,
                CardItemKindEnum.FEE: None,
            }

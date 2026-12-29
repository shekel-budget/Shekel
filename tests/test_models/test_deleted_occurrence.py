"""What the record of a deleted month refuses, and what it goes with.

step#5217's task#7222: one month its owner deleted from a bill or a transfer, by its place in the
schedule's line or by its date where it has none (:mod:`app.models.deleted_occurrence`).
"""

from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models.deleted_occurrence import DeletedOccurrence
from app.models.transfer_template import TransferTemplate
from tests._recurring_items import monthly_item
from tests._test_helpers import constraint_name_from, create_account_of_type

_JAN_10 = date(2026, 1, 10)
_MAR_10 = date(2026, 3, 10)

pytestmark = pytest.mark.usefixtures("seed_periods")


@pytest.fixture(name="item", params=["bill", "transfer"])
def _item(request, seed_user):
    """$100.00 on the 10th from Jan 10, a bill or a transfer."""
    return monthly_item(seed_user, request.param, _JAN_10)


def _owner(item):
    """The column of a record that names *item*."""
    return (
        "transfer_template_id" if isinstance(item, TransferTemplate)
        else "transaction_template_id"
    )


def _refused(row):
    """Add *row*, and return the name of the constraint that refuses it."""
    db.session.add(row)
    with pytest.raises(IntegrityError) as caught:
        db.session.flush()
    name = constraint_name_from(caught.value)
    db.session.rollback()
    return name


def _kept():
    """How many records there are."""
    return db.session.execute(
        text("SELECT count(*) FROM budget.deleted_occurrences")
    ).scalar_one()


def test_an_item_keeps_its_own(item):
    """By place or by date, each read off the item."""
    item.deleted_occurrences.extend([
        DeletedOccurrence(place_in_line=3), DeletedOccurrence(occurs_on=_MAR_10),
    ])
    db.session.commit()
    db.session.expire_all()

    assert [
        (getattr(one, _owner(item)), one.place_in_line, one.occurs_on)
        for one in item.deleted_occurrences
    ] == [(item.id, 3, None), (item.id, None, _MAR_10)]


def test_a_month_is_deleted_once(item):
    """A second record of one place, or of one date, is refused."""
    owner, number = _owner(item), item.id
    db.session.add_all([
        DeletedOccurrence(**{owner: number}, place_in_line=3),
        DeletedOccurrence(**{owner: number}, occurs_on=_MAR_10),
    ])
    db.session.commit()

    name = f"uq_deleted_occurrences_{owner}"
    assert _refused(DeletedOccurrence(**{owner: number}, place_in_line=3)) == name
    assert _refused(DeletedOccurrence(**{owner: number}, occurs_on=_MAR_10)) == name


def test_it_says_which_month_once(item):
    """A place or a date, never both and never neither."""
    owner, number = _owner(item), item.id

    assert _refused(DeletedOccurrence(
        **{owner: number}, place_in_line=3, occurs_on=_MAR_10,
    )) == "ck_deleted_occurrences_a_place_or_a_date"
    assert _refused(DeletedOccurrence(**{owner: number})) == (
        "ck_deleted_occurrences_a_place_or_a_date"
    )
    assert _refused(DeletedOccurrence(**{owner: number}, place_in_line=0)) == (
        "ck_deleted_occurrences_positive_place_in_line"
    )


def test_it_is_one_items(seed_user):
    """A bill's or a transfer's, never both and never neither's."""
    bill = monthly_item(seed_user, "bill", _JAN_10).id
    transfer = monthly_item(seed_user, "transfer", _JAN_10).id

    assert _refused(DeletedOccurrence(place_in_line=3)) == "ck_deleted_occurrences_one_owner"
    assert _refused(DeletedOccurrence(
        transaction_template_id=bill, transfer_template_id=transfer, place_in_line=3,
    )) == "ck_deleted_occurrences_one_owner"


def test_a_card_has_its_day(item, seed_user):
    """Which card its row was on, and since when; the card's own delete clears the card alone."""
    card = create_account_of_type(seed_user, db.session, "Credit Card", "Card").id
    db.session.commit()
    assert _refused(DeletedOccurrence(
        **{_owner(item): item.id}, place_in_line=3, on_card_id=card,
    )) == "ck_deleted_occurrences_a_card_has_its_day"

    item.deleted_occurrences.append(
        DeletedOccurrence(place_in_line=3, on_card_id=card, on_card_from=_MAR_10),
    )
    db.session.commit()
    for table in ("account_openings", "account_anchor_history", "accounts"):
        column = "id" if table == "accounts" else "account_id"
        db.session.execute(text(f"DELETE FROM budget.{table} WHERE {column} = :card"), {
            "card": card,
        })
    db.session.expire_all()

    (month,) = item.deleted_occurrences
    assert (month.place_in_line, month.on_card_id, month.on_card_from) == (3, None, _MAR_10)


def test_it_outlasts_the_repeat_and_goes_with_the_item(item):
    """The repeat cleared, the month is still deleted; the item gone, there is no month."""
    item.deleted_occurrences.append(DeletedOccurrence(occurs_on=_MAR_10))
    item.recurrence_rule = None
    db.session.commit()
    assert _kept() == 1

    owner, number = _owner(item), item.id
    rows, link = (
        ("transfers", "transfer_template_id") if owner == "transfer_template_id"
        else ("transactions", "template_id")
    )
    items = owner.replace("_id", "s")
    db.session.execute(text(f"DELETE FROM budget.{rows} WHERE {link} = :item"), {"item": number})
    db.session.execute(text(f"DELETE FROM budget.{items} WHERE id = :item"), {"item": number})

    assert _kept() == 0

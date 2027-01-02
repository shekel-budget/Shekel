"""The page that asks before two rows of one name are joined, and each door that asks (step#6532).

ruling#8003 ("4B").  Nothing is saved as the page is drawn, and either of its buttons makes the
whole save again.  What a joined row holds and what stops a join are
``tests/test_services/test_item_join.py``'s.

**The example**: a Kindle row of two one-time purchases, $12.99 paid and $5.00 to pay, and a
Kindle that repeats, $9.99 each paycheck, both under Groceries on checking.
"""

from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services.one_off import place_row_of
from tests._definition_edits import as_flashed, post_edit
from tests._events import all_made, paid
from tests._every_balance import every_balance
from tests._filed_lines import a_purchase_in_a_minted_envelope
from tests._statement_forms import form_fields
from tests._test_helpers import (
    cadence_payload,
    derived_span,
    generate_row_of,
    leftover_answer_for,
    make_expense_template,
    repriced_by_the_owner,
    resolved_amount,
    row_to_place,
)
from tests.test_routes._row_cards import placed_one_off, submit_whole_row

#: The current paycheck of ``seed_periods_today``.
_NOW = 4

_JOIN = "join-rows"
_ANOTHER_NAME = "other-name"


@pytest.fixture(name="kindle")
def _kindle(seed_user, seed_periods_today):
    """The two purchases, the paid one first."""
    was_paid = placed_one_off(
        seed_user, seed_periods_today[_NOW - 1], name="Kindle", amount="12.99",
    )
    waiting = place_row_of(
        was_paid.template, derived_span(seed_periods_today[_NOW]), row_to_place("5.00"),
        scenario_id=seed_user["scenario"].id,
    )
    paid(was_paid, on=seed_periods_today[_NOW - 1].start_date)
    db.session.commit()
    return [was_paid, waiting]


def _repeating(seed_user, name, *periods):
    """A bill of $9.99 each paycheck, with a row in each of *periods*."""
    bill = make_expense_template(
        db.session, seed_user, name=name, amount="9.99", category_key="Groceries",
    )
    for period in periods:
        generate_row_of(bill, period)
    db.session.commit()
    return bill


def _add(client, seed_user, **typed):
    """Save a bill of $9.99 each paycheck on the form that adds one, *typed* over the rest."""
    typed = {
        "name": "Kindle", "amount": "9.99", "leftover_answer_id": str(leftover_answer_for()),
        "category_id": str(seed_user["categories"]["Groceries"].id),
        **cadence_payload(), **typed,
    }
    page = client.get("/templates/new?type=expense").get_data(as_text=True)
    sent = [pair for pair in form_fields(page, "/templates") if pair[0] not in typed]
    return client.post(
        "/templates", data=MultiDict([*sent, *typed.items()]), follow_redirects=True,
    )


def _press(client, asked, which, **typed):
    """Press the button of the form *which* on the page that *asked*, *typed* over its boxes."""
    sent = [
        (name, typed.get(name, value)) for name, value in form_fields(
            asked.get_data(as_text=True), asked.request.path, within=which,
        )
    ]
    return client.post(asked.request.path, data=MultiDict(sent), follow_redirects=True)


def _asks(response, *, offers_to_join=True):
    """The page that asks, as text, having checked that it is that page."""
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert "Nothing has been saved yet." in page
    assert ("Join them" in page) is offers_to_join
    return page


def _items():
    """Every item's id and what its rows read, by its name as stored."""
    db.session.expire_all()
    return {
        (item.id, item.name): sorted(
            resolved_amount(row) for row in
            db.session.query(Transaction).filter_by(template_id=item.id)
        )
        for item in db.session.query(TransactionTemplate)
    }


def _of_name(name):
    """The one item called *name*."""
    db.session.expire_all()
    return db.session.query(TransactionTemplate).filter_by(name=name).one()


class TestAdding:
    """A repeating item added under a name a one-time row has."""

    def test_it_asks_and_saves_nothing(self, auth_client, seed_user, kindle):
        """It names both rows, and says what the one would be."""
        before = _items()

        page = " ".join(_asks(_add(auth_client, seed_user, name="kindle")).split())

        assert "You already have a Kindle row" in page
        assert "Kindle on Checking, 2 one-time purchases." in page
        assert f'href="/templates/{kindle[0].template_id}/rename"' in page
        assert "It takes the other's 2 one-time purchases. What was paid, and when," in page
        assert "It repeats: Every paycheck" in page
        assert "Your companion does not see it" in page
        assert _items() == before

    def test_joined(self, auth_client, seed_user, kindle):
        """One row, which repeats and holds the $12.99 and the $5.00."""
        asked = _add(auth_client, seed_user)

        response = _press(auth_client, asked, _JOIN)

        assert response.request.path == "/templates"
        bill = _of_name("Kindle")
        assert bill.recurs
        assert {row.template_id for row in kindle} == {bill.id}
        assert [resolved_amount(row) for row in kindle] == [Decimal("12.99"), Decimal("5.00")]
        planned = db.session.query(Transaction).filter(
            Transaction.template_id == bill.id, Transaction.first_due_on.isnot(None),
        )
        assert {resolved_amount(row) for row in planned} == {Decimal("9.99")}

    def test_under_another_name(self, auth_client, seed_user, kindle):
        """Kindle Unlimited is a row of its own, and the two purchases are as they were."""
        item_id = kindle[0].template_id
        asked = _add(auth_client, seed_user)

        _press(auth_client, asked, _ANOTHER_NAME, name="Kindle Unlimited")

        assert _of_name("Kindle Unlimited").recurs
        assert {row.template_id for row in kindle} == {_of_name("Kindle").id} == {item_id}

    def test_a_yes_to_one_row_is_no_yes_to_another(self, auth_client, seed_user, kindle):
        """The row it asked about is called Nook now, and another has taken the name."""
        asked = _add(auth_client, seed_user)
        kindle[0].template.name = "Nook"
        other = placed_one_off(seed_user, kindle[1].pay_period, name="Kindle", amount="80.00")
        before = _items()

        again = _press(auth_client, asked, _JOIN)

        assert f'href="/templates/{other.template_id}/rename"' in _asks(again)
        assert _items() == before

        _asks(_press(auth_client, again, _ANOTHER_NAME, name="Nook"))
        assert _items() == before

    def test_a_yes_to_what_can_no_longer_be_joined(self, auth_client, seed_user, kindle):
        """Archived since, its $5.00 unpaid: it says why not, and nothing is joined."""
        asked = _add(auth_client, seed_user)
        kindle[0].template.archive(kindle[1].payday)
        kindle[1].is_deleted = True
        db.session.commit()
        before = _items()

        page = _asks(_press(auth_client, asked, _JOIN), offers_to_join=False)

        assert "is in the Archived list with something unpaid in it." in page
        assert _items() == before

    def test_where_both_repeat(self, auth_client, seed_user, seed_periods_today):
        """It says why not, where the other is, and takes another name."""
        bill = _repeating(seed_user, "Kindle", seed_periods_today[_NOW])
        before = _items()

        asked = _add(auth_client, seed_user)

        page = _asks(asked, offers_to_join=False)
        assert as_flashed(
            "Both repeat, and a row has one schedule, so they can't be joined.",
        ).decode() in page
        assert f'href="/templates/{bill.id}/edit"' in page
        assert _items() == before

        _press(auth_client, asked, _ANOTHER_NAME, name="Kindle, yearly")
        assert _of_name("Kindle, yearly").recurs

    def test_another_owners_row_is_not_his(self, auth_client, seed_user, seed_second_user):
        """Nothing is asked: the other Kindle is somebody else's."""
        theirs = make_expense_template(
            db.session, seed_second_user, name="Kindle", amount="1.00",
        )
        db.session.commit()

        response = _add(auth_client, seed_user)

        assert "Nothing has been saved yet." not in response.get_data(as_text=True)
        assert {
            item.user_id for item in
            db.session.query(TransactionTemplate).filter_by(name="Kindle")
        } == {seed_user["user"].id, theirs.user_id}


class TestEditing:
    """A repeating item given that name on its own page."""

    def test_joined(self, auth_client, seed_user, seed_periods_today, kindle):
        """It asks with nothing saved; joined, no balance moves."""
        bill = _repeating(seed_user, "Reader", *seed_periods_today[_NOW:])
        before, balances = _items(), every_balance(seed_user, seed_periods_today)

        asked = post_edit(auth_client, bill, name="Kindle")
        _asks(asked)
        assert _items() == before

        _press(auth_client, asked, _JOIN)

        assert {row.template_id for row in kindle} == {_of_name("Kindle").id} == {bill.id}
        assert every_balance(seed_user, seed_periods_today) == balances

    def test_with_a_row_changed_by_hand(
        self, auth_client, seed_user, seed_periods_today, kindle,
    ):
        """A new price and the name in one save: each page's answer goes on to the next.

        Kept at $20.00 by his answer, and joined by the next.
        """
        bill = _repeating(seed_user, "Reader", *seed_periods_today[_NOW:_NOW + 2])
        by_hand = (
            db.session.query(Transaction).filter_by(template_id=bill.id)
            .order_by(Transaction.id.desc()).first()
        )
        repriced_by_the_owner(by_hand, "20.00")
        db.session.commit()

        chooser = post_edit(auth_client, bill, name="Kindle", amount="10.99")
        page = chooser.get_data(as_text=True)
        assert "conflict_apply" in page
        asked = auth_client.post(f"/templates/{bill.id}", data=MultiDict([
            *(pair for pair in form_fields(page, f"/templates/{bill.id}")
              if pair[0] != f"conflict_decision_{by_hand.id}"),
            (f"conflict_decision_{by_hand.id}", "keep"),
        ]))
        _asks(asked)
        _press(auth_client, asked, _JOIN)

        assert _of_name("Kindle") is bill
        assert resolved_amount(by_hand) == Decimal("20.00")
        assert {row.template_id for row in kindle} == {bill.id}


class TestRenamingAWholeRow:
    """A row of one-time purchases given the name of one that repeats."""

    def test_joined(self, auth_client, seed_user, seed_periods_today, kindle):
        """The repeating one stays, and it lands on the grid saying where they went."""
        bill = _repeating(seed_user, "Reader", seed_periods_today[_NOW])
        before, balances = _items(), every_balance(seed_user, seed_periods_today)

        asked = submit_whole_row(auth_client, kindle[0].template_id, name="reader")
        page = " ".join(_asks(asked).split())
        assert f'href="/templates/{bill.id}/edit"' in page
        assert "You are saving</dt> <dd class=\"col-sm-8\">Kindle, 2 one-time purchases." in page
        assert _items() == before

        landed = _press(auth_client, asked, _JOIN)

        assert landed.request.path == "/grid"
        assert as_flashed("'Kindle' is now in the 'Reader' row.") in landed.data
        assert [(row.template_id, row.name) for row in kindle] == [(bill.id, "Reader")] * 2
        assert every_balance(seed_user, seed_periods_today) == balances

    def test_from_another_category(self, auth_client, seed_user, seed_periods_today, kindle):
        """Filed under Rent until now: each takes the name and the category in one save."""
        rent, groceries = (seed_user["categories"][name].id for name in ("Rent", "Groceries"))
        submit_whole_row(auth_client, kindle[0].template_id, category_id=str(rent))
        bill = _repeating(seed_user, "Reader", seed_periods_today[_NOW])

        asked = submit_whole_row(
            auth_client, kindle[0].template_id, name="Reader", category_id=str(groceries),
        )
        _press(auth_client, asked, _JOIN)

        db.session.expire_all()
        assert [(row.template_id, row.category_id) for row in kindle] == [
            (bill.id, groceries),
        ] * 2

    def test_under_another_name(self, auth_client, seed_user, seed_periods_today, kindle):
        """Each of them, as the page it came from does."""
        bill = _repeating(seed_user, "Reader", seed_periods_today[_NOW])
        item_id = kindle[0].template_id

        asked = submit_whole_row(auth_client, item_id, name="Reader")
        _press(auth_client, asked, _ANOTHER_NAME, name="E-books")

        assert _of_name("Reader") is bill
        assert [(row.template_id, row.name) for row in kindle] == [(item_id, "E-books")] * 2

    def test_changed_since_the_page_was_drawn(
        self, auth_client, seed_user, seed_periods_today, kindle,
    ):
        """Another tab renamed it: nothing is joined, and the page says so."""
        _repeating(seed_user, "Reader", seed_periods_today[_NOW])
        asked = submit_whole_row(auth_client, kindle[0].template_id, name="Reader")
        submit_whole_row(auth_client, kindle[0].template_id, name="E-books")
        before = _items()

        response = _press(auth_client, asked, _JOIN)

        assert response.request.path == f"/templates/{kindle[0].template_id}/rename"
        assert _items() == before

    def test_a_purchase_the_bank_import_made_is_his_from_then_on(self, auth_client, seed_user):
        """Undoing its match no longer takes it away, as a name typed on it says."""
        _, created = a_purchase_in_a_minted_envelope(seed_user)
        row = db.session.get(Transaction, created.transaction_id)
        there = make_expense_template(
            db.session, seed_user, name="Reader", amount="9.99", is_envelope=True,
        )
        there.category_id = row.category_id
        db.session.commit()
        assert {made.by_hand_at for made in all_made()} == {None}

        asked = submit_whole_row(auth_client, row.template_id, name="Reader")
        _press(auth_client, asked, _JOIN)

        db.session.expire_all()
        assert row.template_id == there.id
        assert None not in {made.by_hand_at for made in all_made()}

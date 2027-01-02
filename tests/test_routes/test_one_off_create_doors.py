"""
Shekel Budget App -- the grid's two create doors mint a ONE-OFF (balance:X-bi-7b)

``POST /transactions/inline`` (a grid cell) and ``POST /transactions`` (the
Add Transaction modal) wrote a bare link-less ``Transaction`` carrying its own
flags and figure until this step.  Both now hand the form to the one producer
(``one_off.place_one_off``), so what a browser's Create leaves behind is a
RULE-LESS DEFINITION plus its placed row (ruling **R-BAL20**).  These cases
grade the doors as the wire reaches them -- every field the forms render,
posted -- and read back through the app's own readers:

* the row names a definition with no rule, and that definition carries the
  name, category, type and flags the form posted;
* the typed figure is the ROW's own, and its definition states no price
  (step#6532);
* the row is due on its paycheck's start where the form offers no date
  (**R-BAL22**) and on the stated day where it does, which the row states
  alone (step#6536), since no schedule names it (task#8006);
* the inline door's defaulted name reaches the definition;
* a name its owner has already is that item, and one more purchase in its row (step#6532);
* the IDOR and loan refusals fire BEFORE anything is minted -- a refused
  create leaves no definition behind;
* the cell the door renders shows the resolved figure, so the grid a
  browser swaps in reads the same number the balance does.
"""
import re
from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum, TxnTypeEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services.template_amount_service import amount_versions
from tests._empty import EMPTY_LIST
from tests._recurring_items import moved_to
from tests._test_helpers import (
    create_account_of_type,
    generate_row_of,
    is_an_envelope,
    leftover_answer_for,
    make_expense_template,
    resolved_amount,
)


def _inline_payload(seed_user, seed_periods_today, **overrides):
    """Return what the quick-create form posts, with *overrides*."""
    data = {
        "estimated_amount": "162.25",
        "account_id": seed_user["account"].id,
        "category_id": seed_user["categories"]["Groceries"].id,
        "pay_period_id": seed_periods_today[4].id,
        "transaction_type_id": ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        "leftover_answer_id": leftover_answer_for(),
        "scenario_id": seed_user["scenario"].id,
    }
    data.update(overrides)
    return data


def _modal_payload(seed_user, seed_periods_today, **overrides):
    """Return what the Add Transaction modal posts, with *overrides*."""
    data = {
        "name": "Kayla's Kindle",
        "estimated_amount": "162.25",
        "account_id": seed_user["account"].id,
        "category_id": seed_user["categories"]["Groceries"].id,
        "pay_period_id": seed_periods_today[4].id,
        "transaction_type_id": ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        "leftover_answer_id": leftover_answer_for(),
        "scenario_id": seed_user["scenario"].id,
    }
    data.update(overrides)
    return data


def _the_row_named(name):
    """Return the one row called *name*."""
    return db.session.query(Transaction).filter_by(name=name).one()


def _definition_count():
    """Return how many definitions the database holds."""
    return db.session.query(TransactionTemplate).count()


class TestTheInlineDoor:
    """``POST /transactions/inline`` -- the grid cell's quick create."""

    def test_the_row_names_a_rule_less_definition_carrying_the_form(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Name, category, type, both flags on the DEFINITION; no rule."""
        with app.app_context():
            resp = auth_client.post("/transactions/inline", data=_inline_payload(
                seed_user, seed_periods_today,
                name="Kayla's Kindle", leftover_answer_id=leftover_answer_for(is_envelope=True),
                companion_visible="true",
            ))
            assert resp.status_code == 201, resp.data[:400]

            row = _the_row_named("Kayla's Kindle")
            assert row.template_id is not None
            definition = row.template
            assert definition.recurrence_rule is None
            assert row.recurs is False
            assert definition.name == "Kayla's Kindle"
            assert definition.category_id == seed_user["categories"]["Groceries"].id
            assert definition.transaction_type_id == ref_cache.txn_type_id(
                TxnTypeEnum.EXPENSE,
            )
            assert definition.newest_account_id == seed_user["account"].id
            assert definition.user_id == seed_user["user"].id
            assert is_an_envelope(definition) is True
            assert definition.companion_visible is True
            assert row.tracks_purchases is True
            assert row.visible_to_companion is True

    def test_the_typed_figure_is_the_rows_own_and_its_definition_states_no_price(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """What was typed is this purchase's amount, and no other's (step#6532)."""
        with app.app_context():
            resp = auth_client.post("/transactions/inline", data=_inline_payload(
                seed_user, seed_periods_today, name="Kayla's Kindle",
            ))
            assert resp.status_code == 201, resp.data[:400]

            row = _the_row_named("Kayla's Kindle")
            assert row.estimated_amount == Decimal("162.25")
            assert (row.amount_source_id, row.series_number) == (None, None)
            assert resolved_amount(row) == Decimal("162.25")
            assert amount_versions(row.template) == EMPTY_LIST

    def test_the_row_is_due_on_its_paychecks_start_and_states_no_day(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """R-BAL22: the cell's forms offer no date."""
        with app.app_context():
            resp = auth_client.post("/transactions/inline", data=_inline_payload(
                seed_user, seed_periods_today, name="Kayla's Kindle",
            ))
            assert resp.status_code == 201, resp.data[:400]

            row = _the_row_named("Kayla's Kindle")
            assert row.due_date == seed_periods_today[4].start_date
            assert (row.stated_due_date, row.occurs_on) == (None, None)
            assert row.pay_period_id == seed_periods_today[4].id
            assert row.status_id == ref_cache.status_id(StatusEnum.PROJECTED)
            assert row.is_override is False

    def test_a_blank_name_defaults_to_the_category_on_the_definition(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Grid audit A5's default reaches the DEFINITION, and the row reads it."""
        with app.app_context():
            category = seed_user["categories"]["Groceries"]
            resp = auth_client.post("/transactions/inline", data=_inline_payload(
                seed_user, seed_periods_today, name="",
            ))
            assert resp.status_code == 201, resp.data[:400]

            row = _the_row_named(category.display_name)
            assert row.template.name == category.display_name

    def test_the_rendered_cell_shows_the_resolved_figure(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The cell a browser swaps in reads the number the balance does."""
        with app.app_context():
            resp = auth_client.post("/transactions/inline", data=_inline_payload(
                seed_user, seed_periods_today, name="Kayla's Kindle",
                estimated_amount="162.25",
            ))
            assert resp.status_code == 201, resp.data[:400]
            html = resp.data.decode()
            assert "162.25" in html
            assert "None" not in re.sub(r"<[^>]+>", " ", html)

    def test_a_foreign_category_is_refused_before_anything_is_minted(
        self, app, auth_client, seed_user, seed_second_user, seed_periods_today,
    ):
        """The IDOR probe fires first; no definition is left behind."""
        with app.app_context():
            before = _definition_count()
            foreign = next(iter(seed_second_user["categories"].values()))
            resp = auth_client.post("/transactions/inline", data=_inline_payload(
                seed_user, seed_periods_today, category_id=foreign.id,
            ))
            assert resp.status_code == 404
            assert _definition_count() == before

    def test_a_foreign_paycheck_is_refused_before_anything_is_minted(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """An id the owner's calendar does not carry is absent, not minted into."""
        with app.app_context():
            before = _definition_count()
            resp = auth_client.post("/transactions/inline", data=_inline_payload(
                seed_user, seed_periods_today, pay_period_id=999999,
            ))
            assert resp.status_code == 404
            assert _definition_count() == before


class TestTheModalDoor:
    """``POST /transactions`` -- the Add Transaction modal's full create."""

    def test_the_row_names_a_rule_less_definition_and_keeps_its_own_amount(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The same shape the inline door mints, from the other form."""
        with app.app_context():
            resp = auth_client.post("/transactions", data=_modal_payload(
                seed_user, seed_periods_today, companion_visible="true",
            ))
            assert resp.status_code == 201, resp.data[:400]

            row = _the_row_named("Kayla's Kindle")
            assert row.template_id is not None
            assert row.recurs is False
            assert row.template.companion_visible is True
            assert is_an_envelope(row.template) is False
            assert row.estimated_amount == Decimal("162.25")
            assert resolved_amount(row) == Decimal("162.25")
            assert amount_versions(row.template) == EMPTY_LIST

    def test_a_stated_due_date_lands_on_the_row(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """R-BAL22's other arm: the owner's day is the row's."""
        with app.app_context():
            stated = seed_periods_today[4].start_date + timedelta(days=5)
            resp = auth_client.post("/transactions", data=_modal_payload(
                seed_user, seed_periods_today, due_date=stated.isoformat(),
            ))
            assert resp.status_code == 201, resp.data[:400]

            row = _the_row_named("Kayla's Kindle")
            assert row.due_date == stated
            assert (row.stated_due_date, row.occurs_on) == (stated, None)

    def test_a_note_is_the_rows(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The one field the definition does not state lands on the row."""
        with app.app_context():
            resp = auth_client.post("/transactions", data=_modal_payload(
                seed_user, seed_periods_today, notes="ordered 5/2",
            ))
            assert resp.status_code == 201, resp.data[:400]
            assert _the_row_named("Kayla's Kindle").notes == "ordered 5/2"

    def test_an_income_one_off_takes_the_income_type_on_its_definition(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Type is the definition's; the row reads it (``is_income``)."""
        with app.app_context():
            income_id = ref_cache.txn_type_id(TxnTypeEnum.INCOME)
            resp = auth_client.post("/transactions", data=_modal_payload(
                seed_user, seed_periods_today, name="Rebate",
                transaction_type_id=income_id,
                category_id=seed_user["categories"]["Salary"].id,
            ))
            assert resp.status_code == 201, resp.data[:400]

            row = _the_row_named("Rebate")
            assert row.template.transaction_type_id == income_id
            assert row.is_income is True

    def test_a_foreign_category_is_refused_before_anything_is_minted(
        self, app, auth_client, seed_user, seed_second_user, seed_periods_today,
    ):
        """The IDOR probe fires first on this door too."""
        with app.app_context():
            before = _definition_count()
            foreign = next(iter(seed_second_user["categories"].values()))
            resp = auth_client.post("/transactions", data=_modal_payload(
                seed_user, seed_periods_today, category_id=foreign.id,
            ))
            assert resp.status_code == 404
            assert _definition_count() == before


class TestANameInUse:
    """One name is one item, so what is added under it goes in its row (ruling#7985)."""

    @staticmethod
    def _added(auth_client, payload, door="/transactions"):
        """Add one; its row."""
        known = {row_id for (row_id,) in db.session.query(Transaction.id)}
        resp = auth_client.post(door, data=payload)
        assert resp.status_code == 201, resp.data[:400]
        (row,) = (
            row for row in db.session.query(Transaction).all() if row.id not in known
        )
        return row

    @pytest.mark.parametrize("door, payload", [
        ("/transactions/inline", _inline_payload), ("/transactions", _modal_payload),
    ])
    def test_two_of_one_name_are_two_purchases_of_one_item(
        self, auth_client, seed_user, seed_periods_today, door, payload,
    ):
        """Two $4.00 coffees in one paycheck: two purchases, each with its amount."""
        before = _definition_count()

        rows = [
            self._added(auth_client, payload(
                seed_user, seed_periods_today, name=name, estimated_amount="4.00",
            ), door)
            for name in ("Coffee", " coffee")
        ]

        assert rows[0].template_id == rows[1].template_id
        assert [(row.name, resolved_amount(row)) for row in rows] == [
            ("Coffee", Decimal("4.00")),
        ] * 2
        assert _definition_count() == before + 1

    def test_another_category_or_the_other_way_is_another_item(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Coffee under Rent, and money received for Coffee, share no row with it."""
        rows = [
            self._added(auth_client, _modal_payload(
                seed_user, seed_periods_today, name="Coffee", **says,
            ))
            for says in (
                {}, {"category_id": seed_user["categories"]["Rent"].id},
                {"transaction_type_id": ref_cache.txn_type_id(TxnTypeEnum.INCOME)},
            )
        ]

        assert len({row.template_id for row in rows}) == 3

    def test_it_goes_in_a_repeating_row_as_a_purchase_of_its_own(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Water is $60.00 a paycheck; $25.00 added beside it is no bill of its schedule's."""
        water = make_expense_template(
            db.session, seed_user, name="Water", amount="60.00", category_key="Groceries",
        )
        bill = generate_row_of(water, seed_periods_today[4])
        db.session.commit()

        fee = self._added(auth_client, _modal_payload(
            seed_user, seed_periods_today, name="Water", estimated_amount="25.00",
        ))

        assert (fee.template_id, fee.recurs, fee.is_override) == (water.id, False, False)
        assert [resolved_amount(row) for row in (bill, fee)] == [
            Decimal("60.00"), Decimal("25.00"),
        ]

    def test_the_rows_own_settings_stand(self, auth_client, seed_user, seed_periods_today):
        """What the form says of money left over and his wife is for a new row."""
        first = self._added(auth_client, _modal_payload(
            seed_user, seed_periods_today, name="Coffee", companion_visible="true",
        ))

        second = self._added(auth_client, _modal_payload(
            seed_user, seed_periods_today, name="Coffee",
            leftover_answer_id=leftover_answer_for(is_envelope=True),
        ))

        assert second.template_id == first.template_id
        assert second.template.companion_visible is True
        assert is_an_envelope(second.template) is False

    def test_an_archived_name_takes_it_and_stays_archived(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """It is the item of its name still."""
        first = self._added(auth_client, _modal_payload(
            seed_user, seed_periods_today, name="Coffee",
        ))
        item_id = first.template_id
        assert auth_client.post(f"/templates/{item_id}/archive").status_code == 302

        second = self._added(auth_client, _modal_payload(
            seed_user, seed_periods_today, name="Coffee",
        ))

        assert second.template_id == item_id
        assert (second.template.is_active, second.is_deleted) == (False, False)


class TestANameThatTakesNothing:
    """It says why, and adds nothing."""

    @staticmethod
    def _refused(auth_client, payload):
        """What the form says, no row and no item made."""
        before = (_definition_count(), db.session.query(Transaction).count())
        resp = auth_client.post("/transactions", data=payload)
        assert resp.status_code == 400
        assert (_definition_count(), db.session.query(Transaction).count()) == before
        return resp.get_data(as_text=True)

    def test_money_set_aside_with_an_open_amount_there(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$600.00 is open in that paycheck: a second amount would be held back beside it."""
        item = make_expense_template(
            db.session, seed_user, name="Weekly shop", amount="600.00",
            category_key="Groceries", is_envelope=True,
        )
        generate_row_of(item, seed_periods_today[4])
        db.session.commit()

        said = self._refused(auth_client, _modal_payload(
            seed_user, seed_periods_today, name="Weekly shop",
        ))

        assert "That paycheck already has money set aside for Weekly shop." in said

    def test_the_money_set_aside_for_one_time_expenses(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Shekel works it out."""
        item = make_expense_template(
            db.session, seed_user, name="Unplanned", amount="200.00",
            category_key="Groceries", is_envelope=True,
        )
        item.takes_one_time_expenses = True
        db.session.commit()

        said = self._refused(auth_client, _modal_payload(
            seed_user, seed_periods_today, name="unplanned",
        ))

        assert "is the money set aside for one-time expenses" in said
        assert "Use another name, or rename that row first." in said

    def test_a_row_still_on_another_account_then(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Water is on Checking until the next payday, and on Credit union from then.

        Added in its row, a $25.00 fee asked for on Credit union would leave Checking.
        """
        water = make_expense_template(
            db.session, seed_user, name="Water", amount="60.00", category_key="Groceries",
        )
        union = create_account_of_type(
            seed_user, db.session, "Savings", "Credit union",
            observed_on=seed_periods_today[0].start_date,
        )
        moved_to(water, union, since=seed_periods_today[5].start_date)
        db.session.commit()
        asked = {"name": "Water", "account_id": union.id, "estimated_amount": "25.00"}

        said = self._refused(auth_client, _modal_payload(
            seed_user, seed_periods_today, **asked,
        ))

        assert (
            "In that paycheck Water is on Checking, so nothing can be added to it on "
            "Credit union. Use another name."
        ) in said
        # From the day it is on Credit union, the same fee goes in its row.
        taken = auth_client.post("/transactions", data=_modal_payload(
            seed_user, seed_periods_today, pay_period_id=seed_periods_today[5].id, **asked,
        ))
        assert taken.status_code == 201
        fee = db.session.query(Transaction).filter_by(
            template_id=water.id, estimated_amount=Decimal("25.00"),
        ).one()
        assert fee.account_id == union.id

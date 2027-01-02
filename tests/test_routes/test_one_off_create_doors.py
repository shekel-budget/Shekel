"""
Shekel Budget App -- a new row by Add Transaction is a ONE-OFF (balance:X-bi-7b)

``POST /transactions`` wrote a bare link-less ``Transaction`` carrying its own flags and
figure until that step.  It hands the form to the one producer (``one_off.make_item`` and
``place_row_of``), so what a browser's Add leaves behind is a RULE-LESS DEFINITION plus its
placed row (ruling **R-BAL20**).  These cases grade the door as the wire reaches it -- every
field the window's form sends for a new row, posted -- and read back through the app's own
readers:

* the row names a definition with no rule, and that definition carries the
  name, category, type and flags the form posted;
* the typed figure is the ROW's own, and its definition states no price
  (step#6532);
* the row is due on its paycheck's start where the form offers no date
  (**R-BAL22**) and on the stated day where it does, which the row states
  alone (step#6536), since no schedule names it (task#8006);
* another category, or the other way, is another item of that name (step#6532);
* the IDOR and loan refusals fire BEFORE anything is minted -- a refused
  create leaves no definition behind;
* the cell the door renders shows the resolved figure, so the grid a
  browser swaps in reads the same number the balance does.

What is added to a row its owner has is ``test_add_transaction/``'s.
"""
import re
from datetime import timedelta
from decimal import Decimal

from app import ref_cache
from app.enums import StatusEnum, TxnTypeEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services.template_amount_service import amount_versions
from tests._empty import EMPTY_LIST
from tests._test_helpers import is_an_envelope, leftover_answer_for, resolved_amount


def _payload(seed_user, seed_periods_today, **overrides):
    """Return what Add Transaction posts for a new row, with *overrides*."""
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


class TestTheDoor:
    """``POST /transactions``, with no row named."""

    def test_the_row_names_a_rule_less_definition_carrying_the_form(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Name, category, type, both flags on the DEFINITION; no rule."""
        with app.app_context():
            resp = auth_client.post("/transactions", data=_payload(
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
            resp = auth_client.post("/transactions", data=_payload(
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
        """R-BAL22: the window offers no date."""
        with app.app_context():
            resp = auth_client.post("/transactions", data=_payload(
                seed_user, seed_periods_today, name="Kayla's Kindle",
            ))
            assert resp.status_code == 201, resp.data[:400]

            row = _the_row_named("Kayla's Kindle")
            assert row.due_date == seed_periods_today[4].start_date
            assert (row.stated_due_date, row.occurs_on) == (None, None)
            assert row.pay_period_id == seed_periods_today[4].id
            assert row.status_id == ref_cache.status_id(StatusEnum.PROJECTED)
            assert row.is_override is False

    def test_the_rendered_cell_shows_the_resolved_figure(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The cell a browser swaps in reads the number the balance does."""
        with app.app_context():
            resp = auth_client.post("/transactions", data=_payload(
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
            resp = auth_client.post("/transactions", data=_payload(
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
            resp = auth_client.post("/transactions", data=_payload(
                seed_user, seed_periods_today, pay_period_id=999999,
            ))
            assert resp.status_code == 404
            assert _definition_count() == before

    def test_a_stated_due_date_lands_on_the_row(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """R-BAL22's other arm: the owner's day is the row's."""
        with app.app_context():
            stated = seed_periods_today[4].start_date + timedelta(days=5)
            resp = auth_client.post("/transactions", data=_payload(
                seed_user, seed_periods_today, due_date=stated.isoformat(),
            ))
            assert resp.status_code == 201, resp.data[:400]

            row = _the_row_named("Kayla's Kindle")
            assert row.due_date == stated
            assert (row.stated_due_date, row.occurs_on) == (stated, None)

    def test_an_income_one_off_takes_the_income_type_on_its_definition(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Type is the definition's; the row reads it (``is_income``)."""
        with app.app_context():
            income_id = ref_cache.txn_type_id(TxnTypeEnum.INCOME)
            resp = auth_client.post("/transactions", data=_payload(
                seed_user, seed_periods_today, name="Rebate",
                transaction_type_id=income_id,
                category_id=seed_user["categories"]["Salary"].id,
            ))
            assert resp.status_code == 201, resp.data[:400]

            row = _the_row_named("Rebate")
            assert row.template.transaction_type_id == income_id
            assert row.is_income is True

    def test_another_category_or_the_other_way_is_another_item(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Coffee under Rent, and money received for Coffee, share no row with it."""
        for says in (
            {}, {"category_id": seed_user["categories"]["Rent"].id},
            {"transaction_type_id": ref_cache.txn_type_id(TxnTypeEnum.INCOME)},
        ):
            assert auth_client.post("/transactions", data=_payload(
                seed_user, seed_periods_today, name="Coffee", **says,
            )).status_code == 201

        rows = db.session.query(Transaction).filter_by(name="Coffee").all()
        assert (len(rows), len({row.template_id for row in rows})) == (3, 3)

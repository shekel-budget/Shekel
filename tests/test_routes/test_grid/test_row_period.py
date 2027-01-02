"""Grid route tests: what each row holds in each paycheck, and a name's purchases in its row."""

import re
from decimal import Decimal

import pytest
from flask import template_rendered

from app import ref_cache
from app.enums import StatusEnum, TxnTypeEnum
from app.extensions import db
from app.services.one_off import OneOffToPlace, place_one_off

from tests._test_helpers import (
    current_pay_period,
    derived_span,
    generate_row_of,
    make_expense_template,
    make_income_template,
    one_off_row_of,
    leftover_answer_for,
    row_to_place,
)

from ._helpers import _grid_route_source


def _capture_grid_context(app, auth_client):
    """Return the (template, context) tuple captured from /grid.

    Uses Flask's ``template_rendered`` signal to record what the
    grid route handed to ``render_template`` so the test can
    inspect ``boxes`` (and any other context key)
    without parsing rendered HTML.  Returns the first
    ``grid/grid.html`` record; raises ``AssertionError`` if the
    route rendered a different template (the ``no_setup`` or
    ``no_periods`` branch) so the test fails loud rather than
    silently inspecting the wrong context.
    """
    recorded: list[tuple] = []

    def _record(_sender, template, context, **_extra):
        recorded.append((template, context))

    template_rendered.connect(_record, app)
    try:
        response = auth_client.get("/grid")
    finally:
        template_rendered.disconnect(_record, app)
    assert response.status_code == 200, (
        f"GET /grid returned {response.status_code}; expected 200"
    )
    grid_records = [
        (t, c) for t, c in recorded if t.name == "grid/grid.html"
    ]
    assert grid_records, (
        "GET /grid did not render grid/grid.html; templates "
        f"rendered: {[t.name for t, _ in recorded]!r}"
    )
    return grid_records[0]


def _held(boxes):
    """What a page's *boxes* hold: ``{(item, paycheck): the plans of each box, by id}``."""
    return {
        (key.row.item_id, key.period_id): [
            [part.item.id for part in box.parts] for box in cell
        ]
        for key, cell in boxes.items()
    }


class TestWhatEachRowHolds:
    """``boxes``, the page's map of what each of its rows holds in each paycheck it shows."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_every_plan_but_a_deleted_one_is_in_its_items_row(self, app, auth_client, seed_user):
        """A paycheck's deposit, a purchase and a cancelled one are each in a box of their own.

        The cancelled one's box is where its cancel is undone (ruling#6683); the deleted one is
        in none.
        """
        with app.app_context():
            current = current_pay_period(seed_user["user"].id)
            groceries = seed_user["categories"]["Groceries"]
            salary = generate_row_of(make_income_template(
                db.session, seed_user, amount="2500.00",
                name="Biweekly Salary", category_key="Salary",
            ), current)
            bought, cancelled, deleted = (
                one_off_row_of(
                    current, name=name, amount=Decimal(amount), user_id=current.user_id,
                    account_id=seed_user["account"].id, scenario_id=seed_user["scenario"].id,
                    transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
                    category_id=groceries.id,
                ) for name, amount in (
                    ("Bought", "85.00"), ("Cancelled", "50.00"), ("Deleted", "60.00"),
                )
            )
            cancelled.status_id = ref_cache.status_id(StatusEnum.CANCELLED)
            deleted.is_deleted = True
            db.session.commit()

            _, context = _capture_grid_context(app, auth_client)

            assert _held(context["boxes"]) == {
                (row.template_id, current.id): [[row.id]] for row in (salary, bought, cancelled)
            }
            assert {
                (key.row.item_id, key.row.is_income, key.row.category_id)
                for key in context["boxes"]
            } == {
                (salary.template_id, True, seed_user["categories"]["Salary"].id),
                (bought.template_id, False, groceries.id),
                (cancelled.template_id, False, groceries.id),
            }

    def test_no_balance_resolver_reads(self):
        """C2-4: NO direct reads of canonical-producer source columns.

        Plan Section 1 rule 2 ("Canonical producers only for monetary
        values"): the route must not read
        ``Account.current_anchor_balance`` /
        ``Account.current_anchor_period_id`` /
        ``LoanParams.current_principal`` / ``LoanParams.interest_rate``.

        **The baseline is ZERO since plan step X-f1c3a**, and that is the
        finding rather than a tightening.  It was ONE -- the header's
        ``anchor_balance = account.current_anchor_balance`` -- carried as a
        legitimate exception because the header's starting figure is a display
        value rather than a projection.  Ruling R-EH deleted the column: the
        header now reads the account's latest ASSERTION through
        ``cash_ledger.resolve_anchor``, which is a canonical producer, so the
        exception has nothing left to except and every count here is zero.

        Complements the existing
        ``test_grid_balance_computation_routed_through_resolver``
        (F-6 lock) by pinning the *count* of legacy reads rather
        than the presence/absence of the canonical-producer symbol.

        Scoped to the whole ``app/routes/grid/`` package since plan step
        C2-f2b; see :func:`_grid_route_source`.
        """
        grid_source = _grid_route_source()
        current_anchor_balance_reads = len(
            re.findall(r"\.current_anchor_balance\b", grid_source),
        )
        current_anchor_period_id_reads = len(
            re.findall(r"\.current_anchor_period_id\b", grid_source),
        )
        current_principal_reads = len(
            re.findall(r"\.current_principal\b", grid_source),
        )
        interest_rate_reads = len(
            re.findall(r"\.interest_rate\b", grid_source),
        )

        assert current_anchor_balance_reads == 0, (
            "app/routes/grid/ contains "
            f"{current_anchor_balance_reads} reads of "
            "``.current_anchor_balance`` (expected 0 -- ruling R-EH deleted "
            "the column, and the header reads the account's latest assertion "
            "through ``cash_ledger.resolve_anchor``); route all monetary "
            "values through a canonical producer"
        )
        assert current_anchor_period_id_reads == 0, (
            "app/routes/grid/ reads "
            "``.current_anchor_period_id`` directly; route through "
            "``balance_resolver`` instead"
        )
        assert current_principal_reads == 0, (
            "app/routes/grid/ reads ``.current_principal`` directly; "
            "route through ``loan_resolver`` instead"
        )
        assert interest_rate_reads == 0, (
            "app/routes/grid/ reads ``.interest_rate`` directly; "
            "route through ``loan_resolver`` instead"
        )


class TestTheGridGroupsAOneOffsRowsByName:
    """What is added under a name is in that name's row, whatever is in it already.

    One name is one item (ruling#6571, step#6532), so two purchases of a name, and one beside
    a repeating item of it, share a row (ruling#7985).  Each is in one cell and no other (the
    six-cell double-display of ``from_scratch_architecture.md`` 10.4 trace 5 stays fixed).
    Graded on the CONTEXT the grid route renders, so the real producers over the real
    row set are what is measured -- in paychecks 4 and 5, the current one
    and the next, which the grid's default window draws.
    """

    @staticmethod
    def _place(seed_user, period, name, **spec):
        """Place a one-off called *name* in *period* through the producer."""
        fields = {
            "user_id": seed_user["user"].id,
            "account_id": seed_user["account"].id,
            "transaction_type_id": ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            "name": name,
            "category_id": seed_user["categories"]["Groceries"].id,
            "leftover_answer_id": leftover_answer_for(),
        }
        fields.update(spec)
        return place_one_off(
            OneOffToPlace(**fields), derived_span(period), row_to_place("4.50"),
            scenario_id=seed_user["scenario"].id,
        )

    @staticmethod
    def _expense_rows(app, auth_client):
        """Return ``/grid``'s expense rows, as ``(label, item)``, and what each holds."""
        _, context = _capture_grid_context(app, auth_client)
        return (
            [(rk.label, rk.row.item_id) for rk in context["expense_row_keys"]],
            _held(context["boxes"]),
        )

    def test_two_same_named_one_offs_are_one_row_with_two_cells(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Two "Coffee" one-offs, one category, two paychecks: ONE row."""
        with app.app_context():
            first = self._place(seed_user, seed_periods_today[4], "Coffee")
            second = self._place(seed_user, seed_periods_today[5], "Coffee")
            db.session.commit()
            assert first.template_id == second.template_id

            rows, held = self._expense_rows(app, auth_client)

            assert rows == [("Coffee", first.template_id)]
            assert held == {
                (first.template_id, seed_periods_today[4].id): [[first.id]],
                (first.template_id, seed_periods_today[5].id): [[second.id]],
            }

    def test_a_one_off_of_a_recurring_definitions_name_is_in_its_row(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Streaming repeats, and one more is added in paycheck 4: one row, both in one cell."""
        with app.app_context():
            template = make_expense_template(
                db.session, seed_user, amount="15.00", name="Streaming",
                category_key="Groceries",
            )
            gen_0 = generate_row_of(template, seed_periods_today[4])
            gen_1 = generate_row_of(template, seed_periods_today[5])
            one_off = self._place(seed_user, seed_periods_today[4], "Streaming")
            db.session.commit()

            rows, held = self._expense_rows(app, auth_client)

            assert rows == [("Streaming", template.id)]
            assert held == {
                (template.id, seed_periods_today[4].id): [[gen_0.id, one_off.id]],
                (template.id, seed_periods_today[5].id): [[gen_1.id]],
            }

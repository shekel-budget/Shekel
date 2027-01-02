"""An amount typed on an envelope holding carried money is its own budget.

Plan step balance:X-ax, task#3992, ruling#3978: *"The box shows `$100.00` with
'+ `$157.60` carried from May 21' beside it, so typing `$200` gives a total of `$357.60`.
A later `$30` purchase on the old envelope makes it `$327.60`. What you type stays what you
typed."*  The two forms that offer an amount, the edit card and the inline quick edit, open
on the row's OWN figure and post it back beside whatever is typed, so a save states the own
budget and the carry stays on top.

Each save here posts what the rendered form submits, control by control, with the one figure
the case types changed.  Every figure is worked by hand from three `$100.00` budgets.
"""

import re
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import transaction_service
from app.services.amount_ownership import owns_its_amount
from tests._empty import EMPTY_LIST
from tests._events import events_of
from tests._grid_reads import cell_id
from tests._statement_forms import ReconcileFormReader
from tests._test_helpers import (
    generate_row_of,
    make_expense_template,
)
from tests.test_routes._undo_button import said
from tests.test_routes.test_cc5_4a3_captions import (
    _form_fields,
    _popover,
)
from tests.test_routes.test_the_carried_into_cells import (
    _carry,
    _oob_cells,
    _post_purchase,
    _spend,
)

_FORMS = ("full-edit", "quick-edit")


def _form(client, row, form):
    """Return the markup of *row*'s edit card or inline quick edit."""
    response = client.get(f"/transactions/{row.id}/{form}")
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _submitted(html):
    """Return ``{name: value}`` of what the form that PATCHes the row submits."""
    start = html.rindex("<form", 0, html.index("hx-patch"))
    reader = ReconcileFormReader()
    reader.feed(html[start:html.index("</form>", start)])
    return dict(reader.fields)


def _carried_lines(html, row):
    """Return the carried lines under *row*'s amount box, ``[]`` where none is drawn."""
    found = re.search(
        rf'id="carried-in-{row.id}">(.*?)</(?:div|small)>', html, re.S,
    )
    if found is None:
        assert "carried from" not in html
        assert "carried-in-" not in html, "the box names a caption nothing draws"
        return []
    assert f'aria-describedby="carried-in-{row.id}"' in html
    return re.findall(r"<span[^>]*>(.*?)</span>", found.group(1))


def _cell(client, row):
    """Return *row*'s grid cell."""
    return client.get(f"/transactions/{row.id}/cell").get_data(as_text=True)


def _day_of(period):
    """Return *period*'s payday as the forms say it."""
    return period.start_date.strftime("%b %-d")


def _envelope(seed_user, amount="100.00"):
    """Return an every-paycheck envelope definition."""
    return make_expense_template(
        db.session, seed_user, amount=amount, name="Spending Money",
        category_key="Groceries", is_envelope=True,
    )


@pytest.fixture(name="holding_a_carry")
def _holding_a_carry(app, seed_user, seed_periods):
    """Yield ``(source, target)``: the target worth `$257.60`, `$157.60` of it carried in.

    Three `$100.00` budgets, carried paycheck to paycheck::

        first:  100                    spent 42.40, unspent  57.60
        source: 100 +  57.60 = 157.60  spent  0.00, unspent 157.60
        target: 100 + 157.60 = 257.60
    """
    with app.app_context():
        template = _envelope(seed_user)
        first, source, target = (
            generate_row_of(template, period) for period in seed_periods[:3]
        )
        _spend(first, "42.40")
        _carry(seed_user, seed_periods[0], seed_periods[1])
        _carry(seed_user, seed_periods[1], seed_periods[2])
        assert source.rolled_into is target, "fixture: the carry is linked"
        yield source, target


class TestTheBoxStatesTheOwnBudget:
    """What each form opens on, and what it says sits on top."""

    @pytest.mark.parametrize("form", _FORMS)
    def test_the_own_figure_with_the_carry_beside_it(
        self, auth_client, holding_a_carry, seed_periods, form,
    ):
        """`$100.00` in the box, "+ $157.60 carried from" the source's payday under it.

        The figure posted back as shown is the same `$100.00`: the two are compared to
        decide whether a person typed one (ruling R-JR).  The cell shows the total.
        """
        _source, target = holding_a_carry

        html = _form(auth_client, target, form)

        fields = _submitted(html)
        assert fields["estimated_amount"] == "100.00"
        assert fields["estimated_amount_as_rendered"] == "100.00"
        assert _carried_lines(html, target) == [
            f"+ $157.60 carried from {_day_of(seed_periods[1])}",
        ]
        assert "Spending Money: $257.60 -- Projected" in _cell(auth_client, target)

    def test_a_paid_rows_quick_edit_shows_the_same_two_figures_locked(
        self, auth_client, holding_a_carry, seed_periods,
    ):
        """Marked Paid the box is disabled, still the own `$100.00`, the carry still under it."""
        _source, target = holding_a_carry
        transaction_service.settle_transaction(target)
        db.session.commit()

        html = _form(auth_client, target, "quick-edit")

        box = re.search(
            r'<input[^>]*name="estimated_amount"[^>]*>', html, re.S,
        ).group(0)
        assert 'value="100.00"' in box
        assert "disabled" in box
        assert _carried_lines(html, target) == [
            f"+ $157.60 carried from {_day_of(seed_periods[1])}",
        ]

    def test_a_paid_rows_page_says_the_same_two_figures_as_text(
        self, auth_client, holding_a_carry, seed_periods,
    ):
        """Marked Paid its page draws no estimate box (ruling#6495): both figures, one line."""
        _source, target = holding_a_carry
        transaction_service.settle_transaction(target)
        db.session.commit()

        html = _form(auth_client, target, "full-edit")

        assert 'name="estimated_amount"' not in html
        assert (
            f"Planned $100.00 + $157.60 carried from {_day_of(seed_periods[1])} Due"
        ) in said(html)

    def test_a_cancelled_rows_card_says_the_same_two_figures_as_text(
        self, auth_client, holding_a_carry, seed_periods,
    ):
        """Cancelled, its own `$100.00` and the carry on top, never `$257.60` plus the carry.

        The cancelled card (ruling#6686) says the plan an undo gives back.
        """
        _source, target = holding_a_carry
        assert auth_client.post(f"/transactions/{target.id}/cancel").status_code == 200

        page = said(_form(auth_client, target, "full-edit"))

        assert (
            f"Planned $100.00 + $157.60 carried from {_day_of(seed_periods[1])} Due"
        ) in page
        assert "$257.60" not in page

    @pytest.mark.parametrize("form", _FORMS)
    def test_two_envelopes_carried_in_are_two_lines(
        self, app, auth_client, seed_user, seed_periods, form,
    ):
        """`$40.00` and `$75.00` left over in one row, the earlier paycheck named first.

        The later one is carried first, so the order is the paychecks' and not the order
        the links were written in.
        """
        with app.app_context():
            template = _envelope(seed_user)
            first, second, target = (
                generate_row_of(template, period) for period in seed_periods[:3]
            )
            _spend(first, "60.00")
            _spend(second, "25.00")
            _carry(seed_user, seed_periods[1], seed_periods[2])
            _carry(seed_user, seed_periods[0], seed_periods[2])

            html = _form(auth_client, target, form)

            assert _submitted(html)["estimated_amount"] == "100.00"
            assert _carried_lines(html, target) == [
                f"+ $40.00 carried from {_day_of(seed_periods[0])}",
                f"+ $75.00 carried from {_day_of(seed_periods[1])}",
            ]

    @pytest.mark.parametrize("form", _FORMS)
    def test_a_fully_spent_envelope_has_no_line(
        self, app, auth_client, seed_user, seed_periods, form,
    ):
        """All `$100.00` spent and linked all the same (ruling#3976): nothing to say."""
        with app.app_context():
            template = _envelope(seed_user)
            source, target = (
                generate_row_of(template, period) for period in seed_periods[:2]
            )
            _spend(source, "100.00")
            _carry(seed_user, seed_periods[0], seed_periods[1])
            assert source.rolled_into is target

            html = _form(auth_client, target, form)

            assert _submitted(html)["estimated_amount"] == "100.00"
            assert _carried_lines(html, target) == EMPTY_LIST

    @pytest.mark.parametrize("form", _FORMS)
    def test_an_envelope_nothing_rolled_into_has_no_line(
        self, app, auth_client, seed_user, seed_periods, form,
    ):
        """The ordinary row: its `$100.00` and no caption."""
        with app.app_context():
            row = generate_row_of(_envelope(seed_user), seed_periods[0])
            db.session.commit()

            html = _form(auth_client, row, form)

            assert _submitted(html)["estimated_amount"] == "100.00"
            assert _carried_lines(html, row) == EMPTY_LIST


class TestWhatIsTypedStaysWhatWasTyped:
    """The ruling's worked example, through each form's own save."""

    @pytest.mark.parametrize("form", _FORMS)
    def test_two_hundred_typed_is_357_60_then_327_60(
        self, auth_client, holding_a_carry, form,
    ):
        """`200 + 157.60 = $357.60`; `$30.00` spent on the source, `200 + 127.60 = $327.60`."""
        source, target = holding_a_carry
        fields = _submitted(_form(auth_client, target, form))
        fields["estimated_amount"] = "200"

        saved = auth_client.patch(f"/transactions/{target.id}", data=fields)

        assert saved.status_code == 200
        assert "Spending Money: $357.60 -- Projected" in saved.get_data(as_text=True)
        cells = _oob_cells(_post_purchase(auth_client, source, "30.00"))
        assert "Spending Money: $327.60 -- Projected" in cells[cell_id(target)]
        reopened = _form(auth_client, target, form)
        assert _submitted(reopened)["estimated_amount"] == "200.00"

    @pytest.mark.parametrize("form", _FORMS)
    def test_the_total_typed_is_a_budget_like_any_other(
        self, auth_client, holding_a_carry, form,
    ):
        """`$257.60` typed, the cell's own total: `257.60 + 157.60 = $415.20`.

        The figure the box opened on until this task, when saving it untouched was no
        edit at all.
        """
        _source, target = holding_a_carry
        fields = _submitted(_form(auth_client, target, form))
        fields["estimated_amount"] = "257.60"

        saved = auth_client.patch(f"/transactions/{target.id}", data=fields)

        assert "Spending Money: $415.20 -- Projected" in saved.get_data(as_text=True)

    @pytest.mark.parametrize("form", _FORMS)
    def test_a_save_that_types_nothing_leaves_the_row_its_definitions(
        self, auth_client, holding_a_carry, form,
    ):
        """An untouched save: still `$257.60`, still priced by the definition, no pencil."""
        _source, target = holding_a_carry
        fields = _submitted(_form(auth_client, target, form))

        saved = auth_client.patch(f"/transactions/{target.id}", data=fields)

        assert saved.status_code == 200
        assert "Spending Money: $257.60 -- Projected" in saved.get_data(as_text=True)
        db.session.expire_all()
        row = db.session.get(Transaction, target.id)
        assert not owns_its_amount(row)
        assert row.is_override is False


class TestAZeroOfItsOwnIsNotAZeroTotal:
    """A row whose own `$0.00` still records the money carried into it."""

    def test_the_save_records_the_carried_money(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Own `$0.00` beside Paid books the `$100.00` carried in: `120 - 20 = $100.00`.

        Until step#6229 the card also warned, under ruling R-CC129, where `$0.00`
        saved as Paid would free a kept payment's bank line, and this case held the
        warning away from a row whose total was the carry.
        """
        with app.app_context():
            template = _envelope(seed_user, "120.00")
            source, target = (
                generate_row_of(template, period) for period in seed_periods[:2]
            )
            db.session.commit()
            _spend(source, "20.00")
            _carry(seed_user, seed_periods[0], seed_periods[1])

            html = _popover(auth_client, target.id)

            assert _carried_lines(html, target) == [
                f"+ $100.00 carried from {_day_of(seed_periods[0])}",
            ]
            fields = _form_fields(html)
            fields["estimated_amount"] = "0.00"
            fields["status_id"] = str(ref_cache.status_id(StatusEnum.DONE))
            saved = auth_client.patch(f"/transactions/{target.id}", data=fields)
            assert saved.status_code == 200
            db.session.expire_all()
            row = db.session.get(Transaction, target.id)
            assert row.status_id == ref_cache.status_id(StatusEnum.DONE)
            assert sum(moved.amount for moved in events_of(row)) == Decimal("100.00")

"""Grid route tests: the grid view and its row scoping."""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.ref import TransactionType

from tests._test_helpers import current_pay_period, freeze_today, one_off_row_of

from ._helpers import _row_figures


class TestGridView:
    """Tests for the main grid page at /."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_grid_loads_with_periods(self, app, auth_client):
        """GET / renders the budget grid with pay period columns."""
        with app.app_context():
            response = auth_client.get("/grid")
            assert response.status_code == 200
            # Check for key grid elements.
            assert b"Checking Balance" in response.data
            assert b"Projected End Balance" in response.data

    def test_grid_shows_no_periods_page(self, app, auth_client):
        """GET / shows the no-periods prompt when none exist."""
        with app.app_context():
            response = auth_client.get("/grid")
            assert response.status_code == 200
            assert b"No Pay Periods" in response.data

    @pytest.mark.usefixtures("seed_periods_today")
    def test_grid_shows_dynamic_account_name(self, app, auth_client):
        """GET / shows the resolved account name in the header."""
        with app.app_context():
            response = auth_client.get("/grid")
            assert response.status_code == 200
            assert b"Checking Balance" in response.data

    @pytest.mark.usefixtures("seed_periods")
    def test_grid_period_controls(self, app, auth_client, monkeypatch):
        """Grid respects the periods query parameter.

        Asserts the literal "01/02" rendered in the header, which is
        the start of seed_periods[0] (2026-01-02).  Uses the calendar-
        anchored seed_periods + freeze_today to keep the assertion
        stable regardless of wall-clock date.
        """
        freeze_today(monkeypatch, date(2026, 1, 5))
        with app.app_context():
            response = auth_client.get("/grid?periods=3")
            assert response.status_code == 200
            assert b"01/02" in response.data
            assert b"Projected End Balance" in response.data

    @pytest.mark.usefixtures("seed_periods")
    def test_grid_periods_large_value(self, app, auth_client, monkeypatch):
        """GET / with periods larger than available still renders.

        Asserts the literal "01/02" header (start of seed_periods[0]),
        so uses the calendar-anchored seed_periods fixture and freezes
        today inside the period range.
        """
        freeze_today(monkeypatch, date(2026, 1, 5))
        with app.app_context():
            # Request 100 periods when only 10 exist -- should render what's available.
            resp = auth_client.get("/grid?periods=100")
            assert resp.status_code == 200
            assert b"Projected End Balance" in resp.data
            assert b"01/02" in resp.data


class TestGridRowScoping:
    """Tests for the compact-view default and ?show_all=1 opt-out.

    Compact view (the default) generates row keys only from
    transactions whose pay_period_id is in the visible window.  This
    hides one-offs and infrequent recurring items that have nothing
    to render in the current view.  ``?show_all=1`` restores the old
    full-projection behavior for full planning sessions.  Subtotals
    and projected balances must be identical either way -- only which
    rows render changes.
    """

    def _make_oneoff(
        self, seed_user, period, name, amount="42.00",
    ):
        """Place one one-off expense in the given period."""
        expense_type = db.session.query(TransactionType).filter_by(
            name="Expense",
        ).one()
        txn = one_off_row_of(
            period,
            name=name,
            amount=Decimal(amount),
            user_id=period.user_id,
            account_id=seed_user["account"].id,
            scenario_id=seed_user["scenario"].id,
            transaction_type_id=expense_type.id,
            category_id=seed_user["categories"]["Rent"].id,
        )
        db.session.flush()
        return txn

    def _visible_period(self, seed_user, seed_periods_today):
        """Return a period that falls in the default visible window.

        The grid starts at the current period; seed_periods_today places
        period 4 around today's date so the containment lookup always
        answers a real period.  No fallback is needed.
        """
        # pylint: disable=unused-argument
        return current_pay_period(
            seed_user["user"].id,
        )

    def _hidden_period(self, seed_user, seed_periods_today):
        """Return a period that is NOT in the default visible window.

        ``seed_periods_today[0]`` sits ~8 weeks before today.  With
        ``grid_default_periods=6`` the visible window starts at the
        current period, so that period is historical and hidden in
        compact view.
        """
        # pylint: disable=unused-argument
        return seed_periods_today[0]

    def test_compact_view_hides_oneoff_outside_visible_window(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """A one-off in a hidden period must not render its row label."""
        with app.app_context():
            hidden = self._hidden_period(seed_user, seed_periods_today)
            self._make_oneoff(
                seed_user, hidden, name="HIDDEN_FAR_AWAY_BILL",
            )
            db.session.commit()

            resp = auth_client.get("/grid")
            assert resp.status_code == 200
            assert b"HIDDEN_FAR_AWAY_BILL" not in resp.data

    def test_compact_view_shows_oneoff_inside_visible_window(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """A one-off in the visible window must render its row label."""
        with app.app_context():
            visible = self._visible_period(seed_user, seed_periods_today)
            self._make_oneoff(
                seed_user, visible, name="VISIBLE_NEARBY_BILL",
            )
            db.session.commit()

            resp = auth_client.get("/grid")
            assert resp.status_code == 200
            assert b"VISIBLE_NEARBY_BILL" in resp.data

    def test_show_all_reveals_oneoff_outside_visible_window(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """?show_all=1 must render rows from the full forward projection."""
        with app.app_context():
            hidden = self._hidden_period(seed_user, seed_periods_today)
            self._make_oneoff(
                seed_user, hidden, name="FAR_REVEALED_BY_SHOW_ALL",
            )
            db.session.commit()

            resp = auth_client.get("/grid?show_all=1")
            assert resp.status_code == 200
            assert b"FAR_REVEALED_BY_SHOW_ALL" in resp.data

    @pytest.mark.usefixtures("seed_periods_today")
    def test_compact_toggle_button_defaults_to_show_all_link(self, app, auth_client):
        """The toggle button in compact view must link to show_all=1."""
        with app.app_context():
            resp = auth_client.get("/grid")
            assert resp.status_code == 200
            assert b"show_all=1" in resp.data
            assert b"All Rows" in resp.data

    @pytest.mark.usefixtures("seed_periods_today")
    def test_show_all_toggle_button_links_back_to_compact(self, app, auth_client):
        """When show_all is active, the button must link back without it."""
        with app.app_context():
            resp = auth_client.get("/grid?show_all=1")
            assert resp.status_code == 200
            assert b"Compact" in resp.data

    def test_scoping_does_not_change_visible_subtotals(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Adding a hidden-period txn must not shift any visible subtotal.

        This is the key correctness invariant: hiding a row is a pure
        display filter, so the computed totals for visible periods
        must be the same before and after the hidden txn exists.

        The balance is another matter: a bill nobody has paid still comes out
        of the account, wherever its row is drawn.  Checking holds $1,000.00
        and nothing else is planned, so it ends each of the six visible
        paychecks at 1,000 - 999 = $1, and Period timing says where the $999
        went.
        """
        with app.app_context():
            baseline = auth_client.get("/grid").get_data(as_text=True)
            hidden = self._hidden_period(seed_user, seed_periods_today)
            self._make_oneoff(
                seed_user, hidden, name="HIDDEN_SUBTOTAL_PROBE",
                amount="999.00",
            )
            db.session.commit()

            after = auth_client.get("/grid").get_data(as_text=True)
            assert "HIDDEN_SUBTOTAL_PROBE" not in after

            for total in ("Total Income", "Total Expenses", "Net Cash Flow"):
                assert _row_figures(baseline, total) == ["$0"] * 6
                assert _row_figures(after, total) == ["$0"] * 6
            assert _row_figures(baseline, "Projected End Balance") == ["$1,000"] * 6
            assert _row_figures(after, "Projected End Balance") == ["$1"] * 6
            assert _row_figures(after, "Period timing") == ["-$999"] + ["$0"] * 5

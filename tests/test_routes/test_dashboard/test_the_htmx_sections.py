"""The HTMX section endpoints: the pulse partial the balanceChanged event swaps in, the
#balance-display fragment the anchor editor reverts to, and the editor's Cancel and Escape cycle
back to it.
"""

from datetime import timedelta

import pytest

from app.extensions import db
from tests._test_helpers import add_txn as _add_txn, current_pay_period


# ── HTMX section endpoints ──────────────────────────────────────────


class TestPulseSection:
    """``dashboard.pulse_section`` -- the balanceChanged swap target."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_pulse_section_htmx_returns_partial(self, app, auth_client, seed_user):
        """GET /dashboard/pulse with HX-Request -> 200 with the pulse partial.

        The partial (NOT the full page) carries the pulse markers but not
        the base-template chrome (no navbar). A dated current-period bill
        renders in the swapped-in STREET band.  Re-pointed off the removed
        "Due Soon" header (audit "Rebuild decisions" anatomy item 3) to the
        street head + the bill's street event.
        """
        with app.app_context():
            cur = current_pay_period(seed_user["user"].id)
            _add_txn(
                db.session, seed_user, cur, "Rent", "300.00",
                due_date=cur.start_date + timedelta(days=2),
            )
            db.session.commit()

            resp = auth_client.get(
                "/dashboard/pulse", headers={"HX-Request": "true"},
            )
            assert resp.status_code == 200
            html = resp.data.decode()
            assert "This period, day by day" in html
            assert "Rent" in html
            assert "$300.00" in html
            # Fragment only -- no full-page navbar chrome.
            assert "<nav" not in html

    @pytest.mark.usefixtures("seed_periods_today")
    def test_pulse_section_no_htmx_redirects(self, app, auth_client):
        """GET /dashboard/pulse without HX-Request -> 302 to the page."""
        with app.app_context():
            resp = auth_client.get("/dashboard/pulse")
            assert resp.status_code == 302
            assert "/dashboard" in resp.headers["Location"]

    def test_pulse_section_no_current_period_renders_cta(self, app, auth_client):
        """No pay period covers today -> 200 with the generate-periods CTA.

        When the schedule lapses between page load and a ``balanceChanged``
        refresh the producer returns ``None``; the swap target must render
        the "No pay period covers today" CTA rather than 500 on a missing
        hero.  seed_user (no seed_periods_today) has only the bootstrap
        period, so no period contains today.
        """
        with app.app_context():
            resp = auth_client.get(
                "/dashboard/pulse", headers={"HX-Request": "true"},
            )
            assert resp.status_code == 200
            html = resp.data.decode()
            assert "No pay period covers today" in html
            assert "Generate Pay Periods" in html
            # The CTA fragment carries no pulse hero markup.
            assert 'id="balance-display"' not in html

    def test_pulse_section_companion_blocked(self, companion_client):
        """A companion is blocked from /dashboard/pulse (404, not-yours rule)."""
        resp = companion_client.get(
            "/dashboard/pulse", headers={"HX-Request": "true"},
        )
        assert resp.status_code == 404


class TestBalanceSection:
    """``dashboard.balance_section`` -- the anchor-edit revert fragment."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_balance_section_htmx_returns_display_fragment(self, app, auth_client):
        """GET /dashboard/balance with HX-Request -> 200 #balance-display.

        The fragment is the click-to-edit hero control the anchor editor
        replaced: it carries ``id="balance-display"``, the as-of-today
        figure ($1,000.00 for the un-transacted seed account), and the
        anchor_form opener with ``revert=dashboard`` (the cancel-path
        contract).
        """
        with app.app_context():
            resp = auth_client.get(
                "/dashboard/balance", headers={"HX-Request": "true"},
            )
            assert resp.status_code == 200
            html = resp.data.decode()
            assert 'id="balance-display"' in html
            assert "$1,000.00" in html
            assert "revert=dashboard" in html
            # Fragment only -- no full-page chrome.
            assert "<nav" not in html

    @pytest.mark.usefixtures("seed_periods_today")
    def test_balance_section_no_htmx_redirects(self, app, auth_client):
        """GET /dashboard/balance without HX-Request -> 302 to the page."""
        with app.app_context():
            resp = auth_client.get("/dashboard/balance")
            assert resp.status_code == 302
            assert "/dashboard" in resp.headers["Location"]

    @pytest.mark.usefixtures("seed_periods_today")
    def test_balance_section_no_account_renders_fallback(self, app, auth_client, seed_user):
        """No resolvable account -> 200 with the neutral no-data fallback.

        If the account is deactivated while the anchor editor is open, the
        Cancel / Escape revert (``dashboard.balance_section``) finds no
        account: the producer returns ``{"hero": None}``.  The fragment
        must render a neutral, non-editable ``#balance-display`` (keeping
        the id so any enclosing swap target stays valid) rather than 500 on
        a missing ``account_id``.
        """
        # pylint: disable=import-outside-toplevel
        from app.models.account import Account

        with app.app_context():
            account = db.session.get(Account, seed_user["account"].id)
            account.is_active = False
            db.session.commit()

            resp = auth_client.get(
                "/dashboard/balance", headers={"HX-Request": "true"},
            )
            assert resp.status_code == 200
            html = resp.data.decode()
            assert 'id="balance-display"' in html
            assert "No balance data available" in html
            # No editable anchor opener when there is no account to edit.
            assert "revert=dashboard" not in html

    def test_balance_section_companion_blocked(self, companion_client):
        """A companion is blocked from /dashboard/balance (404)."""
        resp = companion_client.get(
            "/dashboard/balance", headers={"HX-Request": "true"},
        )
        assert resp.status_code == 404


# ── Anchor-edit revert cycle (the dashboard cancel/409 contract) ────


# ``test_anchor_409_conflict_reopens_in_dashboard`` was DELETED at plan step
# X-f1c3c (ruling R-EN), for the reason its investment twin was: the 409 it
# graded does not exist, because a true-up appends rather than overwrites.  The
# Cancel / Escape revert cycle this class is really about is untouched.


class TestAnchorEditRevertCycle:
    """The dashboard anchor-edit Cancel / Escape cycle still threads.

    The hero control opens ``accounts.anchor_form?revert=dashboard``; the
    editor's Cancel reverts to ``dashboard.balance_section`` (mapped by
    ``accounts._anchor_surfaces.revert_url``), which re-renders the #balance-display
    fragment.  This locks the full round-trip at the route layer.
    """

    @pytest.mark.usefixtures("seed_periods_today")
    def test_anchor_form_opens_with_dashboard_revert(self, app, auth_client, seed_user):
        """The editor opened with revert=dashboard cancels to balance_section.

        The Cancel button's hx-get must target ``/dashboard/balance`` (the
        dashboard revert URL), not the grid display cell, so the dashboard
        card is restored rather than stranded on the grid's whole-dollar
        cell.
        """
        with app.app_context():
            account_id = seed_user["account"].id
            resp = auth_client.get(
                f"/accounts/{account_id}/anchor-form?revert=dashboard",
                headers={"HX-Request": "true"},
            )
            assert resp.status_code == 200
            html = resp.data.decode()
            # Cancel reverts to the dashboard balance fragment.
            assert 'hx-get="/dashboard/balance"' in html
            # The PATCH carries the dashboard revert token through the
            # round-trip, so the success re-render lands on the dashboard
            # card.  It also served a 409 conflict re-open until ruling R-EN
            # deleted that response (plan step X-f1c3c).
            assert "revert=dashboard" in html

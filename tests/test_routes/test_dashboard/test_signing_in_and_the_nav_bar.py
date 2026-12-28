"""The dashboard's doors refuse a visitor who has not signed in, and the nav bar's Dashboard and
Budget links point where they should and mark the page they are on.
"""

import pytest


# ── Auth ─────────────────────────────────────────────────────────────


class TestDashboardAuth:
    """Authentication requirements for the dashboard and its endpoints."""

    def test_dashboard_requires_auth(self, app, client):
        """GET /dashboard redirects unauthenticated users to login."""
        with app.app_context():
            resp = client.get("/dashboard")
            assert resp.status_code == 302
            assert "/login" in resp.headers["Location"]

    def test_root_requires_auth(self, app, client):
        """GET / redirects unauthenticated users to login."""
        with app.app_context():
            resp = client.get("/")
            assert resp.status_code == 302
            assert "/login" in resp.headers["Location"]

    def test_pulse_section_requires_auth(self, app, client):
        """GET /dashboard/pulse unauthenticated -> login redirect."""
        with app.app_context():
            resp = client.get("/dashboard/pulse")
            assert resp.status_code == 302
            assert "/login" in resp.headers["Location"]

    def test_balance_section_requires_auth(self, app, client):
        """GET /dashboard/balance unauthenticated -> login redirect."""
        with app.app_context():
            resp = client.get("/dashboard/balance")
            assert resp.status_code == 302
            assert "/login" in resp.headers["Location"]


# ── Nav bar (unchanged chrome) ──────────────────────────────────────


class TestNavBar:
    """The nav bar's dashboard / budget links and active states."""

    @pytest.mark.usefixtures("seed_periods_today")
    def test_nav_has_dashboard_link(self, app, auth_client):
        """Nav bar on the grid page contains a 'Dashboard' link."""
        with app.app_context():
            resp = auth_client.get("/grid")
            assert resp.status_code == 200
            assert b"Dashboard" in resp.data

    @pytest.mark.usefixtures("seed_periods_today")
    def test_nav_budget_points_to_grid(self, app, auth_client):
        """The Budget nav link href contains '/grid'."""
        with app.app_context():
            resp = auth_client.get("/dashboard")
            assert resp.status_code == 200
            assert b'href="/grid"' in resp.data

    @pytest.mark.usefixtures("seed_periods_today")
    def test_nav_dashboard_active_on_root(self, app, auth_client):
        """The dashboard nav item is active on /."""
        with app.app_context():
            resp = auth_client.get("/")
            html = resp.data.decode()
            assert 'class="nav-link active" href="/"' in html or \
                   'class="nav-link active" href="/dashboard"' in html

    @pytest.mark.usefixtures("seed_periods_today")
    def test_nav_budget_active_on_grid(self, app, auth_client):
        """The Budget nav item is active on /grid."""
        with app.app_context():
            resp = auth_client.get("/grid")
            html = resp.data.decode()
            assert 'class="nav-link active" href="/grid"' in html

    @pytest.mark.usefixtures("seed_periods_today")
    def test_no_redirect_loop(self, app, auth_client):
        """GET / and GET /dashboard both return 200, no redirect loops."""
        with app.app_context():
            resp1 = auth_client.get("/")
            assert resp1.status_code == 200
            resp2 = auth_client.get("/dashboard")
            assert resp2.status_code == 200

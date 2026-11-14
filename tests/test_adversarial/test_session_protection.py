"""
Shekel Budget App -- Adversarial Tests for Session Protection (strong)

Audit finding F-038 (CWE-384 Session Fixation): Flask-Login's default
``session_protection = "basic"`` only flips ``session["_fresh"]`` to
False on per-request identifier drift and leaves the rest of the
session in place.  The ``"strong"`` mode pops every Flask-Login
session key on drift and schedules the remember-me cookie for
clearing, forcing a complete re-authentication.  See remediation
Commit C-07 for the rationale.

These tests assert the runtime divergence between basic and strong
end-to-end against the actual ``app/extensions.py:login_manager``
configuration -- a regression that re-introduces ``"basic"`` (or
disables session protection entirely with ``None``) must fail one of
the behavior tests below, not just the static config inspection in
``tests/test_config/test_settings_every_config_shares.py``.

Flask-Login derives the per-request identifier from
``sha512(remote_addr || "|" || user_agent)`` (see
``flask_login/utils.py:_create_identifier``), where ``remote_addr``
prefers the LEFTMOST ``X-Forwarded-For`` entry over
``request.remote_addr`` (see ``flask_login/utils.py:_get_remote_addr``).
The app removes that header once it has chosen the client's address
(``app/utils/client_address.py``, ruling plan#4213), so the address the
session check hashes is ``request.remote_addr``: the client nginx
forwarded, for a request from nginx, and the socket's peer for any
other caller.  Each drift test changes one input and verifies the
session is no longer authoritative on the next request; the forged
address tests verify that a header the app does not believe moves
nothing.

Test client defaults established once at the top of the module so
every test in the file shares the same baseline:

- ``REMOTE_ADDR`` defaults to ``127.0.0.1`` (Werkzeug
  ``EnvironBuilder``) when no override is supplied.  It is on no
  ``FORWARDED_ALLOW_IPS``, so it is the address the session check
  hashes whatever ``X-Forwarded-For`` the request sends.
- ``User-Agent`` defaults to the ``Werkzeug/X.Y`` string emitted by
  the test client.
- A request from nginx is spelled with
  :func:`tests._limited_app.through_nginx`, from an address the test
  config trusts.
"""

import pytest

from app.extensions import login_manager
from tests._limited_app import (
    NGINX_ADDRESS,
    signed_in_browser,
    stolen_session,
    through_nginx,
)
from tests._seed_owner_fixtures import OWNERS_PAGE, SEED_USER_EMAIL, SEED_USER_PASSWORD
from tests._two_factor_sign_in import sign_in_from_a_trusted_browser


# A second IP address distinct from Werkzeug's test-client default
# (127.0.0.1).  Picked from the TEST-NET-1 documentation range
# (RFC 5737) so it cannot resolve to a real host.
_OTHER_REMOTE_ADDR = "192.0.2.42"

# A second client address, from RFC 5737 TEST-NET-2, for the tests
# that send a client's address in X-Forwarded-For.  The specific value
# is unimportant; what matters is that it is distinct from
# _OTHER_REMOTE_ADDR, the address the session signs in from there.
_OTHER_FORWARDED_ADDR = "198.51.100.7"

# A second User-Agent string that sha512-hashes to a different
# identifier than the Werkzeug test-client default.
_OTHER_USER_AGENT = "Mozilla/5.0 (TestProbe/1.0)"


class TestStrongSessionProtection:
    """End-to-end behaviour of ``login_manager.session_protection``.

    The fixture ``auth_client`` logs in once at the Werkzeug default
    fingerprint (``REMOTE_ADDR=127.0.0.1`` / ``User-Agent=Werkzeug/
    *``).  Each test simulates a single attribute drift on the next
    request and asserts the session is no longer authoritative.
    """

    def test_remote_addr_change_invalidates_session(
        self, auth_client
    ):
        """A subsequent request from a different IP must be treated
        as anonymous and redirected to ``/login``.

        Identifier component changed: ``REMOTE_ADDR``.

        ``auth_client`` logs in at ``127.0.0.1``.  We then issue
        ``GET /dashboard`` with ``REMOTE_ADDR`` overridden to a
        TEST-NET-1 address so the per-request identifier hash
        changes.  ``_session_protection_failed`` must fire under
        ``"strong"`` mode, the session must be wiped, and Flask-Login
        must redirect to the login view.

        Pre-strong (basic) regression check: under ``"basic"``, the
        session would remain populated and only ``session["_fresh"]``
        would flip to False; ``GET /dashboard`` would still return
        200.  This test must therefore fail with status 200 if a
        future change accidentally re-introduces ``"basic"``.
        """
        # Sanity: the auth_client is logged in at the default IP.
        pre = auth_client.get("/dashboard")
        assert pre.status_code == 200, (
            "Setup failed: auth_client should be logged in before the "
            f"identifier drift; got {pre.status_code}"
        )

        # Request from a different IP.  The app receives no
        # X-Forwarded-For, so _get_remote_addr() reads REMOTE_ADDR.
        post = auth_client.get(
            "/dashboard",
            environ_overrides={"REMOTE_ADDR": _OTHER_REMOTE_ADDR},
            follow_redirects=False,
        )
        assert post.status_code == 302, (
            "Strong session protection should redirect to /login on "
            f"REMOTE_ADDR drift; got {post.status_code}"
        )
        assert "/login" in post.headers["Location"], (
            "Redirect target must be the login view; got "
            f"{post.headers['Location']!r}"
        )

    def test_user_agent_change_invalidates_session(self, auth_client):
        """A subsequent request from a different User-Agent must be
        treated as anonymous and redirected to ``/login``.

        Identifier component changed: ``User-Agent``.

        Mirrors ``test_remote_addr_change_invalidates_session`` but
        drifts the second component of the identifier hash.
        Together the two tests prove that BOTH inputs to
        ``_create_identifier`` are wired into the protection -- a
        future bug that hashes only one input would leave the other
        as a session-fixation hole.
        """
        pre = auth_client.get("/dashboard")
        assert pre.status_code == 200, (
            "Setup failed: auth_client should be logged in before the "
            f"identifier drift; got {pre.status_code}"
        )

        post = auth_client.get(
            "/dashboard",
            headers={"User-Agent": _OTHER_USER_AGENT},
            follow_redirects=False,
        )
        assert post.status_code == 302, (
            "Strong session protection should redirect to /login on "
            f"User-Agent drift; got {post.status_code}"
        )
        assert "/login" in post.headers["Location"], (
            "Redirect target must be the login view; got "
            f"{post.headers['Location']!r}"
        )

    @pytest.mark.usefixtures("db", "seed_user")
    def test_a_changed_address_through_nginx_invalidates_session(self, client):
        """A request through nginx from another client address must
        be treated as anonymous.

        Identifier component changed: the client's address as nginx
        forwards it, the production path.  A request from nginx's
        address is from a caller on ``FORWARDED_ALLOW_IPS``, so the
        app takes the client's address from its ``X-Forwarded-For``
        and the session check hashes that address.  Without this test
        the IP-drift coverage would assert only a direct caller's
        ``REMOTE_ADDR``, never the address nginx forwards.

        Uses a fresh client (rather than ``auth_client``) so the
        sign-in itself arrives through nginx.
        """

        # Sign in through nginx, so the session's stored "_id" is the
        # sha512 of the forwarded address.  The shared sign-in, on a
        # browser the owner trusts, so the password finishes it.
        sign_in_from_a_trusted_browser(
            client, SEED_USER_EMAIL, SEED_USER_PASSWORD, OWNERS_PAGE,
            **through_nginx(_OTHER_REMOTE_ADDR),
        )

        # Sanity: the same forwarded address still reaches the dashboard.
        same = client.get("/dashboard", **through_nginx(_OTHER_REMOTE_ADDR))
        assert same.status_code == 200, (
            "Setup failed: the same address through nginx should keep "
            f"the session valid; got {same.status_code}"
        )

        # Another client address, through the same nginx.
        drift = client.get(
            "/dashboard",
            follow_redirects=False,
            **through_nginx(_OTHER_FORWARDED_ADDR),
        )
        assert drift.status_code == 302, (
            "Strong session protection should redirect to /login when "
            f"nginx forwards another address; got {drift.status_code}"
        )
        assert "/login" in drift.headers["Location"], (
            "Redirect target must be the login view; got "
            f"{drift.headers['Location']!r}"
        )

    @pytest.mark.usefixtures("db", "seed_user")
    def test_a_stolen_session_naming_the_owners_address_is_signed_out(self, app):
        """A copy of the owner's session, sent from another address
        with the owner's address forged leftmost in
        ``X-Forwarded-For``, must be treated as anonymous.

        The attack ruling plan#4213 closes.  A proxy that appends
        (``$proxy_add_x_forwarded_for``) leaves the client's own claim
        leftmost, and Flask-Login reads the leftmost entry for itself,
        so a thief who knew the owner's address and browser passed the
        check.  The app removes the header once it has chosen the
        address, so the check hashes the address the proxy wrote: the
        thief's.

        The copy first asks from the owner's own address and is let
        in, so its later redirect is the forged address's doing and
        nothing else about the copy.
        """
        owner = signed_in_browser(app, _OTHER_REMOTE_ADDR)
        thief = stolen_session(app, owner)

        at_the_owners_address = thief.get(
            "/dashboard", **through_nginx(_OTHER_REMOTE_ADDR),
        )
        assert at_the_owners_address.status_code == 200, (
            "Setup failed: the copy should answer at the owner's "
            f"address; got {at_the_owners_address.status_code}"
        )

        forged = thief.get(
            "/dashboard",
            environ_base={"REMOTE_ADDR": NGINX_ADDRESS},
            # As an appending proxy writes it: the thief's claim, then
            # the address the proxy saw.
            headers={
                "X-Forwarded-For": (
                    f"{_OTHER_REMOTE_ADDR}, {_OTHER_FORWARDED_ADDR}"
                ),
            },
            follow_redirects=False,
        )
        assert forged.status_code == 302, (
            "A forged leftmost X-Forwarded-For must not carry a stolen "
            f"session; got {forged.status_code}"
        )
        assert "/login" in forged.headers["Location"], (
            "Redirect target must be the login view; got "
            f"{forged.headers['Location']!r}"
        )

    @pytest.mark.usefixtures("db", "seed_user")
    def test_an_untrusted_callers_forwarded_address_moves_nothing(self, client):
        """A caller the app does not trust cannot change the address
        its session is bound to by sending ``X-Forwarded-For``.

        The test client's ``127.0.0.1`` is on no
        ``FORWARDED_ALLOW_IPS``, so the app ignores its header for the
        address the limits count, and the session check reads that
        same address: a changed header from it is not a changed
        device, so the session stays signed in.
        """
        sign_in_from_a_trusted_browser(
            client, SEED_USER_EMAIL, SEED_USER_PASSWORD, OWNERS_PAGE,
            headers={"X-Forwarded-For": _OTHER_REMOTE_ADDR},
        )

        moved = client.get(
            "/dashboard",
            headers={"X-Forwarded-For": _OTHER_FORWARDED_ADDR},
            follow_redirects=False,
        )
        assert moved.status_code == 200, (
            "An untrusted caller's X-Forwarded-For must not move its "
            f"session; got {moved.status_code}"
        )

    def test_unchanged_fingerprint_preserves_session(self, auth_client):
        """Control test: when neither identifier input changes, the
        session must remain authoritative.

        Without this test, a buggy implementation that nuked every
        session unconditionally would still pass the drift tests
        (status 302 on the drifted request).  Asserting that the
        unchanged-fingerprint path returns 200 closes that gap and
        proves the drift tests measure drift, not a pathological
        kill-switch.
        """
        # Two consecutive requests with no environ or header
        # overrides.  REMOTE_ADDR and User-Agent stay at the
        # Werkzeug test-client defaults -- identical to the values
        # at login time -- so the per-request identifier hash
        # matches session["_id"] exactly.
        first = auth_client.get("/dashboard")
        assert first.status_code == 200, (
            f"Baseline request failed with status {first.status_code}"
        )

        second = auth_client.get("/dashboard")
        assert second.status_code == 200, (
            "Session was invalidated despite identical fingerprint; "
            "got status "
            f"{second.status_code}.  This indicates strong mode is "
            "either misconfigured or hashing inputs that drift "
            "between consecutive identical requests."
        )

    def test_strong_mode_pops_session_keys_not_just_fresh_flag(
        self, auth_client
    ):
        """The strong-mode signature: every Flask-Login session key
        is removed on drift, not just ``_fresh`` flipped to False.

        Distinguishes strong from basic at the session-state level
        rather than the redirect level:

        - Basic: ``session["_fresh"]`` becomes False, but
          ``_user_id``, ``_id``, and other Flask-Login keys persist.
          The user remains logged in for any non-fresh-required
          endpoint.
        - Strong: every key in Flask-Login's ``SESSION_KEYS`` is
          popped (see flask_login.login_manager.
          _session_protection_failed); the after-request remember-me
          cookie clear is the only surviving residue.

        Asserting on ``_user_id`` absence after drift proves we are
        in strong-mode territory -- a regression to basic would leave
        ``_user_id`` populated and fail this assertion.
        """
        # Sanity: post-login the session has _user_id and _id.
        with auth_client.session_transaction() as sess:
            assert "_user_id" in sess, (
                "Setup failed: login_user did not set _user_id"
            )
            assert "_id" in sess, (
                "Setup failed: login_user did not set _id"
            )

        # Trigger drift on the next request.  We do not care about
        # the response itself here -- the strong-mode wipe happens
        # during request processing, before the route runs.
        auth_client.get(
            "/dashboard",
            environ_overrides={"REMOTE_ADDR": _OTHER_REMOTE_ADDR},
        )

        with auth_client.session_transaction() as sess:
            assert "_user_id" not in sess, (
                "Strong mode must remove _user_id from the session "
                f"on drift; saw {sess.get('_user_id')!r}"
            )
            assert "_id" not in sess, (
                "Strong mode must remove _id from the session "
                f"on drift; saw {sess.get('_id')!r}"
            )


class TestSessionProtectionAttributeIsConfigured:
    """Belt-and-braces: the ``app/extensions.py`` module-level
    assignment is exercised here as well so a refactor that moves
    the assignment elsewhere (or accidentally drops it) is caught
    even if the static inspection in
    ``tests/test_config/test_settings_every_config_shares.py::TestLoginManagerConfig``
    is skipped or deselected.

    That class covers the *intent* (the literal value);
    this class covers the *binding* (the attribute is actually set
    on the module-level ``login_manager`` instance the rest of the
    app imports).
    """

    def test_login_manager_attribute_set_to_strong(self):
        """``login_manager.session_protection`` must equal the
        literal string ``"strong"``.

        Flask-Login's ``_session_protection_failed`` short-circuits
        to ``return False`` when ``session_protection`` is not in
        ``["basic", "strong"]`` (see
        flask_login.login_manager.LoginManager._session_protection_failed).
        That makes ``None``, ``""``, or any typo silently disable
        the protection -- so an exact-string check is required.
        """
        assert login_manager.session_protection == "strong", (
            "login_manager.session_protection must be 'strong' to "
            "satisfy ASVS L2 V3.2.1 / audit finding F-038; got "
            f"{login_manager.session_protection!r}"
        )

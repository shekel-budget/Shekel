"""A re-confirm returns the person to the page they were on (step#2174).

Every page that holds a button asking a re-confirm, for each role that reaches
it: the page is opened, the button pressed past the five minutes with the
Referer a browser sends, the re-confirm finished by password and code, and the
page opened again where the browser is sent.  The act itself is not repeated,
and the page says so.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from html.parser import HTMLParser

import pytest

from app.extensions import db
from app.models.account import Account
from app.models.user import User
from app.services.auth_service import verify_password
from app.utils.session_helpers import FRESH_LOGIN_AT_KEY
from tests._seed_owner_fixtures import SEED_USER_PASSWORD
from tests._test_helpers import create_savings_account
from tests._two_factor_sign_in import (
    SEED_COMPANION_EMAIL, SEED_COMPANION_PASSWORD, code_now, two_factor_secret_of,
)

#: Past ``FRESH_LOGIN_MAX_AGE_MINUTES``'s five.
_STALE = timedelta(minutes=6)

_COMPANIONS = "/settings?section=companions"

_ADD_A_PASSKEY = "/security/passkeys/add"

#: What the page says where a pressed button asked for the re-confirm.
_NOTHING_CHANGED = "Nothing has been changed yet"


def _make_stale(client):
    """Age the browser's fresh-login stamp, so the next gated act asks a re-confirm."""
    with client.session_transaction() as session:
        session[FRESH_LOGIN_AT_KEY] = (datetime.now(timezone.utc) - _STALE).isoformat()


class _PasswordForm(HTMLParser):
    """The ``action`` of the page's form that holds the password box."""

    def __init__(self):
        super().__init__()
        self.action = None
        self._form = None

    def handle_starttag(self, tag, attrs):
        """Note each form's action, and keep the one the password box is in."""
        attributes = dict(attrs)
        if tag == "form":
            self._form = attributes["action"]
        elif tag == "input" and attributes.get("name") == "password":
            self.action = self._form


def _password_form_action(response):
    """Return where the re-confirm page in *response* posts its password form."""
    assert response.status_code == 200
    form = _PasswordForm()
    form.feed(response.get_data(as_text=True))
    assert form.action is not None, "the re-confirm page renders no password form"
    return form.action


def _finish_re_confirm(client, bounced, user_id, password):
    """Follow *bounced* to ``/reauth`` and finish it; return where the browser is sent.

    Each post goes where the page's own form says, as a browser's does.  A
    wrong password and then a wrong code are refused first, so the page to
    come back to outlives a refused try.

    Args:
        client: The signed-in browser.
        bounced: The gated act's answer.
        user_id: Whose code is typed.
        password: Their password.

    Returns:
        The ``Location`` the finished re-confirm answers.
    """
    assert bounced.status_code == 302
    asked = bounced.headers["Location"]
    assert asked.startswith("/reauth")
    page = client.get(asked)
    code = code_now(two_factor_secret_of(user_id))
    for wrong in (
        {"password": "not-it", "totp_code": code},
        {"password": password, "totp_code": "000000" if code != "000000" else "000001"},
    ):
        page = client.post(_password_form_action(page), data=wrong)
    done = client.post(
        _password_form_action(page), data={"password": password, "totp_code": code},
    )
    assert done.status_code == 302
    return done.headers["Location"]


def _press_and_re_confirm(client, page, action, user_id, password):
    """Press the button on *page* that posts to *action*, past the window; return where it ends.

    The page must hold the form, so a button that moves to another page fails
    here rather than leaving a case that walks nothing.
    """
    opened = client.get(page)
    assert opened.status_code == 200
    assert f'action="{action}"' in opened.get_data(as_text=True)
    _make_stale(client)
    bounced = client.post(action, headers={"Referer": f"http://localhost{page}"})
    return _finish_re_confirm(client, bounced, user_id, password)


class TestTheOwner:
    """The owner comes back to each page that holds a gated button."""

    @pytest.mark.parametrize(("page", "action"), [
        (_COMPANIONS, "/settings/companions"),
        (_COMPANIONS, "/settings/companions/{companion}/deactivate"),
        (_COMPANIONS, "/settings/companions/{companion}/reset-two-factor"),
        (_COMPANIONS + "&edit={companion}", "/settings/companions/{companion}/edit"),
        ("/accounts/{account}/edit", "/accounts/{account}/hard-delete"),
    ])
    @pytest.mark.usefixtures("companion_client")
    def test_a_pressed_button_returns_to_its_page(
        self, auth_client, seed_user, seed_companion, page, action,
    ):
        """Back on the page the button was on, which opens, and nothing was done."""
        user_id, companion_id = seed_user["user"].id, seed_companion["user"].id
        ids = {"companion": companion_id, "account": seed_user["account"].id}
        page, action = page.format(**ids), action.format(**ids)

        landed = _press_and_re_confirm(
            auth_client, page, action, user_id, SEED_USER_PASSWORD,
        )

        assert landed == page
        back = auth_client.get(landed)
        assert back.status_code == 200
        assert _NOTHING_CHANGED in back.get_data(as_text=True)
        db.session.expire_all()
        companion = db.session.get(User, companion_id)
        assert companion.is_active and companion.has_two_factor
        assert db.session.get(Account, ids["account"]) is not None

    def test_a_typed_password_is_never_taken_for_saved(
        self, auth_client, seed_user, seed_companion,
    ):
        """The edit form comes back empty of it, and says once that nothing was changed.

        Saved again as it stands, the form answers "updated" and keeps the old
        password, so the page is where the person must learn theirs was not.
        """
        companion_id = seed_companion["user"].id
        page = f"{_COMPANIONS}&edit={companion_id}"
        _make_stale(auth_client)
        bounced = auth_client.post(
            f"/settings/companions/{companion_id}/edit",
            data={
                "email": SEED_COMPANION_EMAIL, "display_name": "New Name",
                "password": "a-new-password", "password_confirm": "a-new-password",
            },
            headers={"Referer": f"http://localhost{page}"},
        )

        landed = _finish_re_confirm(
            auth_client, bounced, seed_user["user"].id, SEED_USER_PASSWORD,
        )

        assert landed == page
        back = auth_client.get(landed).get_data(as_text=True)
        assert _NOTHING_CHANGED in back
        assert "New Name" not in back and "a-new-password" not in back
        assert _NOTHING_CHANGED not in auth_client.get(landed).get_data(as_text=True)
        db.session.expire_all()
        companion = db.session.get(User, companion_id)
        assert companion.display_name == "Companion User"
        assert verify_password(SEED_COMPANION_PASSWORD, companion.password_hash)

    def test_reactivate_returns_to_companions(self, auth_client, seed_user, seed_companion):
        """The button a deactivated companion's row holds."""
        seed_companion["user"].is_active = False
        db.session.commit()
        companion_id = seed_companion["user"].id

        landed = _press_and_re_confirm(
            auth_client, _COMPANIONS, f"/settings/companions/{companion_id}/reactivate",
            seed_user["user"].id, SEED_USER_PASSWORD,
        )

        assert landed == _COMPANIONS
        assert auth_client.get(landed).status_code == 200

    def test_deleting_an_archived_account_returns_to_savings(self, auth_client, seed_user):
        """Account delete is on two pages, and each is returned to: here the archived drawer's."""
        # A second account, since an owner whose only account is archived is
        # shown the page's empty state, with no drawer.
        archived = create_savings_account(seed_user, db.session, "Old Savings", Decimal("0.00"))
        archived.is_active = False
        db.session.commit()
        account_id = archived.id

        landed = _press_and_re_confirm(
            auth_client, "/savings", f"/accounts/{account_id}/hard-delete",
            seed_user["user"].id, SEED_USER_PASSWORD,
        )

        assert landed == "/savings"
        assert auth_client.get(landed).status_code == 200

    def test_a_form_redrawn_with_its_error_lands_on_the_dashboard(self, auth_client, seed_user):
        """Its page answers only POST, so there is none to come back to, and no error page."""
        _make_stale(auth_client)
        bounced = auth_client.post(
            "/settings/companions",
            headers={"Referer": "http://localhost/settings/companions"},
        )

        landed = _finish_re_confirm(
            auth_client, bounced, seed_user["user"].id, SEED_USER_PASSWORD,
        )

        assert landed == "/dashboard"


class TestEitherRole:
    """What the owner and a companion both reach, each comes back to."""

    @pytest.fixture(name="person", params=["owner", "companion"])
    def _person(self, request, seed_user, seed_companion):
        """Each role's signed-in browser, id and password."""
        if request.param == "owner":
            return (
                request.getfixturevalue("auth_client"), seed_user["user"].id,
                SEED_USER_PASSWORD,
            )
        return (
            request.getfixturevalue("companion_client"), seed_companion["user"].id,
            SEED_COMPANION_PASSWORD,
        )

    def test_add_a_passkey_opens_after_the_re_confirm(self, person):
        """Its link on the Security page leads through the re-confirm to the page itself."""
        client, user_id, password = person
        _make_stale(client)
        bounced = client.get(
            _ADD_A_PASSKEY, headers={"Referer": "http://localhost/security"},
        )

        landed = _finish_re_confirm(client, bounced, user_id, password)

        assert landed == _ADD_A_PASSKEY
        back = client.get(landed)
        assert back.status_code == 200
        # Nothing was pressed that they must press again: the page is open.
        assert _NOTHING_CHANGED not in back.get_data(as_text=True)

    def test_regenerate_returns_to_security(self, person):
        """Back on her own Security page, not on the dashboard that answers a companion 404."""
        client, user_id, password = person

        landed = _press_and_re_confirm(
            client, "/security", "/mfa/regenerate-backup-codes", user_id, password,
        )

        assert landed == "/security"
        assert client.get(landed).status_code == 200

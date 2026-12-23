"""A file that is the same for everyone is asked for, and answered, with no session (step#2538).

A browser asks for the static files, the service worker, the manifest and the
icons by itself, on its own schedule, and sometimes as another program: iOS
asks for a site's icons under agents of its own.  The session is one cookie
and the last answer to set it wins, so an answer to one of these that set it
could sign the person out, or undo what the page's own request had just
written.  :mod:`app.session_interface` gives these requests no session, so
their answers have nothing to set.

Every test here asks a file and reads what came back, then asks a page and
reads who it is for.  Each has a page as its control: the same request made
of a page does what the file's must not.
"""

import pytest

from app.extensions import db
from app.models.user import User
from tests._seed_owner_fixtures import OWNERS_PAGE, SEED_USER_EMAIL, log_in_seed_user
from tests._session_copies import is_signed_in

_MISSING_FILE = "/static/no-such-file.css"

#: An address of each file, and its answer's status: those a route serves at
#: the site's root, one under ``/static/``, and one that is not there, whose
#: answer is the 404 page.
_FILES = (
    ("/sw.js", 200),
    ("/manifest.json", 200),
    ("/favicon.ico", 200),
    ("/apple-touch-icon.png", 200),
    ("/apple-touch-icon-120x120-precomposed.png", 200),
    ("/static/css/base.css", 200),
    (_MISSING_FILE, 404),
)

#: How a request differs from the browser that signed in: the two things
#: Flask-Login's session protection compares.
_ANOTHER_BROWSER = (
    pytest.param(
        {"headers": {"User-Agent": "MobileSafari/8622 CFNetwork/3860 Darwin/25"}},
        id="another-agent",
    ),
    pytest.param(
        {"environ_overrides": {"REMOTE_ADDR": "192.0.2.42"}},
        id="another-address",
    ),
)


def _sets_the_session(app, response):
    """Return whether *response* sets or deletes the session cookie."""
    cookie = f"{app.config['SESSION_COOKIE_NAME']}="
    return any(
        value.startswith(cookie) for value in response.headers.getlist("Set-Cookie")
    )


@pytest.mark.usefixtures("db", "seed_user")
class TestASignedInBrowser:
    """What a signed-in browser's file is answered with, and what it leaves alone."""

    @pytest.mark.parametrize(("path", "status"), _FILES)
    def test_its_file_sets_no_cookie(self, app, client, path, status):
        """The cookie holds the whole session, so an answer that set it could wipe another's.

        The browser fetches ``/sw.js`` as each page opens: one that set the
        cookie could answer just after the page's own request and lose what
        that wrote, a passkey add's state.  The control: a page sets it, to
        stamp the last activity.
        """
        log_in_seed_user(client)

        asked = client.get(path)
        page = client.get(OWNERS_PAGE)

        assert asked.status_code == status
        assert "Set-Cookie" not in asked.headers
        assert _sets_the_session(app, page)

    @pytest.mark.parametrize(("path", "status"), _FILES)
    @pytest.mark.parametrize("asked_as", _ANOTHER_BROWSER)
    def test_its_file_asked_as_another_browser_signs_nobody_out(
        self, client, path, status, asked_as,
    ):
        """The same cookie sent by another program, or from another address, stays signed in."""
        log_in_seed_user(client)

        asked = client.get(path, **asked_as)

        assert asked.status_code == status
        assert "Set-Cookie" not in asked.headers
        assert is_signed_in(client)

    @pytest.mark.parametrize("asked_as", _ANOTHER_BROWSER)
    def test_a_page_asked_as_another_browser_still_signs_out(
        self, app, client, asked_as,
    ):
        """The control: session protection judges every page as it did."""
        log_in_seed_user(client)

        asked = client.get(OWNERS_PAGE, **asked_as)

        assert asked.status_code == 302
        assert _sets_the_session(app, asked)
        assert not is_signed_in(client)

    def test_a_missing_files_page_names_nobody(self, client):
        """The 404 page for a file is everyone's too; the one for a page is the person's.

        A file's answer carries no ``no-store``, so one naming the person
        could be kept by a cache that others read from.
        """
        log_in_seed_user(client)
        user = db.session.query(User).filter_by(email=SEED_USER_EMAIL).one()
        name = user.display_name or user.email

        of_a_file = client.get(_MISSING_FILE)
        of_a_page = client.get("/no-such-page")

        assert (of_a_file.status_code, of_a_page.status_code) == (404, 404)
        assert name in of_a_page.get_data(as_text=True)
        assert name not in of_a_file.get_data(as_text=True)


class TestASignedOutBrowser:
    """A signed-out browser's session holds its form token, and a sign-in half done."""

    @pytest.mark.parametrize(("path", "status"), _FILES)
    def test_its_file_sets_no_cookie(self, app, client, path, status):
        """Asked both ways a browser asks: with no cookie, and with the sign-in page's.

        With none, it must bring no new session.  That page is the control:
        it does set the cookie.
        """
        without = client.get(path)
        page = client.get("/login")
        with_one = client.get(path)

        assert (without.status_code, with_one.status_code) == (status, status)
        assert _sets_the_session(app, page)
        assert "Set-Cookie" not in without.headers
        assert "Set-Cookie" not in with_one.headers

    def test_a_missing_file_leaves_a_waiting_message_and_token_alone(self, app, client):
        """The 404 page shows waiting messages and makes a form token: neither reaches the session.

        The session is given what makes that page write to it: a message no
        page has shown yet, and no form token.  The message is then the next
        page's to show, which is the control: that page does take it.
        """
        with client.session_transaction() as sess:
            sess["_flashes"] = [("info", "A message still waiting")]

        asked = client.get(_MISSING_FILE)
        page = client.get("/login")

        assert asked.status_code == 404
        assert "Set-Cookie" not in asked.headers
        assert "A message still waiting" not in asked.get_data(as_text=True)
        assert "A message still waiting" in page.get_data(as_text=True)
        assert _sets_the_session(app, page)

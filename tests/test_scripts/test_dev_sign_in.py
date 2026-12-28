"""Tests for ``tools/dev_sign_in.py``: the dev key, and the dev-app tools' one sign-in.

The key comes from the environment, then the checkout's ``.env``, and a missing
or malformed one says how to make another.  The sign-in
(:func:`tools.dev_sign_in.sign_in_with_dev_key`) answers whether it got in, and
why not, at each page a sign-in can stop on.
"""

import pyotp
import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from tests._seed_owner_fixtures import SEED_USER_EMAIL, SEED_USER_PASSWORD
from tools import dev_sign_in

#: The dev key the tests type, made the way ``.env``'s is made, so no secret
#: is written into the repository.
_DEV_KEY = pyotp.random_base32()

#: Another key, for a source the dev key is read ahead of.
_ANOTHER_KEY = pyotp.random_base32()


class TestDevSecret:
    """The dev key comes from the environment, then the checkout's ``.env``."""

    def test_the_environment_is_read_first(self, monkeypatch, tmp_path):
        """A key in the process environment wins over one in ``.env``."""
        env_file = tmp_path / ".env"
        env_file.write_text(f"{dev_sign_in.SECRET_VARIABLE}={_ANOTHER_KEY}\n")
        monkeypatch.setattr(dev_sign_in, "ENV_FILE", env_file)
        monkeypatch.setenv(dev_sign_in.SECRET_VARIABLE, _DEV_KEY)
        assert dev_sign_in.dev_secret() == _DEV_KEY

    def test_the_env_file_is_read_when_the_environment_has_none(
        self, monkeypatch, tmp_path,
    ):
        """With no key in the environment, ``.env``'s is read, its quotes stripped."""
        env_file = tmp_path / ".env"
        env_file.write_text(
            f"# the dev key\n{dev_sign_in.SECRET_VARIABLE}='{_DEV_KEY}'\n",
        )
        monkeypatch.setattr(dev_sign_in, "ENV_FILE", env_file)
        monkeypatch.delenv(dev_sign_in.SECRET_VARIABLE, raising=False)
        assert dev_sign_in.dev_secret() == _DEV_KEY

    def test_no_key_anywhere_says_how_to_make_one(self, monkeypatch, tmp_path):
        """With neither source set, the exit names the variable and how to make a key."""
        monkeypatch.setattr(dev_sign_in, "ENV_FILE", tmp_path / "absent.env")
        monkeypatch.delenv(dev_sign_in.SECRET_VARIABLE, raising=False)
        with pytest.raises(SystemExit) as refused:
            dev_sign_in.dev_secret()
        message = str(refused.value)
        assert f"{dev_sign_in.SECRET_VARIABLE} is not set" in message
        assert "pyotp.random_base32()" in message

    def test_a_key_that_is_not_base32_is_refused(self, monkeypatch):
        """A value no authenticator could hold is refused, not typed as a wrong code later."""
        monkeypatch.setenv(dev_sign_in.SECRET_VARIABLE, "not-base32-at-all!")
        with pytest.raises(SystemExit) as refused:
            dev_sign_in.dev_secret()
        assert "is not a base32 secret" in str(refused.value)


class _ScriptedPage:
    """A stand-in for a Playwright page: each click lands where the case says.

    It records what was typed into each field, and its ``wait_for_url``
    raises Playwright's own timeout when the page is not where the predicate
    asks, as a real page does once its wait runs out.
    """

    def __init__(self, *landings):
        """Start blank; the Nth click lands on the Nth of *landings* (paths)."""
        self.url = "about:blank"
        self.typed = {}
        self._landings = list(landings)

    def goto(self, url, wait_until=None):  # pylint: disable=unused-argument
        """Open *url*.

        Pylint: ``unused-argument`` -- ``wait_until`` is Playwright's keyword,
        which the sign-in passes; a page here has nothing to wait for.
        """
        self.url = url

    def fill(self, selector, value):
        """Type *value* into the field *selector* names."""
        self.typed[selector] = value

    def click(self, selector):  # pylint: disable=unused-argument
        """Submit the form: the page lands on the next landing.

        Pylint: ``unused-argument`` -- ``selector`` is Playwright's; every
        click here submits the page's one form.
        """
        self.url = _DEV_APP + self._landings.pop(0)

    def wait_for_url(self, predicate, timeout):  # pylint: disable=unused-argument
        """Return at once when *predicate* holds of the page, else time out.

        Pylint: ``unused-argument`` -- ``timeout`` is Playwright's keyword,
        which the sign-in passes; the page here never moves on its own.
        """
        if not predicate(self.url):
            raise PlaywrightTimeoutError(f"still at {self.url}")


#: The dev app's origin the stand-in page answers for.
_DEV_APP = "http://127.0.0.1:5000"


class TestSignInWithDevKey:
    """The dev-app tools' one sign-in: the password, then the dev key's code."""

    @pytest.fixture(autouse=True)
    def _dev_key(self, monkeypatch):
        """The dev key the code is typed from."""
        monkeypatch.setenv(dev_sign_in.SECRET_VARIABLE, _DEV_KEY)

    def _sign_in(self, page):
        """Sign *page* in as the seed owner through the function under test."""
        return dev_sign_in.sign_in_with_dev_key(
            page, _DEV_APP, SEED_USER_EMAIL, SEED_USER_PASSWORD, timeout_ms=1,
        )

    def test_the_password_then_the_dev_keys_code_signs_in(self):
        """Sent to the code form, it types the dev key's code; landing on a page, it is in."""
        page = _ScriptedPage("/mfa/verify", "/grid")

        assert self._sign_in(page) is True
        assert page.typed["#email"] == SEED_USER_EMAIL
        assert page.typed["#password"] == SEED_USER_PASSWORD
        assert pyotp.TOTP(_DEV_KEY).verify(page.typed["#totp_code"], valid_window=1)

    def test_a_refused_code_is_not_signed_in_and_says_why(self):
        """Left at the code form, it answers no, and the sentence names the dev key's fix."""
        page = _ScriptedPage("/mfa/verify", "/mfa/verify")

        assert self._sign_in(page) is False
        why = dev_sign_in.why_not_signed_in(page.url, SEED_USER_EMAIL)
        assert why.startswith("It stopped at /mfa/verify: the code was refused.")
        assert f"python -m tools.dev_two_factor {SEED_USER_EMAIL}" in why

    def test_a_refused_password_is_not_signed_in_and_says_why(self):
        """Left at the sign-in form, it answers no without typing a code."""
        page = _ScriptedPage("/login")

        assert self._sign_in(page) is False
        assert "#totp_code" not in page.typed
        why = dev_sign_in.why_not_signed_in(page.url, SEED_USER_EMAIL)
        assert why.startswith("It stopped at /login: the email or password was refused")

    def test_an_account_held_at_setup_is_not_signed_in_and_says_why(self):
        """An account without two-factor lands on setup: no, and the fix is the dev key."""
        page = _ScriptedPage("/mfa/setup")

        assert self._sign_in(page) is False
        assert "#totp_code" not in page.typed
        why = dev_sign_in.why_not_signed_in(page.url, SEED_USER_EMAIL)
        assert why.startswith("It stopped at /mfa/setup: the account has no two-factor")
        assert f"python -m tools.dev_two_factor {SEED_USER_EMAIL}" in why

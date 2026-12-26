"""Auth helpers tests: own_page, the lookup that names the page of Shekel's own an address means.

It is what stands between an address the request supplied (a ``next``, or the
Referer) and the browser, at sign-in, at re-confirm and at the security
banner's dismissal, so every known way off a site is a case here.
"""

import pytest

from app.utils.auth_helpers import own_page

# Each is no page of Shekel's: another site, a form a browser reads as one, a
# script, an address the table does not hold, or one that cannot be parsed.
_NO_PAGE = [
    pytest.param(None, id="none"),
    pytest.param("", id="empty"),
    pytest.param("   ", id="whitespace"),
    pytest.param("https://evil.com", id="another-site"),
    pytest.param("https://evil.com/phishing", id="another-sites-page"),
    pytest.param("https://evil.com/settings", id="another-sites-page-named-as-ours"),
    pytest.param("  https://evil.com", id="leading-whitespace"),
    pytest.param("HTTP://evil.com", id="mixed-case-scheme"),
    pytest.param("ftp://evil.com/file", id="ftp"),
    pytest.param("//evil.com", id="two-slashes"),
    pytest.param("//evil.com/settings", id="two-slashes-and-a-page-of-ours"),
    pytest.param("///evil.com", id="three-slashes"),
    # step#2174: read as a path by ``urlsplit`` and as a host by Firefox.
    pytest.param("////evil.com", id="four-slashes"),
    pytest.param("/////evil.com", id="five-slashes"),
    pytest.param("/\\evil.com", id="slash-backslash"),
    pytest.param("/\\/evil.com", id="slash-backslash-slash"),
    pytest.param("\\evil.com", id="backslash"),
    pytest.param("\\\\evil.com", id="two-backslashes"),
    pytest.param("/%5Cevil.com", id="encoded-backslash"),
    pytest.param("/%2Fevil.com", id="encoded-slash"),
    pytest.param("/.//evil.com", id="dot-segment"),
    pytest.param("/settings/..//evil.com", id="dot-dot-segment"),
    pytest.param("javascript:alert(1)", id="javascript"),
    pytest.param("data:text/html,<h1>phish</h1>", id="data"),
    pytest.param("/safe\nevil.com", id="newline"),
    pytest.param("/safe\tevil.com", id="tab"),
    pytest.param("/safe\revil.com", id="carriage-return"),
    # ``urlsplit`` raises ValueError on it.
    pytest.param("http://[evil", id="unparseable-host"),
    pytest.param("/no-such-page", id="no-such-page"),
]

# Shekel's own addresses that only a form posts to: a browser sent there is
# answered 405.
_POST_ONLY = [
    "/settings/companions",
    "/accounts/5/hard-delete",
    "/mfa/regenerate-backup-codes",
    "/logout",
]

# What was asked for, and the page that comes back.
_PAGES = [
    pytest.param("/templates", "/templates", id="a-page"),
    pytest.param(
        "/settings?section=companions&edit=3", "/settings?section=companions&edit=3",
        id="its-query",
    ),
    pytest.param("/settings?section=", "/settings?section=", id="an-empty-value"),
    pytest.param("/accounts/5/edit", "/accounts/5/edit", id="a-page-with-an-id"),
    pytest.param("http://localhost/savings", "/savings", id="a-whole-address"),
    # The proxies send ``Host $host``, without the port the browser's own
    # addresses keep.
    pytest.param("http://localhost:8080/savings", "/savings", id="the-port-dropped"),
    # A page of Shekel's written so a browser would read it as a host comes
    # back as the page, never as it was written.
    pytest.param("////settings", "/settings", id="four-slashes-and-a-page"),
    # Orders to ``url_for``, were the query handed to it.
    pytest.param(
        "/settings?_external=1&_scheme=ftp&_method=PUT",
        "/settings?_external=1&_scheme=ftp&_method=PUT",
        id="url-for-arguments",
    ),
    pytest.param(
        "/settings?a=\\\\evil.com", "/settings?a=%5C%5Cevil.com", id="encoded-again",
    ),
    pytest.param("/settings#section", "/settings", id="no-fragment"),
]


class TestOwnPage:
    """What own_page makes of an address, against the app's own route table."""

    @pytest.mark.parametrize("url", _NO_PAGE)
    def test_what_is_not_a_page_of_shekels_is_none(self, app, url):
        """Another site, in every form known to pass for a path, names no page."""
        with app.test_request_context():
            assert own_page(url) is None

    @pytest.mark.parametrize("url", _POST_ONLY)
    def test_an_address_only_a_form_posts_to_is_none(self, app, url):
        """The browser is never sent to an address that answers only POST."""
        with app.test_request_context():
            assert own_page(url) is None

    @pytest.mark.parametrize(("url", "page"), _PAGES)
    def test_a_page_of_shekels_comes_back_built_again(self, app, url, page):
        """A page is its own path and query, whatever host or slashes it came with."""
        with app.test_request_context():
            assert own_page(url) == page

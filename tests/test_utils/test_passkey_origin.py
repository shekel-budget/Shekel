"""The site's origin, and the relying party id derived from it.

A ceremony's client data names its origin as a browser writes it, and the
service compares the two exactly, so a configured origin in any other form
would refuse every passkey.  Each form a browser never writes is refused.
"""

import pytest

from app.config import configuration
from app.utils.passkey_origin import relying_party_id
from tests._configurations import production_environment


@pytest.mark.parametrize("origin, host", [
    ("https://shekel.test", "shekel.test"),
    ("https://shekel.test:8443", "shekel.test"),
    ("http://localhost", "localhost"),
    ("http://localhost:5000", "localhost"),
])
def test_an_origin_as_a_browser_writes_it_gives_its_host(origin, host):
    """The relying party id is the host, never the port."""
    assert relying_party_id(origin) == host


@pytest.mark.parametrize("origin", [
    "https://shekel.test/",        # a trailing slash
    "https://shekel.test/login",   # a path
    "https://shekel.test?x=1",     # a query
    "https://Shekel.test",         # upper case
    "https://shekel.test:443",     # https's own port, which a browser leaves out
    "http://localhost:80",         # http's own port
    "http://shekel.test",          # insecure, and not localhost
    "https://user@shekel.test",    # a user name
    "https://shekel.test:port",    # a port that is not a number
    "shekel.test",                 # no scheme
    "https://bücher.example",      # a browser writes it as xn--bcher-kva.example
    "https://[abc",                # a bracket that holds no address
    "",
])
def test_a_form_no_browser_writes_is_refused_by_name(origin):
    """The message names the setting and the value."""
    with pytest.raises(ValueError, match="PASSKEY_ORIGIN must be an origin") as caught:
        relying_party_id(origin)
    assert repr(origin) in str(caught.value)


def test_the_suite_signs_for_its_own_pinned_origin():
    """The suite's configuration pins the origin the software authenticator signs for."""
    origin = configuration("testing")["PASSKEY_ORIGIN"]
    assert origin == "https://shekel.test"
    assert relying_party_id(origin) == "shekel.test"


def test_host_flask_run_defaults_to_the_address_it_serves(monkeypatch):
    """With no PASSKEY_ORIGIN in the environment, development names http://localhost:5000."""
    monkeypatch.delenv("PASSKEY_ORIGIN", raising=False)
    assert configuration("development")["PASSKEY_ORIGIN"] == "http://localhost:5000"


def test_the_environment_names_the_origin_for_dev_and_production(monkeypatch):
    """An origin in the environment is development's and production's; the suite keeps its own."""
    production_environment(monkeypatch, PASSKEY_ORIGIN="https://budget.example.com")
    named = {
        name: configuration(name)["PASSKEY_ORIGIN"]
        for name in ("development", "production", "testing")
    }
    assert named == {
        "development": "https://budget.example.com",
        "production": "https://budget.example.com",
        "testing": "https://shekel.test",
    }

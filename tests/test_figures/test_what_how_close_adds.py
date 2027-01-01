"""What step#7101's module says the How close page and Settings say, against the pages themselves.

Graded as the runner asks it (:mod:`tests.figures.expect`), for an owner with nothing written down
yet, as every owner is on the night of the release.
"""

import json
from decimal import Decimal

import pytest

from app.extensions import db
from tests._kept_forecasts import settings_of
from tests.figures.names import figures_text
from tests.figures.page import parsed
from tests.figures.pages import amounts_on
from tests.test_figures._expecting import MODULES, expect

_MODULE = MODULES / "a_finished_paycheck_says_how_close_it_came.py"
_AFTER = {
    "page/analytics/how-close": "/analytics/how-close",
    "page/settings": "/settings",
    "page/settings/general": "/settings?section=general",
}


def _say(client, address):
    """The amounts the page at *address* says, as the reader writes them."""
    page = client.get(address, headers={"HX-Request": "true"}).get_data(as_text=True)
    return figures_text(amounts_on(parsed(page))) or "no amount"


@pytest.mark.usefixtures("seed_periods_today")
@pytest.mark.parametrize(("rate", "before", "after"), [
    # The one amount the section said is the inflation rate, which has a point and may be unset.
    (Decimal("0.0300"), "3.00", "3.00, 250.00"),
    (None, "no amount", "250.00"),
])
def test_settings_says_what_close_means_last(request, tmp_path, rate, before, after):
    """And How close, with no forecast to compare a paycheck with, holds no amount."""
    settings_of(request.getfixturevalue("seed_user")).default_inflation_rate = rate
    db.session.commit()
    figures = {"page/settings": before, "page/settings/general": before, "page/debt": "12.00"}

    done, written = expect(tmp_path, _MODULE.read_text(encoding="utf-8"), figures)

    assert done.returncode == 0, done.stderr
    expected = json.loads(written.read_text(encoding="utf-8"))
    assert expected == {
        "page/analytics/how-close": "no amount", "page/settings": after,
        "page/settings/general": after, "page/debt": "12.00",
    }
    client = request.getfixturevalue("auth_client")
    assert {name: _say(client, address) for name, address in _AFTER.items()} == {
        name: expected[name] for name in _AFTER
    }

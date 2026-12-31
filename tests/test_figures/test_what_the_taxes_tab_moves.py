"""What step#7648's module says the Taxes tab and the form that counts the refunds say.

Graded as the runner asks it (:mod:`tests.figures.expect`), on a made-up filer whose figures
``tests/_tax_returns.py`` works by hand, and then against the pages themselves.  The version
before said the two returns added together first, which each case works out here.
"""

import json
from datetime import date

from tests._held_clock import signed_in_on
from tests._tax_returns import years_of_pay
from tests.figures.names import figures_text
from tests.figures.page import parsed
from tests.figures.pages import amounts_on
from tests.test_figures._expecting import MODULES, amounts, expect

_MODULE = MODULES / "the_taxes_tab_leads_with_each_refund.py"
_THE_TAB = "page/analytics/taxes"
_THE_FORM = f"{_THE_TAB}/refunds"

#: 2026's federal and state refund, $130.06 and $611.85, and the two added.
_IN_2026, _TOGETHER_2026 = "130.06, 611.85", "741.91"
#: 2027's: $37.84 owed on the federal and $522.75 back from the state, so 522.75 - 37.84.
_IN_2027, _TOGETHER_2027 = "37.84, 522.75", "484.91"


def _says(client, path, **query):
    """Every amount the page at *path* says, as the reader has it."""
    response = client.get(path, headers={"HX-Request": "true"}, query_string=query)
    assert response.status_code == 200
    return figures_text(amounts_on(parsed(response.get_data(as_text=True)))) or "no amount"


def _becomes(tmp_path, before):
    """What the module says *before* becomes."""
    done, written = expect(tmp_path, _MODULE.read_text(encoding="utf-8"), before)
    assert done.returncode == 0, done.stderr
    return json.loads(written.read_text(encoding="utf-8"))


def test_each_year_leads_with_its_two_and_the_form_says_the_next(
    auth_client, seed_user, tmp_path,
):
    """On Nov 20, 2026 both refunds next to come are 2026's.  2027 owes on the federal alone."""
    years_of_pay(seed_user, saved=40)

    with signed_in_on(auth_client, date(2026, 11, 20)):
        now = {
            _THE_TAB: _says(auth_client, "/analytics/taxes"),
            f"{_THE_TAB}/year-2026": _says(auth_client, "/analytics/taxes", year=2026),
            f"{_THE_TAB}/year-2027": _says(auth_client, "/analytics/taxes", year=2027),
            _THE_FORM: _says(auth_client, "/analytics/taxes/refunds"),
        }
        assert now[f"{_THE_TAB}/year-2026"].startswith(f"{_IN_2026}, ")
        assert now[f"{_THE_TAB}/year-2027"].startswith(f"{_IN_2027}, ")
        assert now[_THE_FORM] == _IN_2026
        others = {f"{_THE_TAB}/opens-on": "year-2026", "balance/1/x": "610.00"}
        before = {
            _THE_TAB: amounts(_TOGETHER_2026, now[_THE_TAB]),
            f"{_THE_TAB}/year-2026": amounts(_TOGETHER_2026, now[f"{_THE_TAB}/year-2026"]),
            f"{_THE_TAB}/year-2027": amounts(_TOGETHER_2027, now[f"{_THE_TAB}/year-2027"]),
            **others,
        }

        assert _becomes(tmp_path, before) == {**now, **others}


def test_between_the_two_days_the_state_alone_is_last_years(auth_client, seed_user, tmp_path):
    """On Mar 16, 2027 federal is 2027's, $37.84 owed, and the state is 2026's, $611.85."""
    years_of_pay(seed_user, saved=40)

    with signed_in_on(auth_client, date(2027, 3, 16)):
        assert _says(auth_client, "/analytics/taxes/refunds") == "37.84, 611.85"
        assert _becomes(tmp_path, {
            f"{_THE_TAB}/year-2026": amounts(_TOGETHER_2026, _IN_2026),
            f"{_THE_TAB}/year-2027": amounts(_TOGETHER_2027, _IN_2027),
        })[_THE_FORM] == "37.84, 611.85"


def test_a_year_that_cannot_be_worked_out_says_what_it_did(auth_client, seed_user, tmp_path):
    """Its page may say a pay stub's own figures, and no two of them are its refunds."""
    years_of_pay(seed_user, saved=40)
    before = {
        f"{_THE_TAB}/year-2026": "9000.00, 700.00, 300.00, 5.00", _THE_TAB: "no amount",
    }

    with signed_in_on(auth_client, date(2026, 11, 20)):
        assert _becomes(tmp_path, before) == {**before, _THE_FORM: "no amount"}

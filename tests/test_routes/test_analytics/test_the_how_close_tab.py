"""The How close tab: a finished paycheck beside what Shekel had shown for it (step#7101).

What a paycheck came to, and why, is worked out in ``test_forecast_comparison.py``, and which
paychecks have an answer in ``test_how_close_report.py``.  These read what the page says of it.

**The world**, on ``seed_periods``: biweekly paychecks from 2026-01-02, ending January 15 and 29,
February 12 and 26, March 12 and 26, on to May 21, and it is March 20 (this package's conftest).
Checking opened with $1,000.00.  Streaming is $100.00 on the 10th of each month from February.  A
forecast is written January 17; $300.00 of repairs is planned for March 1; another is written
February 14.  So for March 12 Shekel showed 1,000 - 100 - 100 = $800.00, and then $500.00.

Then February's Streaming was put in as paid on the 10th for $104.00, the repairs cost $340.00,
and March's Streaming was paid the 16th, after the paycheck.  It came to 1,000 - 104 - 340 =
$556.00.
"""

import json
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.enums import CardItemKindEnum, ItemlessMoneyEnum, StatusEnum
from app.extensions import db
from app.routes._how_close_view import _ITEMLESS_NAMES
from tests._card_charges import groceries_envelope, post_charge, swipe_card, visa_at_29_owing_800
from tests._card_items import charged_under
from tests._card_payments import one_off_payment, settle_payment
from tests._card_terms import a_visa
from tests._events import paid
from tests._grid_reads import by_id
from tests._kept_forecasts import settings_of, write_down
from tests._recurring_items import monthly_bill, row_answering
from tests._statement_rows import an_import
from tests._test_helpers import add_txn, freeze_today
from tests.figures.page import parsed
from tests.test_routes.test_analytics._helpers import _shell_autoload_target

_URL = "/analytics/how-close"
_JAN_17 = date(2026, 1, 17)
_FEB_10 = date(2026, 2, 10)
_FEB_14 = date(2026, 2, 14)
_MAR_1 = date(2026, 3, 1)


def _asked(client, query="", status=200):
    """The tab for *query* as htmx asks for it, its text."""
    db.session.commit()
    answer = client.get(f"{_URL}{query}", headers={"HX-Request": "true"})
    assert answer.status_code == status
    return answer.get_data(as_text=True)


def _tab(client, query=""):
    """:func:`_asked`, as a tree."""
    return parsed(_asked(client, query))


def _said(tab, css_class):
    """The text of each element of *tab* with *css_class*."""
    return [one.text() for one in tab.inside(css_class)]


def _drawn(tab, canvas):
    """The series the chart on *canvas* is drawn from."""
    return json.loads(dict(by_id(tab))[canvas].attributes["data-chart"])


def _links(tab):
    """The address of each arrow, the one back first."""
    return [
        one.attributes["hx-get"] for one in tab.inside("btn-outline-secondary")
        if "disabled" not in one.attributes
    ]


@pytest.fixture(name="march")
def _march(request, seed_user):
    """The module docstring's world; the paycheck of February 27 to March 12."""
    paycheck = request.getfixturevalue("seed_periods")[4]
    streaming = monthly_bill(seed_user, seed_user["account"], _FEB_10)
    write_down(seed_user, _JAN_17)
    repairs = add_txn(db.session, seed_user, paycheck, "Repairs", "300.00", due_date=_MAR_1)
    write_down(seed_user, _FEB_14)
    paid(row_answering(streaming, _FEB_10), on=_FEB_10, amount=Decimal("104.00"))
    paid(repairs, on=_MAR_1, amount=Decimal("340.00"))
    paid(row_answering(streaming, date(2026, 3, 10)), on=date(2026, 3, 16))
    db.session.commit()
    return paycheck


class TestAFinishedPaycheck:
    """Shown, came to, whether that is close, and what made the difference."""

    @pytest.mark.usefixtures("march")
    def test_how_far_off_it_was_and_whether_that_is_close(self, auth_client):
        """556 - 800 = $244.00 lower; with the $100.00 paid 6 days late set aside, $344.00."""
        tab = _tab(auth_client)

        assert _said(tab, "analytics-picker-label") == ["Feb 27 - Mar 12"]
        assert _said(tab, "nw-hero") == [
            "Checking came out $244.00 lower than Shekel showed 54 days before",
        ]
        assert _said(tab, "pulse-chip") == [
            "Shekel showed $800.00 on Jan 17, for Mar 12",
            "It came to $556.00 on Mar 12",
            "Close? Not close $344.00 lower with timing set aside · within $250",
        ]

    @pytest.mark.usefixtures("march")
    def test_what_made_the_difference_by_reason_the_largest_first(self, auth_client):
        """Repairs were in no plan on January 17: -340.00 + 100.00 - 4.00 = -$244.00."""
        tab = _tab(auth_client)

        assert _said(tab, "spend-group__head") == [
            "Added since Jan 17 Repairs -$340.00",
            "Came late Streaming +$100.00",
            "More or less than planned Streaming -$4.00",
        ]
        assert _said(tab, "hc-about") == ["planned by Mar 12, came after or not yet"]
        assert _said(tab, "hc-row--item") == [
            "Repairs -$340.00",
            "Streaming +$100.00",
            "Streaming planned $100.00, came to $104.00 -$4.00",
        ]
        assert _said(tab, "hc-total") == ["Difference -$244.00"]
        # Each is out of the largest, on its amount's side, which is half the track: 100 / 340 is
        # 29.41%, so 14.705, and 4 / 340 is 1.18%, so 0.59.
        assert [
            (fill.classes & {"hc-fill--up", "hc-fill--down"}, fill.attributes["data-progress-pct"])
            for fill in tab.inside("hc-fill")
        ] == [
            ({"hc-fill--down"}, "50.0"), ({"hc-fill--up"}, "14.705"), ({"hc-fill--down"}, "0.59"),
        ]

    @pytest.mark.usefixtures("march")
    def test_compared_with_a_nearer_forecast(self, auth_client):
        """February 14 showed $500.00: $56.00 higher, and $44.00 lower without the late $100.00."""
        tab = _tab(auth_client, "?at=0")

        assert _said(tab, "nw-hero") == [
            "Checking came out $56.00 higher than Shekel showed 26 days before",
        ]
        assert _said(tab, "hc-close") == [
            "Close? Close $44.00 lower with timing set aside · within $250",
        ]
        assert _said(tab, "spend-group__head") == [
            "Came late Streaming +$100.00",
            "More or less than planned Repairs, Streaming -$44.00",
        ]

    def test_as_shown_to_the_cent(self, auth_client, march, seed_periods):
        """The paycheck through January 29: $1,000.00 shown and $1,000.00 came."""
        assert march.id != seed_periods[1].id

        tab = _tab(auth_client, f"?period_id={seed_periods[1].id}")

        assert _said(tab, "nw-hero") == [
            "Checking came out $0.00 away from what Shekel showed 12 days before",
        ]
        assert _said(tab, "hc-close") == [
            "Close? Close Exactly as shown with timing set aside · within $250",
        ]
        assert _said(tab, "card-body") == [
            "Everything came as it was planned. Difference $0.00",
        ]

    @pytest.mark.usefixtures("march")
    def test_the_owners_settings_are_named(self, auth_client, seed_user):
        """$349.50 and 1 day: the $344.00 is within it, and 6 days late is no longer timing."""
        settings_of(seed_user).close_within_amount = Decimal("349.50")
        settings_of(seed_user).early_late_days = 1

        tab = _tab(auth_client)

        assert _said(tab, "hc-close") == [
            "Close? Close $244.00 lower with timing set aside · within $349.50",
        ]
        assert _said(tab, "hc-legend") == [
            "timing: early or late by up to 1 day, or still owed on a card everything else",
        ]
        assert [link.attributes["href"] for link in tab.inside("text-accent")] == [
            "/settings?section=general#close_within_amount",
        ]

    @pytest.mark.usefixtures("march")
    def test_it_can_still_change_until_the_banks_files_reach_its_end(self, auth_client, seed_user):
        """A file through March 10 leaves two days unseen, and one through the 12th none."""
        an_import(seed_user, declared=(date(2026, 1, 1), date(2026, 3, 10)))
        page = _asked(auth_client)
        assert "Your bank files reach Mar 10, so this can still change." in page
        assert "Checking came out, so far" in page
        assert "Came to $556.00, so far" in page

        an_import(seed_user, declared=(date(2026, 3, 1), date(2026, 3, 12)))
        page = _asked(auth_client)
        assert "bank files" not in page
        assert "so far" not in page


@pytest.mark.usefixtures("seed_periods")
class TestTheReasonsWords:
    """What each line of What made the difference is called, and how a long one is cut short."""

    def _bought_since(self, seed_user, seed_periods, count):
        """*count* things nobody planned, $1.00, $2.00 and so on, each a dollar more."""
        write_down(seed_user, _JAN_17)
        for dollars in range(1, count + 1):
            add_txn(
                db.session, seed_user, seed_periods[4], f"Thing {dollars}", f"{dollars}.00",
                status_enum=StatusEnum.DONE, due_date=_MAR_1, settled_on=_MAR_1,
            )

    def test_six_are_listed_and_the_rest_folded_away(self, auth_client, seed_user, seed_periods):
        """Of eight, $8.00 down to $3.00 are listed and $2.00 and $1.00 are behind a press."""
        self._bought_since(seed_user, seed_periods, 8)

        tab = _tab(auth_client)

        assert _said(tab, "spend-group__head") == [
            "Added since Jan 17 Thing 8, Thing 7 and 6 more -$36.00",
        ]
        smaller = dict(by_id(tab))["how-close-smaller-1"]
        assert _said(smaller, "hc-row--item") == ["Thing 2 -$2.00", "Thing 1 -$1.00"]
        assert _said(tab, "hc-more__show") == ["Show 2 smaller ones, -$3.00 together"]

    def test_one_left_over_is_listed(self, auth_client, seed_user, seed_periods):
        """A press that shows one more takes the room the one would."""
        self._bought_since(seed_user, seed_periods, 7)

        tab = _tab(auth_client)

        assert len(_said(tab, "hc-row--item")) == 7
        assert "smaller ones" not in tab.text()

    def test_three_names_are_all_said(self, auth_client, seed_user, seed_periods):
        """Two and "1 more" would take the room of the third."""
        self._bought_since(seed_user, seed_periods, 3)

        assert _said(_tab(auth_client), "spend-group__head") == [
            "Added since Jan 17 Thing 3, Thing 2, Thing 1 -$6.00",
        ]

    def test_more_owed_on_a_card_is_not_paid_yet(self, auth_client, seed_user, seed_periods):
        """$80.00 of groceries, planned from checking, went on the Visa."""
        card = a_visa(seed_user)
        groceries = groceries_envelope(seed_user, seed_periods[1], "80.00")
        write_down(seed_user, _JAN_17)
        swipe_card(seed_user, groceries, card, "80.00", date(2026, 1, 21))
        paid(groceries)

        tab = _tab(auth_client)

        assert _said(tab, "hc-row") == [
            "Owed on Visa more than shown, which Checking has not paid +$80.00",
        ]
        assert _said(tab, "hc-close") == [
            "Close? Close Exactly as shown with timing set aside · within $250",
        ]

    def test_less_owed_on_a_card_says_no_more_than_that(
        self, auth_client, seed_user, seed_periods,
    ):
        """$60.00 nobody planned was paid to a Visa owed $800.00.

        Less would be owed too had $60.00 less been bought on it, with nothing out of checking.
        """
        card = a_visa(seed_user)
        post_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
        write_down(seed_user, _JAN_17)
        on = date(2026, 1, 25)
        settle_payment(one_off_payment(seed_user, card, seed_periods[1], "60.00", on), on)

        assert _said(_tab(auth_client), "hc-row") == [
            "Owed on Visa less than shown -$60.00",
        ]

    def test_a_card_owed_what_was_shown_has_no_line(self, auth_client, seed_user):
        """A Visa nobody used."""
        a_visa(seed_user)
        write_down(seed_user, _JAN_17)

        assert _said(_tab(auth_client), "card-body") == [
            "Everything came as it was planned. Difference $0.00",
        ]

    def test_money_no_item_holds_is_named(self, auth_client, seed_user, seed_periods):
        """$19.94 of interest was worked out for the card's February 5 close; $20.15 charged."""
        card, closed_on = visa_at_29_owing_800(seed_user, seed_periods), date(2026, 2, 5)
        write_down(seed_user, date(2026, 1, 31))
        charged_under(
            seed_user, seed_periods, card, CardItemKindEnum.INTEREST,
            ("20.15", closed_on, closed_on),
        )

        tab = _tab(auth_client, f"?period_id={seed_periods[2].id}")

        assert _said(tab, "hc-row--item") == [
            "Card interest planned $19.94, came to $20.15 -$0.21",
        ]

    def test_every_kind_of_such_money_has_a_name(self):
        """One added to the enum is named here too, or the tab would fail on it."""
        assert set(_ITEMLESS_NAMES) == set(ItemlessMoneyEnum)


@pytest.fixture(name="in_may")
def _in_may(monkeypatch):
    """May 20, before anyone signs in."""
    freeze_today(monkeypatch, date(2026, 5, 20))


@pytest.mark.usefixtures("in_may")
@pytest.mark.parametrize(("kept_on", "ends", "said"), [
    # Three months before April 23 is January 23, and April 9 is 18 + 31 + 9 = 58 days after
    # February 10.
    (_JAN_17, date(2026, 4, 23), "3 months before"),
    (date(2026, 1, 23), date(2026, 4, 23), "3 months before"),
    (date(2026, 1, 24), date(2026, 4, 23), "2 months before"),
    (date(2026, 2, 9), date(2026, 4, 9), "2 months before"),
    (_FEB_10, date(2026, 4, 9), "58 days before"),
    (date(2026, 3, 11), date(2026, 3, 12), "1 day before"),
])
def test_how_long_before_is_in_months_from_two_and_in_days_under(request, kept_on, ends, said):
    """How long before the paycheck's last day the forecast was written, as he would say it."""
    [paycheck] = [
        period for period in request.getfixturevalue("seed_periods")
        if period.start_date == ends - timedelta(days=13)
    ]
    write_down(request.getfixturevalue("seed_user"), kept_on)

    tab = _tab(request.getfixturevalue("auth_client"), f"?period_id={paycheck.id}")

    assert _said(tab, "nw-hero__cap") == [f"away from what Shekel showed {said}"]


class TestTheSlider:
    """Every forecast written for the paycheck, and which one it is compared with."""

    def test_the_line_and_the_slider_have_one_place_for_each(self, auth_client, march):
        """Two were written: the slider's left end is the older, one back from the newest."""
        tab = _tab(auth_client)

        slider = dict(by_id(tab))["how-close-when"].attributes
        assert (slider["min"], slider["max"], slider["value"]) == ("-1", "0", "-1")
        assert slider["hx-get"] == f"{_URL}?period_id={march.id}"
        assert slider["name"] == "at"
        assert _said(tab, "hc-said") == ["Jan 17, 54 days before: $800.00"]
        assert slider["aria-valuetext"] == "Jan 17, 54 days before: $800.00"
        assert _drawn(tab, "how-close-line") == {
            "days": ["Jan 17", "Feb 14"],
            "shown": [800.0, 500.0],
            "came_to": 556.0,
            "came_to_said": "came to $556.00",
            "said": ["Jan 17, 54 days before: $800.00", "Feb 14, 26 days before: $500.00"],
        }

    @pytest.mark.usefixtures("march")
    @pytest.mark.parametrize(("at", "value", "said"), [
        ("0", "0", "Feb 14, 26 days before: $500.00"),
        ("-1", "-1", "Jan 17, 54 days before: $800.00"),
        # Further back than any was written is the oldest, and there is none after the newest.
        ("-9", "-1", "Jan 17, 54 days before: $800.00"),
        ("5", "0", "Feb 14, 26 days before: $500.00"),
        # What is no number is not asked, so it is where the slider starts.
        ("soon", "-1", "Jan 17, 54 days before: $800.00"),
    ])
    def test_it_stands_on_the_one_compared_with(self, auth_client, at, value, said):
        """The slider's own value, counted from the newest."""
        tab = _tab(auth_client, f"?at={at}")

        assert dict(by_id(tab))["how-close-when"].attributes["value"] == value
        assert _said(tab, "hc-said") == [said]

    @pytest.mark.usefixtures("march")
    def test_one_forecast_has_no_slider(self, auth_client, seed_periods):
        """Only January 17's was written before the paycheck through February 12 ended."""
        tab = _tab(auth_client, f"?period_id={seed_periods[2].id}")

        assert _said(tab, "nw-hero__cap") == ["than Shekel showed 26 days before"]
        assert {"how-close-when", "how-close-line"}.isdisjoint(dict(by_id(tab)))
        assert "how-close-beside" in dict(by_id(tab))


class TestThePaychecksAroundIt:
    """The bars, and the arrows from one to the next."""

    def test_each_bar_is_one_finished_paycheck(self, auth_client, march, seed_periods):
        """Streaming cost $4.00 over in February, so two paychecks are $4.00 under."""
        bars = _drawn(_tab(auth_client), "how-close-beside")

        assert bars["days"] == ["Jan 29", "Feb 12", "Feb 26", "Mar 12"]
        assert bars["off"] == ["$0", "-$4", "-$4", "-$244"]
        assert bars["apart"] == [0.0, -4.0, -4.0, -344.0]
        assert bars["timing"] == [0.0, 0.0, 0.0, 100.0]
        assert bars["is_close"] == [True, True, True, False]
        assert bars["period_ids"] == [period.id for period in seed_periods[1:5]]
        assert bars["period_ids"][bars["chosen"]] == march.id
        assert bars["titles"][3] == "Feb 27 - Mar 12"
        assert bars["said"][3] == [
            "Shown $800.00, 54 days before", "Came to $556.00", "$244.00 lower",
            "$344.00 lower with timing set aside",
        ]

    @pytest.mark.usefixtures("march")
    def test_the_bars_move_with_the_slider(self, auth_client):
        """By its newest forecast: February 14's for the last two, January 17's for the others."""
        tab = _tab(auth_client, "?at=0")
        bars = _drawn(tab, "how-close-beside")

        assert [said[0] for said in bars["said"]] == [
            "Shown $1,000.00, 12 days before", "Shown $900.00, 26 days before",
            "Shown $900.00, 12 days before", "Shown $500.00, 26 days before",
        ]
        assert "each compared the same time before it, or as near as there is" in tab.text()
        assert dict(by_id(tab))["how-close-beside"].attributes["data-nav-url"] == f"{_URL}?at=0"

    @pytest.mark.usefixtures("march")
    def test_the_arrows_go_to_the_next_with_an_answer(self, auth_client, seed_periods):
        """And stop at the first and the last; the slider's place goes with them."""
        def address(period, at=""):
            return f"{_URL}?period_id={seed_periods[period].id}{at}"

        assert _links(_tab(auth_client)) == [address(3)]
        assert _links(_tab(auth_client, f"?period_id={seed_periods[2].id}&at=-1")) == [
            address(1, "&at=-1"), address(3, "&at=-1"),
        ]
        assert _links(_tab(auth_client, f"?period_id={seed_periods[1].id}")) == [address(2)]

    @pytest.mark.usefixtures("march")
    def test_the_address_follows_what_is_shown(self, auth_client):
        """One wrapper puts each load in the address in place of the last."""
        assert _asked(auth_client).count('hx-replace-url="true"') == 1


class TestAPaycheckWithNoAnswer:
    """The one that ended before the first forecast, one not over, and one not the owner's."""

    def test_it_is_not_found(self, auth_client, march, seed_periods, seed_second_periods):
        """Each beside one that is, so the address is known to be the tab's."""
        _asked(auth_client, f"?period_id={march.id}")

        for period_id in (
            seed_periods[0].id, seed_periods[5].id, seed_second_periods[4].id, 999999,
        ):
            _asked(auth_client, f"?period_id={period_id}", status=404)

    @pytest.mark.usefixtures("march")
    def test_another_owner_sees_nothing_of_it(self, second_auth_client):
        """No forecast is written for them."""
        assert "Nothing is written down yet." in _asked(second_auth_client)


class TestBeforeTheFirstAnswer:
    """The past is not rebuilt, so the tab waits for a paycheck to end."""

    @pytest.mark.usefixtures("seed_periods")
    def test_nothing_is_written_down_yet(self, auth_client):
        """It says when that happens."""
        page = _asked(auth_client)

        assert "Nothing is written down yet." in page
        assert "The night after each payday" in page
        assert "how-close-beside" not in page

    @pytest.mark.usefixtures("seed_periods")
    def test_a_first_one_waits_for_its_paycheck_to_end(self, auth_client, seed_user):
        """Written March 14; that paycheck ends the 26th."""
        write_down(seed_user, date(2026, 3, 14))

        page = _asked(auth_client)

        assert "Shekel wrote down your balances on Mar 14." in page
        assert "When this paycheck ends, on Mar 26, you'll see here how close it came." in page

    def test_an_owner_with_no_paychecks_yet(self, auth_client):
        """A new owner opens it before setting a payday."""
        assert "Nothing is written down yet." in _asked(auth_client)


class TestOpenedByItsAddress:
    """Budget's link, a reload and a bookmark ask for the whole page."""

    def _shell(self, client, query=""):
        """The whole page at the tab's address."""
        answer = client.get(f"{_URL}{query}")
        assert answer.status_code == 200
        return answer.get_data(as_text=True)

    def test_the_page_asks_the_tab_for_the_same(self, auth_client, march):
        """The paycheck and the forecast the address names, on the tab's own pill."""
        page = self._shell(auth_client, f"?period_id={march.id}&at=-1")

        assert _shell_autoload_target(page) == f"{_URL}?period_id={march.id}&amp;at=-1"
        [active] = [
            pill for pill in parsed(page).inside("nav-link")
            if "active" in pill.classes and "hx-get" in pill.attributes
        ]
        # Pressing the pill starts again.
        assert (active.text(), active.attributes["hx-get"]) == ("How close", _URL)

    def test_a_bare_address_asks_for_the_last_one(self, auth_client):
        """Nothing named, nothing passed on."""
        assert _shell_autoload_target(self._shell(auth_client)) == _URL

    def test_another_owners_paycheck_is_not_found(self, auth_client, march, seed_second_periods):
        """Before any page is drawn for it."""
        self._shell(auth_client, f"?period_id={march.id}")

        answer = auth_client.get(f"{_URL}?period_id={seed_second_periods[4].id}")

        assert answer.status_code == 404

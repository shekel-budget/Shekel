"""The Taxes tab leads with each return's figure and offers to count the refunds (step#7648).

Laid out as Josh picked it (ruling#7781): the federal and the state figure, each with what the
plan holds for it under it, or what came of it beside what Shekel had estimated, and the button
that counts the refunds in checking, its form opening in its place.

``tests/_tax_returns.py`` works out the filer's figures by hand.  **Today is held at
2026-11-20** but where a case says another, before the sign-in; forty saved paychecks end on
2027-07-15, so 2026's refunds have saved rows and 2027's are past them.
"""

import re
from datetime import date
from decimal import Decimal
from html import unescape

import pytest

from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.transaction_template import TransactionTemplate
from app.services.amount_ownership import state_own_amount
from app.services.tax_return_items import live_items
from app.utils.error_fragments import DESIGNED_FRAGMENT_HEADER
from tests._events import payment_of, shown
from tests._statement_forms import form_fields
from tests._tax_returns import (
    FEDERAL,
    STATE,
    record,
    row_of,
    tax_return_item,
    the_four,
    year_end_stub,
    years_of_pay,
)
from tests._test_helpers import freeze_today, make_tax_profile, rebuild_calendar

_REFUND = TxnTypeEnum.INCOME
_OWED = TxnTypeEnum.EXPENSE
_BEFORE = date(2026, 11, 20)
_AFTER = date(2027, 4, 20)

_HTMX = {"HX-Request": "true"}
_TAB = "/analytics/taxes?year={}"
_REFUNDS = "/analytics/taxes/refunds?year={}"
_BUTTON = "Count my refunds in Checking"


@pytest.fixture(name="job", params=[_BEFORE])
def _job(monkeypatch, request, seed_user):
    """The filer's job, on the day the case is: its param."""
    freeze_today(monkeypatch, request.param)
    return years_of_pay(seed_user, saved=40)


@pytest.fixture(name="browser")
def _browser(job, auth_client):
    """The filer's browser, signed in on that day."""
    assert job.is_active
    return auth_client


@pytest.fixture(name="items")
def _items(browser, seed_user):
    """The four items, in the plan of the filer with the browser."""
    assert browser
    return the_four(seed_user)


def _text(html):
    """*html*'s words, one space apart.  A tag ends past its quoted attributes, ``>`` or not."""
    words = re.sub(r"""<(?:"[^"]*"|'[^']*'|[^>"'])+>""", " ", html)
    return " ".join(unescape(words).split()).replace(" ,", ",")


def _tab(client, year=2026):
    """The tab on *year*, as the page asks for it."""
    response = client.get(_TAB.format(year), headers=_HTMX)
    assert response.status_code == 200
    return response.data.decode()


def _form(client, year=2026, **days):
    """The form, or the same form asked for with a day changed."""
    response = client.get(
        "/analytics/taxes/refunds", headers=_HTMX, query_string={"year": year, **days},
    )
    assert response.status_code == 200
    return response.data.decode()


def _boxes(html, year=2026):
    """What the form in *html* would send, but for its token."""
    fields = dict(form_fields(html, _REFUNDS.format(year), attribute="hx-post"))
    assert fields.pop("csrf_token")
    return fields


def _count(client, year=2026, **typed):
    """Press the form's own button, with *typed* in its boxes."""
    sent = {**_boxes(_form(client, year), year), **typed}
    return client.post(_REFUNDS.format(year), data=sent, headers=_HTMX)


def _live(owner):
    """The owner's tax return items that repeat, read again."""
    db.session.expire_all()
    return live_items(owner["user"].id)


class TestTheTwoFigures:
    """They lead, each with its own story under it."""

    def test_nothing_counted_is_each_figure_and_the_button(self, browser):
        """No line under either, and one button for both."""
        text = _text(_tab(browser))

        assert (
            "Federal refund, estimated $130.06 NC state refund, estimated $611.85 "
            f"{_BUTTON} Effective rate"
        ) in text
        assert "In your plan" not in text

    def test_counted_each_says_its_day_with_a_way_to_change_it(self, browser, items):
        """The link is that item's own form, and nothing is offered any more."""
        html = _tab(browser)

        assert (
            "Federal refund, estimated $130.06 In your plan, Mar 15, 2027 Change "
            "NC state refund, estimated $611.85 In your plan, Mar 15, 2027 Change "
            "Effective rate"
        ) in _text(html)
        assert re.findall(r'href="/templates/(\d+)/edit"', html) == [
            str(items[kind, _REFUND].id) for kind in (FEDERAL, STATE)
        ]

    def test_a_year_owed_is_in_the_plan_as_a_bill(self, browser, items):
        """2027's federal: $37.84, on April 15, 2028."""
        assert items
        assert (
            "Federal tax owed, estimated $37.84 In your plan as a bill, Apr 15, 2028 Change "
            "NC state refund, estimated $522.75 In your plan, Mar 15, 2028 Change"
        ) in _text(_tab(browser, 2027))

    def test_a_figure_typed_over_is_said_beside_the_day(self, browser, items):
        """Shekel's own stays the large one."""
        state_own_amount(row_of(items[FEDERAL, _REFUND]), Decimal("95.00"))
        db.session.commit()

        assert (
            "Federal refund, estimated $130.06 In your plan as $95.00, Mar 15, 2027 Change"
        ) in _text(_tab(browser))

    def test_tax_owed_whose_bill_is_not_there_is_said_to_be_left_out(self, browser, seed_user):
        """The refund's item alone, on a year that asks $37.84: the plan holds none of that."""
        tax_return_item(seed_user, FEDERAL, date(2027, 3, 15))
        html = _tab(browser, 2027)

        assert (
            "Federal tax owed, estimated $37.84 Your plan leaves this out: its tax bill isn't "
            "on your Recurring page . NC state refund"
        ) in _text(html)
        assert '<a href="/templates">Recurring page</a>' in html
        assert "leaves this out" not in _text(_tab(browser, 2026))


@pytest.mark.parametrize("job", [_AFTER], indirect=True)
class TestWhatCameBesideTheEstimate:
    """How close it was, for each return and each year."""

    @pytest.mark.parametrize("amount, how_close", [
        ("125.00", "$130.06, $5.06 too much"),
        ("140.00", "$130.06, $9.94 too little"),
        ("130.06", "$130.06, exactly right"),
    ])
    def test_a_refund(self, browser, items, amount, how_close):
        """What came is the large figure, and the other return's story is its own."""
        record(row_of(items[FEDERAL, _REFUND]), amount, date(2027, 3, 17))

        assert (
            f"Federal refund, received ${amount} Came Mar 17, 2027 "
            f"Shekel estimated {how_close} "
            "NC state refund, estimated $611.85 In your plan, Mar 15, 2027 Change"
        ) in _text(_tab(browser))

    @pytest.mark.parametrize("amount, how_close", [
        ("50.00", "$20.00, $30.00 too little"), ("15.00", "$20.00, $5.00 too much"),
    ])
    def test_tax_paid(self, browser, items, job, amount, how_close):
        """The stub made 2026 $20.00 owed."""
        year_end_stub(job, "8100.00")
        record(row_of(items[FEDERAL, _OWED]), amount, date(2027, 4, 15))

        assert (
            f"Federal tax, paid ${amount} Paid Apr 15, 2027 Shekel estimated {how_close} NC"
        ) in _text(_tab(browser))

    def test_the_other_way_than_expected_the_estimate_says_which(self, browser, items, job):
        """$20.00 owed expected and $5.00 came; $611.85 back expected and $8.00 paid."""
        year_end_stub(job, "8100.00")
        record(row_of(items[FEDERAL, _REFUND]), "5.00", date(2027, 3, 17))
        record(row_of(items[STATE, _OWED]), "8.00", date(2027, 4, 15))

        assert (
            "Federal refund, received $5.00 Came Mar 17, 2027 "
            "Shekel estimated $20.00 owed, $25.00 too little "
            "NC state tax, paid $8.00 Paid Apr 15, 2027 "
            "Shekel estimated a $611.85 refund, $619.85 too much"
        ) in _text(_tab(browser))

    def test_one_the_bank_posted_later_says_the_day_it_came(self, browser, items):
        """He said March 17, and its line is two days later."""
        refund = row_of(items[FEDERAL, _REFUND])
        record(refund, "125.00", date(2027, 3, 17))
        shown(payment_of(refund), Decimal("125.00"), date(2027, 3, 19))
        db.session.commit()

        assert "Federal refund, received $125.00 Came Mar 17, 2027 " in _text(_tab(browser))

    def test_two_records_are_each_listed_under_their_sum(self, browser, items):
        """$125.00 came and $20.00 was paid back."""
        record(row_of(items[FEDERAL, _REFUND]), "125.00", date(2027, 3, 17))
        record(row_of(items[FEDERAL, _OWED]), "20.00", date(2027, 4, 10))

        assert (
            "Federal refund, received $105.00 Came Mar 17, 2027, $125.00 "
            "Paid Apr 10, 2027, $20.00 Shekel estimated $130.06, $25.06 too much"
        ) in _text(_tab(browser))

    @pytest.mark.parametrize("half, says", [
        (_REFUND, "refund, received $125.00 Came Mar 17, 2027 "
                  "Shekel had no estimate for it when it came."),
        (_OWED, "tax, paid $125.00 Paid Mar 17, 2027 "
                "Shekel had no estimate for it when you paid it."),
    ])
    def test_with_no_estimate_that_day_it_says_so(self, browser, items, job, half, says):
        """The job was off when he recorded it."""
        job.is_active = False
        db.session.commit()
        record(row_of(items[FEDERAL, half]), "125.00", date(2027, 3, 17))
        job.is_active = True
        db.session.commit()

        assert f"Federal {says}" in _text(_tab(browser))


class TestTheForm:
    """A day for each refund, which says what it counts."""

    def test_it_opens_on_each_ones_usual_day(self, browser):
        """The year and the amount are the day's, and both boxes hold a day."""
        html = _form(browser)

        assert (
            "2026 federal, $130.06, comes on 2026 NC, $611.85, comes on Count them Cancel"
        ) in _text(html)
        assert _boxes(html) == {"federal_on": "2027-03-15", "state_on": "2027-04-15"}
        assert html.count('min="2026-11-20" max="2027-12-31"') == 2

    def test_with_one_left_it_speaks_of_one(self, browser, seed_user):
        """The federal one is in the plan already."""
        tax_return_item(seed_user, FEDERAL, date(2027, 3, 15))

        assert "Count my NC refund in Checking" in _text(_tab(browser))
        text = _text(_form(browser))
        assert "It goes into your plan on its day, every year." in text
        assert "2026 NC, $611.85, comes on Count it Cancel" in text

    @pytest.mark.parametrize("job", [date(2027, 3, 20)], indirect=True)
    def test_a_year_owed_says_so_and_a_changed_day_moves_it(self, browser):
        """Its usual day gone, the box opens on 2028's; April 2 of this year is 2026's."""
        assert (
            "2027 federal, $37.84 owed. A refund comes on 2026 NC, $611.85, comes on"
        ) in _text(_form(browser))
        assert "2026 federal, $130.06, comes on" in _text(_form(browser, federal_on="2027-04-02"))

    @pytest.mark.parametrize("typed", ["", "soon", "2026-11-19"])
    def test_a_day_that_is_none_says_which_there_are(self, browser, typed):
        """The other box keeps its own."""
        text = _text(_form(browser, federal_on=typed, state_on="2027-05-01"))

        assert (
            "Federal refund comes on Pick a day from Nov 20, 2026 to Dec 31, 2027. "
            "2026 NC, $611.85, comes on"
        ) in text

    def test_typed_in_the_address_bar_it_is_the_page(self, browser):
        """A whole page, never the bare form."""
        response = browser.get(_REFUNDS.format(2026))

        assert response.status_code == 200
        assert b"<!DOCTYPE html>" in response.data

    def test_with_nothing_left_it_goes_back_to_the_tab(self, browser, items):
        """Another tab counted them while this one stood open."""
        assert items
        response = browser.get(_REFUNDS.format(2026), headers=_HTMX)

        assert response.headers["HX-Redirect"] == _TAB.format(2026)


class TestTheYes:
    """The button counts them, and the tab comes back saying so."""

    def test_the_tab_comes_back_with_both_in_the_plan(self, browser, seed_user):
        """The four items are there, and the days are the ones typed."""
        response = _count(browser, federal_on="2027-03-22")

        assert response.status_code == 200
        text = _text(response.data.decode())
        assert "$130.06 In your plan, Mar 22, 2027 Change" in text
        assert "$611.85 In your plan, Apr 15, 2027 Change" in text
        assert _BUTTON not in text
        assert set(_live(seed_user)) == {
            (kind, is_income) for kind in (FEDERAL, STATE) for is_income in (True, False)
        }

    @pytest.mark.parametrize("job", [_AFTER], indirect=True)
    def test_it_comes_back_on_the_year_it_was_pressed_on(self, browser):
        """On 2026's page in April 2027, both days gone: what it counted is on the next page."""
        html = _count(browser, year=2026).data.decode()

        assert '<option value="2026" selected>' in html
        assert "In your plan" not in _text(html)
        assert "$37.84 In your plan as a bill, Apr 15, 2028 Change" in _text(_tab(browser, 2027))

    def test_a_second_press_adds_nothing(self, browser, seed_user):
        """The same form sent twice, as a double press would."""
        sent = _boxes(_form(browser))
        answers = [
            browser.post(_REFUNDS.format(2026), data=sent, headers=_HTMX) for _ in range(2)
        ]

        assert [answer.status_code for answer in answers] == [200, 200]
        assert answers[1].data == answers[0].data
        assert db.session.query(TransactionTemplate).filter(
            TransactionTemplate.user_id == seed_user["user"].id,
            TransactionTemplate.tax_return_kind_id.is_not(None),
        ).count() == 4

    @pytest.mark.parametrize("typed", ["", "2028-01-01"])
    def test_a_day_it_cannot_count_from_draws_the_form_again(self, browser, seed_user, typed):
        """Nothing is written, the reason is beside its box, and the other day stays typed."""
        response = _count(browser, federal_on=typed, state_on="2027-05-01")

        assert response.status_code == 422
        assert DESIGNED_FRAGMENT_HEADER in response.headers
        assert response.headers["HX-Retarget"] == "#refund-offer"
        assert response.headers["HX-Reswap"] == "outerHTML"
        html = response.data.decode()
        assert "Pick a day from Nov 20, 2026 to Dec 31, 2027." in _text(html)
        assert _boxes(html) == {"federal_on": typed, "state_on": "2027-05-01"}
        assert not _live(seed_user)


class TestAYearThatCannotBeWorkedOut:
    """What the offer waits for, and what is told of such a year all the same."""

    @pytest.fixture(name="waiting")
    def _waiting(self, monkeypatch, request, seed_user):
        """A browser of someone whose records open inside 2026, with no pay stub entered."""
        freeze_today(monkeypatch, _BEFORE)
        rebuild_calendar(seed_user["user"].id, date(2026, 3, 13), 40, 14)
        make_tax_profile(seed_user, first_payday=date(2026, 3, 13))
        db.session.commit()
        return request.getfixturevalue("auth_client")

    def test_its_own_page_says_the_button_will_be_there(self, waiting):
        """The page already says which pay stub it needs."""
        text = _text(_tab(waiting))

        assert "Estimated 2026 refund Can't be worked out yet" in text
        assert (
            "Once it is worked out, you can count your refunds in Checking from here."
        ) in text
        assert _BUTTON not in text

    def test_another_years_page_links_it(self, waiting):
        """2027 is worked out, and the first refund to come is 2026's."""
        html = _tab(waiting, 2027)

        assert (
            "You can count your refunds in Checking once your 2026 taxes can be worked out."
        ) in _text(html)
        assert 'hx-get="/analytics/taxes?year=2026"' in html
        assert _BUTTON not in _text(html)

    def test_a_year_before_the_records_offers_nothing(self, waiting):
        """Nothing entered could ever work it out."""
        assert "count your refunds" not in _text(_tab(waiting, 2025))

    def test_counted_already_its_row_is_said_to_wait(self, waiting, seed_user):
        """The plan counts it at $0.00 until the year is worked out."""
        tax_return_item(seed_user, FEDERAL, date(2027, 3, 15))

        assert (
            "Federal refund In your plan as $0.00 until then, Mar 15, 2027 Change"
        ) in _text(_tab(waiting))

    def test_a_sent_yes_is_refused_by_its_year(self, waiting, seed_user):
        """A form left open while the stub was turned off."""
        response = waiting.post(_REFUNDS.format(2026), headers=_HTMX, data={
            "federal_on": "2027-03-15", "state_on": "2027-04-15",
        })

        assert response.status_code == 422
        text = _text(response.data.decode())
        for name in ("federal", "NC"):
            assert (
                f"Shekel can't work out your 2026 {name} refund. Pick a day in another year."
            ) in text
        assert not _live(seed_user)


class TestTheYearList:
    """It goes on to every year whose refund stands in a saved paycheck."""

    @pytest.mark.parametrize("saved, last", [(40, 2026), (60, 2027)])
    def test_as_far_as_the_saved_refunds_do(self, monkeypatch, request, saved, last):
        """Sixty paychecks end in April 2028 and hold 2027's; today is in 2026."""
        freeze_today(monkeypatch, _BEFORE)
        owner = request.getfixturevalue("seed_user")
        years_of_pay(owner, saved=saved)
        the_four(owner)

        tab = _tab(request.getfixturevalue("auth_client"))
        years = [int(year) for year in re.findall(r'<option value="(\d{4})"', tab)]
        assert years == list(range(last, 2023, -1))

    def test_with_nothing_counted_it_ends_this_year(self, browser):
        """As it did."""
        assert re.search(r'<option value="(\d{4})"', _tab(browser)).group(1) == "2026"


class TestWhoMayCount:
    """The owner alone."""

    @pytest.mark.usefixtures("job")
    def test_a_companion_finds_neither_door(self, companion_client, seed_user):
        """Read and sent, with the owner's own browser finding both."""
        sent = {"federal_on": "2027-03-15", "state_on": "2027-04-15"}
        assert companion_client.get(_REFUNDS.format(2026), headers=_HTMX).status_code == 404
        assert companion_client.post(
            _REFUNDS.format(2026), data=sent, headers=_HTMX,
        ).status_code == 404
        assert not _live(seed_user)

    def test_the_owner_finds_both(self, browser, seed_user):
        """The control: the same two asks."""
        assert _BUTTON in _text(_tab(browser))
        assert _count(browser).status_code == 200
        assert len(_live(seed_user)) == 4


def test_with_no_payday_nothing_is_offered(browser, seed_user):
    """Its page for the year is the sentence it was."""
    db.session.query(PayPeriod).filter_by(user_id=seed_user["user"].id).delete()
    db.session.commit()

    assert "refunds in" not in _text(_tab(browser))

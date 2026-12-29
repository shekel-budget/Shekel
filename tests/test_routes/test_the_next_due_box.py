"""
Shekel Budget App -- the edit page's "Next due" box moves the bill a typed date belongs to

Step#5216, its task#5863 (**ruling#5860**).  An edit's date box opens on the next occurrence
still to be paid, and a date typed there is the day an occurrence is due: a monthly bill's in
the month typed, otherwise the nearest.  The save re-dates the bills there are and never adds
or ends one (**ruling#5682**).

**The failing controls**, each measured through the real page before this: unpaid Feb 25 moved
to the 10th was lost (finding#1565), paid Feb 10 moved to the 25th was owed again and a
deleted March came back (finding#5196).

Paydays are Jan 2, Jan 16, Jan 30, Feb 13, Feb 27, Mar 13, Mar 27, Apr 10, Apr 24 and May 8,
whose paycheck ends May 21, so four monthly rows stand from January or February on.  Today is
Feb 16 unless a case says otherwise.  Every save posts what the edit page rendered with the
one box typed over, over a $100.00 bill and over a transfer to savings.
"""

import html
from datetime import date

import pytest

from app.extensions import db
from app.models.transfer_template import TransferTemplate
from tests._definition_edits import delete_by_its_popover, post_edit, save_edit
from tests._held_clock import held_at
from tests._recurring_items import every_row_of, monthly_item, row_answering
from tests._statement_forms import form_fields
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_an_answer_takes_the_whole_edit import _url
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _live_dates

_JAN_10 = date(2026, 1, 10)
_FEB_10 = date(2026, 2, 10)
_FEB_16 = date(2026, 2, 16)
_FEB_25 = date(2026, 2, 25)
_MAR_10 = date(2026, 3, 10)
_MAR_25 = date(2026, 3, 25)
_APR_10 = date(2026, 4, 10)
_APR_20 = date(2026, 4, 20)
_APR_25 = date(2026, 4, 25)
_MAY_10 = date(2026, 5, 10)
_MAY_20 = date(2026, 5, 20)

_LEFT_AS_IT_WAS = "The next due date was not changed"


@pytest.fixture(name="on_feb_16", autouse=True)
def _on_feb_16():
    """Today is Feb 16, inside Feb 13's paycheck."""
    with held_at(_FEB_16):
        yield


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Which edit door the case goes through."""
    return request.param


def _box(client, definition):
    """``(date, place)`` the edit page's date box opens on, as a browser would post them."""
    url = _url(definition)
    posted = dict(form_fields(client.get(f"{url}/edit").data.decode(), url))
    return posted.get("starts_on"), posted.get("next_due_place")


def _starts(definition):
    """``(date, place)`` the rule stores."""
    db.session.expire_all()
    rule = definition.recurrence_rule
    return rule.newest.starts_on, rule.newest.from_place


def _refused_with(client, definition, sentence, **typed):
    """Save the edit, and assert it changed nothing and says *sentence*."""
    before = _starts(definition), _live_dates(definition)
    page = " ".join(
        html.unescape(post_edit(client, definition, **typed).data.decode()).split(),
    )
    assert sentence in page
    assert (_starts(definition), _live_dates(definition)) == before


@pytest.mark.usefixtures("seed_periods")
class TestTheDateTypedIsTheNextOnes:
    """The first unpaid occurrence, and the later ones, move; every other stays as it is."""

    def test_an_unpaid_month_whose_new_day_has_passed_stays(
        self, auth_client, seed_user, kind,
    ):
        """finding#1565: Feb 25 unpaid, the 10th typed for March: February keeps Feb 25."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        ids = set(every_row_of(paying))

        save_edit(auth_client, paying, starts_on="2026-03-10")

        assert _live_dates(paying) == [_FEB_25, _MAR_10, _APR_10, _MAY_10]
        assert ids <= set(every_row_of(paying))
        assert _starts(paying) == (_MAR_10, 2)

    def test_a_past_day_typed_states_the_day_alone(self, auth_client, seed_user, kind):
        """Feb 10 typed on Feb 16 is "the 10th": February has passed it, so March is first."""
        paying = monthly_item(seed_user, kind, _FEB_25)

        save_edit(auth_client, paying, starts_on="2026-02-10")

        assert _live_dates(paying) == [_FEB_25, _MAR_10, _APR_10, _MAY_10]
        assert _starts(paying) == (_MAR_10, 2)

    def test_a_paid_month_is_not_owed_again(self, auth_client, seed_user, kind):
        """finding#5196: Feb 10 paid and Mar 25 typed: February owes nothing more."""
        paying = monthly_item(seed_user, kind, _FEB_10)
        _pay(auth_client, row_answering(paying, _FEB_10))
        assert _box(auth_client, paying) == ("2026-03-10", "2")

        save_edit(auth_client, paying, starts_on="2026-03-25")

        assert _live_dates(paying) == [_FEB_10, _MAR_25, _APR_25]

    def test_a_date_in_a_paid_month_goes_to_the_next_unpaid(
        self, auth_client, seed_user, kind,
    ):
        """Feb 10 paid and Feb 25 typed: March's bill is due early, and April's follows."""
        paying = monthly_item(seed_user, kind, _FEB_10)
        _pay(auth_client, row_answering(paying, _FEB_10))
        march = row_answering(paying, _MAR_10).id

        save_edit(auth_client, paying, starts_on="2026-02-25")

        assert _live_dates(paying) == [_FEB_10, _FEB_25, _MAR_25, _APR_25]
        assert row_answering(paying, _FEB_25).id == march
        assert _starts(paying) == (_FEB_25, 2)

    def test_a_date_in_a_month_with_one_paid_and_one_not(
        self, auth_client, seed_user, kind,
    ):
        """Feb 20 unpaid, March's put on Feb 27 and paid early: Feb 26 is Feb 20's new day.

        Feb 27 is the nearer, and paid: read as its, the date would go to April's, which
        would be due in February while Feb 20 stayed due beside it.
        """
        paying = monthly_item(seed_user, kind, date(2026, 2, 20))
        save_edit(auth_client, paying, starts_on="2026-02-27", next_due_taken_by="2")
        _pay(auth_client, row_answering(paying, date(2026, 2, 27)))

        save_edit(auth_client, paying, starts_on="2026-02-26")

        assert _live_dates(paying) == [
            date(2026, 2, 26), date(2026, 2, 27), date(2026, 4, 26),
        ]
        assert _starts(paying) == (date(2026, 2, 26), 1)

    def test_a_deleted_month_stays_deleted(self, auth_client, seed_user, kind):
        """finding#5196: March deleted, then the 20th typed for February: none in March."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        delete_by_its_popover(auth_client, row_answering(paying, _MAR_25))

        save_edit(auth_client, paying, starts_on="2026-02-20")

        assert _live_dates(paying) == [date(2026, 2, 20), _APR_20, _MAY_20]

    def test_a_date_two_months_on_leaves_the_months_before_it(
        self, auth_client, seed_user, kind,
    ):
        """Apr 20 typed with Feb 25 and Mar 25 unpaid: both stay, and April's moves."""
        paying = monthly_item(seed_user, kind, _FEB_25)

        save_edit(auth_client, paying, starts_on="2026-04-20")

        assert _live_dates(paying) == [_FEB_25, _MAR_25, _APR_20, _MAY_20]
        # The box still opens on what is owed first, not on the date just typed.
        assert _box(auth_client, paying) == ("2026-02-25", "1")

    def test_an_overdue_month_is_the_next_one_due(self, auth_client, seed_user, kind):
        """Feb 10 unpaid on Feb 16 is what the box opens on; typed as Feb 25, it moves."""
        paying = monthly_item(seed_user, kind, _FEB_10)
        assert _box(auth_client, paying) == ("2026-02-10", "1")

        save_edit(auth_client, paying, starts_on="2026-02-25")

        assert _live_dates(paying) == [_FEB_25, _MAR_25, _APR_25]


@pytest.mark.usefixtures("seed_periods")
class TestAYearlyBill:
    """ruling#5861: the date typed is the next one, year and all."""

    def _yearly(self, client, seed_user, kind, first):
        """A yearly *kind* whose first occurrence, *first*, is paid."""
        paying = monthly_item(seed_user, kind, first)
        paying.recurrence_rule.newest.interval_n = 12
        db.session.flush()
        for row in every_row_of(paying).values():
            if row.occurs_on != first:
                db.session.delete(row)
        db.session.commit()
        _pay(client, row_answering(paying, first))
        return paying

    def test_insurance_paid_in_march_is_due_the_february_typed(
        self, auth_client, seed_user, kind,
    ):
        """Paid Mar 1 2026, Feb 1 2027 typed: due then, with none added in 2026."""
        first = date(2026, 3, 1)
        paying = self._yearly(auth_client, seed_user, kind, first)
        assert _box(auth_client, paying) == ("2027-03-01", "2")

        save_edit(auth_client, paying, starts_on="2027-02-01")

        assert _live_dates(paying) == [first]
        assert _starts(paying) == (date(2027, 2, 1), 2)
        assert _box(auth_client, paying) == ("2027-02-01", "2")

    def test_dues_paid_and_due_again_the_month_after(
        self, auth_client, seed_user, kind,
    ):
        """Paid Jan 10 2026, Feb 20 2026 typed: the next one is due then, 11 months early.

        The HOA dues of ruling#5861, paid Dec 10 and typed Jan 10, on this calendar: the
        paid one is nearest the date, so the next one takes it, and the page adds its row.
        """
        paying = self._yearly(auth_client, seed_user, kind, _JAN_10)
        assert _box(auth_client, paying) == ("2027-01-10", "2")

        save_edit(auth_client, paying, starts_on="2026-02-20")

        assert _live_dates(paying) == [_JAN_10, date(2026, 2, 20)]
        assert _starts(paying) == (date(2026, 2, 20), 2)


@pytest.mark.usefixtures("seed_periods")
class TestASaveThatChangesNoDate:
    """The form posts the place its box opened on, so an unchanged date re-dates nothing."""

    def test_a_rename_after_a_later_date_was_typed(self, auth_client, seed_user, kind):
        """The rule starts at April while the box shows Feb 25: the rename moves neither."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        save_edit(auth_client, paying, starts_on="2026-04-20")

        save_edit(auth_client, paying, name="Renamed")

        assert _live_dates(paying) == [_FEB_25, _MAR_25, _APR_20, _MAY_20]
        assert _starts(paying) == (_APR_20, 3)

    def test_a_bill_paid_in_another_tab_since_the_page_opened(
        self, auth_client, seed_user, kind,
    ):
        """The page opened on Feb 25, which is then paid: its date is still unchanged."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        url = _url(paying)
        opened = dict(form_fields(auth_client.get(f"{url}/edit").data.decode(), url))
        _pay(auth_client, row_answering(paying, _FEB_25))
        db.session.expire_all()
        # The version the page holds is still the stored one: paying a row edits no bill.
        assert opened["version_id"] == str(paying.version_id)

        response = auth_client.post(
            url, data={**opened, "name": "Renamed"}, follow_redirects=True,
        )

        assert response.status_code == 200
        assert _live_dates(paying) == [_FEB_25, _MAR_25, _APR_25]
        assert _starts(paying) == (_FEB_25, 1)
        assert "Renamed" in response.data.decode()


@pytest.mark.usefixtures("seed_periods")
class TestADateTheScheduleCannotTake:
    """Refused in words its owner can act on, or left alone and said so."""

    def test_the_day_of_one_already_paid(self, auth_client, seed_user, kind):
        """April's is paid early and Apr 25 typed: May's would be due on its very day."""
        paying = monthly_item(seed_user, kind, _FEB_25)
        _pay(auth_client, row_answering(paying, _APR_25))

        _refused_with(
            auth_client, paying,
            "There is already one of these on Apr 25, 2026", starts_on="2026-04-25",
        )

    def test_past_the_end_date_the_save_sets(self, auth_client, seed_user, kind):
        """Stopping on Mar 31 with Apr 20 typed: the two say different things."""
        paying = monthly_item(seed_user, kind, _FEB_25)

        _refused_with(
            auth_client, paying,
            "This stops repeating on Mar 31, 2026, before its next due date, "
            "Apr 20, 2026",
            starts_on="2026-04-20", recurrence_end_mode="on_date", end_date="2026-03-31",
        )

    def test_past_the_number_of_times_it_repeats(self, auth_client, seed_user, kind):
        """Twice, in February and March: April's date has no occurrence to take it."""
        paying = monthly_item(seed_user, kind, _FEB_25)

        _refused_with(
            auth_client, paying,
            "This repeats 2 times, and none are left to be due on Apr 20, 2026",
            starts_on="2026-04-20", recurrence_end_mode="after_occurrences",
            max_occurrences="2",
        )

    def test_a_past_date_with_nothing_due_after_it(self, auth_client, seed_user, kind):
        """Once, on Feb 10, and paid: a past date has nothing to move, and the page says so."""
        paying = monthly_item(seed_user, kind, _FEB_10)
        _pay(auth_client, row_answering(paying, _FEB_10))
        save_edit(
            auth_client, paying, recurrence_end_mode="after_occurrences",
            max_occurrences="1",
        )
        assert _live_dates(paying) == [_FEB_10]
        assert _box(auth_client, paying) == ("", None)

        page = save_edit(auth_client, paying, starts_on="2026-02-05")

        assert _LEFT_AS_IT_WAS in " ".join(html.unescape(page).split())
        assert _live_dates(paying) == [_FEB_10]
        assert _starts(paying) == (_FEB_10, 1)

    def test_an_end_before_the_dates_typed_last(self, auth_client, seed_user, kind):
        """April typed, then "stop on Feb 28": February alone is left, and the dates stay.

        February and March are places 1 and 2, and Apr 20 was typed for the third, where the
        dates still begin (task#6411's Decision; they went back to February before it, and
        "Never" then planned February's day again from there).
        """
        paying = monthly_item(seed_user, kind, _FEB_25)
        save_edit(auth_client, paying, starts_on="2026-04-20")

        save_edit(
            auth_client, paying, recurrence_end_mode="on_date", end_date="2026-02-28",
        )

        assert _live_dates(paying) == [_FEB_25]
        assert _starts(paying) == (date(2026, 4, 20), 3)


@pytest.mark.usefixtures("seed_periods")
class TestTheReadingBesideTheBox:
    """The box's date is read as the repeat means it, not as the day it happens to show."""

    def test_the_31st_shown_as_feb_28_stays_the_31st(self, auth_client, seed_user, kind):
        """Jan 31 paid: the box shows Feb 28, and a rename leaves March on the 31st."""
        paying = monthly_item(seed_user, kind, date(2026, 1, 31))
        _pay(auth_client, row_answering(paying, date(2026, 1, 31)))
        assert _box(auth_client, paying) == ("2026-02-28", "2")

        save_edit(auth_client, paying, name="Renamed")

        assert _live_dates(paying) == [
            date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30),
        ]


@pytest.mark.usefixtures("seed_periods")
class TestWhichFormsAsk:
    """An edit of a repeat asks "Next due"; a form with no dates yet asks "Starts on"."""

    def test_an_edit_asks_when_it_is_next_due(self, auth_client, seed_user, kind):
        """The label, the place and the sentence that says what a change does."""
        paying = monthly_item(seed_user, kind, _FEB_25)

        page = " ".join(auth_client.get(f"{_url(paying)}/edit").data.decode().split())

        assert "Next due</label>" in page and "Starts on</label>" not in page
        assert "The next one still to be paid." in page

    def test_a_create_form_asks_when_it_starts(self, auth_client, kind):
        """A new definition has no occurrence yet, so its first is what the box states."""
        door = "transfers" if kind == "transfer" else "templates"

        page = " ".join(auth_client.get(f"/{door}/new").data.decode().split())

        assert "Starts on</label>" in page and "Next due</label>" not in page
        assert 'name="next_due_place"' not in page

    def test_a_definition_that_does_not_repeat_asks_when_it_starts(
        self, auth_client, seed_user,
    ):
        """A transfer whose repeat was cleared has no dates either."""
        paying = monthly_item(seed_user, "transfer", _FEB_25)
        save_edit(auth_client, paying, recurrence_unit="")
        assert isinstance(paying, TransferTemplate) and paying.recurrence_rule is None

        page = " ".join(auth_client.get(f"{_url(paying)}/edit").data.decode().split())

        assert "Starts on</label>" in page and "Next due</label>" not in page

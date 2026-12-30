"""The real average beside the amount he sets aside, and its ticks (step#6129, ruling#7573).

On the form that sets Unplanned up, where it opens showing what it is made of, and on the
item's edit form, where it opens closed.  The figure itself is graded in
``tests/test_services/test_one_time_average.py``, and what a tick makes an expense say in
``tests/test_services/test_one_time_answer.py``; here it is what each page shows and what one
press saves.

``seed_periods_today`` puts today in paycheck 4 of 10, so 0 to 3 have finished and the average
is over four paychecks.
"""

import json
import logging
import re
from datetime import datetime, time, timedelta, timezone

import pytest

from app.enums import OneTimeAnswerEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services.one_time_answer import OneTimeTerms, terms_of
from app.services.statement_match import NewEnvelope, PurchaseCreation
from app.utils.dates import day_with_year_if_not_this
from tests._cards import add_savings
from tests._carried_envelopes import spend_on_payday
from tests._events import all_made
from tests._filed_lines import add_purchase
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    capture_sql_statements,
    generate_row_of,
    make_expense_template,
)
from tests._unplanned import bought_once, set_aside

_FORM = "/templates/unplanned/new"


def _text(html):
    """The words of *html*, on one line."""
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _figure(html):
    """The words above the list: the figure and what it is over."""
    [found] = re.findall(
        r'<div id="one-time-average-figure".*?(?=<details|<label|<div class="mb-3">|\Z)',
        html, re.DOTALL,
    )
    return _text(found)


def _lines(html):
    """``(name, day and category, spent, counted, struck through)`` of each expense, in order."""
    return [
        (
            _text(re.search(r'__name">(.*?)</span>', line, re.DOTALL).group(1)),
            _text(re.search(r"<small>(.*?)</small>", line, re.DOTALL).group(1)),
            _text(re.search(r'__spent font-mono">(.*?)</span>', line, re.DOTALL).group(1)),
            " checked" in line,
            "one-time-average__line--out" in line,
        )
        for line in re.findall(r'<label class="one-time-average__line.*?</label>', html, re.DOTALL)
    ]


def _press(client, page, row):
    """Press *row*'s tick on *page* as HTMX does: what the box says it posts, where it says."""
    [box] = re.findall(rf'<input[^>]*id="one-time-{row.id}-counted"[^>]*>', page)
    assert " name=" not in box, "a named box would be posted by the form around it too"
    assert 'hx-params="counted"' in box
    return client.post(
        re.search(r'hx-post="([^"]+)"', box).group(1),
        data=json.loads(re.search(r"hx-vals='([^']+)'", box).group(1)),
        headers={"HX-Request": "true"},
    )


def _says(row):
    """What *row* says as stored, read afresh."""
    db.session.expire_all()
    return terms_of(db.session.get(Transaction, row.id))


class TestWhatTheFormShows:
    """The figure, the paychecks it is over, and each expense it is made of."""

    def test_the_figure_and_each_expense_largest_first(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """(200.00 + 80.00) / 4 = $70.00, the $4,000.00 roof he left out listed and struck."""
        bought_once(seed_user, seed_periods_today[1], "Tire", "80.00")
        bought_once(seed_user, seed_periods_today[3], "Dishwasher part", "200.00")
        bought_once(
            seed_user, seed_periods_today[2], "Roof", "4000.00",
            answer=OneTimeAnswerEnum.LEFT_OUT,
        )
        said = [day_with_year_if_not_this(period.start_date) for period in seed_periods_today]
        ended = day_with_year_if_not_this(
            seed_periods_today[4].start_date - timedelta(days=1),
        )

        page = auth_client.get(_FORM).data.decode()

        assert _figure(page) == (
            "$70.00 a paycheck is your real average Your one-time expenses over 4 finished "
            f"paychecks, {said[0]} to {ended}. 1 left out. Untick anything you were paid back "
            "for."
        )
        groceries = seed_user["categories"]["Groceries"].display_name
        assert _lines(page) == [
            ("Roof", f"{said[2]} &middot; {groceries}", "$4,000.00", False, True),
            ("Dishwasher part", f"{said[3]} &middot; {groceries}", "$200.00", True, False),
            ("Tire", f"{said[1]} &middot; {groceries}", "$80.00", True, False),
        ]
        assert "<details open>" in page

    def test_the_ten_largest_and_the_rest_behind_one_press(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Twelve expenses: ten in view, and "Show all 12" holding the two smallest."""
        for at in range(12):
            bought_once(seed_user, seed_periods_today[0], f"Item {at}", f"{at + 1}.00")

        page = auth_client.get(_FORM).data.decode()

        assert "<summary>Show all 12</summary>" in page
        shown, rest = page.split("<summary>Show all 12</summary>")
        assert [name for name, *_ in _lines(shown)] == [f"Item {at}" for at in range(11, 1, -1)]
        assert [name for name, *_ in _lines(rest)] == ["Item 1", "Item 0"]

    def test_what_was_bought_straight_from_it_has_no_tick(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """(60.00 + 20.00) / 4 = $20.00: the $60.00 bought in Unplanned has no box to untick."""
        item, (row,) = set_aside(seed_user, seed_periods_today[1])
        spend_on_payday(row, "60.00")
        tire = bought_once(seed_user, seed_periods_today[2], "Tire", "20.00")

        page = auth_client.get(f"/templates/{item.id}/edit").data.decode()

        assert _figure(page).startswith("$20.00 a paycheck is your real average")
        assert [name for name, *_ in _lines(page)] == ["Tire"]
        [line] = re.findall(
            r'<div class="one-time-average__line .*?</div>', page, re.DOTALL,
        )
        assert _text(line) == (
            f"Unplanned {day_with_year_if_not_this(seed_periods_today[1].start_date)} &middot; "
            "bought straight from it $60.00"
        )
        assert "<input" not in line
        assert page.index(line) < page.index(f'id="one-time-{tire.id}"')

    def test_with_nothing_to_untick_it_says_nothing_of_unticking(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """All of it bought straight from Unplanned: 60.00 / 4 = $15.00."""
        item, (row,) = set_aside(seed_user, seed_periods_today[1])
        spend_on_payday(row, "60.00")

        page = auth_client.get(f"/templates/{item.id}/edit").data.decode()

        assert _figure(page).startswith("$15.00 a paycheck is your real average")
        assert "Untick" not in page

    @pytest.mark.usefixtures("seed_periods_today")
    def test_nothing_bought_once_is_an_average_of_nothing(self, auth_client):
        """$0.00 a paycheck, with no list and nothing to untick."""
        page = auth_client.get(_FORM).data.decode()

        assert _figure(page).startswith("$0.00 a paycheck is your real average")
        assert "Untick" not in page
        assert "made of" not in page

    @pytest.mark.usefixtures("seed_user")
    def test_before_a_paycheck_has_finished(self, auth_client):
        """An owner with no paycheck behind him is told when it will show."""
        page = auth_client.get(_FORM).data.decode()

        assert _figure(page) == (
            "What your one-time expenses really come to shows here once a paycheck has "
            "finished."
        )

    def test_its_statements_do_not_grow_with_the_expenses(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """One expense or eight, the page asks the database as often."""
        bought_once(seed_user, seed_periods_today[0], "Item", "10.00")
        auth_client.get(_FORM)
        _page, few = capture_sql_statements(lambda: auth_client.get(_FORM))
        for at in range(7):
            bought_once(seed_user, seed_periods_today[at % 4], f"Item {at}", "10.00")
        _page, many = capture_sql_statements(lambda: auth_client.get(_FORM))

        assert len(many) == len(few)


class TestTheEditForm:
    """Changing the amount later, with the same average beside it."""

    def test_it_is_beside_the_amount_and_closed(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """80.00 / 4 = $20.00, what it is made of behind a press."""
        bought_once(seed_user, seed_periods_today[1], "Tire", "80.00")
        item, _rows = set_aside(seed_user, seed_periods_today[4])

        page = auth_client.get(f"/templates/{item.id}/edit").data.decode()

        assert _figure(page).startswith("$20.00 a paycheck is your real average")
        assert [name for name, *_ in _lines(page)] == ["Tire"]
        assert "<details>" in page
        assert "<details open>" not in page

    def test_no_other_expense_shows_it(self, auth_client, seed_user, seed_periods_today):
        """Groceries is not what one-time expenses come out of."""
        bought_once(seed_user, seed_periods_today[1], "Tire", "80.00")
        set_aside(seed_user, seed_periods_today[4])
        groceries = make_expense_template(
            db.session, seed_user, amount="500.00", name="Groceries",
            category_key="Groceries", is_envelope=True,
        )
        db.session.commit()

        page = auth_client.get(f"/templates/{groceries.id}/edit").data.decode()

        assert "real average" not in page

    def test_it_is_of_the_account_the_money_is_on(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The grid opening on savings since changes neither the figure nor a tick's answer."""
        tire = bought_once(seed_user, seed_periods_today[1], "Tire", "80.00")
        item, _rows = set_aside(seed_user, seed_periods_today[4])
        seed_user["settings"].default_grid_account_id = add_savings(seed_user).id
        db.session.commit()

        page = auth_client.get(f"/templates/{item.id}/edit").data.decode()

        assert _figure(page).startswith("$20.00 a paycheck")
        assert _figure(_press(auth_client, page, tire).data.decode()).startswith("$0.00")


class TestATick:
    """Saved as it is pressed; the answer draws its line and the figure again."""

    def test_taken_off_it_leaves_the_average_and_put_back_it_returns(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """(200.00 + 80.00) / 4 = $70.00; without the 200.00, $20.00; then $70.00 again."""
        bought_once(seed_user, seed_periods_today[1], "Tire", "80.00")
        roof = bought_once(seed_user, seed_periods_today[2], "Roof", "200.00")
        page = auth_client.get(_FORM).data.decode()

        off = _press(auth_client, page, roof)

        assert off.status_code == 200
        off = off.data.decode()
        assert _figure(off).startswith("$20.00 a paycheck")
        assert "1 left out." in _figure(off)
        assert [(name, counted) for name, _day, _spent, counted, _out in _lines(off)] == [
            ("Roof", False),
        ]
        assert re.search(r'id="one-time-average-figure"\s+hx-swap-oob="true"', off)
        assert _says(roof) == OneTimeTerms(OneTimeAnswerEnum.LEFT_OUT)

        back = _press(auth_client, off, roof).data.decode()

        assert _figure(back).startswith("$70.00 a paycheck")
        assert "left out" not in _figure(back)
        assert _says(roof) == OneTimeTerms(OneTimeAnswerEnum.COMES_OUT)

    def test_put_back_it_says_what_it_did_when_he_added_it(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Added the evening before its paycheck began, his day not UTC's: on top again.

        Three in the morning UTC on the payday is still the day before where he lives.
        """
        roof = bought_once(
            seed_user, seed_periods_today[2], "Roof", "200.00",
            answer=OneTimeAnswerEnum.LEFT_OUT,
        )
        roof.created_at = datetime.combine(
            seed_periods_today[2].start_date, time(3), tzinfo=timezone.utc,
        )
        db.session.commit()

        _press(auth_client, auth_client.get(_FORM).data.decode(), roof)

        assert _says(roof) == OneTimeTerms(OneTimeAnswerEnum.ON_TOP)

    def test_one_from_an_ended_paycheck_stays_that_ones(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Moved on from paycheck 1 and paid in 3: neither press changes whose it is."""
        repair = bought_once(seed_user, seed_periods_today[3], "Repair", "90.00")
        repair.comes_out_of_period_id = seed_periods_today[1].id
        db.session.commit()

        off = _press(auth_client, auth_client.get(_FORM).data.decode(), repair).data.decode()
        assert _says(repair) == OneTimeTerms(
            OneTimeAnswerEnum.LEFT_OUT, seed_periods_today[1].id,
        )
        _press(auth_client, off, repair)
        assert _says(repair) == OneTimeTerms(
            OneTimeAnswerEnum.COMES_OUT, seed_periods_today[1].id,
        )

    def test_it_is_his_change_to_an_expense_a_match_made(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Undoing the match would take the expense away, had he said nothing of it since."""
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-200.00",
            posted_on=seed_periods_today[2].start_date,
        )
        roof = db.session.get(Transaction, add_purchase(seed_user, PurchaseCreation(
            line_id=line.id, new_envelope=NewEnvelope(
                name="Roof", category_id=seed_user["categories"]["Rent"].id,
            ),
        )).transaction_id)
        db.session.commit()
        page = auth_client.get(_FORM).data.decode()
        assert [made.by_hand_at for made in all_made()] == [None, None]

        assert _press(auth_client, page, roof).status_code == 200

        assert _says(roof) == OneTimeTerms(OneTimeAnswerEnum.LEFT_OUT)
        assert None not in [made.by_hand_at for made in all_made()]

    def test_an_expense_that_is_not_his_is_not_found(
        self, auth_client, seed_user, seed_periods_today, caplog, request,
    ):
        """And it is logged as one owner reaching for another's; its own owner's is saved."""
        tire = bought_once(seed_user, seed_periods_today[1], "Tire", "80.00")
        door = f"/templates/unplanned/average/{tire.id}"
        stranger = request.getfixturevalue("second_auth_client")

        with caplog.at_level(logging.WARNING):
            answer = stranger.post(door, data={"counted": "false"})

        assert answer.status_code == 404
        assert "access_denied_cross_user" in {
            getattr(record, "event", None) for record in caplog.records
        }
        assert _says(tire) == OneTimeTerms(OneTimeAnswerEnum.COMES_OUT)
        assert auth_client.post(door, data={"counted": "false"}).status_code == 200

    @pytest.mark.parametrize("made", ["planned", "repeating", "the money itself"])
    def test_one_his_average_gives_no_tick_is_not_found(
        self, auth_client, seed_user, seed_periods_today, made,
    ):
        """One nothing was paid on yet, and one of a repeating item, which says nothing.

        What was bought straight from Unplanned is listed, and says nothing either.
        """
        if made == "planned":
            row = bought_once(seed_user, seed_periods_today[1], "Tire")
        elif made == "the money itself":
            _item, (row,) = set_aside(seed_user, seed_periods_today[1])
            spend_on_payday(row, "60.00")
        else:
            gas = make_expense_template(
                db.session, seed_user, amount="80.00", name="Gas",
                category_key="Groceries", is_envelope=True,
            )
            row = generate_row_of(gas, seed_periods_today[1])
            db.session.commit()
        before = _says(row)

        answer = auth_client.post(
            f"/templates/unplanned/average/{row.id}", data={"counted": "false"},
        )

        assert answer.status_code == 404
        assert _says(row) == before

    @pytest.mark.parametrize("sent", [{}, {"counted": "maybe"}])
    def test_a_press_that_says_neither_is_refused(
        self, auth_client, seed_user, seed_periods_today, sent,
    ):
        """No page sends one."""
        tire = bought_once(seed_user, seed_periods_today[1], "Tire", "80.00")

        answer = auth_client.post(f"/templates/unplanned/average/{tire.id}", data=sent)

        assert answer.status_code == 400
        assert _says(tire) == OneTimeTerms(OneTimeAnswerEnum.COMES_OUT)

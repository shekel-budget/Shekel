"""
Shekel Budget App -- the grid's table counts every change made to it (step#7148)

After a change ``GET /grid/table`` draws the table's totals and balances again: Total Income,
Total Expenses with Net Cash Flow, and the footer.  What it draws must be what loading the page
again would draw, for the columns the page is showing.  Each case asks at the address the page
itself gives (``tests/_grid_reads.py``).

That a change made while the read is on its way is not lost only a browser shows:
``tests/manual/verify_a_phone_follows_a_change.py``.

The figures are by hand.  Checking holds $1,000.00.  This paycheck takes in $2,000.00 and plans
$1,400.00 of rent, so its net is 2,000 - 1,400 = $600.00 and it ends at $1,600.00.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.scenario import Scenario
from app.services import balance_at
from app.services.balance_at import BalanceContext
from tests._cards import add_savings
from tests._events import bought
from tests._grid_reads import (
    by_id,
    grid_page,
    read_address,
    read_again,
    table_read,
    whole,
)
from tests._seed_owner_fixtures import log_in_seed_user
from tests._test_helpers import (
    add_txn,
    create_settled_cash_transaction,
    current_pay_period,
    freeze_today,
)
from tests._two_factor_sign_in import sign_in_seed_companion
from tests.figures.page import parsed
from tests.test_routes._grid_rows import row_figures


#: The three sections the read draws, by their ids, in the order the table holds them.
_SECTIONS = ("grid-subtotals-income", "grid-subtotals-expense", "grid-summary")


def _drawn(html):
    """The three sections of *html*, by their ids."""
    named = dict(by_id(parsed(html)))
    return {name: whole(named[name]) for name in _SECTIONS}


@pytest.fixture(name="paycheck")
def _paycheck(request, seed_user):
    """This paycheck, with the income and the rent of the module's docstring.

    The schedule must be there before its paycheck is asked for.
    """
    request.getfixturevalue("seed_periods_today")
    now = current_pay_period(seed_user["user"].id)
    add_txn(db.session, seed_user, now, "Paycheck", "2000.00", is_income=True)
    add_txn(db.session, seed_user, now, "Rent", "1400.00")
    db.session.commit()
    return now


class TestTheReadSaysWhatThePageSays:
    """One answer, from one balance walk, for the columns on the screen."""

    @pytest.mark.usefixtures("paycheck")
    def test_all_three_sections_and_their_figures(self, app, auth_client):
        """$2,000 in, $1,400 out, $600 net, and the balance it leaves: 1,000 + 600 = $1,600."""
        with app.app_context():
            read = table_read(auth_client)
        assert row_figures(read, "Total Income")[0] == "$2,000"
        assert row_figures(read, "Total Expenses")[0] == "$1,400"
        assert row_figures(read, "Net Cash Flow")[0] == "$600"
        assert row_figures(read, "Projected End Balance")[0] == "$1,600"

    @pytest.mark.parametrize(("seen", "columns", "timed"), [
        pytest.param("", 6, True, id="as it opens"),
        pytest.param("?periods=3&offset=2", 3, False, id="further on"),
        # Today is in the fifth of ten paychecks: six columns from two before the first are four.
        pytest.param("?periods=6&offset=-6", 4, True, id="starting before the first payday"),
        pytest.param("?account_id={savings}", 6, False, id="another account's grid"),
    ])
    def test_wherever_the_page_is(  # pylint: disable=too-many-arguments
        self, app, auth_client, seed_user, seed_periods_today, paycheck, *,
        seen, columns, timed,
    ):
        """The read is of the paychecks and the account this page shows, and of no others.

        $20.00 was bought in the second paycheck and its bank took it in this one, so a Period
        timing row explains both, and only a page showing one of them has the row.

        Pylint: ``too-many-arguments`` (9/5) -- pytest's fixtures, and the case's three values.
        """
        with app.app_context():
            second = seed_periods_today[1]
            bought(
                add_txn(db.session, seed_user, second, "Gas", "20.00", is_envelope=True),
                Decimal("20.00"), second.start_date, bank_day=paycheck.start_date,
            )
            savings = add_savings(seed_user)
            add_txn(db.session, seed_user, paycheck, "Interest", "7.00", is_income=True,
                    account=savings)
            db.session.commit()
            page = grid_page(auth_client, seen.format(savings=savings.id))
            read = read_again(auth_client, read_address(page)).get_data(as_text=True)
        assert _drawn(read) == _drawn(page)
        assert len(row_figures(read, "Projected End Balance")) == columns
        assert ("Period timing" in read) == timed

    def test_a_page_left_open_over_a_payday(
        self, app, auth_client, seed_user, seed_periods, monkeypatch,
    ):
        """The totals stay under their own headings: rent is the second column's before and after.

        The page is opened in the first paycheck, January 2 to 15, and the read is asked for on
        January 19, in the second, by a browser signed in again.  1,000 - 1,400 = -$400.00 from
        the second column on.
        """
        with app.app_context():
            freeze_today(monkeypatch, date(2026, 1, 12))
            add_txn(db.session, seed_user, seed_periods[1], "Rent", "1400.00")
            db.session.commit()
            address = read_address(grid_page(auth_client, "?periods=3"))

            freeze_today(monkeypatch, date(2026, 1, 19))
            later = log_in_seed_user(app.test_client())
            read = read_again(later, address).get_data(as_text=True)
            page = grid_page(later, "?periods=3&offset=-1")
        assert row_figures(read, "Total Expenses") == ["$0", "$1,400", "$0"]
        assert row_figures(read, "Projected End Balance") == ["$1,000", "-$400", "-$400"]
        assert _drawn(read) == _drawn(page)

    def test_a_settled_post_anchor_row_raises_the_balance_not_a_banner(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The stale-anchor banner is GONE, and the row it warned about counts.

        The anchor sits at periods[0]; a Paid (settled) $1,200.00 expense in a
        later period used to be the "stale anchor" condition -- the balance
        row's response carried a warning banner out-of-band saying the
        projection might be wrong, because that row contributed nothing to it
        and only a re-anchor could fix the figure.

        Since plan step X-c2b2 the balance is a fold that counts the row from
        the day its money moved, so there is nothing left to warn about: the
        banner, its flag and its detector are deleted, and the balance itself
        moves.  Hand-computed: $1,000.00 anchor - $1,200.00 = -$200.00 from
        that period on.

        The row's settle day is the user's today, which
        is after every seeded period here, so the balance drops in the LAST
        column rather than in the row's own -- which is why the assertion reads
        the final period and why finding N-42 (nothing records when money
        moved) is the follow-up plan step X-f exists for.
        """
        with app.app_context():
            create_settled_cash_transaction(
                seed_user, seed_periods_today[2],
                Decimal("1200.00"), name="Paid Rent",
            )
            db.session.commit()

            read = table_read(auth_client)
            # The banner and every trace of its wiring are gone.
            assert 'id="stale-anchor-warning"' not in read
            assert "marked as done in periods after your anchor" not in read
            assert "<template>" not in read
            # And the settled row is IN the balance.
            balances = balance_at.cash_balance_map(
                seed_user["account"],
                BalanceContext.build(seed_user["user"].id),
            )
            assert balances[seed_periods_today[-1].id] == Decimal("-200.00")
            assert row_figures(read, "Projected End Balance")[-1] == "-$200"


class TestWhatAsksForIt:
    """An element its own answer replaces loses the change made while it was asking."""

    @pytest.mark.usefixtures("paycheck")
    def test_it_is_in_nothing_it_draws_again_and_nothing_else_asks(self, app, auth_client):
        """One element asks, outside the table, and no section carries a request of its own."""
        with app.app_context():
            page = grid_page(auth_client)
            read = read_again(auth_client, read_address(page)).get_data(as_text=True)
        asks = dict(by_id(parsed(page)))["table-read"].attributes
        assert asks["hx-trigger"] == "balanceChanged from:body"
        assert asks["hx-swap"] == "none"
        assert asks["hx-sync"] == "this:replace"
        assert "table-read" not in page[page.index("<table"):page.index("</table>")]
        for html in (page, read):
            for name in _SECTIONS:
                section = str(whole(dict(by_id(parsed(html)))[name]))
                assert "hx-get" not in section and "hx-trigger" not in section, name

    @pytest.mark.usefixtures("paycheck")
    def test_only_whole_sections_are_in_it(self, app, auth_client):
        """Each says it goes to its place by its id, and nothing stands before or between them.

        A browser drops the section tags that follow a ``<div>`` or a bare ``<tr>`` in an answer,
        and their ids with them, so nothing would be drawn.
        """
        with app.app_context():
            answer = parsed(table_read(auth_client))
        assert [(part.tag, part.attributes["id"], part.attributes["hx-swap-oob"])
                for part in answer.children] == [
            ("tbody", "grid-subtotals-income", "true"),
            ("tbody", "grid-subtotals-expense", "true"),
            ("tfoot", "grid-summary", "true"),
        ]
        assert "".join(part for part in answer.held if isinstance(part, str)).strip() == ""

    @pytest.mark.usefixtures("paycheck")
    def test_each_section_is_announced(self, app, auth_client):
        """A screen reader says the new figures when it is free, each section whole."""
        with app.app_context():
            answer = parsed(table_read(auth_client))
        assert [(part.attributes["aria-live"], part.attributes["aria-atomic"])
                for part in answer.children] == [("polite", "true")] * 3


class TestWhoseFiguresTheyAre:
    """The paychecks and the accounts named are this owner's, or nothing is drawn of them."""

    @pytest.mark.usefixtures("paycheck")
    def test_another_owners_paycheck(self, app, auth_client, seed_second_user):
        """204: their paycheck is not in this owner's schedule, so it is as if it did not exist."""
        with app.app_context():
            theirs = seed_second_user["bootstrap_period"].id
            answer = auth_client.get(f"/grid/table?period_id={theirs}&periods=6")
        assert (answer.status_code, answer.data) == (204, b"")

    def test_another_owners_account(self, app, auth_client, paycheck, seed_second_user):
        """This owner's own checking is drawn instead, and none of the other's $9,999."""
        with app.app_context():
            add_txn(
                db.session, seed_second_user, seed_second_user["bootstrap_period"],
                "Other Paycheck", "9999.00", is_income=True,
            )
            db.session.commit()
            read = auth_client.get(
                f"/grid/table?period_id={paycheck.id}&periods=6"
                f"&account_id={seed_second_user['account'].id}",
            ).get_data(as_text=True)
        assert "$9,999" not in read
        assert row_figures(read, "Total Income")[0] == "$2,000"

    @pytest.mark.usefixtures("seed_companion")
    def test_a_companion_is_not_answered(self, app, paycheck):
        """The owner's figures are the owner's alone; the address is there for the owner."""
        answer = sign_in_seed_companion(app).get(f"/grid/table?period_id={paycheck.id}&periods=6")
        assert answer.status_code == 404


class TestWhenThereIsNothingToDraw:
    """A read that cannot answer leaves the page as it is, and says nothing of why."""

    @pytest.mark.parametrize("asked", [
        "", "?periods=6", "?period_id={now}", "?period_id={now}&periods=0",
    ])
    def test_no_column_named(self, app, auth_client, paycheck, asked):
        """204, with nothing in it."""
        with app.app_context():
            answer = auth_client.get(f"/grid/table{asked.format(now=paycheck.id)}")
        assert (answer.status_code, answer.data) == (204, b"")

    @pytest.mark.usefixtures("paycheck")
    def test_no_baseline_scenario(self, app, auth_client, seed_user):
        """204 where the page's own answer is the repair card (F-099).

        The answer is the application-level ``BaselineMissingError`` handler's (plan step X-v2,
        ruling R-BW), which tells a read from a visit by the ``HX-Request`` header, so the read
        is sent with it, as htmx sends it.
        """
        with app.app_context():
            address = read_address(grid_page(auth_client))
            db.session.query(Scenario).filter_by(user_id=seed_user["user"].id).delete()
            db.session.commit()
            answer = read_again(auth_client, address)
        assert (answer.status_code, answer.data) == (204, b"")

    def test_after_the_last_saved_paycheck(
        self, app, auth_client, seed_user, seed_periods, monkeypatch,
    ):
        """A page left open past the end of the schedule still counts a change to what it shows."""
        with app.app_context():
            freeze_today(monkeypatch, date(2026, 1, 12))
            address = read_address(grid_page(auth_client, "?periods=2"))
            freeze_today(monkeypatch, date(2027, 6, 30))
            add_txn(db.session, seed_user, seed_periods[1], "Rent", "1400.00")
            db.session.commit()
            read = read_again(log_in_seed_user(app.test_client()), address)
        assert read.status_code == 200
        assert row_figures(read.get_data(as_text=True), "Total Expenses") == ["$0", "$1,400"]

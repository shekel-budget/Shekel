"""What the screens say of an account a typed balance only checks (ruling#7032, ruling#7035).

A balance typed for Checking moves no money (ruling#5020).  So the grid's big figure is what
the bank should show now, the line under it says how the last check came out, and a save says
whether the two match.  The figures' own cases are
``tests/test_services/test_bank_check.py``'s; these grade what a browser is sent.

**The money.**  Checking opened with $1,000.00 and today is Jan 22, inside Jan 16's paycheck.
A $200.00 bill is marked Paid and $40.00 of groceries entered, which the bank has not posted:
``1,000 - 200 - 40 = 760``.  $735.00 typed is ``735 - 760 = -25``, a purchase nobody entered.
Savings whose interest is estimated is the control: a balance typed there is its balance.
"""

import re
from datetime import date
from decimal import Decimal
from html import unescape
from pathlib import Path

import pytest

from app.extensions import db
from app.models.account import AccountAnchorHistory
from tests._events import bought, paid
from tests._held_clock import held_at
from tests._statement_rows import seed_import
from tests._test_helpers import (
    append_balance_assertion,
    create_account_of_type,
    create_envelope_txn,
    create_hysa_account,
    generate_row_of,
    make_expense_template,
    set_default_grid_account,
    settle_instant_on,
)
from tests.test_routes.test_a_cards_page_states_what_it_owes import _words

_HX = {"HX-Request": "true"}
_JAN_2 = date(2026, 1, 2)
_JAN_5 = date(2026, 1, 5)
_JAN_17 = date(2026, 1, 17)
_JAN_19 = date(2026, 1, 19)
_JAN_20 = date(2026, 1, 20)
_JAN_22 = date(2026, 1, 22)

#: The message's mount, which every save answers into.
_MESSAGE = 'hx-swap-oob="beforeend:#anchor-ack-mount"'


@pytest.fixture(name="on_jan_22", autouse=True)
def _on_jan_22():
    """Today is Jan 22, from before the client signs in."""
    with held_at(_JAN_22):
        yield


@pytest.fixture(name="checking")
def _checking(seed_user, seed_periods):
    """Checking, whose bank should show $760.00: the bill Paid, the groceries on their way."""
    bill = generate_row_of(
        make_expense_template(db.session, seed_user, amount="200.00", name="Power"),
        seed_periods[1],
    )
    groceries = create_envelope_txn(
        seed_user, db.session, seed_periods[1], "Groceries", Decimal("300.00"),
    )
    paid(bill, on=_JAN_17)
    bought(groceries, Decimal("40.00"), _JAN_19)
    db.session.commit()
    return seed_user["account"]


@pytest.fixture(name="savings")
def _savings(seed_user, seed_periods):
    """Savings whose interest is estimated, opened with $1,000.00 on Jan 2."""
    return create_hysa_account(
        seed_user, db.session, seed_periods[0], Decimal("1000.00"), apy=Decimal("0.00000"),
    )


def _get(client, path):
    """GET *path* as htmx does, and return its body."""
    answer = client.get(path, headers=_HX)
    assert answer.status_code == 200, answer.data[:300]
    return answer.get_data(as_text=True)


def _types(client, account, balance, day=_JAN_22):
    """Save *balance* for *day* from the grid's box, and return what comes back."""
    answer = client.patch(f"/accounts/{account.id}/true-up", data={
        "anchor_balance": balance, "observed_on": day.isoformat(),
    }, headers=_HX)
    assert answer.status_code == 200, answer.data[:300]
    return answer.get_data(as_text=True)


def _typed_on(account, balance, day):
    """*balance* typed for *account* on *day*, for that day."""
    append_balance_assertion(db.session, account, Decimal(balance), settle_instant_on(day))
    db.session.commit()


def _message(body):
    """The message in *body*, in words, or ``None`` where it carries none."""
    if _MESSAGE not in body:
        return None
    return _words(f"<div {body.split(_MESSAGE, 1)[1]}")


def _line(body):
    """The check line in *body*: its classes, and its words."""
    found = re.search(r'<span class="(check-line[^"]*)">(.*?)</span>\s*</div>', body, re.DOTALL)
    assert found is not None, "no check line"
    return found.group(1), _words(found.group(2))


class TestTheGrid:
    """The figure at the top of the budget grid, and the line under it."""

    def test_it_shows_what_the_bank_should_show(self, auth_client, checking):
        """$760.00 to the cent, over what it is and how the last check came out."""
        _typed_on(checking, "760.00", _JAN_22)

        page = _get(auth_client, "/grid")

        cell = page.split('id="anchor-cell"', 1)[1]
        assert "$760.00" in cell.split("</div>", 1)[0]
        # The words before the line name the bank, so the line does not name it again.
        assert "your bank should show matched Jan 22 · $40.00 not posted yet" in _words(cell)
        assert _line(cell) == ("check-line", "matched Jan 22 · $40.00 not posted yet")
        # The page has no other name for the account the figure is of.
        assert 'title="Checking: click to type what your bank shows"' in cell
        # The day is the line's now, so no second caption stands beside it.
        assert 'id="anchor-as-of"' not in page

    @pytest.mark.parametrize(("typed", "said"), [
        ("735.00", "your bank had $25.00 less on Jan 22"),
        ("790.00", "your bank had $30.00 more on Jan 22"),
    ])
    def test_a_difference_is_a_warning(self, auth_client, checking, typed, said):
        """735 - 760 = -25 and 790 - 760 = 30, and the figure above is $760.00 still."""
        _typed_on(checking, typed, _JAN_22)

        cell = _get(auth_client, f"/accounts/{checking.id}/anchor-display")

        assert "$760.00" in cell
        assert _line(cell) == (
            "check-line check-line--off", f"{said} · $40.00 not posted yet",
        )
        assert "bi-exclamation-triangle-fill" in cell
        # A line of its own: after these words it would say what the bank should show.
        assert '<div class="grid-head__under">your bank should show</div>' in cell

    def test_an_old_check_is_a_warning(self, auth_client, checking):
        """$1,000.00 matched on Jan 5, 17 days ago: older than his 14."""
        _typed_on(checking, "1000.00", _JAN_5)

        cell = _get(auth_client, f"/accounts/{checking.id}/anchor-display")

        assert _line(cell) == (
            "check-line check-line--off", "last checked Jan 5 · $40.00 not posted yet",
        )

    def test_a_bank_file_is_the_last_check(self, auth_client, checking):
        """$735.00 typed for Jan 19, then a file for Jan 2 to 20: the file's day, no warning."""
        _typed_on(checking, "735.00", _JAN_19)
        seed_import(checking, lines=[(_JAN_2, "-5.00"), (_JAN_20, "-9.00")])
        db.session.commit()

        cell = _get(auth_client, f"/accounts/{checking.id}/anchor-display")

        assert _line(cell) == (
            "check-line",
            "last checked Jan 20, by your bank file · $40.00 not posted yet",
        )

    def test_it_draws_itself_again_when_a_balance_changes(self, auth_client, checking):
        """The cell listens, and the box that replaces it while it is open does not.

        What it reads goes inside it (step#4866), so it is there to hear the next change.
        """
        cell = _get(auth_client, f"/accounts/{checking.id}/anchor-display")
        opening = cell.split('<div id="anchor-cell"', 1)[1].split("<div", 1)[0]
        assert f'hx-get="/accounts/{checking.id}/anchor-display"' in opening
        assert 'hx-trigger="balanceChanged from:body"' in opening
        assert 'hx-swap="innerHTML"' in opening
        assert 'hx-select="#anchor-cell > *"' in opening
        # The figure opens the box over the WHOLE cell, line and listener with it.
        figure = cell.split('<div id="anchor-display"', 1)[1].split(">", 1)[0]
        assert 'hx-target="#anchor-cell"' in figure

        box = _get(auth_client, f"/accounts/{checking.id}/anchor-form")
        assert "balanceChanged" not in box

    def test_the_box_opens_on_that_figure(self, auth_client, checking):
        """$760.00, not the $1,000.00 last typed: Enter says the bank shows the same."""
        box = _get(auth_client, f"/accounts/{checking.id}/anchor-form")

        assert 'value="760.00"' in box
        assert 'value="1000.00"' not in box

    def test_an_account_a_balance_sets_keeps_its_own(self, auth_client, seed_user, savings):
        """$1,250.00 typed for savings is its balance, with the day it is for beside it."""
        set_default_grid_account(db.session, seed_user["user"].id, savings.id)
        _typed_on(savings, "1250.00", _JAN_20)

        page = _get(auth_client, "/grid")

        assert 'id="anchor-as-of"' in page
        assert "your bank should show" not in page
        assert 'id="anchor-cell"' not in page
        assert "$1,250" in page
        assert 'value="1250.00"' in _get(auth_client, f"/accounts/{savings.id}/anchor-form")


def test_the_command_box_suggests_a_word_that_finds_the_balance(app, auth_client, checking):
    """Ctrl+K's hint offers "balance", which is in the name of the action that types one.

    The box matches what is typed against each action's name (``command_palette.js``), so a
    hint that names no action sends its reader to an empty list.
    """
    page = unescape(_get(auth_client, "/grid"))
    assert 'id="anchor-display"' in page, f"no balance to type for {checking.name}"

    hint = re.search(r'id="cmdk-input".*?placeholder="(.*?)"\s+autocomplete', page, re.DOTALL)
    script = (Path(app.static_folder) / "js" / "command_palette.js").read_text(encoding="utf-8")
    name = re.search(r"kind: 'anchor',\s+label: '([^']+)'", script)

    offered = re.findall(r'"([^"]+)"', hint.group(1))
    assert offered == ["pay", "balance"]
    assert offered[-1] in name.group(1)


class TestTheMessageAfterASave:
    """Whether the bank and the records match, and by how much if they do not."""

    @pytest.fixture(name="posted")
    def _posted(self, seed_user, seed_periods):
        """Checking with a $240.00 bill paid: $760.00, and nothing left to tick."""
        paid(generate_row_of(
            make_expense_template(db.session, seed_user, amount="240.00", name="Power"),
            seed_periods[1],
        ), on=_JAN_19)
        db.session.commit()
        return seed_user["account"]

    def test_the_same_figure_says_they_match(self, auth_client, posted):
        """1,000 - 240 = 760, and $760.00 typed."""
        assert _message(_types(auth_client, posted, "760.00")) == (
            "Your bank and your records match Checking · $760.00 as of Jan 22, 2026"
        )

    def test_another_says_by_how_much_and_that_nothing_moved(self, auth_client, posted):
        """735 - 760: $25.00 less, with the way to the page's own card."""
        body = _types(auth_client, posted, "735.00")

        assert _message(body) == (
            "Your bank and your records differ Checking · you typed $735.00 for Jan 22, 2026 "
            "$25.00 less than your records. Your balance has not changed. See the difference"
        )
        assert f"/accounts/{posted.id}/details#outstanding-difference-{posted.id}" in body
        # And the cell it answers with is where it was.
        assert "$760.00" in body.split(_MESSAGE, 1)[0]

    def test_the_same_one_again_says_it_again(self, auth_client, posted):
        """Nothing is stored for a second $735.00 for one day, and he is told the same."""
        first = _types(auth_client, posted, "735.00")
        stored = db.session.query(AccountAnchorHistory).filter_by(account_id=posted.id).count()

        second = _types(auth_client, posted, "735.00")

        assert "$25.00 less than your records" in _message(first)
        assert _message(second) == _message(first)
        assert db.session.query(AccountAnchorHistory).filter_by(
            account_id=posted.id,
        ).count() == stored

    def test_an_older_days_is_held_against_that_day(self, auth_client, posted):
        """$990.00 for Jan 17, before the $240.00: $10.00 less, and no card to go to."""
        _types(auth_client, posted, "760.00")

        body = _types(auth_client, posted, "990.00", _JAN_17)

        assert _message(body) == (
            "Your bank and your records differ Checking · you typed $990.00 for Jan 17, 2026 "
            "$10.00 less than your records. Your balance has not changed."
        )

    def test_a_match_is_said_over_the_list_a_save_opens(self, auth_client, checking):
        """The $40.00 is there to tick, and $760.00 leaves it out: already true, so said."""
        body = _types(auth_client, checking, "760.00")

        assert "data-modal-auto-show" in body
        assert _message(body).startswith("Your bank and your records match")

    def test_a_difference_waits_for_that_list(self, auth_client, checking):
        """The $40.00 is there to tick, so the list opens alone and its save says it."""
        body = _types(auth_client, checking, "735.00")
        assert "data-modal-auto-show" in body
        assert _message(body) is None

        ticked = auth_client.post(f"/accounts/{checking.id}/reconcile", data={}, headers=_HX)

        assert ticked.status_code == 200
        assert _message(ticked.get_data(as_text=True)) == (
            "Your bank and your records differ Checking · you typed $735.00 for Jan 22, 2026 "
            "$25.00 less than your records. Your balance has not changed. See the difference"
        )

    def test_the_lists_save_says_nothing_once_a_file_has_answered(self, auth_client, checking):
        """Ticked later, from the page, after a file covered the day: no comparison is left."""
        _typed_on(checking, "735.00", _JAN_19)
        seed_import(checking, lines=[(_JAN_2, "-5.00"), (_JAN_20, "-9.00")])
        db.session.commit()

        ticked = auth_client.post(f"/accounts/{checking.id}/reconcile", data={}, headers=_HX)

        assert ticked.status_code == 200
        assert _message(ticked.get_data(as_text=True)) is None

    def test_a_balance_that_is_the_balance_says_nothing_of_it(self, auth_client, savings):
        """$1,250.00 typed for savings moves its figure, which is its own answer."""
        body = _types(auth_client, savings, "1250.00")

        assert _message(body) is None
        assert "$1,250" in body


class TestTheDashboard:
    """The caption under the hero's figure."""

    @pytest.mark.parametrize(("typed", "day", "said", "warns"), [
        ("760.00", _JAN_22, "matched your bank on Jan 22", False),
        ("735.00", _JAN_22, "your bank had $25.00 less on Jan 22", True),
        ("1000.00", _JAN_5, "last checked Jan 5", True),
    ])
    def test_it_says_how_the_last_check_came_out(  # pylint: disable=too-many-arguments
        self, auth_client, checking, *, typed, day, said, warns,
    ):
        """In the grid's words, and a warning where the grid warns.

        Pylint: ``too-many-arguments`` -- the row of the table beside two fixtures.
        """
        _typed_on(checking, typed, day)

        page = _get(auth_client, "/dashboard")

        caption = re.search(r'<span id="anchor-as-of"(.*?)</span>\s*(?:·|<br|</)', page, re.DOTALL)
        assert caption is not None
        assert said in _words(f"<span {caption.group(1)}")
        assert ("pulse-stale" in caption.group(1)) is warns
        assert "last updated" not in page


class TestTheCheckingPage:
    """The account's own page: its caption, its comparison, and the balances typed."""

    def test_the_caption(self, auth_client, checking):
        """How far the figure above is projected, and the grid's line under it."""
        _typed_on(checking, "735.00", _JAN_22)

        band = _get(auth_client, f"/accounts/{checking.id}/details/band")

        assert "projected through Jan 29" in _words(band)
        assert _line(band) == (
            "check-line check-line--off",
            "your bank had $25.00 less on Jan 22 · $40.00 not posted yet",
        )

    def test_the_comparison(self, auth_client, checking):
        """Both sides, what is left out, the difference, and that nothing moves."""
        _typed_on(checking, "735.00", _JAN_22)

        card = _get(auth_client, f"/accounts/{checking.id}/outstanding-difference")

        assert re.findall(r'<dd class="font-mono mb-0">(.*?)</dd>', card) == [
            "$735.00", "$760.00", "-$25.00",
        ]
        words = _words(card)
        assert "Does your bank agree?" in words
        assert "You typed Jan 22, 2026" in words
        assert (
            "Your records $1,000.00 opening, plus everything you have recorded up to that day"
        ) in words
        assert "Leaves out $40.00 you spent that your bank had not posted by that day." in words
        assert (
            "Your bank has less: something you spent is not recorded here, or money you "
            "recorded has not arrived. It shows here until you import a bank file that covers "
            "this day, and your balance does not change."
        ) in words

    def test_the_balances_typed(self, auth_client, checking, savings):
        """A plain list on Checking; savings keeps the log it had."""
        typed = _words(_get(auth_client, f"/accounts/{checking.id}/balance-history"))
        assert "Balances you typed" in typed
        assert "For You typed" in typed
        assert "none of them changes your balance" in typed

        kept = _words(_get(auth_client, f"/accounts/{savings.id}/balance-history"))
        assert "Balance history" in kept
        assert "As of Recorded" in kept
        assert "you typed" not in kept.lower()


class TestTheBankComparison:
    """Day by day beside the bank: a balance typed corrects nothing on Checking."""

    def _page(self, client, account):
        """The comparison of *account*, once a file for Jan 19 and 20 is in."""
        seed_import(account, lines=[(_JAN_19, "-5.00"), (_JAN_20, "-9.00")])
        db.session.commit()
        return _get(client, f"/accounts/{account.id}/statements/agreement")

    @staticmethod
    def _columns(page):
        """How many columns the head has, and each comparison row, spans counted."""
        head = page.split("<thead", 1)[1].split("</thead>", 1)[0]
        body = page.split("<tbody", 1)[1].split("</tbody>", 1)[0]
        rows = [
            sum(
                int(span.group(1)) if (span := re.search(r'colspan="(\d+)"', cell)) else 1
                for cell in re.findall(r"<t[dh]\b[^>]*>", row)
            )
            for row in re.findall(r"<tr\b.*?</tr>", body, re.DOTALL)
        ]
        return head.count("<th "), {count for count in rows if count}

    def test_checking_has_no_corrections(self, auth_client, checking):
        """Seven columns, every row as wide as the head, and no total of corrections."""
        page = self._page(auth_client, checking)

        assert "You corrected" not in page
        assert "your balance corrections moved" not in page
        assert self._columns(page) == (7, {7})
        assert 'colspan="7"' in _get(
            auth_client,
            f"/accounts/{checking.id}/statements/agreement/day?day={_JAN_19.isoformat()}",
        )

    @pytest.mark.usefixtures("seed_periods")
    def test_a_card_keeps_them(self, auth_client, seed_user):
        """Its typed balance moves what it owes, so the column is there to say so."""
        card = create_account_of_type(
            seed_user, db.session, "Credit Card", "Visa",
            anchor_balance=Decimal("-100.00"), observed_on=_JAN_2,
        )
        page = self._page(auth_client, card)

        assert "You corrected" in page
        assert "your balance corrections moved" in page
        assert self._columns(page) == (8, {8})
        assert 'colspan="8"' in _get(
            auth_client,
            f"/accounts/{card.id}/statements/agreement/day?day={_JAN_19.isoformat()}",
        )


class TestRestatingTheOpening:
    """On Checking the balance moves by the change; on savings a correction takes it up."""

    def _restates(self, client, account):
        """Save books that opened with $1,100.00, and return the page it lands on."""
        page = _get(client, f"/accounts/{account.id}/edit")
        opened_on = re.search(r'name="opened_on"[^>]*?value="([\d-]+)"', page, re.DOTALL)
        answer = client.post(f"/accounts/{account.id}/opening", data={
            "opened_on": opened_on.group(1), "opening_equity": "1100.00",
        }, follow_redirects=True)
        assert answer.status_code == 200
        return _words(page), _words(answer.get_data(as_text=True))

    def test_checking_moves_by_the_change(self, auth_client, checking):
        """100.00 more at the opening is $860.00 the bank should show, where it was $760.00."""
        form, saved = self._restates(auth_client, checking)

        assert "changing it changes your balance by the same amount" in form
        assert "Your balance is now that figure plus everything you have recorded since." in saved
        assert "$860.00" in _get(auth_client, f"/accounts/{checking.id}/anchor-display")

    def test_savings_keeps_its_words(self, auth_client, savings):
        """The balance typed since stands, and the change is a correction against it."""
        form, saved = self._restates(auth_client, savings)

        assert "the difference shows up as a correction against the first of them" in form
        assert "Your balance stays right" in saved
        assert "changes your balance" not in form

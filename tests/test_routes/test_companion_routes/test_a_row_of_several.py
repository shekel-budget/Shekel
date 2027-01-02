"""Several purchases of one row in one paycheck, on a companion's page (ruling#8074, step#6532).

"1A": one row, as the owner's grid has it, with their total and a small number, and opening it
lists each.  The page has no windows, so a line opens in place onto what may be done with it, and
a press on any of it is answered with the whole row.

Two cases.  Two pairs of Snow Boots, bills of $30.00 and $12.50: $42.50.  And Groceries, $600.00
set aside with $200.00 of it spent, beside a finished $40.00 purchase:
200 + 40 + 400 left = $640.00.
"""

from collections import Counter
from decimal import Decimal

import pytest

from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.routes._mobile_card import THE_CARD_PRESSED
from app.services import transaction_service
from app.utils.dates import display_today
from tests._empty import EMPTY_LIST
from tests._events import bought, matched, paid_in_part, payment_of, purchases_of
from tests._grid_reads import by_id, phone_id
from tests._statement_forms import ReconcileFormReader
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import add_txn, cancelled_by_hand, capture_sql_statements
from tests._the_only import the_only
from tests.figures.page import parsed

#: ``seed_periods_today``'s paycheck holding today.
_NOW = 4


@pytest.fixture(name="plan")
def _plan(seed_user, seed_periods_today):
    """Return what plans a visible amount of a name in today's paycheck, or *ahead* on."""
    def made(amount, name="Snow Boots", *, ahead=0, **said):
        row = add_txn(
            db.session, seed_user, seed_periods_today[_NOW + ahead], name, amount,
            **{"category_key": "Groceries", **said},
        )
        row.template.companion_visible = True
        db.session.commit()
        return row
    return made


@pytest.fixture(name="boots")
def _boots(plan):
    """The $30.00 pair and the $12.50 pair."""
    return plan("30.00"), plan("12.50")


@pytest.fixture(name="groceries")
def _groceries(plan):
    """$600.00 set aside with $200.00 spent, and a $40.00 purchase that is closed."""
    envelope, once = (
        plan(amount, "Groceries", is_envelope=True) for amount in ("600.00", "40.00")
    )
    bought(envelope, Decimal("200.00"), display_today(), description="Corner Market")
    bought(once, Decimal("40.00"), display_today(), description="Farm Stand")
    transaction_service.settle_transaction(once)
    db.session.commit()
    return envelope, once


def _html(answer, status=200):
    """What *answer* holds, refusing one of another *status*."""
    html = answer.get_data(as_text=True)
    assert answer.status_code == status, html[:400]
    return html


def _page(browser, period_id=None):
    """The companion's page of a paycheck, today's where none is named."""
    return _html(browser.get(f"/companion/period/{period_id}" if period_id else "/companion/"))


def _rows(html):
    """Every row a page or an answer draws, as what a tap on it presses."""
    return list(parsed(html).inside("mobile-txn-card"))


class _Drawn:
    """A row as a page or an answer draws it.

    Attributes:
        card: The element an answer replaces.
        heading: What a tap on the row presses.
        lines: What a tap on each line presses, by its plan's id.
    """

    def __init__(self, html, row):
        """Read *row*'s row off *html*."""
        self.pieces = dict(by_id(parsed(html)))
        self.card = self.pieces[phone_id(row)]
        self.heading = the_only(list(self.card.inside("mobile-txn-card")))
        self.lines = {
            int(line.attributes["data-mobile-txn-id"]): line
            for line in self.card.inside("box-line")
        }

    def opens(self, pressed):
        """What a tap on *pressed* opens, which it names."""
        return self.pieces[pressed.attributes["aria-controls"]]

    def says(self):
        """The row in words, and each line."""
        return self.heading.text(), [line.text() for line in self.lines.values()]

    def is_open(self):
        """The plans whose line is open, or ``None`` where the row itself is shut."""
        shown = {}
        for name, pressed in (("the row", self.heading), *self.lines.items()):
            shown[name] = "show" in self.opens(pressed).classes
            assert pressed.attributes["aria-expanded"] == ("true" if shown[name] else "false")
        return [name for name in self.lines if shown[name]] if shown["the row"] else None


def _press(browser, html, address, method="post", **typed):
    """Press the button of the form *html* draws for *address*, sending what it holds."""
    attribute = f'hx-{method}="{address}'
    start = html.index(attribute)
    reader = ReconcileFormReader()
    reader.feed(html[html.rindex("<form", 0, start):html.index("</form>", start)])
    target = html[start:].split('hx-target="', 1)[1].split('"', 1)[0]
    asked = html[start:].split('"', 2)[1]
    return target, getattr(browser, method)(asked, data=dict(reader.fields) | typed)


def _the_row_again(answer, row):
    """*answer* as it replaces *row*'s whole card, whichever line was pressed."""
    assert answer.headers["HX-Retarget"] == THE_CARD_PRESSED
    assert "HX-Trigger" not in answer.headers
    html = _html(answer)
    (only,) = parsed(html).children
    assert only.classes == {"mobile-card-wrapper"} and only.attributes["id"] == phone_id(row)
    return _Drawn(html, row)


class TestTheRow:
    """Their total and how many, shut, and a line for each inside it."""

    def test_one_row_for_both(self, companion_client, boots):
        """$42 and a small 2, in the words and the figure the owner's phone has."""
        html = _page(companion_client)
        drawn = _Drawn(html, boots[0])

        assert [one.text() for one in _rows(html)] == ["Snow Boots 2 $42"]
        assert drawn.heading.attributes["aria-label"] == "Snow Boots: $42.50 -- 2 purchases"
        assert list(drawn.lines) == [row.id for row in boots]
        assert drawn.is_open() is None
        assert drawn.says()[1] == [
            "Not paid yet $30.00 Checking", "Not paid yet $12.50 Checking",
        ]

    def test_every_id_is_on_the_page_once(self, companion_client, groceries):
        """The row, its lines, what each opens and every form in them."""
        ids = Counter(name for name, _ in by_id(parsed(_page(companion_client))))

        assert {f"card-tp-{row.id}" for row in groceries} <= set(ids)
        assert [name for name, times in ids.items() if times > 1] == EMPTY_LIST

    def test_what_one_line_opens_onto(self, companion_client, groceries):
        """The envelope its purchases, its add form and its close; the finished one its Undo."""
        envelope, once = groceries
        drawn = _Drawn(_page(companion_client), envelope)

        assert drawn.says() == (
            "Groceries 2 $640",
            [f"Closed {display_today().strftime('%b')} {display_today().day} $40.00 "
             "Checking · Farm Stand",
             "Still open $600.00 Checking · Corner Market · $200.00 spent, $400.00 left"],
        )
        of_the_open, of_the_closed = (
            drawn.opens(drawn.lines[row.id]) for row in (envelope, once)
        )
        assert "Corner Market $200.00" in of_the_open.text()
        assert "Farm Stand" not in of_the_open.text()
        assert list(of_the_open.inside("close-envelope"))
        assert "Undo, open it again" in of_the_closed.text()

    def test_the_bank_is_not_named(self, companion_client, seed_user, plan):
        """A companion is shown no bank line of the owner's (rulings R-CC130, R-CC132)."""
        tent, _stove = (plan(amount, "Camping", is_envelope=True) for amount in ("40.00", "9.00"))
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-40.00", posted_on=display_today(),
            description="POS DEBIT 0042 TRAIL SHOP", merchant="Trail Shop",
        )
        matched(line, bought(tent, Decimal("40.00"), display_today(), description="Tent"))
        db.session.commit()

        html = _page(companion_client)

        assert "Tent" in _Drawn(html, tent).lines[tent.id].text()
        assert "trail shop" not in html.lower()

    def test_a_cancelled_one_is_not_in_it(self, companion_client, plan, boots):
        """Only its owner sees it, to undo it (ruling#6683); with one left the row is that one."""
        third = plan("99.00")
        cancelled_by_hand(db.session, third)
        assert _Drawn(_page(companion_client), boots[0]).says()[0] == "Snow Boots 2 $42"
        cancelled_by_hand(db.session, boots[1])

        html = _page(companion_client)

        only = the_only(_rows(html))
        assert only.text() == "Snow Boots $30"
        assert only.attributes["data-mobile-txn-id"] == str(boots[0].id)
        assert list(parsed(html).inside("box-list")) == EMPTY_LIST

    def test_what_was_paid_early_is_in_the_paycheck_of_its_day(
        self, companion_client, plan, boots,
    ):
        """$10.00 of the next paycheck's $45.00, paid today: 30 + 12.50 + 10 = $52.50 here.

        And 45 - 10 = $35.00 there, where the row holds that alone (step#6537).
        """
        later = plan("45.00", ahead=1)
        paid_in_part(later, Decimal("10.00"), on=display_today())
        db.session.commit()

        here = _Drawn(_page(companion_client), boots[0])
        there = the_only(_rows(_page(companion_client, later.pay_period_id)))

        assert here.heading.attributes["aria-label"] == "Snow Boots: $52.50 -- 1 of 3 paid"
        assert "$10.00" in here.lines[later.id].text()
        assert there.text() == "Snow Boots $35"

    def test_it_reads_no_more_for_more_of_them(self, companion_client, plan, boots):
        """Two purchases and five ask the database the same number of questions."""
        def asked():
            page, statements = capture_sql_statements(lambda: _page(companion_client))
            return len(_Drawn(page, boots[0]).lines), len(statements)
        asked()
        held, for_two = asked()
        for amount in ("1.00", "2.00", "3.00"):
            plan(amount)
        asked()

        assert (held, asked()) == (2, (5, for_two))


class TestAPressInIt:
    """Answered with the whole row, its total too, open at the line pressed."""

    def test_each_marked_paid(self, companion_client, boots):
        """1/2 with the second one paid, then a check mark and 2 with both."""
        said = []
        for row in reversed(boots):
            target, answer = _press(
                companion_client, _page(companion_client), f"/transactions/{row.id}/mark-done",
            )
            drawn = _the_row_again(answer, row)
            assert (target, drawn.is_open()) == (f"#card-tp-{row.id}", [row.id])
            said.append(drawn.says()[0])

        assert said == ["Snow Boots 1/2 $42", "Snow Boots ✓ 2 $42"]
        db.session.expire_all()
        assert [payment_of(row).amount for row in boots] == [Decimal("30.00"), Decimal("12.50")]

    def test_a_purchase_added_changed_and_taken_off(self, companion_client, groceries):
        """$450.00 more spends 650 of 600: 650 + 40 = $690.  At $420.00, $660.  Off, $640.

        The purchase doors were answered at the line alone, which would leave the old total.
        """
        envelope, _once = groceries
        address = f"/transactions/{envelope.id}/entries"
        _, added = _press(
            companion_client, _page(companion_client), address,
            amount="450.00", description="Warehouse",
        )
        (newest,) = [
            one for one in purchases_of(envelope) if one.amount == Decimal("450.00")
        ]
        form = _html(companion_client.get(f"{address}?editing={newest.ref}&host=tp"))
        _, changed = _press(
            companion_client, form, f"{address}/{newest.ref}", "patch", amount="420.00",
        )
        removed = companion_client.delete(f"{address}/{newest.ref}?host=tp")

        for answer, total in ((added, "$690"), (changed, "$660"), (removed, "$640")):
            drawn = _the_row_again(answer, envelope)
            assert (drawn.says()[0], drawn.is_open()) == (f"Groceries 2 {total}", [envelope.id])

    def test_the_envelope_closed_and_opened_again(self, companion_client, groceries):
        """Closed gives the $400.00 left back: 200 + 40 = $240.  Its Undo is there at once."""
        envelope, _once = groceries
        _, closed = _press(
            companion_client, _page(companion_client), f"/transactions/{envelope.id}/close",
        )
        drawn = _the_row_again(closed, envelope)
        assert (drawn.says()[0], drawn.is_open()) == ("Groceries ✓ 2 $240", [envelope.id])

        _, opened = _press(
            companion_client, _html(closed), f"/transactions/{envelope.id}/reopen",
        )

        drawn = _the_row_again(opened, envelope)
        assert (drawn.says()[0], drawn.is_open()) == ("Groceries 2 $640", [envelope.id])

    def test_one_refused_says_why_over_the_row(self, companion_client, groceries):
        """$450.00 more was spent on another device since: 650 + 40 = $690, and it stays open.

        The close asked about the $400.00 that was left, so it is not made.
        """
        envelope, _once = groceries
        page = _page(companion_client)
        bought(envelope, Decimal("450.00"), display_today(), description="Warehouse")
        db.session.commit()

        _, answer = _press(companion_client, page, f"/transactions/{envelope.id}/close")

        html = _html(answer, 409)
        assert answer.headers["HX-Retarget"] == THE_CARD_PRESSED
        drawn = _Drawn(html, envelope)
        why = the_only(list(drawn.card.inside("alert")))
        assert "it was not closed" in why.text()
        assert (drawn.says()[0], drawn.is_open()) == ("Groceries 2 $690", [envelope.id])

    def test_one_cancelled_since_leaves_the_row_as_it_is_now(self, companion_client, boots):
        """It is no longer in their row, so the reason is over the one that is, shut."""
        page = _page(companion_client)
        cancelled_by_hand(db.session, boots[1])

        _, answer = _press(companion_client, page, f"/transactions/{boots[1].id}/mark-done")

        html = _html(answer, 400)
        assert answer.headers["HX-Retarget"] == THE_CARD_PRESSED
        heading = the_only(_rows(html))
        assert (heading.text(), heading.attributes["aria-expanded"]) == ("Snow Boots $30", "false")
        assert list(parsed(html).inside("alert"))
        assert payment_of(db.session.get(Transaction, boots[1].id)) is None

    def test_one_deleted_since_is_said_at_its_own_line(self, companion_client, auth_client, boots):
        """The answer has the id of that line, which the press names, and the others stay."""
        page = _page(companion_client)
        boots_gone = boots[1].id
        assert auth_client.delete(f"/transactions/{boots_gone}").status_code == 200

        target, answer = _press(
            companion_client, page, f"/transactions/{boots_gone}/mark-done",
        )

        (said,) = parsed(_html(answer, 404)).children
        assert "HX-Retarget" not in answer.headers
        assert target == f"#{said.attributes['id']}"
        assert target[1:] in dict(by_id(parsed(page)))


@pytest.mark.parametrize("is_spent, said", ((False, 1), (True, 0)))
def test_no_purchases_yet_is_said_only_where_it_is_so(companion_client, plan, is_spent, said):
    """$69.27 closed at its whole amount was paid, with no purchase under it."""
    coat = plan(
        "69.27", "Winter Coat", is_envelope=True,
        status_enum=StatusEnum.DONE if is_spent else None,
    )
    assert list(purchases_of(coat)) == EMPTY_LIST

    assert _page(companion_client).count("No purchases recorded yet") == said

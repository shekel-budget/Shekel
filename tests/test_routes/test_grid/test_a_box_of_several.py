"""A row that holds several purchases in one paycheck is one box, with a total and a list.

step#6532.

"I would like for both purchases to show in the same row and if in the same paycheck the same box
with their total. I would like to be able to see that they are separate purchases if I click on
the total" (ruling#7985); the small number beside it is ruling#8002's.

Every case is two pairs of Snow Boots, $30.00 and $12.50, in the paycheck holding today: $42.50.
A figure on the grid is in whole dollars, as every other there is, and its title has the cents.
"""

from decimal import Decimal

import pytest

from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.routes._refused_press import SAID_IN_THE_WINDOW_HEADER
from app.services import transaction_service
from tests._cards import add_card, add_savings
from tests._empty import EMPTY_LIST
from tests._events import paid_in_part, payment_of
from tests._form_controls import press
from tests._grid_reads import by_id, cell_id, grid_page, heading_id, read_address, read_again
from tests._popups import bills_popup
from tests._test_helpers import add_txn, create_transfer
from tests._the_only import the_only
from tests.figures.page import parsed

#: ``seed_periods_today``'s paycheck holding today.
_NOW = 4


@pytest.fixture(name="plan")
def _plan(seed_user, seed_periods_today):
    """Return what plans an amount of a name in today's paycheck, or *ahead* paychecks on."""
    def made(amount, name="Snow Boots", *, ahead=0, **said):
        row = add_txn(
            db.session, seed_user, seed_periods_today[_NOW + ahead], name, amount,
            **{"category_key": "Groceries", **said},
        )
        db.session.commit()
        return row
    return made


@pytest.fixture(name="boots")
def _boots(plan):
    """The $30.00 pair and the $12.50 pair."""
    return plan("30.00"), plan("12.50")


def _pieces(html):
    """``{id: element}`` of a page or of an answer."""
    return dict(by_id(parsed(html)))


def _html(answer, status=200):
    """What *answer* holds, refusing one of another *status*."""
    html = answer.get_data(as_text=True)
    assert answer.status_code == status, html[:400]
    return html


def _the(element, css_class):
    """The one element of *css_class* inside *element*."""
    return the_only(list(element.inside(css_class)))


def _opener(element):
    """The part of a cell a press opens it by."""
    return _the(element, "txn-open")


def _on_the_grid(client, row):
    """What the page draws of *row*'s box: its cell, its phone row and its Plan line, in words."""
    page = grid_page(client)
    pieces = _pieces(page)
    (plan_line,) = [
        line for line in pieces["plan-accordion"].inside("justify-content-between")
        if line.tag == "li"
    ]
    return pieces[cell_id(row)], pieces[heading_id(row)], plan_line


def _list_of(client, row, **asked):
    """The list a press on *row*'s box opens, as its element."""
    return _pieces(_html(client.get(f"/transactions/{row.id}/box", query_string=asked)))[
        "box-window"
    ]


def _lines(window):
    """Each line of a list in words, with the words of the button beside it."""
    return [
        [child.text() for child in line.children] for line in _the(window, "box-list").children
    ]


def _paid_in_the_list(client, row, headers=None):
    """Press Paid beside *row* in its box's list, sending what the button says it sends."""
    (button,) = [
        one for line in _the(_list_of(client, row), "box-list").children
        for one in line.children
        if one.attributes.get("hx-post") == f"/transactions/{row.id}/mark-done"
    ]
    assert button.attributes["hx-vals"] == '{"render": "box"}'
    assert (button.attributes["hx-target"], button.attributes["hx-swap"]) == (
        "#box-window", "outerHTML",
    )
    return client.post(
        button.attributes["hx-post"],
        data={"render": "box", "shown_in": row.pay_period_id}, headers=headers,
    )


class TestTheGridDrawsOneBox:
    """In the table, on a phone and on its Plan tab."""

    def test_their_total_and_how_many(self, auth_client, boots):
        """$42 and a small 2, once in each, with a press that lists them and no check."""
        first, second = boots

        cell, line, planned = _on_the_grid(auth_client, second)

        assert (cell.text(), line.text(), planned.text()) == (
            "$42 2", "Snow Boots 2 $42", "Snow Boots 2 $42",
        )
        assert _opener(cell).attributes["title"] == "$42.50 -- 2 purchases"
        assert line.attributes["aria-label"] == "Snow Boots: $42.50 -- 2 purchases"
        for opens in (_opener(cell), line):
            assert opens.attributes["data-txn-id"] == str(first.id)
            assert opens.attributes["data-box"] == "1"
        assert [*cell.inside("paybtn"), *line.inside("btn")] == EMPTY_LIST

    def test_as_each_is_paid(self, auth_client, boots):
        """One of two paid is 1/2 and has no check mark; both are a check mark and 2."""
        said = []
        for row in boots:
            transaction_service.settle_transaction(row)
            db.session.commit()
            cell, line, planned = _on_the_grid(auth_client, row)
            said.append((
                cell.text(), line.text(), planned.text(), _opener(cell).attributes["title"],
                "st-done" in _the(cell, "txn-chip").classes,
            ))

        assert said == [
            ("$42 1/2", "Snow Boots 1/2 $42", "Snow Boots 1/2 $42",
             "$42.50 -- 1 of 2 paid", False),
            ("$42 ✓ 2", "Snow Boots ✓ 2 $42", "Snow Boots ✓ 2 $42",
             "$42.50 -- 2 purchases, all paid", True),
        ]

    def test_money_in_is_deposits(self, auth_client, plan):
        """Two odd jobs, the first received."""
        jobs = [
            plan(amount, "Odd jobs", is_income=True, category_key="Salary")
            for amount in ("75.00", "20.00")
        ]
        before = _opener(_on_the_grid(auth_client, jobs[0])[0]).attributes["title"]
        transaction_service.settle_transaction(jobs[0])
        db.session.commit()
        after = _opener(_on_the_grid(auth_client, jobs[0])[0]).attributes["title"]

        assert (before, after) == ("$95.00 -- 2 deposits", "$95.00 -- 1 of 2 received")

    def test_all_of_it_on_the_card(self, auth_client, seed_user, boots):
        """CC where the check mark would be, as one bill on a card is drawn."""
        card = add_card(seed_user)
        for row in boots:
            transaction_service.mark_as_credit(row, card_account_id=card.id)
        db.session.commit()

        cell, line, planned = _on_the_grid(auth_client, boots[0])

        assert (cell.text(), line.text(), planned.text()) == (
            "$42 CC 2", "Snow Boots CC 2 $42", "Snow Boots CC 2 $42",
        )
        assert "st-credit" in _the(cell, "txn-chip").classes

    def test_a_live_one_beside_a_cancelled_one_is_drawn_as_itself(self, auth_client, plan):
        """$30 with its own check and no number, and a press that lists both.

        On a phone too; the Plan tab, which opens nothing, draws the live one.
        """
        live = plan("30.00")
        plan("99.00", status_enum=StatusEnum.CANCELLED)

        cell, line, planned = _on_the_grid(auth_client, live)

        assert (_opener(cell).text(), line.text(), planned.text()) == (
            "$30", "Snow Boots $30", "Snow Boots $30",
        )
        for opens in (_opener(cell), line):
            assert (opens.attributes["data-txn-id"], opens.attributes["data-box"]) == (
                str(live.id), "1",
            )
        assert [check.attributes["hx-post"] for check in cell.inside("paybtn")] == [
            f"/transactions/{live.id}/mark-done",
        ]

    def test_all_of_them_cancelled(self, auth_client, plan):
        """The grey word once, and a press that lists them, where each cancel is undone."""
        rows = [plan(amount, status_enum=StatusEnum.CANCELLED) for amount in ("30.00", "12.50")]
        pieces = _pieces(grid_page(auth_client))

        cell, line = pieces[cell_id(rows[0])], pieces[heading_id(rows[0])]

        assert (cell.text(), line.text()) == ("Cancelled", "Snow Boots Cancelled")
        assert _opener(cell).attributes["data-box"] == line.attributes["data-box"] == "1"

    def test_a_row_of_one_names_no_list(self, auth_client, plan):
        """Its press opens its own window, as it always did."""
        row = plan("30.00")

        cell, line, _planned = _on_the_grid(auth_client, row)

        assert "data-box" not in _opener(cell).attributes
        assert "data-box" not in line.attributes

    def test_two_transfers_keep_a_cell_each(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$25.00 and $40.00 to Savings stand in one cell of the table, each with its own press."""
        checking, savings = seed_user["account"], add_savings(seed_user)
        sent = [
            create_transfer(
                seed_user, checking, savings, seed_periods_today[_NOW], Decimal(amount),
            ) for amount in ("25.00", "40.00")
        ]
        db.session.commit()
        pieces = _pieces(grid_page(auth_client))

        assert [
            _opener(pieces[f"xfer-leg-{one.id}-{checking.id}-{one.pay_period_id}"]).text()
            for one in sent
        ] == ["$25", "$40"]


class TestAChangeToOneDrawsTheWholeBox:
    """Every answer that draws a cell or a row again draws what is in it with it."""

    def test_paid_in_one_ones_own_window(self, auth_client, boots):
        """The answer is the box: $42, and one of two paid."""
        answer = auth_client.post(f"/transactions/{boots[1].id}/mark-done")

        assert _opener(parsed(_html(answer))).text() == "$42 1/2"

    def test_an_amount_changed(self, auth_client, boots):
        """$12.50 made $20.00: 30 + 20 = $50."""
        save = press(bills_popup(auth_client, boots[1]), "Save", estimated_amount="20.00")

        assert _opener(parsed(_html(save.send(auth_client)))).text() == "$50 2"

    def test_what_a_phone_is_sent_for_it(self, auth_client, boots):
        """The read after a change draws the row's own line, by its id, as the page would."""
        page = grid_page(auth_client)
        auth_client.post(f"/transactions/{boots[0].id}/mark-done")

        read = _pieces(_html(read_again(auth_client, read_address(page, "phone-read"))))

        assert read[heading_id(boots[0])].text() == "Snow Boots 1/2 $42"
        assert read[heading_id(boots[0])].attributes["hx-swap-oob"] == "true"

    def test_one_in_another_paycheck_is_no_part_of_it(self, auth_client, boots, plan):
        """A third pair, $45.00 a paycheck on, is a cell of its own in the same row."""
        later = plan("45.00", ahead=1)

        here = auth_client.get(f"/transactions/{boots[0].id}/cell")
        there = auth_client.get(f"/transactions/{later.id}/cell")

        assert [_opener(parsed(_html(one))).text() for one in (here, there)] == ["$42 2", "$45"]


class TestTheList:
    """What a press on the total opens."""

    def test_it_says_the_total_and_a_line_for_each(self, auth_client, boots, seed_user):
        """Opened by either, it is the same: each line opens that one's own window in its place."""
        windows = [_list_of(auth_client, row) for row in boots]

        assert windows[0] == windows[1]
        window = windows[0]
        where = seed_user["account"].name
        payday = boots[0].pay_period.start_date
        assert window.attributes["data-item-name"] == "Snow Boots"
        assert _the(window, "item-window__name").text() == (
            f"Snow Boots {payday:%b} {payday.day} paycheck"
        )
        assert _the(window, "item-window__amount").text() == "$42.50"
        assert _the(window, "item-window__said").text() == "$42.50 still to pay"
        assert _lines(window) == [
            [f"Not paid yet $30.00 {where}", "Paid"], [f"Not paid yet $12.50 {where}", "Paid"],
        ]
        assert [
            (line.attributes["hx-get"], line.attributes["hx-target"], line.attributes["hx-swap"])
            for line in window.inside("box-line")
        ] == [(f"/transactions/{row.id}/full-edit", "#box-window", "outerHTML") for row in boots]

    def test_a_cancelled_one_is_listed_and_not_counted(self, auth_client, boots, plan):
        """Last, by the grey word, with no amount and no Paid; the total is the other two's."""
        gone = plan("99.00", status_enum=StatusEnum.CANCELLED)

        window = _list_of(auth_client, boots[0])

        assert _the(window, "item-window__amount").text() == "$42.50"
        assert [line.attributes["id"] for line in window.inside("box-line")] == [
            f"box-line-{row.id}" for row in (*boots, gone)
        ]
        assert len(_lines(window)[2]) == 1
        assert _lines(window)[2][0].startswith("Cancelled ")
        assert "$" not in _lines(window)[2][0]

    def test_with_every_one_cancelled_it_says_no_total(self, auth_client, plan):
        """Each is there to be opened, and nothing is said to be paid."""
        rows = [plan(amount, status_enum=StatusEnum.CANCELLED) for amount in ("30.00", "12.50")]

        window = _list_of(auth_client, rows[0])

        assert len(_lines(window)) == 2
        assert [
            *window.inside("item-window__amount"), *window.inside("item-window__said"),
        ] == EMPTY_LIST

    def test_what_was_planned_where_one_came_to_another_amount(self, auth_client, boots):
        """$30.00 planned and $31.00 paid: $43.50, planned $42.50."""
        transaction_service.settle_transaction(boots[0], submitted=Decimal("31.00"))
        db.session.commit()

        window = _list_of(auth_client, boots[0])

        assert _the(window, "item-window__amount").text() == "$43.50 planned $42.50"

    def test_it_is_the_paychecks_it_was_opened_from(self, auth_client, boots, plan):
        """One in another paycheck is not in it, and the list says which cell it lands in."""
        later = plan("45.00", ahead=1)
        now = boots[0].pay_period_id

        window = _list_of(auth_client, boots[0], shown_in=now)

        assert later.template_id == boots[0].template_id
        assert f"box-line-{later.id}" not in dict(by_id(window))
        assert window.attributes["data-shown-in"] == str(now)

    def test_another_owners_is_not_found(
        self, auth_client, second_auth_client, boots,
    ):
        """404 as for one that is not there; its own owner has it at the same address."""
        address = f"/transactions/{boots[0].id}/box"

        assert [
            client.get(address).status_code for client in (second_auth_client, auth_client)
        ] == [404, 200]
        assert auth_client.get("/transactions/999999999/box").status_code == 404

    def test_a_companion_has_none(self, companion_client, boots):
        """Their page has no window (ruling#8074), and the address is the owner's alone."""
        boots[0].template.companion_visible = True
        db.session.commit()

        assert companion_client.get(f"/transactions/{boots[0].id}/box").status_code == 404


class TestPaidInTheList:
    """It marks that one, the list stays, and the grid is drawn again behind it."""

    def test_one_then_the_other(self, auth_client, boots):
        """$30.00 paid and $12.50 still to pay, then all of it, and the cell with each."""
        said = []
        for row in boots:
            answer = _paid_in_the_list(auth_client, row)
            pieces = _pieces(_html(answer))
            assert "balanceChanged" in answer.headers["HX-Trigger"]
            cell = pieces[cell_id(row)]
            assert cell.attributes["hx-swap-oob"] == "true"
            said.append((
                _the(pieces["box-window"], "item-window__said").text(), cell.text(),
                [words[1:] for words in _lines(pieces["box-window"])],
            ))

        assert said == [
            ("$30.00 paid, $12.50 still to pay", "$42 1/2", [[], ["Paid"]]),
            ("All paid", "$42 ✓ 2", [[], []]),
        ]
        db.session.expire_all()
        assert [payment_of(row).amount for row in boots] == [Decimal("30.00"), Decimal("12.50")]

    @pytest.mark.parametrize("from_a_box", (True, False))
    def test_one_that_cannot_be_says_why_in_the_list(self, auth_client, boots, from_a_box):
        """Cancelled in another tab: the reason at the list's top, and nothing recorded.

        The page's script marks a press of a window a box opened; one it did not mark is
        answered as a cell's always was.
        """
        row = boots[1]
        window = _list_of(auth_client, row)
        assert "popup-refusal" in dict(by_id(window))
        assert auth_client.post(f"/transactions/{row.id}/cancel").status_code == 200

        answer = auth_client.post(
            f"/transactions/{row.id}/mark-done", data={"render": "box"},
            headers={SAID_IN_THE_WINDOW_HEADER: "1"} if from_a_box else None,
        )

        said = _html(answer, 400)
        assert (answer.headers.get("HX-Retarget") == "#popup-refusal") is from_a_box
        assert ('role="alert"' in said) is from_a_box
        db.session.expire_all()
        assert payment_of(db.session.get(Transaction, row.id)) is None

    def test_a_companion_that_asks_for_the_list_is_not_given_it(self, companion_client, boots):
        """It is their own press on their own card: answered with that, and with no window."""
        boots[0].template.companion_visible = True
        db.session.commit()

        answer = companion_client.post(
            f"/transactions/{boots[0].id}/mark-done", data={"render": "box"},
        )

        assert "box-window" not in _html(answer)


class TestOneThatIsInTwoPaychecks:
    """$10.00 of the next paycheck's $45.00 is paid in this one, beside the two pairs here.

    What is paid counts in the paycheck of its day (step#6537), so one plan is in the
    boxes of two: 30 + 12.50 + 10 = $52.50 here, and 45 - 10 = $35.00 there.
    """

    @pytest.fixture(name="later")
    def _later(self, plan, boots):
        """The next paycheck's $45.00, $10.00 of it paid on this one's payday."""
        row = plan("45.00", ahead=1)
        paid_in_part(row, Decimal("10.00"), on=boots[0].pay_period.start_date)
        db.session.commit()
        return row

    def test_each_cell_has_its_share(self, auth_client, boots, later):
        """And each says it has a plan that is elsewhere too; what waits alone has its check."""
        pieces = _pieces(grid_page(auth_client))

        drawn = [pieces[cell_id(row)] for row in (boots[0], later)]

        assert [cell.text() for cell in drawn] == ["$52 1/3", "$35 ✓"]
        assert _the(drawn[1], "paybtn").tag == "button"
        assert ["data-divided" in cell.attributes for cell in drawn] == [True, True]

    def test_the_list_has_its_share_and_its_day(self, auth_client, boots, later):
        """A line of the $10.00 on its day, and the $35.00 still to pay is not in the total."""
        paid_on = boots[0].pay_period.start_date

        window = _list_of(auth_client, later, shown_in=boots[0].pay_period_id)

        assert _the(window, "item-window__amount").text() == "$52.50"
        (line,) = [words for words in _lines(window) if "$10.00" in words[0]]
        assert line[0].startswith(f"Paid {paid_on:%b} {paid_on.day} $10.00")
        assert "data-divided" in window.attributes

    def test_one_paid_on_another_paychecks_day(self, auth_client, plan):
        """The next paycheck's, paid today: it goes to today's, so the page is asked for again.

        The list is answered all the same, without it.
        """
        first, second = plan("45.00", ahead=1), plan("20.00", ahead=1)

        answer = _paid_in_the_list(auth_client, first)

        window = _pieces(_html(answer))["box-window"]
        assert "gridRefresh" in answer.headers["HX-Trigger"]
        assert [line.attributes["id"] for line in window.inside("box-line")] == [
            f"box-line-{second.id}",
        ]
        assert _the(window, "item-window__amount").text() == "$20.00"


class TestTheWayBack:
    """A window opened from a list leads back to it."""

    def test_one_of_several_names_its_list(self, auth_client, boots):
        """In the window's own place, whichever it is."""
        for row in boots:
            back = _the(parsed(bills_popup(auth_client, row)), "box-back")
            assert back.text() == "Back to Snow Boots"
            assert back.attributes["hx-get"] == f"/transactions/{row.id}/box"
            assert back.attributes["hx-target"] == f"#txn-full-edit-{row.id}"
            assert back.attributes["hx-swap"] == "outerHTML"

    def test_one_beside_a_cancelled_one_does_too(self, auth_client, plan):
        """Each of the two is reached by the list, so each leads back to it."""
        for row in (plan("30.00"), plan("99.00", status_enum=StatusEnum.CANCELLED)):
            assert "Back to Snow Boots" in bills_popup(auth_client, row)

    def test_one_alone_names_none(self, auth_client, plan):
        """There is no list behind it."""
        assert "box-back" not in bills_popup(auth_client, plan("30.00"))

"""A one-time expense says whether it comes out of Unplanned, and takes another answer (step#6129).

ruling#7574: one line of words on its popup, with the other answers behind Change, and the same
line in Add Transaction.  $350.00 is set aside in the running paycheck, and
each amount in the words is worked by hand from what the case records.  Which figures the words
are made of is :mod:`tests.test_services.test_unplanned_answer`'s.

``seed_periods_today`` puts today in paycheck 4 of 10.
"""

from dataclasses import dataclass
from decimal import Decimal

import pytest
from flask.testing import FlaskClient

from app import ref_cache
from app.enums import OneTimeAnswerEnum, TxnTypeEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import pay_calendar
from app.services.one_off import RowToPlace, place_row_of
from app.services.one_time_answer import (
    COMES_OUT,
    NOT_ASKED,
    OneTimeTerms,
    terms_of,
)
from tests._cards import add_card, add_savings
from tests._events import paid
from tests._form_controls import press
from tests._grid_reads import by_id
from tests._popups import bills_popup
from tests._statement_forms import form_fields
from tests._test_helpers import add_txn, leftover_answer_for, make_expense_template
from tests._unplanned import bought_once, set_aside
from tests.figures.page import parsed
from tests.test_routes._add_window import AddWindow

_RUNNING = 4
_ON_TOP = OneTimeTerms(OneTimeAnswerEnum.ON_TOP)
_LEFT_OUT = OneTimeTerms(OneTimeAnswerEnum.LEFT_OUT)

#: The two fields the line posts: the answer picked, and the one it was drawn with.
_ANSWER, _DRAWN = "one_time_answer_id", "one_time_answer_id_as_rendered"


def _id_of(answer):
    """The id a form posts *answer* as."""
    return str(ref_cache.one_time_answer_id(answer))


@pytest.fixture(name="unplanned")
def _unplanned(seed_user, seed_periods_today):
    """The $350.00 set aside in the running paycheck."""
    _item, (row,) = set_aside(seed_user, seed_periods_today[_RUNNING])
    return row


def _all(element):
    """Yield every element inside *element*, in page order."""
    for child in element.children:
        yield child
        yield from _all(child)


@dataclass(frozen=True)
class _Line:
    """The line of words a page draws.

    Attributes:
        in_view: What it says as it opens.
        behind: What it would say with each answer picked, by the answer.
        offers: What the answers behind Change say, by the answer.
    """

    in_view: str
    behind: "dict[OneTimeAnswerEnum, str]"
    offers: "dict[OneTimeAnswerEnum, str]"


def _line(html):
    """The line *html* draws, or ``None`` where it draws none."""
    boxes = [e for e in _all(parsed(html)) if "data-unplanned-answer" in e.attributes]
    if not boxes:
        return None
    (box,) = boxes
    said = {
        e.attributes["data-answer"]: e for e in _all(box) if "data-answer" in e.attributes
    }
    (in_view,) = [e.text() for e in said.values() if "d-none" not in e.classes]
    choices = {
        next(e for e in _all(label) if e.tag == "input").attributes["value"]: label.text()
        for label in _all(box) if label.tag == "label"
    }
    return _Line(
        in_view,
        {answer: said[_id_of(answer)].text() for answer in OneTimeAnswerEnum},
        {answer: choices[_id_of(answer)] for answer in OneTimeAnswerEnum},
    )


def _named(paycheck):
    """*paycheck* as the words name it: "Dec 17"."""
    return f"{paycheck.start_date:%b} {paycheck.start_date.day}"


def _day(row):
    """*row*'s paycheck, as :func:`_named` has it."""
    return _named(row.pay_period)


def _stored(row):
    """What *row* says as it is stored."""
    db.session.expire_all()
    return terms_of(db.session.get(Transaction, row.id))


@dataclass(frozen=True)
class _Case:
    """An expense beside another that comes out of the same $350.00.

    Attributes:
        cost: What it is planned at.
        others: What the other one is planned at, if there is one.
        is_paid: Whether it is paid.
        is_closed: Whether the $350.00 is closed.
    """

    cost: str
    others: "str | None" = None
    is_paid: bool = False
    is_closed: bool = False

    def drawn(self, client, seed_user, unplanned):
        """The line on its popup."""
        if self.others:
            bought_once(seed_user, unplanned.pay_period, "Order", planned=self.others)
        row = bought_once(
            seed_user, unplanned.pay_period, "Tires", planned=self.cost, is_envelope=False,
        )
        if self.is_paid:
            paid(row)
        if self.is_closed:
            paid(unplanned)
        db.session.commit()
        return _line(bills_popup(client, row))


@pytest.mark.parametrize("case, says", [
    pytest.param(_Case("80.00"), "It takes $80.00 of {day}'s $350.00.", id="covered"),
    pytest.param(
        _Case("80.00", is_paid=True), "It took $80.00 of {day}'s $350.00.", id="covered, paid",
    ),
    # 1,350 - 350 = $1,000.00.
    pytest.param(
        _Case("1350.00"),
        "Later balances fall by $1,000.00, the part {day}'s $350.00 doesn't cover.",
        id="more than all of it",
    ),
    # 350 - 300 = $50.00 left, and 80 - 50 = $30.00 past it.
    pytest.param(
        _Case("80.00", others="300.00"),
        "Later balances fall by $30.00, the part the $50.00 left of {day}'s $350.00 "
        "doesn't cover.",
        id="more than is left",
    ),
    pytest.param(
        _Case("80.00", others="300.00", is_paid=True),
        "Later balances fell by $30.00, the part the $50.00 left of {day}'s $350.00 "
        "didn't cover.",
        id="more than is left, paid",
    ),
    pytest.param(
        _Case("80.00", others="360.00"),
        "Later balances fall by all $80.00. Nothing is left of {day}'s $350.00.",
        id="none is left",
    ),
    pytest.param(
        _Case("80.00", others="360.00", is_paid=True),
        "Later balances fell by all $80.00. Nothing is left of {day}'s $350.00.",
        id="none is left, paid",
    ),
    pytest.param(_Case("0.00"), "It takes nothing from {day}'s $350.00.", id="planned at $0"),
    # Closed, what was left of it went back: it took what it took, whether paid yet or not.
    pytest.param(
        _Case("80.00", is_closed=True), "It took $80.00 of {day}'s $350.00.",
        id="covered, and closed since",
    ),
    # 400 - 350 = $50.00.
    pytest.param(
        _Case("400.00", is_closed=True),
        "It took all of {day}'s $350.00, and went $50.00 past it.",
        id="more than all of it, and closed since",
    ),
    pytest.param(
        _Case("80.00", others="300.00", is_closed=True),
        "It took the $50.00 left of {day}'s $350.00, and went $30.00 past it.",
        id="more than was left, and closed since",
    ),
    pytest.param(
        _Case("80.00", others="360.00", is_closed=True),
        "Nothing was left of {day}'s $350.00 for it.",
        id="none was left, and closed since",
    ),
])
def test_what_coming_out_of_it_does(auth_client, seed_user, unplanned, case, says):
    """Said in view, and beside the answer behind Change in the same words."""
    line = case.drawn(auth_client, seed_user, unplanned)

    said = f"Comes out of Unplanned {says.format(day=_day(unplanned))}"
    assert line.in_view == said
    assert line.offers[OneTimeAnswerEnum.COMES_OUT] == said


@pytest.mark.parametrize("case, says", [
    pytest.param(
        _Case("80.00", others="300.00"),
        "Later balances fall by all $80.00. {day}'s $350.00 stays for everything else.",
        id="open",
    ),
    pytest.param(
        _Case("80.00", is_paid=True),
        "Later balances fell by all $80.00. {day}'s $350.00 stays for everything else.",
        id="paid",
    ),
    pytest.param(
        _Case("0.00"), "{day}'s $350.00 stays for everything else.", id="planned at $0",
    ),
    pytest.param(
        _Case("80.00", is_closed=True), "{day}'s $350.00 was left for everything else.",
        id="closed since",
    ),
])
def test_what_being_on_top_of_it_would_do(auth_client, seed_user, unplanned, case, says):
    """Behind Change on an expense that comes out, and what its line says once it is picked."""
    line = case.drawn(auth_client, seed_user, unplanned)

    said = f"On top of Unplanned {says.format(day=_day(unplanned))}"
    assert line.offers[OneTimeAnswerEnum.ON_TOP] == said
    assert line.behind[OneTimeAnswerEnum.ON_TOP] == said


@pytest.mark.parametrize("is_closed, says", [
    (False, ("It added $34.40 to {day}'s $350.00, so later balances don't rise yet.",
             "Later balances rose by all $34.40. {day}'s $350.00 stays for everything else.")),
    (True, ("It added $34.40 to {day}'s $350.00.",
            "{day}'s $350.00 was left for everything else.")),
])
def test_what_a_refund_does(auth_client, seed_user, unplanned, is_closed, says):
    """Written down as an expense of its own, below $0.00: coming out of it, and on top."""
    row = bought_once(seed_user, unplanned.pay_period, "Boots back", "-34.40")
    paid(row)
    if is_closed:
        paid(unplanned)
    db.session.commit()

    line = _line(bills_popup(auth_client, row))

    comes_out, on_top = (one.format(day=_day(unplanned)) for one in says)
    assert line.in_view == f"Comes out of Unplanned {comes_out}"
    assert line.offers[OneTimeAnswerEnum.ON_TOP] == f"On top of Unplanned {on_top}"


@pytest.mark.parametrize("order_and_close, says", [
    # 464.81 - 350 = $114.81 over without it, and 114.81 - 34.40 = $80.41 over with it.
    pytest.param(
        ("464.81", False),
        "Later balances rose by all $34.40. Without it, {day}'s $350.00 is $114.81 over.",
        id="over by more",
    ),
    # 370 - 350 = $20.00 over without it, and 34.40 - 20 = $14.40 is left.
    pytest.param(
        ("370.00", False),
        "Later balances rose by $20.00. Without it, {day}'s $350.00 is $20.00 over. The other "
        "$14.40 is left in it.",
        id="over by less",
    ),
    pytest.param(
        ("464.81", True), "It made up $34.40 of the $114.81 that went past {day}'s $350.00.",
        id="over by more, and closed since",
    ),
    pytest.param(
        ("370.00", True),
        "It made up the $20.00 that went past {day}'s $350.00, and added $14.40 to it.",
        id="over by less, and closed since",
    ),
])
def test_what_a_refund_does_where_the_money_is_over(
    auth_client, seed_user, unplanned, order_and_close, says,
):
    """It lowers how far over it is first, which later balances had fallen by.

    Beside an order at the first of *order_and_close*, the money closed since where the
    second says so.
    """
    others, is_closed = order_and_close
    bought_once(seed_user, unplanned.pay_period, "Order", planned=others)
    row = bought_once(seed_user, unplanned.pay_period, "Boots back", "-34.40")
    paid(row)
    if is_closed:
        paid(unplanned)
    db.session.commit()

    line = _line(bills_popup(auth_client, row))

    assert line.in_view == f"Comes out of Unplanned {says.format(day=_day(unplanned))}"


class TestItsPopup:
    """The line on an expense's own popup, planned or paid."""

    def test_the_answer_it_has_is_the_one_in_view(self, auth_client, seed_user, unplanned):
        """Left out of his average: said so, with no figure, and its button is the pressed one."""
        row = bought_once(
            seed_user, unplanned.pay_period, "Roof", planned="900.00",
            answer=OneTimeAnswerEnum.LEFT_OUT,
        )

        popup = bills_popup(auth_client, row)

        assert _line(popup).in_view == (
            "On top, and not in my average The same as on top. Your average leaves it out, "
            "for something you're paid back for."
        )
        assert press(popup, "Save").posted[_ANSWER] == [_id_of(OneTimeAnswerEnum.LEFT_OUT)]

    def test_why_one_added_ahead_is_on_top(self, auth_client, seed_user, seed_periods_today):
        """Added today to a paycheck not begun: the reason is on the line, not behind Change."""
        _item, (ahead,) = set_aside(seed_user, seed_periods_today[_RUNNING + 1])
        row = bought_once(
            seed_user, ahead.pay_period, "Tires", planned="80.00",
            answer=OneTimeAnswerEnum.ON_TOP,
        )

        line = _line(bills_popup(auth_client, row))

        does = f"Later balances fall by all $80.00. {_day(ahead)}'s $350.00 stays for " \
            "everything else."
        assert line.in_view == (
            f"On top of Unplanned You added it before its paycheck began. {does}"
        )
        assert line.offers[OneTimeAnswerEnum.ON_TOP] == f"On top of Unplanned {does}"

    @pytest.mark.usefixtures("unplanned")
    def test_a_paycheck_with_none(self, auth_client, seed_user, seed_periods_today):
        """The next paycheck has nothing set aside, and each answer says so."""
        row = bought_once(
            seed_user, seed_periods_today[_RUNNING + 1], "Tires", planned="80.00",
        )

        line = _line(bills_popup(auth_client, row))

        assert line.in_view == (
            f"Comes out of Unplanned There is no Unplanned money in {_day(row)}'s paycheck for "
            "it to come out of."
        )
        assert line.offers[OneTimeAnswerEnum.ON_TOP] == (
            f"On top of Unplanned There is no Unplanned money in {_day(row)}'s paycheck for it "
            "to be on top of."
        )

    def test_one_that_moved_on_from_before_there_was_any(
        self, auth_client, seed_user, seed_periods_today, unplanned,
    ):
        """Last paycheck's repair waits in this one, whose $350.00 it takes nothing from.

        So the paycheck with none is named, and is not the one the repair is in.
        """
        before = seed_periods_today[_RUNNING - 1]
        repair = bought_once(seed_user, unplanned.pay_period, "Repair", planned="200.00")
        repair.comes_out_of_period_id = before.id
        db.session.commit()

        assert _line(bills_popup(auth_client, repair)).in_view == (
            "Comes out of Unplanned There is no Unplanned money in "
            f"{_named(before)}'s paycheck for it to come out of."
        )

    def test_it_says_what_he_calls_the_money(self, auth_client, seed_user, seed_periods_today):
        """His item is "Surprises"."""
        _item, (row,) = set_aside(seed_user, seed_periods_today[_RUNNING], name="Surprises")

        line = _line(bills_popup(
            auth_client, bought_once(seed_user, row.pay_period, "Tires", planned="80.00"),
        ))

        assert line.in_view.startswith("Comes out of Surprises ")

    def test_none_where_nothing_is_set_aside(self, auth_client, seed_user, seed_periods_today):
        """An expense of an owner who sets nothing aside, and the money's own popup."""
        row = bought_once(seed_user, seed_periods_today[_RUNNING], "Tires", planned="80.00")
        assert _line(bills_popup(auth_client, row)) is None

        _item, (money,) = set_aside(seed_user, seed_periods_today[_RUNNING])
        assert _line(bills_popup(auth_client, money)) is None


class TestPickedOnItsPopup:
    """Save, with the answer picked or left as it was drawn."""

    @pytest.fixture(name="bill")
    def _bill(self, seed_user, unplanned):
        """An $80.00 bill that comes out of the money."""
        return bought_once(
            seed_user, unplanned.pay_period, "Repair", planned="80.00", is_envelope=False,
        )

    @staticmethod
    def _save(client, popup, **typed):
        """Press Save on *popup* with *typed*."""
        saved = press(popup, "Save", **typed).send(client)
        assert saved.status_code == 200, saved.get_data(as_text=True)[:400]
        return saved

    @pytest.mark.parametrize("is_paid", [False, True])
    @pytest.mark.parametrize("picked", [_ON_TOP, _LEFT_OUT])
    def test_a_pick_is_saved(self, auth_client, bill, is_paid, picked):
        """On a planned bill's popup and on a paid one's, and the grid is told to read again."""
        if is_paid:
            paid(bill)
            db.session.commit()

        saved = self._save(
            auth_client, bills_popup(auth_client, bill), one_time_answer_id=_id_of(picked.answer),
        )

        assert _stored(bill) == picked
        assert "balanceChanged" in saved.headers["HX-Trigger"]

    @pytest.mark.parametrize("picked", [_ON_TOP, _LEFT_OUT])
    def test_a_pick_is_saved_on_one_added_to_a_row_that_repeats(
        self, auth_client, seed_user, unplanned, picked,
    ):
        """$80.00 added beside Clothes' own $50.00: its window offers the same answers."""
        clothes = make_expense_template(
            db.session, seed_user, amount="50.00", name="Clothes",
            category_key="Groceries", is_envelope=True,
        )
        added = place_row_of(
            clothes, pay_calendar.calendar_for(seed_user["user"].id).period_by_id(
                unplanned.pay_period_id,
            ),
            RowToPlace(Decimal("80.00"), COMES_OUT), scenario_id=seed_user["scenario"].id,
        )
        db.session.commit()

        self._save(
            auth_client, bills_popup(auth_client, added),
            one_time_answer_id=_id_of(picked.answer),
        )

        assert _stored(added) == picked

    def test_a_pick_stands_when_the_same_save_moves_it(
        self, auth_client, seed_user, seed_periods_today, unplanned,
    ):
        """On top, moved ahead and told to come out: it comes out of the later paycheck.

        A move alone to a paycheck not begun leaves it on top.
        """
        row = bought_once(
            seed_user, unplanned.pay_period, "Repair", planned="80.00", is_envelope=False,
            answer=OneTimeAnswerEnum.ON_TOP,
        )
        ahead = seed_periods_today[_RUNNING + 2]

        self._save(
            auth_client, bills_popup(auth_client, row), pay_period_id=str(ahead.id),
            one_time_answer_id=_id_of(OneTimeAnswerEnum.COMES_OUT),
        )

        assert _stored(row) == COMES_OUT
        assert row.pay_period_id == ahead.id

    def test_a_pick_that_moves_on_from_an_ended_paycheck(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Told to come out as it leaves last paycheck: it comes out of last paycheck's."""
        before, running = seed_periods_today[_RUNNING - 1:_RUNNING + 1]
        set_aside(seed_user, before, running)
        row = bought_once(
            seed_user, before, "Repair", planned="80.00", is_envelope=False,
            answer=OneTimeAnswerEnum.ON_TOP,
        )

        self._save(
            auth_client, bills_popup(auth_client, row), pay_period_id=str(running.id),
            one_time_answer_id=_id_of(OneTimeAnswerEnum.COMES_OUT),
        )

        assert _stored(row) == OneTimeTerms(OneTimeAnswerEnum.COMES_OUT, before.id)

    def test_a_move_alone_sets_it_again(self, auth_client, seed_periods_today, bill):
        """Put off to a paycheck not begun: on top, though the form posts what was drawn."""
        self._save(
            auth_client, bills_popup(auth_client, bill),
            pay_period_id=str(seed_periods_today[_RUNNING + 1].id),
        )

        assert _stored(bill) == _ON_TOP

    @pytest.mark.parametrize("sent", [
        pytest.param({_ANSWER: "2"}, id="without the one it was drawn with"),
        pytest.param({_ANSWER: "99", _DRAWN: "1"}, id="an answer there is none of"),
    ])
    def test_what_no_form_sends_is_refused(self, auth_client, bill, sent):
        """One of the three is always picked, so alone it cannot be told from the one drawn."""
        refused = auth_client.patch(
            f"/transactions/{bill.id}", data={**sent, "version_id": bill.version_id},
        )

        assert refused.status_code in {400, 422}
        assert _stored(bill) == COMES_OUT


@dataclass(frozen=True)
class _AddForm:
    """Add Transaction on a new row, with the part of it that asks for its line again.

    Attributes:
        client: The owner's client.
        window: The window.
    """

    client: FlaskClient
    window: AddWindow

    @property
    def asker(self):
        """The part of the form that asks for its line again."""
        (asker,) = [
            e for e in _all(parsed(self.window.html))
            if (e.attributes.get("hx-get") or "").endswith("/transactions/new/unplanned")
        ]
        return asker

    def holds(self, line=None, **typed):
        """What the form holds, *line* in the place of its own and *typed* typed."""
        fields = dict(self.window.sends())
        if line is not None:
            for name in (_ANSWER, _DRAWN):
                fields.pop(name, None)
            fields.update(form_fields(f"<form action='line'>{line}</form>", "line"))
        return {**fields, **typed}

    def asks(self, line=None, **typed):
        """The line drawn again for what the form holds, asked for as the page asks."""
        named = self.asker.attributes["hx-params"].split(",")
        answer = self.client.get(self.asker.attributes["hx-get"], query_string={
            name: value for name, value in self.holds(line, **typed).items() if name in named
        })
        assert answer.status_code == 200, answer.get_data(as_text=True)[:400]
        return answer.get_data(as_text=True)


def _added(window, **typed):
    """The row that Add makes of *window*, of $41.00."""
    answer = window.add(estimated_amount="41.00", **typed)
    assert answer.status_code == 201, answer.get_data(as_text=True)[:400]
    return db.session.query(Transaction).order_by(Transaction.id.desc()).first()


@pytest.fixture(name="form")
def _form(request, auth_client):
    """Add Transaction on a new "Cake", with $350.00 set aside in the running paycheck."""
    request.getfixturevalue("unplanned")
    return _AddForm(auth_client, AddWindow(auth_client).new_row("Cake"))


class TestTheAddTransactionWindow:
    """A new row's line is there once it is one, and again as what it depends on is changed."""

    @pytest.mark.usefixtures("unplanned")
    def test_when_it_asks(self, auth_client, seed_user):
        """On each control the answer turns on, all of them there."""
        add_card(seed_user)
        db.session.commit()

        form = _AddForm(auth_client, AddWindow(auth_client).new_row("Cake"))

        asked_on = [
            each.strip().split(" from:#")
            for each in form.asker.attributes["hx-trigger"].split(",")
        ]
        there = dict(by_id(parsed(form.window.html)))
        assert {
            (event, there[control].attributes.get("name")) for event, control in asked_on
        } == {
            ("change", "transaction_type_id"), ("change", "pay_period_id"),
            ("change", "account_id"),
        }

    def test_it_follows_the_paycheck(self, seed_user, seed_periods_today, form, unplanned):
        """Running, it comes out, and $300.00 of the $350.00 is spoken for; ahead, on top."""
        ahead = seed_periods_today[_RUNNING + 1]
        bought_once(seed_user, unplanned.pay_period, "Order", planned="300.00")

        assert _line(form.asks()).in_view == (
            "Comes out of Unplanned Later balances fall only by what the $50.00 left of "
            f"{_day(unplanned)}'s $350.00 doesn't cover."
        )
        assert _line(form.asks(pay_period_id=str(ahead.id))).in_view == (
            "On top of Unplanned Its paycheck hasn't begun. There is no Unplanned money in "
            f"{_named(ahead)}'s paycheck for it to be on top of."
        )

    def test_it_says_when_none_is_left_or_it_is_closed(self, seed_user, form, unplanned):
        """$350.00 spoken for; then the $350.00 closed."""
        bought_once(seed_user, unplanned.pay_period, "Order", planned="350.00")
        used = _line(form.asks())
        paid(unplanned)
        db.session.commit()
        closed = _line(form.asks())

        day = _day(unplanned)
        assert used.offers[OneTimeAnswerEnum.COMES_OUT] == (
            "Comes out of Unplanned Later balances fall by all of it. Nothing is left of "
            f"{day}'s $350.00."
        )
        assert used.offers[OneTimeAnswerEnum.ON_TOP] == (
            f"On top of Unplanned Later balances fall by all of it. {day}'s $350.00 stays for "
            "everything else."
        )
        assert closed.offers[OneTimeAnswerEnum.COMES_OUT] == (
            f"Comes out of Unplanned It counts against {day}'s $350.00, which is closed."
        )
        assert closed.offers[OneTimeAnswerEnum.ON_TOP] == (
            f"On top of Unplanned {day}'s $350.00 is left for everything else."
        )

    def test_income_and_savings_draw_none(self, seed_user, form):
        """Neither takes from it, and the window goes on as it was."""
        savings = add_savings(seed_user)
        db.session.commit()

        assert _line(form.asks(
            transaction_type_id=str(ref_cache.txn_type_id(TxnTypeEnum.INCOME)),
        )) is None
        assert _line(form.asks(account_id=str(savings.id))) is None

    def test_a_pick_is_kept_as_the_paycheck_changes(self, seed_periods_today, form):
        """Left out of his average, then put in the next paycheck; one left alone follows it."""
        ahead = str(seed_periods_today[_RUNNING + 1].id)
        opened = form.asks()
        picked = _id_of(OneTimeAnswerEnum.LEFT_OUT)

        kept = form.asks(opened, one_time_answer_id=picked, pay_period_id=ahead)

        assert _line(kept).in_view.startswith("On top, and not in my average ")
        assert form.holds(kept)[_DRAWN] == _id_of(OneTimeAnswerEnum.ON_TOP)
        assert _line(form.asks(opened, pay_period_id=ahead)).in_view.startswith(
            "On top of Unplanned ",
        )

    def test_what_it_adds(self, form):
        """As drawn it comes out, and one he picks on top is on top."""
        bill = {"leftover_answer_id": leftover_answer_for()}

        assert _stored(_added(form.window, **bill)) == COMES_OUT
        assert _stored(_added(
            form.window.new_row("Lamp"), **bill,
            one_time_answer_id=_id_of(OneTimeAnswerEnum.ON_TOP),
        )) == _ON_TOP

    def test_income_added_with_a_line_still_drawn_says_nothing(self, form):
        """The type was changed and Add pressed before the line went."""
        cheque = _added(
            form.window, one_time_answer_id=_id_of(OneTimeAnswerEnum.ON_TOP),
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.INCOME),
            leftover_answer_id=leftover_answer_for(),
        )

        assert _stored(cheque) == NOT_ASKED


class TestAddingToARow:
    """A bill he has: its line is there as the window turns to it."""

    @pytest.fixture(name="opened")
    def _opened(self, auth_client, seed_user, seed_periods_today):
        """What opens the window on a row in a paycheck, as an empty cell's three dots do.

        The row's own plan is in the first paycheck, which ended long ago.
        """
        def on(period, *, is_income=False):
            row = add_txn(
                db.session, seed_user, seed_periods_today[0], "Tires", "80.00",
                category_key="Groceries", is_income=is_income,
            )
            db.session.commit()
            return AddWindow(auth_client, item_id=row.template_id, pay_period_id=period.id)
        return on

    def test_its_line(self, seed_periods_today, unplanned, opened):
        """The running paycheck's, and one not begun."""
        assert _line(opened(unplanned.pay_period).html).in_view == (
            "Comes out of Unplanned Later balances fall only by what "
            f"{_day(unplanned)}'s $350.00 doesn't cover."
        )
        assert _line(opened(seed_periods_today[_RUNNING + 1]).html).in_view.startswith(
            "On top of Unplanned Its paycheck hasn't begun. ",
        )

    def test_income_and_nothing_set_aside(self, seed_user, seed_periods_today, opened):
        """A bill of an owner who sets nothing aside, and a row of income."""
        period = seed_periods_today[_RUNNING]
        assert _line(opened(period).html) is None

        set_aside(seed_user, period)
        assert _line(opened(period, is_income=True).html) is None

    def test_what_it_adds(self, unplanned, opened):
        """As drawn it comes out, and one he picks is what he picked."""
        assert _stored(_added(opened(unplanned.pay_period))) == COMES_OUT
        assert _stored(_added(
            opened(unplanned.pay_period), one_time_answer_id=_id_of(OneTimeAnswerEnum.LEFT_OUT),
        )) == _LEFT_OUT


class TestWhoseLineItIs:
    """The read behind the window answers its owner alone."""

    @staticmethod
    def _query(seed_user, period, **more):
        """What a form asks with."""
        return {
            "account_id": seed_user["account"].id, "pay_period_id": period.id,
            "transaction_type_id": ref_cache.txn_type_id(TxnTypeEnum.EXPENSE), **more,
        }

    def test_an_account_or_paycheck_not_his_is_not_found(
        self, auth_client, seed_user, seed_second_user, seed_second_periods, unplanned,
    ):
        """His own with it answers."""
        mine = unplanned.pay_period
        ask = "/transactions/new/unplanned"

        statuses = [
            auth_client.get(ask, query_string=query).status_code for query in (
                self._query(seed_user, mine),
                self._query(seed_user, mine, account_id=seed_second_user["account"].id),
                self._query(seed_user, seed_second_periods[0]),
            )
        ]

        assert statuses == [200, 404, 404]

    @pytest.mark.parametrize("left_out", ["account_id", "pay_period_id", "transaction_type_id"])
    def test_one_that_does_not_say_is_refused(self, auth_client, seed_user, unplanned, left_out):
        """No default stands in for what the form did not send."""
        query = self._query(seed_user, unplanned.pay_period)
        del query[left_out]

        refused = auth_client.get("/transactions/new/unplanned", query_string=query)

        assert refused.status_code == 422
        assert set(refused.get_json()["errors"]) == {left_out}

    def test_a_companion_is_not_asked(self, companion_client, seed_user, unplanned):
        """A companion has no form that adds an expense, so the read is not found."""
        refused = companion_client.get(
            "/transactions/new/unplanned",
            query_string=self._query(seed_user, unplanned.pay_period),
        )

        assert refused.status_code == 404

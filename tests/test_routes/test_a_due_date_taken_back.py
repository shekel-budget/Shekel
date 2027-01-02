"""
Shekel Budget App -- the Due Date box holds an item's own date, and emptying it takes it back

**step#6885** (ruling#6884).  The box on a one-time item's card held the day the item is due
whether or not anybody gave it, so a payday typed read as untouched and was lost, and an
empty box could not say *no date*.  It holds the item's own date now, the day given or the
day a card's bill was bought where a move wrote that down, and is empty where there is none.
Each save posts what the box was drawn with beside what came back, so a day typed, a box
emptied and a box left alone are three things (ruling **R-JR**).

**Emptied, an item follows its paycheck again**, by the rule a move takes
(``one_off.dates_after_move``): its payday, or on a card today once that paycheck has begun
(**ruling#2965**).  **A bill the card already counts from its day keeps it**
(**ruling#2976**), so emptying that one is refused.

Paydays are Jan 2, Jan 16, Jan 30 and Feb 13, checking opens at $1,000.00, and a case's
clock is its fixture's, asked for ahead of ``auth_client``.  Every save posts what the card
renders with what a person typed over it, as a browser does, but for the pages drawn before
this step, which are written by hand.
"""

import re
from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum, TxnTypeEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services.row_valuation import settled_figure
from app.utils.balance_predicates import is_projected
from tests._card_payments import checking_and_card
from tests._card_terms import a_visa
from tests._held_clock import held_at
from tests._seed_owner_fixtures import log_in_seed_user
from tests._test_helpers import (
    clear_the_schedule,
    generate_row_of,
    generate_transfer_of,
    leftover_answer_for,
    make_expense_template,
    make_transfer_template,
)
from tests._typed_balances import true_up_card
from tests.test_routes.test_a_due_date_nobody_gave import _held, _savings
from tests.test_routes.test_card_repeating_row_moved import _move, _rendered, _save
from tests.test_routes.test_card_row_with_no_date import (
    _add_bill,
    _add_extra_payment,
    _THE_ADD_FORM,
)

_JAN_5 = date(2026, 1, 5)
_JAN_16 = date(2026, 1, 16)
_JAN_18 = date(2026, 1, 18)
_JAN_20 = date(2026, 1, 20)
_JAN_22 = date(2026, 1, 22)
_JAN_23 = date(2026, 1, 23)
_JAN_25 = date(2026, 1, 25)
_JAN_30 = date(2026, 1, 30)

_IT_HAS_COME = (
    b"This bill&#39;s due date has come, so your card already counts it from that day "
    b"and the date cannot be taken away. You can type a different day."
)
_OUT_OF_DATE = b"This form is out of date"
_IT_NEEDS_ITS_OWN = b"needs a date of its own"


@pytest.fixture(name="on_jan_22", autouse=True)
def _on_jan_22():
    """Today is Jan 22, inside Jan 16's paycheck, from before the client signs in."""
    with held_at(_JAN_22):
        yield


@pytest.fixture(name="client")
def _client(request):
    """The signed-in client."""
    return request.getfixturevalue("auth_client")


def _box(client, row):
    """The Due Date box on *row*'s card: ``(what it holds, whether it must be filled)``."""
    door = "transfers" if hasattr(row, "from_account_id") else "transactions"
    page = client.get(f"/{door}/{row.id}/full-edit").data.decode()
    box = re.search(r'<input type="date" name="due_date"[^>]*>', page).group(0)
    return re.search(r'value="([^"]*)"', box).group(1), "required" in box


def _words(client, row):
    """What *row*'s window says under its Due box, or ``None``."""
    door = "transfers" if hasattr(row, "from_account_id") else "transactions"
    page = client.get(f"/{door}/{row.id}/full-edit").data.decode()
    (box_id,) = re.findall(r'<label for="(due-\d+)">Due</label>', page)
    under = re.search(rf'<div[^>]*id="{box_id}-says"[^>]*>([^<]*)</div>', page)
    assert (under is not None) == (f'aria-describedby="{box_id}-says"' in page)
    return None if under is None else under.group(1)


def _saved(client, row, **typed):
    """Save *row*'s card with *typed* over it, which lands."""
    response = _save(client, row, **typed)
    assert response.status_code == 200, response.data[:400]


def _refused(client, row, says, **typed):
    """Save *row*'s card with *typed* over it: refused saying *says*, and nothing moved."""
    before = (*_held(row), row.pay_period_id)
    response = _save(client, row, **typed)
    assert response.status_code == 400, response.data[:400]
    assert says in response.data, response.data[:600]
    db.session.expire_all()
    assert (*_held(row), row.pay_period_id) == before


def _off_the_card(kind, client, seed_user, period):
    """A bill on checking, or a transfer to savings, in *period*, given no day."""
    if kind == "bill":
        return _add_bill(client, seed_user, seed_user["account"], period)
    return _add_extra_payment(client, seed_user, _savings(seed_user), period)


@pytest.mark.parametrize("kind", ["bill", "transfer"])
class TestAnItemOffTheCard:
    """A bill on checking and a transfer to savings, in Jan 16's paycheck."""

    def test_its_payday_typed_is_kept_through_a_move(
        self, client, seed_user, seed_periods, kind,
    ):
        """The box is empty; Jan 16 typed is his, and stays when Jan 30's paycheck has it.

        It was already due Jan 16, so the save dropped the day as untouched until this
        step, and the move read Jan 30.
        """
        row = _off_the_card(kind, client, seed_user, seed_periods[1])
        assert _box(client, row) == ("", False)
        assert _held(row) == (None, _JAN_16)

        _saved(client, row, due_date=_JAN_16.isoformat())
        assert _held(row) == (_JAN_16, _JAN_16)
        assert _box(client, row) == ("2026-01-16", False)

        _move(client, row, seed_periods[2])
        assert _held(row) == (_JAN_16, _JAN_16)

    def test_emptied_it_follows_its_paycheck_again(
        self, client, seed_user, seed_periods, kind,
    ):
        """Jan 20 given and taken back: due Jan 16, and Jan 30 once moved there."""
        row = _off_the_card(kind, client, seed_user, seed_periods[1])
        _saved(client, row, due_date=_JAN_20.isoformat())
        assert _held(row) == (_JAN_20, _JAN_20)

        _saved(client, row, due_date="")
        assert _held(row) == (None, _JAN_16)
        assert _box(client, row) == ("", False)

        _move(client, row, seed_periods[2])
        assert _held(row) == (None, _JAN_30)

    def test_emptied_beside_a_move_it_takes_the_new_payday(
        self, client, seed_user, seed_periods, kind,
    ):
        """One save does what the two above do: Jan 20 taken back and moved is due Jan 30."""
        row = _off_the_card(kind, client, seed_user, seed_periods[1])
        _saved(client, row, due_date=_JAN_20.isoformat())

        _move(client, row, seed_periods[2], due_date="")

        assert _held(row) == (None, _JAN_30)

    def test_emptied_beside_paid_it_holds_none(
        self, client, seed_user, seed_periods, kind,
    ):
        """Paid, at its own price, and due on its payday: nobody gave the day it kept."""
        row = _off_the_card(kind, client, seed_user, seed_periods[1])
        _saved(client, row, due_date=_JAN_20.isoformat())

        _saved(
            client, row, due_date="",
            status_id=str(ref_cache.status_id(StatusEnum.DONE)),
        )

        db.session.expire_all()
        assert not is_projected(row)
        assert settled_figure(row) == Decimal("100.00" if kind == "bill" else "200.00")
        assert _held(row) == (None, _JAN_16)

    def test_a_page_drawn_before_this_step_is_refused(
        self, client, seed_user, seed_periods, kind,
    ):
        """It posts the payday its box was filled with and says nothing of what it drew.

        Stored, that would be a day he never gave.  With no box of its own on the page the
        save is as it was.
        """
        row = _off_the_card(kind, client, seed_user, seed_periods[1])
        door, rendered = _rendered(client, row)
        page = {
            name: value for name, value in rendered if name != "due_date_as_rendered"
        }

        for filled in (_JAN_16.isoformat(), ""):
            response = client.patch(
                door, data=page | {"due_date": filled, "notes": "Kept open"},
            )
            assert response.status_code == 422
            assert _OUT_OF_DATE in response.data
            db.session.expire_all()
            assert row.notes is None
            assert _held(row) == (None, _JAN_16)

        del page["due_date"]
        response = client.patch(door, data=page | {"notes": "No box"})
        assert response.status_code == 200, response.data[:400]
        assert _held(row) == (None, _JAN_16)


class TestTheWordsUnderTheBox:
    """ruling#7006: said only where nobody gave a day, with the day it shows all the same."""

    @pytest.mark.parametrize("kind", ["bill", "transfer"])
    def test_they_go_once_a_day_is_given_and_come_back(
        self, client, seed_user, seed_periods, kind,
    ):
        """Its payday is Jan 16: said, gone with Jan 20 given, and said again once emptied."""
        row = _off_the_card(kind, client, seed_user, seed_periods[1])
        assert _words(client, row) == "No day given. Shows as due Jan 16."

        _saved(client, row, due_date=_JAN_20.isoformat())
        assert _words(client, row) is None

        _saved(client, row, due_date="")
        assert _words(client, row) == "No day given. Shows as due Jan 16."

    def test_on_a_card_they_name_the_day_it_was_added(
        self, client, seed_user, seed_periods,
    ):
        """Added Jan 22 to a paycheck that began Jan 16: the day the card counts it from."""
        card = a_visa(seed_user)
        for row in (
            _add_bill(client, seed_user, card, seed_periods[1]),
            _add_extra_payment(client, seed_user, card, seed_periods[1]),
        ):
            assert _words(client, row) == "No day given. Shows as due Jan 22."


class TestABillOnTheCard:
    """A card counts a bill from its day, so what taking it back leaves decides money."""

    def test_dated_ahead_it_counts_from_today(self, client, seed_user, seed_periods):
        """$100 on the card since Jan 5, given Jan 30, $500 trued up Jan 20, taken back.

        It was not in the $500, being due Jan 30.  Due Jan 22 it comes on top: 500 + 100 =
        $600.00 on Jan 22, and the same on Jan 29, counted once.  Put back as it was before
        the day was given it would be due Jan 16, the $500 would hold it, and the card
        would never be paid for it.
        """
        card = a_visa(seed_user)
        row = _add_bill(client, seed_user, card, seed_periods[1])
        row.on_card_from = _JAN_5
        db.session.commit()
        _saved(client, row, due_date=_JAN_30.isoformat())
        true_up_card(card, "500.00", _JAN_20)
        assert checking_and_card(seed_user, card, _JAN_22, _JAN_22)[1] == Decimal("-500.00")
        assert _box(client, row) == ("2026-01-30", False)

        _saved(client, row, due_date="")

        assert _held(row) == (None, _JAN_22)
        for day in (_JAN_22, date(2026, 1, 29)):
            assert checking_and_card(seed_user, card, _JAN_22, day)[1] == Decimal("-600.00")

    @pytest.mark.parametrize("day", [_JAN_18, _JAN_22])
    def test_once_its_day_has_come_it_keeps_it(
        self, client, seed_user, seed_periods, day,
    ):
        """Jan 18, and today's Jan 22 too: refused moved or not, and another day may be typed.

        The browser says so first, its box being one that must be filled.  A save that
        leaves the box alone lands.
        """
        row = _add_bill(
            client, seed_user, a_visa(seed_user), seed_periods[1],
            door=_THE_ADD_FORM, typed=day,
        )
        assert _box(client, row) == (day.isoformat(), True)

        _refused(client, row, _IT_HAS_COME, due_date="")
        _refused(
            client, row, _IT_HAS_COME,
            due_date="", pay_period_id=str(seed_periods[2].id),
        )

        _saved(client, row, notes="Bought at the market")
        assert _held(row) == (day, day)
        _saved(client, row, due_date=_JAN_20.isoformat())
        assert _held(row) == (_JAN_20, _JAN_20)

    def test_a_refund_on_the_card_is_called_a_deposit(
        self, client, seed_user, seed_periods,
    ):
        """$100.00 coming in on the card, dated Jan 18: refused by the card's own noun."""
        response = client.post(_THE_ADD_FORM, data={
            "name": "Refund",
            "estimated_amount": "100.00",
            "account_id": a_visa(seed_user).id,
            "category_id": seed_user["categories"]["Salary"].id,
            "pay_period_id": seed_periods[1].id,
            "transaction_type_id": ref_cache.txn_type_id(TxnTypeEnum.INCOME),
            "scenario_id": seed_user["scenario"].id,
            "due_date": _JAN_18.isoformat(),
        })
        assert response.status_code == 201, response.data[:400]
        row = db.session.query(Transaction).filter_by(name="Refund").one()
        assert _box(client, row) == ("2026-01-18", True)

        _refused(
            client, row, _IT_HAS_COME.replace(b"This bill", b"This deposit"), due_date="",
        )

    def test_a_move_writes_down_the_day_it_was_bought(
        self, client, seed_user, seed_periods,
    ):
        """Given no date and due Jan 22, moved that day: Jan 22 is its own date from then on.

        The box holds it with no words beside it, and it may not be emptied: the card
        counts the bill from that day (**ruling#2976**).
        """
        row = _add_bill(client, seed_user, a_visa(seed_user), seed_periods[1])
        assert _words(client, row) == "No day given. Shows as due Jan 22."

        _saved(client, row, pay_period_id=str(seed_periods[2].id))

        assert _held(row) == (_JAN_22, _JAN_22)
        assert _box(client, row) == ("2026-01-22", True)
        assert _words(client, row) is None

    def test_due_tomorrow_it_may_be_emptied(self, client, seed_user, seed_periods):
        """THE CONTROL for the case above: Jan 23 has not come, so it is still a plan."""
        row = _add_bill(
            client, seed_user, a_visa(seed_user), seed_periods[1],
            door=_THE_ADD_FORM, typed=_JAN_23,
        )
        assert _box(client, row) == ("2026-01-23", False)

        _saved(client, row, due_date="")

        assert _held(row) == (None, _JAN_22)

    def test_one_given_no_day_saves_with_its_box_empty(
        self, client, seed_user, seed_periods,
    ):
        """Its day has come, and nobody gave it: there is nothing to take back or fill in."""
        row = _add_bill(client, seed_user, a_visa(seed_user), seed_periods[1])
        assert _held(row) == (None, _JAN_22)
        assert _box(client, row) == ("", False)

        _saved(client, row, notes="Bought at the market")

        assert _held(row) == (None, _JAN_22)

    def test_made_an_envelope_in_the_same_save_it_lets_go_of_its_day(
        self, client, seed_user, seed_periods,
    ):
        """No card counts an envelope from a day, so there is none to keep: due Jan 16.

        A save made by hand: the box was drawn for a bill, so a browser stops it first
        (``the_date_must_stay``), and two saves do the same.
        """
        row = _add_bill(
            client, seed_user, a_visa(seed_user), seed_periods[1],
            door=_THE_ADD_FORM, typed=_JAN_18,
        )

        _saved(
            client, row, due_date="",
            leftover_answer_id=leftover_answer_for(is_envelope=True),
        )

        assert row.tracks_purchases is True
        assert _held(row) == (None, _JAN_16)

    def test_an_envelope_made_a_bill_in_the_same_save_comes_on_today(
        self, client, seed_user, seed_periods,
    ):
        """Its Jan 18 was an envelope's, so it was not bought by it: due Jan 22."""
        row = _add_bill(
            client, seed_user, a_visa(seed_user), seed_periods[1],
            door=_THE_ADD_FORM, typed=_JAN_18, envelope=True,
        )
        assert _box(client, row) == ("2026-01-18", False)

        _saved(client, row, due_date="", leftover_answer_id=leftover_answer_for())

        assert row.tracks_purchases is False
        assert _held(row) == (None, _JAN_22)


class TestAnExtraPayment:
    """A payment into the card is not sent until marked, so its day can always go."""

    def test_its_day_passed_it_comes_on_today(self, client, seed_user, seed_periods):
        """$200 given Jan 18, $500 trued up Jan 20, taken back Jan 22: due Jan 22.

        The $500 did not hold it, being unpaid, and does not now.  Not marked paid, it
        lands tomorrow at the earliest (ruling#4823): $500.00 on Jan 22, and 500 - 200 =
        $300.00 on Jan 23.
        """
        card = a_visa(seed_user)
        xfer = _add_extra_payment(client, seed_user, card, seed_periods[1])
        _saved(client, xfer, due_date=_JAN_18.isoformat())
        true_up_card(card, "500.00", _JAN_20)
        assert _box(client, xfer) == ("2026-01-18", False)

        _saved(client, xfer, due_date="")

        assert _held(xfer) == (None, _JAN_22)
        assert checking_and_card(seed_user, card, _JAN_22, _JAN_22)[1] == Decimal("-500.00")
        assert checking_and_card(seed_user, card, _JAN_22, _JAN_23)[1] == Decimal("-300.00")


def _answer_the_day_given(row):
    """Have a transfer answer the day it was given, which a bill stores once (:func:`_held`)."""
    if hasattr(row, "from_account_id"):
        row.occurs_on = row.stated_due_date


class TestItsItemsOtherRows:
    """A stopped repeat leaves an item several rows, and one save may set two alike.

    Two bills of one item may be due on one day, and a paycheck may hold several with no day,
    each a purchase of its own (ruling#7985).  Two transfers may fall on one day too
    (ruling#5996), but a paycheck holds one with no day: nothing but its transfer and its
    paycheck tells such a row from another, so the save refuses a second in words.
    """

    @pytest.fixture(name="kind", params=["bill", "transfer"])
    def _kind(self, request):
        """Which of the two the case is of."""
        return request.param

    @pytest.fixture(name="pair")
    def _pair(self, request, kind):
        """Two rows of one item on the card in Jan 16's paycheck, given Jan 23 and Jan 25.

        *client* is asked for first, so the sign-in comes before the rows.
        """
        request.getfixturevalue("client")
        seed_user = request.getfixturevalue("seed_user")
        seed_periods = request.getfixturevalue("seed_periods")
        card = a_visa(seed_user)
        if kind == "bill":
            template = make_expense_template(
                db.session, seed_user, amount="100.00", name="Streaming",
                category_key="Groceries",
            )
            template.newest_account_id = card.id
            generate = generate_row_of
        else:
            template = make_transfer_template(db.session, seed_user, card)
            generate = generate_transfer_of
        first, second = (
            generate(template, seed_periods[1]), generate(template, seed_periods[2]),
        )
        clear_the_schedule(template)
        for row, day in ((first, _JAN_23), (second, _JAN_25)):
            row.pay_period_id = seed_periods[1].id
            row.stated_due_date = day
            _answer_the_day_given(row)
        db.session.commit()
        assert first.is_placed and second.is_placed
        return first, second

    def test_the_first_may_be_emptied_beside_a_dated_one(self, client, pair):
        """Due Jan 22 beside the one given Jan 25, which goes on holding its own."""
        first, second = pair

        _saved(client, first, due_date="")

        assert _held(first) == (None, _JAN_22)
        assert _held(second)[0] == _JAN_25

    def test_the_second_emptied_the_same_day(self, client, kind, pair):
        """Due Jan 22 too: one transfer there has no day already, and a bill may be a second."""
        first, second = pair
        _saved(client, first, due_date="")

        if kind == "transfer":
            _refused(client, second, _IT_NEEDS_ITS_OWN, due_date="")
            return
        _saved(client, second, due_date="")

        assert _held(first) == _held(second) == (None, _JAN_22)

    def test_the_second_emptied_a_day_later(self, app, kind, pair):
        """Jan 23: due that day it meets no other day, and the paycheck holds one undated.

        A second bill with no day is saved all the same, due the day it was emptied.
        """
        first, second = pair
        first.stated_due_date = None
        _answer_the_day_given(first)
        first.on_card_from = _JAN_22
        db.session.commit()
        with held_at(_JAN_23):
            client = log_in_seed_user(app.test_client())
            if kind == "transfer":
                _refused(client, second, _IT_NEEDS_ITS_OWN, due_date="")
                return
            _saved(client, second, due_date="")

        assert _held(first) == (None, _JAN_22)
        assert _held(second) == (None, _JAN_23)

    def test_emptied_onto_the_day_the_other_was_given(self, client, pair):
        """The second is given Jan 22; the first, emptied, would be due that day too."""
        first, second = pair
        second.stated_due_date = _JAN_22
        _answer_the_day_given(second)
        db.session.commit()

        _saved(client, first, due_date="")

        assert _held(first) == (None, _JAN_22)
        assert _held(second) == (_JAN_22, _JAN_22)

    @pytest.mark.usefixtures("kind")
    def test_a_day_typed_that_it_shows_already_is_its_own(self, client, pair):
        """The first is due Jan 22 with no day given; the second is given Jan 22.

        Typed over the first, Jan 22 becomes its own day.  The two were due together
        before the save, so it moves neither (task#8006).
        """
        first, second = pair
        second.stated_due_date = _JAN_22
        first.stated_due_date = None
        for row in pair:
            _answer_the_day_given(row)
        first.on_card_from = _JAN_22
        db.session.commit()
        assert _held(first)[1] == _JAN_22

        _saved(client, first, due_date=_JAN_22.isoformat())

        assert _held(first) == _held(second) == (_JAN_22, _JAN_22)

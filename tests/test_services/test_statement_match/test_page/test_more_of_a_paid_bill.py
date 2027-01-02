"""A waiting line that may be more of a bill already paid (step#8039, ruling#8048).

**The example**: Electric is planned at $120.00 and the bank took $70.00 on Jan 17, which paid it.
A line of $50.00 is exactly what was left, so the page suggests it as the rest of Electric.  Any
other charge within two weeks has a button for the bill.  It is read on Jan 20.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.services.statement_match._waiting import Standing
from app.services.statement_match._words import text_of
from tests._another_charge import (
    JAN_19,
    a_line,
    add_charge,
    electric_and_a_statement,
    repeating_and_paid_in_full,
    taken_short,
)
from tests._electric_in_parts import (
    FIFTY,
    JAN_17,
    JAN_20,
    SEVENTY,
    seventy_paid,
)
from tests._empty import EMPTY_LIST, EMPTY_TUPLE
from tests._events import matched, paid, payment_of
from tests._ledger_rows import a_purchase
from tests._statement_rows import a_bank_line, a_rule, an_import
from tests._test_helpers import add_txn, freeze_today, one_off_row_of
from tests.test_services.test_statement_match._the_page import only_line, waiting

_THE_REST = "the rest of Electric, $50.00 of $120.00"


@pytest.fixture(name="books")
def _books(seed_user, seed_periods, monkeypatch):
    """Electric, $120.00 and nothing paid, read on Jan 20, with an import to hold lines."""
    freeze_today(monkeypatch, JAN_20)
    return electric_and_a_statement(seed_user, seed_periods)


def _offered(line):
    """The bills a waiting line has a button for: ``(name, taken, planned, day)`` of each."""
    return [
        (bill.name, bill.money.spent, bill.money.planned, bill.last_taken_on)
        for bill in line.choices.adding.bills
    ]


def _groceries(books):
    """An open envelope of the paycheck the lines are in."""
    return one_off_row_of(
        books.periods[1], name="Groceries", amount="300.00", is_envelope=True,
        user_id=books.seed_user["user"].id, account_id=books.account.id,
        scenario_id=books.seed_user["scenario"].id,
        transaction_type_id=books.bill.transaction_type_id,
    )


def _water_taken_short(books):
    """Water, planned at $90.00, Paid by a line of $40.00 on Jan 18."""
    water = add_txn(db.session, books.seed_user, books.periods[1], "Water", "90.00")
    paid(water, on=date(2026, 1, 18), amount=Decimal("40.00"))
    matched(a_line(books, "-40.00", date(2026, 1, 18)), payment_of(water))
    db.session.commit()
    return water


class TestTheRestOfABill:
    """The line is exactly what was left of one bill, and the page says so."""

    def test_has_its_own_yes(self, books):
        """$70.00 of $120.00 was taken and the line is $50.00."""
        bill = taken_short(books)
        a_line(books)

        line = only_line(books.seed_user)

        assert line.standing is Standing.ALONE
        assert line.suggested is None
        assert text_of(line.suggested_add.says) == _THE_REST
        assert line.suggested_add.destination == f"bill:{bill.id}"
        assert line.suggested_add.makes is None
        assert not line.is_open

    def test_is_no_second_button_once_he_says_no(self, books):
        """What is under No is everything else."""
        taken_short(books)
        a_line(books)

        assert _offered(only_line(books.seed_user)) == EMPTY_LIST

    def test_of_a_bill_he_paid_in_full_and_the_bank_took_in_two(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """He pressed Paid at $120.00, and the match made it the bank's $70.00."""
        freeze_today(monkeypatch, JAN_20)
        books = repeating_and_paid_in_full(seed_user, seed_periods[1])
        matched(books.first, payment_of(books.bill), difference=FIFTY)
        db.session.commit()

        assert text_of(only_line(seed_user).suggested_add.says) == _THE_REST

    def test_of_a_bill_paid_on_the_card_the_statement_is_for(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """A card's page reads the bills put on that card, and checking's does not."""
        freeze_today(monkeypatch, JAN_20)
        books = repeating_and_paid_in_full(seed_user, seed_periods[1], on_a_card=True)
        matched(books.first, payment_of(books.bill), difference=FIFTY)
        a_line(electric_and_a_statement(seed_user, seed_periods))
        db.session.commit()

        assert text_of(only_line(seed_user, books.account).suggested_add.says) == _THE_REST
        on_checking = only_line(seed_user)
        assert (on_checking.suggested_add, _offered(on_checking)) == (None, EMPTY_LIST)

    def test_comes_before_his_rule_for_the_store(self, books):
        """The rule's envelope is the first thing under No."""
        taken_short(books)
        groceries = _groceries(books)
        a_rule(books.seed_user, "Power Co", template_id=groceries.template_id)
        a_line(books, merchant="Power Co")

        line = only_line(books.seed_user)

        assert text_of(line.suggested_add.says) == _THE_REST
        assert line.choices.adding.envelopes[0].value == str(groceries.id)


class TestWhereItCannotBeSure:
    """Nothing is suggested, and the bill is a button."""

    def test_two_lines_of_one_amount(self, books):
        """A Yes to each would make Electric $170.00."""
        taken_short(books)
        a_line(books)
        a_line(books, sequence_in_group=1)

        lines = waiting(books.seed_user).lines

        assert [(line.standing, line.suggested_add) for line in lines] == [
            (Standing.UNANSWERED, None), (Standing.UNANSWERED, None),
        ]
        assert [_offered(line) for line in lines] == [
            [("Electric", SEVENTY, Decimal("120.00"), JAN_17)],
        ] * 2

    def test_the_other_is_suggested_once_one_is_answered(self, books):
        """$50.00 of Electric and then $50.00 left of Water: one bill and one line again."""
        electric = taken_short(books)
        _water_taken_short(books)
        first, _second = a_line(books), a_line(books, sequence_in_group=1)
        add_charge(books.seed_user, first, electric)
        db.session.commit()

        line = only_line(books.seed_user)

        assert text_of(line.suggested_add.says) == "the rest of Water, $50.00 of $90.00"

    def test_one_line_and_two_bills(self, books):
        """$50.00 is what was left of Electric and of Water."""
        taken_short(books)
        _water_taken_short(books)
        a_line(books)

        line = only_line(books.seed_user)

        assert (line.standing, line.suggested_add) == (Standing.UNANSWERED, None)
        assert [name for name, *_rest in _offered(line)] == ["Electric", "Water"]

    def test_a_purchase_he_wrote_down_could_be_the_line(self, books):
        """$60.00 at Power Co is in Groceries: he says first that it is not this."""
        taken_short(books)
        a_purchase(
            books.seed_user, _groceries(books), amount="60.00", description="Power Co",
            purchased_on=JAN_19,
        )
        a_line(books, merchant="Power Co")

        line = only_line(books.seed_user)

        assert (line.standing, line.suggested_add) == (Standing.UNANSWERED, None)
        assert [row.name for row in line.choices.adding.already_held.rows] == [
            "Groceries: Power Co",
        ]
        assert [name for name, *_rest in _offered(line)] == ["Electric"]

    def test_the_search_for_his_items_was_not_finished(self, books):
        """33 items paid on the line's day are too many to look for several that add up to it."""
        taken_short(books)
        for number in range(33):
            paid(add_txn(
                db.session, books.seed_user, books.periods[1], f"Bill {number}",
                f"{number + 211}.00",
            ), on=JAN_19)
        a_line(books)

        line = only_line(books.seed_user)

        assert (line.standing, line.suggested_add) == (Standing.UNANSWERED, None)
        assert [name for name, *_rest in _offered(line)] == ["Electric"]


class TestALineWithAMatchOfItsOwn:
    """The match is what the page suggests, and it is no second claim on the bill."""

    def test_keeps_its_match_and_has_the_bill_under_no(self, books):
        """Internet is planned at $50.00 and not paid: the line is that."""
        taken_short(books)
        add_txn(db.session, books.seed_user, books.periods[1], "Internet", "50.00")
        a_line(books)

        line = only_line(books.seed_user)

        assert line.standing is Standing.TOGETHER
        assert line.suggested_add is None
        assert [name for name, *_rest in _offered(line)] == ["Electric"]

    def test_leaves_the_bill_to_the_line_with_none(self, books):
        """$50.00 at Kroger is his purchase there, and the other $50.00 is Electric's."""
        taken_short(books)
        a_purchase(
            books.seed_user, _groceries(books), amount="50.00", description="Kroger",
            purchased_on=date(2026, 1, 5),
        )
        kroger = a_line(books, on=date(2026, 1, 5), merchant="Kroger")
        power = a_line(books)

        says = {
            line.line.line_id: line.suggested_add and text_of(line.suggested_add.says)
            for line in waiting(books.seed_user).lines
        }

        assert says == {kroger.id: None, power.id: _THE_REST}


class TestWhichBillsHaveAButton:
    """Those the bank took for less than was planned, within two weeks of the line."""

    @pytest.mark.parametrize("amount", ["-49.99", "-50.01", "-90.00"])
    def test_one_taken_short(self, books, amount):
        """Whatever the line comes to: the bill then reads under or over."""
        taken_short(books)
        a_line(books, amount)

        line = only_line(books.seed_user)

        assert (line.standing, line.suggested_add) == (Standing.UNANSWERED, None)
        assert _offered(line) == [("Electric", SEVENTY, Decimal("120.00"), JAN_17)]

    @pytest.mark.parametrize("took", ["120.00", "130.00"])
    def test_none_for_one_taken_in_full(self, books, took):
        """Nothing was left of it."""
        paid(books.bill, on=JAN_17, amount=Decimal(took))
        matched(a_line(books, f"-{took}", JAN_17), payment_of(books.bill))
        a_line(books)

        line = only_line(books.seed_user)

        assert (line.suggested_add, _offered(line)) == (None, EMPTY_LIST)

    @pytest.mark.parametrize("day, offered", [
        (date(2026, 1, 2), False), (date(2026, 1, 3), True),
        (date(2026, 1, 31), True), (date(2026, 2, 1), False),
    ])
    def test_two_weeks_either_way(self, books, monkeypatch, day, offered):
        """From Jan 17, Jan 3 to Jan 31; a line of its own day for the bill is not asked of."""
        freeze_today(monkeypatch, date(2026, 2, 5))
        taken_short(books)
        a_line(books, "-20.00", day)

        assert bool(_offered(only_line(books.seed_user))) is offered

    def test_each_line_is_asked_by_its_own_day(self, books, monkeypatch):
        """A line of Jan 30 reaches Electric and one of Jan 2 does not, on one page."""
        freeze_today(monkeypatch, date(2026, 2, 5))
        taken_short(books)
        near = a_line(books, "-20.00", date(2026, 1, 30))
        far = a_line(books, "-20.00", date(2026, 1, 2))

        offered = {
            line.line.line_id: len(_offered(line)) for line in waiting(books.seed_user).lines
        }

        assert offered == {near.id: 1, far.id: 0}

    def test_none_for_one_with_a_payment_no_line_has_shown(self, books):
        """$70.00 is matched and $30.00 is not: the line could be that $30.00."""
        bill = seventy_paid(books.bill)
        matched(a_line(books, "-70.00", JAN_17), payment_of(bill))
        paid(bill, on=JAN_19, amount=Decimal("30.00"))
        a_line(books, "-20.00")

        assert _offered(only_line(books.seed_user)) == EMPTY_LIST

    def test_none_for_a_bill_still_to_be_paid(self, books):
        """$70.00 of Electric is paid in part, so the line is matched to what is left."""
        matched(a_line(books, "-70.00", JAN_17), payment_of(seventy_paid(books.bill)))
        db.session.commit()
        a_line(books, "-20.00")

        assert _offered(only_line(books.seed_user)) == EMPTY_LIST

    def test_none_for_money_coming_in(self, books):
        """$50.00 back is no charge."""
        taken_short(books)
        a_line(books, "50.00")

        line = only_line(books.seed_user)

        assert (line.suggested_add, line.choices.adding.bills) == (None, EMPTY_TUPLE)

    def test_none_for_a_line_that_cannot_be_added(self, books):
        """The bank says it was bought the day after it took the money, and no press adds it."""
        taken_short(books)
        a_line(books, transaction_on=JAN_20)

        line = only_line(books.seed_user)

        assert (line.suggested_add, line.choices.adding) == (None, None)
        assert line.choices.reasons != EMPTY_TUPLE

    def test_none_for_a_refund_on_the_card(self, seed_user, seed_periods, monkeypatch):
        """$50.00 back goes where a purchase does, and the charge of $50.00 is still the rest."""
        freeze_today(monkeypatch, JAN_20)
        books = repeating_and_paid_in_full(seed_user, seed_periods[1], on_a_card=True)
        matched(books.first, payment_of(books.bill), difference=FIFTY)
        back = a_bank_line(
            seed_user, an_import(seed_user, account=books.account), amount="50.00",
            posted_on=JAN_19,
            description="POWER CO",
        )
        db.session.commit()

        lines = {line.line.line_id: line for line in waiting(seed_user, books.account).lines}

        assert (lines[back.id].suggested_add, _offered(lines[back.id])) == (None, EMPTY_LIST)
        assert text_of(lines[books.second.id].suggested_add.says) == _THE_REST

    def test_none_of_another_owners(self, books, seed_second_user, seed_second_periods):
        """Their bill was taken short on their own account the same day."""
        theirs = electric_and_a_statement(seed_second_user, seed_second_periods)
        taken_short(theirs)
        a_line(books)

        assert _offered(only_line(books.seed_user)) == EMPTY_LIST

    def test_two_of_one_name_are_told_apart(self, books):
        """The newest first, each with its own day."""
        taken_short(books)
        again = add_txn(db.session, books.seed_user, books.periods[1], "Electric", "80.00")
        paid(again, on=date(2026, 1, 18), amount=Decimal("30.00"))
        matched(a_line(books, "-30.00", date(2026, 1, 18)), payment_of(again))
        a_line(books, "-20.00")

        assert _offered(only_line(books.seed_user)) == [
            ("Electric", Decimal("30.00"), Decimal("80.00"), date(2026, 1, 18)),
            ("Electric", SEVENTY, Decimal("120.00"), JAN_17),
        ]

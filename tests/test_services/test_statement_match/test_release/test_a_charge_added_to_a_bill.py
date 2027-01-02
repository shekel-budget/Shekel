"""Undoing a bank charge that was added to a bill already Paid (step#8039).

Electric, planned at $120.00, was taken as $70.00 on Jan 17 and $50.00 on Jan 19, read on Jan 20
(``tests/_another_charge.py``).  The undo of the $50.00 leaves the bill Paid at $70.00, as it was
before the charge was added, and the undo of the $70.00 waits for it.
"""

from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.enums import StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.services.statement_match import Afterwards, release_matches
from tests._another_charge import (
    JAN_19,
    a_line,
    add_charge,
    bank_took,
    electric_and_a_statement,
    left_in_unplanned,
    repeating_and_paid_in_full,
    taken_short,
)
from tests._cards import add_card
from tests._electric_in_parts import (
    FIFTY,
    JAN_17,
    JAN_20,
    SEVENTY,
    left_of,
    paychecks_end,
    stands_at,
)
from tests._empty import EMPTY_LIST
from tests._events import (
    match_on,
    matched,
    matches,
    paid,
    paid_in_part,
    payment_of,
    payments_of,
    reopened,
    undone_by,
    unmatched,
)
from tests._statement_rows import an_import
from tests._test_helpers import add_txn, freeze_today
from tests._undo_outcomes import outcomes

_TWENTY = Decimal("20.00")
_THIRTY = Decimal("30.00")


@pytest.fixture(name="books")
def _books(seed_user, seed_periods, monkeypatch):
    """Electric, $120.00 and nothing paid, read on Jan 20, with an import to hold lines."""
    freeze_today(monkeypatch, JAN_20)
    return electric_and_a_statement(seed_user, seed_periods)


@pytest.fixture(name="both", params=["checking", "card"])
def _both(request, seed_user, seed_periods, monkeypatch):
    """Electric, which repeats, with $350.00 in Unplanned and its $70.00 matched.

    With them, what the paycheck ends at with the $50.00 added and without.  On checking, which
    began with $1,000.00, that is $530.00 and $580.00.  The card holds both charges, so checking
    has $650.00 either way.
    """
    freeze_today(monkeypatch, JAN_20)
    on_a_card = request.param == "card"
    books = repeating_and_paid_in_full(seed_user, seed_periods[1], on_a_card=on_a_card)
    matched(books.first, payment_of(books.bill), difference=FIFTY)
    books.with_it, books.without = (
        (Decimal("650.00"), Decimal("650.00")) if on_a_card
        else (Decimal("530.00"), Decimal("580.00"))
    )
    return books


def _added(books, amount, day):
    """Add a line of *amount* on *day* to Electric; its match."""
    line = a_line(books, f"-{amount}", day)
    add_charge(books.seed_user, line, books.bill)
    db.session.commit()
    return match_on(line.id)


class TestTheChargeAlone:
    """It goes, and everything it was added to is as it was."""

    def test_the_bill_stays_paid_by_the_first(self, both):
        """Its line is free again, and added again it is the bill's again."""
        for _again in range(2):
            add_charge(both.seed_user, both.second, both.bill, both.account)
            db.session.commit()
            assert bank_took(both.bill) == [(JAN_17, SEVENTY), (JAN_19, FIFTY)]
            assert paychecks_end(both.bill) == both.with_it

            undone = unmatched(match_on(both.second.id))
            db.session.commit()

            assert outcomes(undone) == {
                Afterwards.REMOVED: [("Electric", Decimal("-50.00"))],
            }
            assert bank_took(both.bill) == [(JAN_17, SEVENTY)]
            assert stands_at(both.bill, StatusEnum.DONE)
            assert both.bill.closed_on is None
            assert match_on(both.second.id) is None
            assert match_on(both.first.id) is not None
            assert left_in_unplanned(both) == Decimal("350.00")
            assert paychecks_end(both.bill) == both.without

    def test_one_of_two_that_were_added(self, books):
        """$30.00 and $20.00 are added, and the $30.00 is undone."""
        taken_short(books)
        thirty = _added(books, _THIRTY, JAN_19)
        _added(books, _TWENTY, JAN_20)

        unmatched(thirty)
        db.session.commit()

        assert bank_took(books.bill) == [(JAN_17, SEVENTY), (JAN_20, _TWENTY)]
        assert stands_at(books.bill, StatusEnum.DONE)

    @pytest.mark.parametrize("is_reopened", [False, True])
    def test_a_bill_closed_with_nothing_left(self, books, is_reopened):
        """$120.00 came in two parts, it was closed on Jan 20, and $5.00 was added.

        Opened again since, it stays open: the undo says nothing of the bill.
        """
        for amount, day in ((SEVENTY, JAN_17), (FIFTY, JAN_19)):
            part = paid_in_part(books.bill, amount, on=day)
            matched(a_line(books, f"-{amount}", day), part)
        paid(books.bill, on=JAN_20)
        db.session.commit()
        five = _added(books, Decimal("5.00"), JAN_20)
        if is_reopened:
            reopened(books.bill)
            db.session.commit()

        unmatched(five)
        db.session.commit()

        assert bank_took(books.bill) == [(JAN_17, SEVENTY), (JAN_19, FIFTY)]
        assert stands_at(
            books.bill, StatusEnum.PROJECTED if is_reopened else StatusEnum.DONE,
        )
        assert books.bill.closed_on == (None if is_reopened else JAN_20)


class TestTheBillsOwnMatch:
    """It waits for the charges that were added to what it paid."""

    def test_it_is_refused_while_a_charge_stands(self, books):
        """He typed $120.00, and the bill would read $170.00."""
        paid(books.bill, on=JAN_17)
        first = matched(
            a_line(books, "-70.00", JAN_17), payment_of(books.bill), difference=FIFTY,
        )
        fifty = _added(books, FIFTY, JAN_19)

        with pytest.raises(ValidationError) as refused:
            unmatched(first)

        assert str(refused.value) == (
            f"Electric also holds what the bank took on another line: $50.00 on Jan 19 in "
            f"{books.account.name}.  Undo that match first.  Nothing was changed."
        )
        assert bank_took(books.bill) == [(JAN_17, SEVENTY), (JAN_19, FIFTY)]
        unmatched(fifty)
        assert outcomes(unmatched(first)) == {
            Afterwards.BACK: [("Electric", Decimal("-70.00"))],
        }
        assert [one.amount for one in payments_of(books.bill)] == [Decimal("120.00")]

    def test_one_only_the_match_said_was_paid(self, books):
        """Two charges stand, and each is named."""
        first = matched(a_line(books, "-70.00", JAN_17), books.bill, difference=FIFTY)
        _added(books, _THIRTY, JAN_19)
        _added(books, _TWENTY, JAN_20)

        with pytest.raises(ValidationError, match=(
            r"on other lines: \$30\.00 on Jan 19 in .* and \$20\.00 on Jan 20 in .*  "
            r"Undo those matches first\."
        )):
            unmatched(first)

        assert bank_took(books.bill) == [
            (JAN_17, SEVENTY), (JAN_19, _THIRTY), (JAN_20, _TWENTY),
        ]

    def test_the_charge_is_on_another_accounts_statement(self, books):
        """$40.00 came from checking and $30.00 from the card, which took $50.00 more."""
        card = add_card(books.seed_user)
        from_checking = matched(
            a_line(books, "-40.00", JAN_17),
            paid_in_part(books.bill, Decimal("40.00"), on=JAN_17),
        )
        on_the_card = SimpleNamespace(
            seed_user=books.seed_user, statement=an_import(books.seed_user, account=card),
        )
        matched(
            a_line(on_the_card, "-30.00", JAN_17),
            paid_in_part(books.bill, _THIRTY, on=JAN_17, account=card),
        )
        paid(books.bill, on=JAN_20, amount=Decimal("0.00"))
        db.session.commit()
        charge = a_line(on_the_card)
        add_charge(books.seed_user, charge, books.bill, card)
        db.session.commit()

        with pytest.raises(ValidationError, match=rf"\$50\.00 on Jan 19 in {card.name}"):
            unmatched(from_checking)

    def test_another_bills_match_is_not_held(self, books):
        """The charge was added to Electric, and Water has nothing to do with it."""
        taken_short(books)
        _added(books, FIFTY, JAN_19)
        water = add_txn(db.session, books.seed_user, books.periods[1], "Water", "40.00")
        match = matched(a_line(books, "-40.00", JAN_17), paid(water, on=JAN_17))

        assert outcomes(unmatched(match)) == {
            Afterwards.BACK: [("Water", Decimal("-40.00"))],
        }


class TestTheyEndTogether:
    """What deleting the import that holds both lines does."""

    @staticmethod
    def _both_end(books):
        """Undo every match in one press, and return what it did."""
        undone = release_matches(
            [undone_by(match) for match in matches()],
            books.seed_user["user"].id, books.account.id,
        )
        db.session.commit()
        assert not matches()
        return outcomes(undone)

    def test_a_bill_he_marked_paid(self, books):
        """It is at the $120.00 he typed, and the $50.00 is gone."""
        paid(books.bill, on=JAN_17)
        matched(a_line(books, "-70.00", JAN_17), payment_of(books.bill), difference=FIFTY)
        _added(books, FIFTY, JAN_19)

        assert self._both_end(books) == {
            Afterwards.BACK: [("Electric", Decimal("-70.00"))],
            Afterwards.REMOVED: [("Electric", Decimal("-50.00"))],
        }
        assert [one.amount for one in payments_of(books.bill)] == [Decimal("120.00")]
        assert stands_at(books.bill, StatusEnum.DONE)

    def test_a_bill_only_the_match_said_was_paid(self, books):
        """All of it is waiting to be paid again, and nothing is recorded for it."""
        matched(a_line(books, "-70.00", JAN_17), books.bill, difference=FIFTY)
        _added(books, _THIRTY, JAN_19)
        _added(books, _TWENTY, JAN_20)

        assert self._both_end(books) == {
            Afterwards.UNPAID: [("Electric", Decimal("-70.00"))],
            Afterwards.REMOVED: [
                ("Electric", Decimal("-30.00")), ("Electric", Decimal("-20.00")),
            ],
        }
        assert list(payments_of(books.bill)) == EMPTY_LIST
        assert stands_at(books.bill, StatusEnum.PROJECTED)
        assert left_of(books.bill) == Decimal("120.00")

"""The day a payment was made: his word, its bank line's, and putting it right (step#6537).

**The rule** (the Decisions on step#6537): the earlier of the day he gave and the day the bank
line says the money was spent, or whichever there is; else the day the bank took it.  Both sides
of a transfer were paid on one day, by the line of the account the money left.  A date the app
fills in on a card is the card's day alone, and no word of his.

**He can correct it while a line is matched**, and the day the bank took the money stays the
line's.

**The examples**: Water, $40.00 from Checking, or a $40.00 refund into it; $500.00 from Checking
to Savings; and a $55.00 Pharmacy bill on the Visa.  Days are counted from the seeded paycheck's
first day.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.exceptions import PageOutOfDate, ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.services import money_moved, transaction_service, transfer_service
from app.services.money_moved import DayKnown, HappenedDay
from app.services.money_writer import HandEdit
from app.services.statement_match import IncomeCreation
from app.services.transfer_legs import side_legs
from app.utils.bank_line_days import paid_day
from app.utils.dates import display_today
from tests._events import (
    BankDay,
    HowKnown,
    event_of,
    in_balance,
    match_on,
    matched,
    matches,
    paid,
    paid_in_part,
    payment_of,
    side_on,
    transferred,
    unmatched,
)
from tests._filed_lines import add_income
from tests._ledger_rows import an_assertion
from tests._plans import a_line, a_plan, day_of, savings_of
from tests._test_helpers import create_account_via_service, create_transfer

_FORTY = Decimal("40.00")
_FIVE_HUNDRED = Decimal("500.00")
_FIFTY_FIVE = Decimal("55.00")


def _water(seed_user, *, is_income=False, **planned):
    """The $40.00 bill, or the $40.00 refund into checking, unpaid."""
    return a_plan(seed_user, "Water", _FORTY, is_income=is_income, **planned)


def _waters_line(seed_user, plan, **days):
    """Checking's line for :func:`_water`."""
    return a_line(seed_user, _FORTY if plan.is_income else -_FORTY, **days)


def _to_savings(seed_user):
    """The $500.00 transfer, unpaid."""
    transfer = create_transfer(
        seed_user, seed_user["account"], savings_of(seed_user),
        seed_user["bootstrap_period"], _FIVE_HUNDRED,
    )
    db.session.commit()
    return transfer


def _when_paid(plan):
    """When each payment of *plan*, or each side of it, was paid, read from the database."""
    db.session.commit()
    db.session.expire_all()
    if isinstance(plan, Transaction):
        shares = money_moved.payments_of(plan)
    else:
        shares = [money_moved.payment_of(leg) for leg in side_legs(plan)]
    return [share.happened for share in shares]


@pytest.mark.parametrize("own, spent, day", [
    (None, None, None), (3, None, 3), (None, 2, 2), (3, 1, 1), (1, 3, 1), (2, 2, 2),
])
def test_it_is_the_earlier_of_the_days_there_are(own, spent, day):
    """And none where neither says."""
    own, spent, day = (
        None if one is None else date(2026, 1, one) for one in (own, spent, day)
    )

    assert paid_day(own, spent) == day


class TestABillOrADeposit:
    """$40.00 out of Checking, or into it."""

    @pytest.mark.parametrize("is_income", [False, True], ids=["bill", "deposit"])
    @pytest.mark.parametrize("given, line, was_paid", [
        (3, {"posted": 3, "spent": 1}, (1, DayKnown.BY_THE_BANK)),
        (1, {"posted": 4}, (1, DayKnown.OWN)),
        (1, {"posted": 4, "spent": 3}, (1, DayKnown.OWN)),
        (2, {"posted": 4, "spent": 2}, (2, DayKnown.OWN)),
        (3, {"posted": 2}, (2, DayKnown.BY_THE_BANK)),
        (3, {"posted": 2, "spent": 5}, (2, DayKnown.BY_THE_BANK)),
    ], ids=[
        "marked the day it posted, spent before", "the line says only when it posted",
        "the line says a later day than his", "both say one day",
        "marked after it posted", "the line says a day after it posted",
    ])
    def test_matched_it_is_the_earlier_of_his_day_and_the_lines(
        self, seed_user, is_income, given, line, was_paid,
    ):
        """Undone, it is the day he gave again: nothing was written over it."""
        water = _water(seed_user, is_income=is_income)
        paid(water, on=day_of(seed_user, given))
        his = [HappenedDay(day_of(seed_user, given), DayKnown.OWN)]
        assert _when_paid(water) == his

        match = matched(_waters_line(seed_user, water, **line), water)

        day, known = was_paid
        assert _when_paid(water) == [HappenedDay(day_of(seed_user, day), known)]
        assert event_of(water).side.bank_day == BankDay(
            day_of(seed_user, line["posted"]), HowKnown.BANK,
        )
        unmatched(match)
        assert _when_paid(water) == his

    @pytest.mark.parametrize("line, was_paid", [
        ({"posted": 4, "spent": 2}, 2), ({"posted": 4}, 4),
    ], ids=["it says when it was spent", "it says only when it posted"])
    def test_one_its_line_paid_was_paid_when_the_line_says(self, seed_user, line, was_paid):
        """Nobody gave it a day, so none is his."""
        water = _water(seed_user)

        matched(_waters_line(seed_user, water, **line), water)

        assert _when_paid(water) == [
            HappenedDay(day_of(seed_user, was_paid), DayKnown.BY_THE_BANK),
        ]

    def test_one_ticked_in_a_balance_was_paid_by_that_balances_day(self, seed_user):
        """Until a line says, which is then the better word."""
        water = _water(seed_user)
        in_balance(an_assertion(seed_user, observed_on=day_of(seed_user, 3)), water)
        assert _when_paid(water) == [HappenedDay(day_of(seed_user, 3), DayKnown.BY_THE_BANK)]

        matched(_waters_line(seed_user, water, posted=2, spent=1), water)

        assert _when_paid(water) == [HappenedDay(day_of(seed_user, 1), DayKnown.BY_THE_BANK)]


class TestATransfer:
    """$500.00 from Checking to Savings: one day for both its sides."""

    @pytest.mark.parametrize("left, reached, was_paid", [
        (None, None, (3, DayKnown.OWN)),
        ({"posted": 3, "spent": 1}, None, (1, DayKnown.BY_THE_BANK)),
        ({"posted": 5}, None, (3, DayKnown.OWN)),
        (None, {"posted": 5}, (3, DayKnown.OWN)),
        (None, {"posted": 2}, (2, DayKnown.BY_THE_BANK)),
        ({"posted": 5, "spent": 4}, {"posted": 2, "spent": 1}, (3, DayKnown.OWN)),
    ], ids=[
        "no line", "checking spent it before he marked it", "checking took it later",
        "savings got it later", "savings had it before he marked it",
        "savings' line has no say beside checking's",
    ])
    def test_marked_on_day_3(self, seed_user, left, reached, was_paid):
        """The earlier of his day and the line of the account it left, which is checking's.

        Savings' line counts only for the day the money had left checking by, where checking's
        own bank has not said.
        """
        transfer = _to_savings(seed_user)
        transferred(transfer, on=day_of(seed_user, 3))
        for account, amount, line in (
            (transfer.from_account, -_FIVE_HUNDRED, left),
            (transfer.to_account, _FIVE_HUNDRED, reached),
        ):
            if line is not None:
                matched(a_line(seed_user, amount, account=account, **line), transfer)

        day, known = was_paid
        assert _when_paid(transfer) == [HappenedDay(day_of(seed_user, day), known)] * 2

    @pytest.mark.parametrize("of_checking, was_paid", [(True, 2), (False, 4)], ids=[
        "checking's, which says when it was spent", "savings', which says when it was there",
    ])
    def test_one_its_line_paid(self, seed_user, of_checking, was_paid):
        """Nobody gave it a day: checking's line says when it was sent, and savings' by when."""
        transfer = _to_savings(seed_user)
        account, amount = (
            (transfer.from_account, -_FIVE_HUNDRED) if of_checking
            else (transfer.to_account, _FIVE_HUNDRED)
        )

        matched(a_line(seed_user, amount, account=account, posted=4, spent=2), transfer)

        assert _when_paid(transfer) == [
            HappenedDay(day_of(seed_user, was_paid), DayKnown.BY_THE_BANK),
        ] * 2


@pytest.fixture(name="visa")
def _visa(seed_user):
    """A card owing nothing, opened on the first day."""
    card = create_account_via_service(
        seed_user, db.session, "Credit Card", "Visa", Decimal("0.00"), day_of(seed_user),
    )
    db.session.commit()
    return card


class TestADateFilledInOnACard:
    """Pharmacy, $55.00, due on day 2 and put on the Visa with no day given.

    The card counts it from day 2.  Its own line says day 4, and that is when he paid it.
    """

    @pytest.mark.parametrize("on_the_card", [False, True], ids=["Credit", "Paid"])
    def test_it_is_the_cards_day_and_not_his(self, seed_user, visa, on_the_card):
        """Put there from checking by Credit, or planned on the card and marked Paid."""
        pharmacy = self._pharmacy(seed_user, visa if on_the_card else None)
        if on_the_card:
            paid(pharmacy)
        else:
            transaction_service.mark_as_credit(pharmacy, card_account_id=visa.id)
        db.session.commit()

        assert event_of(pharmacy).side.bank_day == BankDay(
            day_of(seed_user, 2), HowKnown.FILLED_IN,
        )
        assert _when_paid(pharmacy) == [
            HappenedDay(day_of(seed_user, 2), DayKnown.BY_THE_BANK),
        ]
        matched(a_line(seed_user, -_FIFTY_FIVE, account=visa, posted=5, spent=4), pharmacy)
        assert _when_paid(pharmacy) == [
            HappenedDay(day_of(seed_user, 4), DayKnown.BY_THE_BANK),
        ]

    @pytest.mark.parametrize("day", [3, 2], ids=["another day", "its due day"])
    @pytest.mark.parametrize("on_the_card", [False, True], ids=["Credit", "Paid"])
    def test_a_day_he_gives_is_his(self, seed_user, visa, on_the_card, day):
        """Which the card's line of day 4 does not move, whichever day he typed."""
        pharmacy = self._pharmacy(seed_user, visa if on_the_card else None)
        typed = day_of(seed_user, day)
        if on_the_card:
            paid(pharmacy, on=typed)
        else:
            transaction_service.mark_as_credit(pharmacy, card_account_id=visa.id, day=typed)
        db.session.commit()

        assert _when_paid(pharmacy) == [HappenedDay(typed, DayKnown.OWN)]
        assert event_of(pharmacy).counted_on == typed
        matched(a_line(seed_user, -_FIFTY_FIVE, account=visa, posted=5, spent=4), pharmacy)
        assert _when_paid(pharmacy) == [HappenedDay(typed, DayKnown.OWN)]

    def test_moved_to_checking_it_is_still_nobodys_word(self, seed_user, visa):
        """Checking counts it from day 2, until its line says he paid on day 4."""
        pharmacy = self._pharmacy(seed_user, None)
        transaction_service.mark_as_credit(pharmacy, card_account_id=visa.id)
        transaction_service.apply_requested_status(
            pharmacy, pharmacy.status_id, stated=transaction_service.StatedRecord(
                tender_account_id=seed_user["account"].id,
            ),
        )
        db.session.commit()
        assert _when_paid(pharmacy) == [
            HappenedDay(day_of(seed_user, 2), DayKnown.BY_THE_BANK),
        ]

        matched(a_line(seed_user, -_FIFTY_FIVE, posted=5, spent=4), pharmacy)

        assert _when_paid(pharmacy) == [
            HappenedDay(day_of(seed_user, 4), DayKnown.BY_THE_BANK),
        ]

    def test_pressed_before_it_is_due_it_is_today_and_his(self, seed_user, visa):
        """The day of the press, as off a card: no date of the item's is filled in."""
        today = display_today()
        pharmacy = a_plan(
            seed_user, "Pharmacy", _FIFTY_FIVE, due_date=today + timedelta(days=3),
        )

        transaction_service.mark_as_credit(pharmacy, card_account_id=visa.id)
        db.session.commit()

        assert _when_paid(pharmacy) == [HappenedDay(today, DayKnown.OWN)]
        assert event_of(pharmacy).counted_on == today

    @staticmethod
    def _pharmacy(seed_user, account):
        """The bill, planned on *account*, or on checking."""
        return a_plan(
            seed_user, "Pharmacy", _FIFTY_FIVE, account=account, due_date=day_of(seed_user, 2),
        )


@pytest.fixture(name="matched_item", params=["bill", "deposit", "transfer"])
def _matched_item(request, seed_user):
    """One of each kind, marked Paid on day 3, its line posted day 5 and spent day 4."""
    if request.param == "transfer":
        item = _to_savings(seed_user)
        transferred(item, on=day_of(seed_user, 3))
        line = a_line(seed_user, -_FIVE_HUNDRED, posted=5, spent=4)
    else:
        item = _water(seed_user, is_income=request.param == "deposit")
        paid(item, on=day_of(seed_user, 3))
        line = _waters_line(seed_user, item, posted=5, spent=4)
    matched(line, item)
    db.session.commit()
    return item


def _correct(item, day):
    """Say *item* was paid on *day*, as its page's Save does."""
    if isinstance(item, Transaction):
        transaction_service.correct_day_paid(item, day)
    else:
        transfer_service.correct_day_paid(item.id, item.user_id, day)


def _matched_side(item):
    """The side of *item* on Checking, whose line it is."""
    return side_on(event_of(item), item.account_id if isinstance(item, Transaction)
                   else item.from_account_id)


def _day_in_checking(item):
    """The day Checking counts *item* from."""
    return (
        event_of(item).counted_on if isinstance(item, Transaction)
        else _matched_side(item).bank_day.day
    )


def _undo_the_match():
    """Undo the one match there is, and commit."""
    [match] = matches()
    unmatched(match)
    db.session.commit()


class TestPuttingItRight:
    """He says another day while the line stands."""

    @pytest.mark.parametrize("day", [1, 4], ids=["earlier", "the day the line says"])
    def test_it_is_kept_beneath_the_line(self, seed_user, matched_item, day):
        """The bank's own day is the line's as before, and his is there once it is undone."""
        _correct(matched_item, day_of(seed_user, day))

        said = HappenedDay(day_of(seed_user, day), DayKnown.OWN)
        assert set(_when_paid(matched_item)) == {said}
        side = _matched_side(matched_item)
        assert side.bank_day == BankDay(day_of(seed_user, 5), HowKnown.BANK)
        _undo_the_match()
        assert set(_when_paid(matched_item)) == {said}
        assert _day_in_checking(matched_item) == day_of(seed_user, day)

    def test_a_day_after_the_banks_is_refused(self, seed_user, matched_item):
        """In words naming the bank's, and nothing is saved."""
        before = event_of(matched_item)
        spent = day_of(seed_user, 4)

        with pytest.raises(ValidationError) as refusal:
            _correct(matched_item, day_of(seed_user, 5))

        assert str(refusal.value) == (
            f"Nothing was saved. The bank says this was paid on {spent:%b} {spent.day}, "
            f"{spent.year}, so it can't have been paid later than that."
        )
        db.session.commit()
        assert event_of(matched_item) == before

    def test_the_day_it_shows_says_nothing(self, seed_user, matched_item):
        """Every save posts the box, so no version rises and no day is claimed as his."""
        before = event_of(matched_item)

        _correct(matched_item, day_of(seed_user, 3))

        db.session.commit()
        assert event_of(matched_item) == before

    def test_a_day_before_the_first_paycheck_is_refused(self, seed_user, matched_item):
        """A year typed wrong, as for any day typed."""
        before = event_of(matched_item)

        with pytest.raises(ValidationError, match="before this budget's schedule starts"):
            _correct(matched_item, day_of(seed_user, -365))

        db.session.commit()
        assert event_of(matched_item) == before

    def test_with_the_match_undone_the_page_is_out_of_date(self, seed_user, matched_item):
        """Undone in another tab: the page then has one day, which is another box's."""
        _undo_the_match()

        with pytest.raises(PageOutOfDate) as refusal:
            _correct(matched_item, day_of(seed_user, 1))

        assert "The bank match this page showed has been undone." in str(refusal.value)

    @pytest.mark.parametrize("kind", ["bill", "transfer"])
    def test_with_the_payment_undone_it_is_too(self, seed_user, kind):
        """The plan is open, and holds no payment to date."""
        item = _water(seed_user) if kind == "bill" else _to_savings(seed_user)
        db.session.commit()

        with pytest.raises(PageOutOfDate) as refusal:
            _correct(item, day_of(seed_user, 1))

        assert "The payment this page showed has been undone." in str(refusal.value)

    def test_of_a_bill_paid_in_parts_it_says_to_pick_one(self, seed_user):
        """$15.00 and then the rest: the day could be either's."""
        water = _water(seed_user)
        paid_in_part(water, Decimal("15.00"), on=day_of(seed_user, 2))
        paid(water, on=day_of(seed_user, 3))
        db.session.commit()

        with pytest.raises(ValidationError, match="Water holds 2 payments"):
            _correct(water, day_of(seed_user, 1))

    def test_a_day_by_its_accounts_opening_is_refused(self, seed_user):
        """Savings opened on day 2 already had what was paid by then taken out of it."""
        savings = create_account_via_service(
            seed_user, db.session, "Savings", "Savings", Decimal("900.00"), day_of(seed_user, 2),
        )
        water = _water(seed_user, account=savings)
        paid(water, on=day_of(seed_user, 4))
        matched(a_line(seed_user, -_FORTY, account=savings, posted=5), water)
        before = event_of(water)

        with pytest.raises(ValidationError):
            _correct(water, day_of(seed_user, 2))

        db.session.commit()
        assert event_of(water) == before


class TestADepositAMatchMade:
    """$40.00 into Checking on day 4, recorded from its line, and the match then undone."""

    @staticmethod
    def _made(seed_user):
        """The deposit, and its match."""
        line = a_line(seed_user, _FORTY, posted=4)
        recorded = add_income(seed_user, IncomeCreation(line_id=line.id))
        db.session.commit()
        return db.session.get(Transaction, recorded.transaction_id), match_on(line.id)

    def test_dated_by_him_it_is_his_and_stays(self, seed_user):
        """It keeps the day he typed for both its days: the line's went with the line."""
        deposit, match = self._made(seed_user)
        with HandEdit.before(deposit):
            transaction_service.correct_day_paid(deposit, day_of(seed_user, 2))
        db.session.commit()

        unmatched(match)

        assert _when_paid(deposit) == [HappenedDay(day_of(seed_user, 2), DayKnown.OWN)]
        assert payment_of(deposit).amount == _FORTY
        assert payment_of(deposit).counted_on == day_of(seed_user, 2)

    def test_changed_otherwise_it_keeps_the_day_the_line_gave(self, seed_user):
        """He gave it none, so the day its account counted it from is written as his."""
        deposit, match = self._made(seed_user)
        with HandEdit.before(deposit):
            deposit.notes = "From the water company"
        db.session.commit()

        unmatched(match)

        assert _when_paid(deposit) == [HappenedDay(day_of(seed_user, 4), DayKnown.OWN)]

"""A bank line that is another charge of a bill already Paid (step#8039).

**The example**: checking has $1,000.00 and sets $350.00 aside in Unplanned, and Electric is
planned at $120.00 in the same paycheck.  The bank takes it in two charges, $70.00 on Jan 17 and
$50.00 on Jan 19, and it is read on Jan 20 (``tests/_electric_in_parts.py``).  Whatever is
answered first, the paycheck ends with $1,000.00 - $350.00 - $120.00 = $530.00, and Unplanned
still holds its $350.00.  Added as a purchase the $50.00 came out of Unplanned, which then held
$300.00, and the paycheck ended with $580.00.
"""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.enums import StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.scenario import Scenario
from app.models.statement_match import StatementMatchCreation
from app.services.balance_at import BalanceContext
from app.services.statement_match import (
    AddPass,
    BillCharge,
    Consent,
    ReviewedBatch,
    add_charge_to_bill,
    apply_reviewed,
)
from app.services.unplanned_paycheck import unplanned_paycheck
from tests._card_charges import press_credit
from tests._cards import add_card
from tests._electric_in_parts import (
    FIFTY,
    JAN_17,
    JAN_20,
    SEVENTY,
    electric_planned,
    paychecks_end,
    seventy_paid,
    stands_at,
)
from tests._empty import EMPTY_TUPLE
from tests._events import match_on, matched, paid, payment_of, payments_of
from tests._filed_lines import answered
from tests._ledger_rows import a_purchase
from tests._match_submission import a_submission
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    add_txn,
    freeze_today,
    generate_row_of,
    make_expense_template,
    one_off_row_of,
)
from tests._unplanned import set_aside

_JAN_19 = date(2026, 1, 19)


@pytest.fixture(name="books", params=["checking", "card"])
def _books(request, seed_user, seed_periods, monkeypatch):
    """Electric, which repeats, Paid at its $120.00; $350.00 in Unplanned; two bank lines."""
    freeze_today(monkeypatch, JAN_20)
    _item, (unplanned,) = set_aside(seed_user, seed_periods[1])
    bill = generate_row_of(
        make_expense_template(
            db.session, seed_user, amount="120.00", name="Electric", category_key="Groceries",
        ),
        seed_periods[1],
    )
    account = seed_user["account"]
    if request.param == "card":
        account = add_card(seed_user)
        press_credit(bill, card_account_id=account.id)
    else:
        paid(bill, on=JAN_17)
    statement = an_import(seed_user, account=account)
    first, second = (
        a_bank_line(seed_user, statement, amount=amount, posted_on=day, description="POWER CO")
        for amount, day in (("-70.00", JAN_17), ("-50.00", _JAN_19))
    )
    db.session.commit()
    return SimpleNamespace(
        seed_user=seed_user, bill=bill, unplanned=unplanned, account=account,
        first=first, second=second,
    )


@pytest.fixture(name="on_checking")
def _on_checking(seed_user, seed_periods, monkeypatch):
    """Electric, $120.00 and nothing paid, read on Jan 20, with an import to hold lines."""
    freeze_today(monkeypatch, JAN_20)
    return SimpleNamespace(
        seed_user=seed_user, periods=seed_periods, account=seed_user["account"],
        bill=electric_planned(seed_user, seed_periods), statement=an_import(seed_user),
    )


def _line(books, amount="-50.00", on=_JAN_19, **said):
    """A line of the bank's on checking, committed."""
    line = a_bank_line(
        books.seed_user, books.statement, amount=amount, posted_on=on,
        description="POWER CO", **said,
    )
    db.session.commit()
    return line


def _taken_short(books):
    """Mark Electric Paid at the $70.00 of a line of Jan 17, matched to it; Electric."""
    paid(books.bill, on=JAN_17, amount=SEVENTY)
    matched(_line(books, "-70.00", JAN_17), payment_of(books.bill))
    db.session.commit()
    return books.bill


def _took(bill):
    """What the bank took for *bill*, as ``[(day, amount)]`` in the order it was recorded."""
    return [(one.side.bank_day.day, abs(one.amount)) for one in payments_of(bill)]


def _left_in_unplanned(books):
    """What its paycheck still holds for what nobody planned."""
    db.session.expire_all()
    return unplanned_paycheck(
        books.unplanned, BalanceContext.build(books.seed_user["user"].id),
    ).money.left


def _charge(seed_user, line, bill, account=None, *, at_import=False):
    """Add *line* to *bill* by its door, answered for as its page would."""
    scope = a_scope(seed_user, account)
    (sent,) = answered(scope, BillCharge(line_id=line.id, transaction_id=bill.id))
    return add_charge_to_bill(
        sent, AddPass.after_the_matches(scope, filed_at_import=at_import),
    )


def _batch(*charges, matches=(), consent=Consent.TICKED):
    """One press, or one import's pass, of *charges*."""
    return ReviewedBatch(
        matches=matches, creations=(), incomes=(), transfers=(), skips=(),
        consent=consent, bill_charges=charges,
    )


class TestTheRestOfABill:
    """The bill reads what both charges came to, and Unplanned is not touched."""

    def test_the_second_charge_added_after_the_first_is_matched(self, books):
        """Electric reads $70.00 and $50.00, and the $350.00 is all there."""
        on_checking = books.account is books.seed_user["account"]
        ends = Decimal("530.00") if on_checking else Decimal("650.00")
        matched(books.first, payment_of(books.bill), difference=FIFTY)
        db.session.commit()

        charged = _charge(books.seed_user, books.second, books.bill, books.account)
        db.session.commit()

        assert _took(books.bill) == [(JAN_17, SEVENTY), (_JAN_19, FIFTY)]
        assert stands_at(books.bill, StatusEnum.DONE)
        assert {one.side.account_id for one in payments_of(books.bill)} == {books.account.id}
        assert charged.amount == Decimal("-50.00")
        assert match_on(books.second.id).event_refs == {charged.side_id}
        assert _left_in_unplanned(books) == Decimal("350.00")
        assert paychecks_end(books.bill) == ends

    def test_both_in_one_press(self, books):
        """The match is made first, so the bill's payment has its line when the charge is added."""
        scope = a_scope(books.seed_user, books.account)
        (charge,) = answered(
            scope, BillCharge(line_id=books.second.id, transaction_id=books.bill.id),
        )

        outcome = apply_reviewed(_batch(charge, matches=(a_submission(
            scope, line=books.first, transactions=[books.bill], residual=FIFTY,
        ),)), scope)
        db.session.commit()

        assert outcome.refused == EMPTY_TUPLE
        assert [item.amount for item in outcome.applied] == [
            Decimal("-70.00"), Decimal("-50.00"),
        ]
        assert _took(books.bill) == [(JAN_17, SEVENTY), (_JAN_19, FIFTY)]
        assert _left_in_unplanned(books) == Decimal("350.00")

    def test_the_match_says_the_payment_is_its_own_making(self, on_checking):
        """What an undo takes back: the payment, and not the bill it was added to."""
        bill = _taken_short(on_checking)

        charged = _charge(on_checking.seed_user, _line(on_checking), bill)
        db.session.commit()

        (made,) = db.session.query(StatementMatchCreation).filter_by(
            match_id=charged.match_id,
        )
        assert made.event_id is not None
        assert made.transaction_id is None


class TestThePassCountsIt:
    """A press and an import say how many, apart from the purchases."""

    def test_one_charge_is_counted_as_one(self, on_checking):
        """Nothing else is: no purchase was recorded and no row was marked Paid."""
        bill = _taken_short(on_checking)
        line = _line(on_checking)
        scope = a_scope(on_checking.seed_user)
        (charge,) = answered(scope, BillCharge(line_id=line.id, transaction_id=bill.id))
        batch = _batch(charge)

        outcome = apply_reviewed(batch, scope)

        assert batch.item_count == 1
        assert batch.line_ids == {line.id}
        assert outcome.bill_charge_count == 1
        assert outcome.applied_count == 1
        assert (outcome.recorded_count, outcome.settled_count) == (0, 0)

    def test_an_import_may_add_one(self, on_checking):
        """And its match says that no person pressed it."""
        bill = _taken_short(on_checking)
        line = _line(on_checking)

        outcome = apply_reviewed(
            _batch(
                BillCharge(line_id=line.id, transaction_id=bill.id),
                consent=Consent.STANDING,
            ),
            a_scope(on_checking.seed_user),
        )

        assert outcome.bill_charge_count == 1
        assert match_on(line.id).filed_at_import

    def test_one_that_is_refused_leaves_the_other(self, on_checking):
        """$50.00 is added, and the line of money coming back is not."""
        bill = _taken_short(on_checking)
        good, bad = _line(on_checking), _line(on_checking, "5.00")
        scope = a_scope(on_checking.seed_user)
        charges = tuple(
            BillCharge(line_id=line.id, transaction_id=bill.id) for line in (bad, good)
        )

        outcome = apply_reviewed(_batch(*answered(scope, *charges)), scope)

        assert [item.line_ids for item in outcome.applied] == [(good.id,)]
        assert [item.line_ids for item in outcome.refused] == [(bad.id,)]
        assert outcome.bill_charge_count == 1
        assert [amount for _day, amount in _took(bill)] == [SEVENTY, FIFTY]


class TestWhatIsNoChargeOfTheBill:
    """Each is refused with the bill as it was."""

    @staticmethod
    def _refused(books, line, says, bill=None):
        """Adding *line* to *bill*, Electric by default, is refused and writes nothing."""
        bill = books.bill if bill is None else bill
        before = payments_of(bill)
        with pytest.raises(ValidationError, match=says):
            _charge(books.seed_user, line, bill)
        assert payments_of(bill) == before
        assert match_on(line.id) is None

    def test_a_bill_whose_own_payment_has_no_line_yet(self, on_checking):
        """It was marked Paid at $120.00, and the $50.00 could be that money."""
        paid(on_checking.bill, on=JAN_17)
        db.session.commit()

        self._refused(on_checking, _line(on_checking), "have not shown yet")

    def test_a_bill_whose_second_payment_has_no_line_yet(self, on_checking):
        """One line of two is not all of them."""
        bill = seventy_paid(on_checking.bill)
        (seventy,) = payments_of(bill)
        matched(_line(on_checking, "-70.00", JAN_17), seventy)
        paid(bill, on=_JAN_19, amount=FIFTY)
        db.session.commit()

        self._refused(on_checking, _line(on_checking, "-5.00"), "have not shown yet")

    def test_a_bill_still_to_be_paid(self, on_checking):
        """The line is matched to the bill, and pays it."""
        self._refused(on_checking, _line(on_checking), "Electric is not a paid bill")

    def test_a_bill_paid_from_another_account(self, seed_user, on_checking):
        """Its payment is on the card, and this charge is on checking."""
        press_credit(on_checking.bill, card_account_id=add_card(seed_user).id)

        self._refused(on_checking, _line(on_checking), "was not paid from this account")

    def test_an_envelope(self, on_checking):
        """What was spent on one is a purchase."""
        gas = one_off_row_of(
            on_checking.periods[1], name="Gas", amount="80.00", is_envelope=True,
            user_id=on_checking.seed_user["user"].id, account_id=on_checking.account.id,
            scenario_id=on_checking.seed_user["scenario"].id,
            transaction_type_id=on_checking.bill.transaction_type_id,
        )
        paid(gas, on=JAN_17)
        db.session.commit()

        self._refused(on_checking, _line(on_checking), "Gas takes purchases", gas)

    @pytest.mark.parametrize("day, taken", [
        (date(2026, 1, 3), True), (date(2026, 1, 2), False),
    ])
    def test_the_days_between_them(self, on_checking, day, taken):
        """Two weeks before Jan 17 is Jan 3, and a charge of the day before that is not it."""
        bill = _taken_short(on_checking)
        line = _line(on_checking, on=day)

        if taken:
            _charge(on_checking.seed_user, line, bill)
            assert _took(bill) == [(JAN_17, SEVENTY), (day, FIFTY)]
        else:
            self._refused(on_checking, line, "more than 14 days from this charge")

    def test_money_coming_back(self, on_checking):
        """It is no charge at all."""
        _taken_short(on_checking)

        self._refused(on_checking, _line(on_checking, "5.00"), "money coming")

    def test_a_line_already_matched(self, on_checking):
        """It is added once."""
        bill = _taken_short(on_checking)
        line = _line(on_checking)
        _charge(on_checking.seed_user, line, bill)
        db.session.commit()

        with pytest.raises(ValidationError, match="already matched"):
            _charge(on_checking.seed_user, line, bill)

        assert [amount for _day, amount in _took(bill)] == [SEVENTY, FIFTY]

    def test_a_day_that_has_not_come(self, on_checking):
        """The bank dates it Jan 21 and it is Jan 20."""
        _taken_short(on_checking)

        self._refused(on_checking, _line(on_checking, on=date(2026, 1, 21)), "2026-01-21")


class TestABillOutOfReach:
    """An id the page could not have shown is answered as one that names nothing is."""

    @staticmethod
    def _refused(books, bill):
        """Adding a line to *bill* says it is not there, and writes nothing."""
        line = _line(books)
        with pytest.raises(ValidationError, match="no longer there"):
            _charge(books.seed_user, line, bill)
        assert match_on(line.id) is None

    def test_another_owners(self, on_checking, seed_second_user, seed_second_periods):
        """Their bill, paid."""
        theirs = add_txn(
            db.session, seed_second_user, seed_second_periods[1], "Water", "40.00",
        )
        paid(theirs)
        db.session.commit()

        self._refused(on_checking, theirs)
        assert len(payments_of(theirs)) == 1

    def test_a_deleted_one(self, on_checking):
        """It was there when the page was drawn."""
        on_checking.bill.is_deleted = True
        db.session.commit()

        self._refused(on_checking, on_checking.bill)

    def test_a_what_ifs(self, on_checking):
        """A bill of a second budget moved in no bank."""
        what_if = Scenario(
            user_id=on_checking.seed_user["user"].id, name="What if", is_baseline=False,
        )
        db.session.add(what_if)
        db.session.flush()
        on_checking.bill.scenario_id = what_if.id
        db.session.commit()

        self._refused(on_checking, on_checking.bill)


class TestWhatTheOwnerWasShown:
    """It is asked what a purchase from the line is asked (step#4856)."""

    def test_a_page_that_showed_no_day(self, on_checking):
        """It says nothing about the line."""
        bill = _taken_short(on_checking)
        line = _line(on_checking)
        scope = a_scope(on_checking.seed_user)

        with pytest.raises(ValidationError, match="which day it showed you"):
            add_charge_to_bill(
                BillCharge(line_id=line.id, transaction_id=bill.id),
                AddPass.after_the_matches(scope, filed_at_import=False),
            )

        assert _took(bill) == [(JAN_17, SEVENTY)]

    def test_money_already_written_down(self, on_checking):
        """A $50.00 purchase of Jan 19 could be this line, so he says first that it is not."""
        bill = _taken_short(on_checking)
        line = _line(on_checking)
        sent = answered(
            a_scope(on_checking.seed_user), BillCharge(line_id=line.id, transaction_id=bill.id),
        )
        envelope = one_off_row_of(
            on_checking.periods[1], name="Groceries", amount="300.00", is_envelope=True,
            user_id=on_checking.seed_user["user"].id, account_id=on_checking.account.id,
            scenario_id=on_checking.seed_user["scenario"].id,
            transaction_type_id=bill.transaction_type_id,
        )
        a_purchase(on_checking.seed_user, envelope, amount="50.00", purchased_on=_JAN_19)
        db.session.commit()

        with pytest.raises(ValidationError, match="already hold"):
            add_charge_to_bill(*sent, AddPass.after_the_matches(
                a_scope(on_checking.seed_user), filed_at_import=False,
            ))

        assert _took(bill) == [(JAN_17, SEVENTY)]

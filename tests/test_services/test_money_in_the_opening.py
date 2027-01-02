"""Money he says was, or was not, in the balance an account was opened with (step#7251).

**The rule.**  An account starts at what its owner typed to open it, less the recorded money that
balance already had, so each amount is counted once.  Money he says was not in it counts from the
opening's day at the earliest.

**The example**, made up: savings opened with $1,000.00 on a day, and $200.00 sent to it from
checking.  Already in: the account starts at 1,000 - 200 = $800.00 and reads $1,000.00 from the
day it opened.  Not in: it reads 1,000 + 200 = $1,200.00 from the day the money came.

**The failing control** is the tree before the piece, whose account started at the whole
$1,000.00: the $200.00 already in it read $1,200.00 once checking's bank had taken it.

What he said is stored straight through the writer here, the fact under test.  The pages that ask
him are graded where they are.
"""

from datetime import date, timedelta
from decimal import Decimal
from typing import NamedTuple

import pytest

from app.enums import AcctTypeEnum
from app.extensions import db
from app.models.account import Account
from app.models.transfer import Transfer
from app.services import (
    money_moved,
    money_writer,
    outstanding_difference,
    transfer_service,
)
from app.services.balance_at import BalanceContext, balance_at, cash_anchor_history
from app.services.cash_ledger import account_opening_fact, walk_cash_ledger
from app.services.transfer_legs import leg_of, transfer_sides
from app.services.transfer_service import SideDay
from tests._events import BankDay, HowKnown, event_of, shown, side_on
from tests._ledger_reads import (
    linked_key_of,
    linked_net_by_date,
    unbudgeted_lines,
)
from tests._test_helpers import (
    LoanSpec,
    an_entered_day,
    create_account_via_service,
    create_loan_account,
    create_settled_transfer,
    installment_day,
    restate_account_opening,
)

_THOUSAND = Decimal("1000.00")
_TWO_HUNDRED = Decimal("200.00")


class _Moved(NamedTuple):
    """A transfer marked Paid, and what he then says of it on one account."""

    transfer: Transfer

    def _record_on(self, account: Account) -> int:
        """The id of the record of the side on *account*."""
        (side,) = [
            leg for leg in transfer_sides(self.transfer)
            if leg.record.account_id == account.id
        ]
        return side.record.id

    def was_in(self, account: Account) -> None:
        """Say *account*'s opening balance had it already."""
        money_writer.in_balance([self._record_on(account)], _opened_with(account))
        db.session.commit()

    def came_after(self, account: Account) -> None:
        """Say *account*'s opening balance had not."""
        money_writer.not_in_balance(self._record_on(account), _opened_with(account))
        db.session.commit()

    def dated(self, account: Account, day) -> None:
        """State the day *account*'s bank took it, past the save that would refuse the other."""
        money_writer.state_bank_day({self._record_on(account): day})
        db.session.commit()

    def saved(self, **changes) -> None:
        """Save it through the transfer's own door."""
        transfer_service.update_transfer(
            self.transfer.id, self.transfer.user_id, **changes,
        )
        db.session.commit()


def _opened_with(account: Account) -> int:
    """The balance *account*'s opening names."""
    return account_opening_fact(account.id).balance_id


class _Books:
    """An owner's accounts and transfers, their days counted from the one the accounts open."""

    def __init__(self, seed_user, paycheck):
        """The accounts open on *paycheck*'s first day."""
        self.seed_user, self.paycheck = seed_user, paycheck
        self.opened_on = paycheck.start_date
        self.checking = seed_user["account"]

    def day(self, after):
        """The day *after* that many days."""
        return self.opened_on + timedelta(days=after)

    def open(self, kind, figure="1000.00"):
        """Add an account of *kind* as the app adds one."""
        account = create_account_via_service(
            self.seed_user, db.session, kind, f"The {kind}", Decimal(figure), self.opened_on,
        )
        db.session.commit()
        return account

    def send(self, to_account, pressed, amount=_TWO_HUNDRED, *, from_account=None, due_date=None):
        """Send *amount*, from the owner's own checking if no other; Paid is pressed that day.

        A payment into a loan states its *due_date*.
        """
        transfer = create_settled_transfer(
            self.seed_user, from_account or self.checking, to_account,
            self.paycheck, amount=amount, settled_on=self.day(pressed), due_date=due_date,
        )
        db.session.commit()
        return _Moved(transfer)

    def pass_(self):
        """A read pass, ten days on."""
        return BalanceContext.build(self.seed_user["user"].id, as_of=self.day(10))

    def reads(self, account, *after):
        """What *account* reads at the end of each day."""
        ctx = self.pass_()
        return [balance_at(account, ctx, self.day(days)) for days in after]

    def ledger(self, account):
        """What each day moves *account*'s own ledger line by."""
        return linked_net_by_date(
            db.session, linked_key_of(db.session, account.id),
            self.seed_user["scenario"].id,
        )


@pytest.fixture(name="books")
def _books(seed_user, seed_periods):
    """Accounts open on the third paycheck's first day: after the calendar begins."""
    return _Books(seed_user, seed_periods[2])


#: Savings, whose typed balance checks its records, and a kind whose typed balance sets it.
_KINDS = ("Savings", "HYSA")


class TestMoneyThatWasInIt:
    """$200.00 sent to an account that opened with $1,000.00, which had it."""

    @pytest.mark.parametrize("kind", _KINDS)
    @pytest.mark.parametrize("pressed", [1, 3])
    def test_it_is_counted_once_however_late_paid_was_pressed(self, books, kind, pressed):
        """800 + 200 = $1,000.00 on the day it opened and every day after."""
        account = books.open(kind)
        books.send(account, pressed).was_in(account)

        walk = walk_cash_ledger(account, books.seed_user["scenario"].id)
        assert walk.opening_level == Decimal("800.00")
        assert books.reads(account, 0, 1, 3, 9) == [_THOUSAND] * 4

    @pytest.mark.parametrize("kind", _KINDS)
    def test_the_ledger_steps_with_it(self, books, kind):
        """It opens the books at $800.00, and the $200.00 joins it that day; nothing is corrected.

        Read off the typed balance alone, the account that one sets would book the $200.00 a
        second time and then take it off as a loss.
        """
        account = books.open(kind)
        books.send(account, 1).was_in(account)

        corrected = [
            (line.entry_date, line.amount) for line in unbudgeted_lines(
                db.session, linked_key_of(db.session, account.id),
                books.seed_user["scenario"].id,
            ) if line.amount != Decimal("0.00")
        ]
        assert corrected == [(books.opened_on, Decimal("800.00"))]
        assert books.ledger(account) == {books.opened_on: _THOUSAND}

    def test_the_pages_say_what_he_typed(self, books):
        """The opening is $1,000.00 on them all, and his records match it: no difference."""
        savings = books.open("Savings")
        books.send(savings, 1).was_in(savings)
        ctx = books.pass_()

        assert cash_anchor_history(savings, ctx).opening.equity == _THOUSAND
        apart = outstanding_difference.outstanding_difference(savings, ctx).difference
        assert (apart.opening_equity, apart.asserted, apart.books) == (
            _THOUSAND, _THOUSAND, _THOUSAND,
        )

    def test_it_stays_once_the_other_bank_shows_a_later_day(self, books):
        """Checking's line, two days on, says when checking's bank took it: still $1,000.00."""
        savings = books.open("Savings")
        moved = books.send(savings, 1)
        moved.was_in(savings)
        shown(moved.transfer, -_TWO_HUNDRED, books.day(2), account=books.checking)
        db.session.commit()

        assert books.reads(savings, 0, 1, 2, 9) == [_THOUSAND] * 4

    def test_it_joins_the_account_the_day_it_opened_and_never_before(self, books):
        """Checking's bank took it two days before: 800 + 200 on the opening's day, both."""
        savings = books.open("Savings")
        moved = books.send(savings, 1)
        moved.was_in(savings)
        shown(moved.transfer, -_TWO_HUNDRED, books.day(-2), account=books.checking)
        db.session.commit()

        assert books.reads(savings, 0, 1, 9) == [_THOUSAND] * 3
        assert books.ledger(savings) == {books.opened_on: _THOUSAND}

    def test_the_days_before_it_read_what_it_held_without_the_money(self, books):
        """Savings' own chart starts before it was opened here: $800.00, and $1,000.00 since.

        The $200.00 was in checking until then, so the two come to $1,800.00 before it moved
        and after.  At $1,000.00 they would come to $2,000.00 before.
        """
        savings = books.open("Savings")
        books.send(savings, 1).was_in(savings)

        held = books.reads(savings, -20, -1, 9)
        assert held == [Decimal("800.00"), Decimal("800.00"), _THOUSAND]
        assert [
            sum(both) for both in zip(held, books.reads(books.checking, -20, -1, 9))
        ] == [Decimal("1800.00")] * 3

    def test_a_day_typed_for_checking_does_not_end_it(self, books):
        """Nor does one he types there, through the transfer's own save: still $1,000.00."""
        savings = books.open("Savings")
        moved = books.send(savings, 1)
        moved.was_in(savings)

        moved.saved(side_days=(SideDay(books.checking.id, an_entered_day(books.day(2))),))

        assert side_on(event_of(moved.transfer), savings).in_balance_id == (
            _opened_with(savings)
        )
        assert books.reads(savings, 0, 1, 2, 9) == [_THOUSAND] * 4

    def test_a_day_typed_for_savings_does(self, books):
        """That is his word for when it came in: 1,000, then 1,000 + 200 from that day."""
        savings = books.open("Savings")
        moved = books.send(savings, 1)
        moved.was_in(savings)

        moved.saved(side_days=(SideDay(savings.id, an_entered_day(books.day(2))),))

        assert side_on(event_of(moved.transfer), savings).in_balance_id is None
        assert books.reads(savings, 0, 1, 2) == [_THOUSAND, _THOUSAND, Decimal("1200.00")]


class TestMoneyThatCameAfterIt:
    """$1,000.00 sent to savings that opened with $25.81, which had not got it."""

    @pytest.mark.parametrize("left", [-2, 0])
    def test_it_counts_from_the_day_the_account_opened_at_the_earliest(self, books, left):
        """Checking's day is typed as the opening's own, or two days before: 25.81 + 1,000.

        On the ledger it joins the account the day it opened, and never before it.
        """
        savings = books.open("Savings", "25.81")
        moved = books.send(savings, 3, _THOUSAND)
        moved.came_after(savings)
        moved.dated(books.checking, an_entered_day(books.day(left)))

        assert books.reads(savings, 0, 1, 9) == [Decimal("1025.81")] * 3
        assert books.ledger(savings) == {books.opened_on: Decimal("1025.81")}

    def test_it_counts_from_its_own_day_where_that_is_later(self, books):
        """Paid is pressed two days after it opened: $25.81 until then."""
        savings = books.open("Savings", "25.81")
        books.send(savings, 2, _THOUSAND).came_after(savings)

        assert books.reads(savings, 0, 1, 2) == [
            Decimal("25.81"), Decimal("25.81"), Decimal("1025.81"),
        ]

    def test_what_he_said_is_kept_by_the_saves_after_it(self, books):
        """Its name changed, then a day typed for checking: each keeps it."""
        savings = books.open("Savings", "25.81")
        moved = books.send(savings, 2, _THOUSAND)
        moved.came_after(savings)

        for change in (
            {"name": "To the new account"},
            {"side_days": (SideDay(books.checking.id, an_entered_day(books.day(1))),)},
        ):
            moved.saved(**change)
            assert side_on(event_of(moved.transfer), savings).after_balance_id == (
                _opened_with(savings)
            )


@pytest.mark.parametrize("left, on_the_day, after", [
    (0, "1000.00", "1000.00"), (1, "1000.00", "1200.00"),
])
def test_where_he_has_said_nothing_the_day_decides_once(books, left, on_the_day, after):
    """Left checking by the day savings opened: 800 + 200.  A day later: 1,000, then 1,200."""
    savings = books.open("Savings")
    books.send(savings, 3).dated(books.checking, an_entered_day(books.day(left)))

    assert books.reads(savings, 0, 1, 9) == [
        Decimal(on_the_day), Decimal(after), Decimal(after),
    ]


@pytest.mark.parametrize("savings_had_it, checking_had_let_it_go", [
    (True, True), (True, False), (False, True), (False, False),
])
def test_both_accounts_opened_the_same_day(books, savings_had_it, checking_had_let_it_go):
    """$200.00 between two accounts opened that day: each has its own answer.

    Savings held $1,000.00 with it and $800.00 without, checking $800.00 with it gone and
    $1,000.00 before.  Where either had it already the money had moved by that day, so the
    other counts it from then too: savings 800 + 200 = $1,000.00 and checking 1,000 - 200 =
    $800.00, $1,800.00 in all.  Where neither had, each reads what was typed until Paid is
    pressed the day after.
    """
    either_had_it = savings_had_it or checking_had_let_it_go
    typed = (
        "1000.00" if savings_had_it else "800.00",
        "800.00" if checking_had_let_it_go else "1000.00",
    )
    savings = books.open("Savings", typed[0])
    checking = books.open("Checking", typed[1])
    moved = books.send(savings, 1, from_account=checking)
    for account, had in ((savings, savings_had_it), (checking, checking_had_let_it_go)):
        (moved.was_in if had else moved.came_after)(account)

    on_the_day = (_THOUSAND, Decimal("800.00")) if either_had_it else (
        Decimal("800.00"), _THOUSAND,
    )
    assert books.reads(savings, 0, 1, 9) == [on_the_day[0], _THOUSAND, _THOUSAND]
    assert books.reads(checking, 0, 1, 9) == [
        on_the_day[1], Decimal("800.00"), Decimal("800.00"),
    ]


@pytest.mark.parametrize("was_in, owed", [(True, "-800.00"), (False, "-500.00")])
def test_a_card_opened_owing_800(books, was_in, owed):
    """$300.00 paid to a card opened at $800.00 owed.

    Already off it: it started at 800 + 300 = $1,100.00 owed, and owes $800.00.  Not yet: it
    comes off the $800.00, and $500.00 is owed.
    """
    card = books.open("Credit Card", "-800.00")
    moved = books.send(card, 1, Decimal("300.00"))
    (moved.was_in if was_in else moved.came_after)(card)

    assert books.reads(card, 1, 9) == [Decimal(owed)] * 2


def test_a_loans_day_is_not_held_to_its_openings(books):
    """Its books start where it was borrowed, so a payment before its opening's day keeps its own.

    Borrowed Dec 10 and paid on day 1, its opening's record dated day 5.
    """
    loan = create_loan_account(books.seed_user, db.session, LoanSpec(
        name="Mortgage", principal=Decimal("200000.00"), rate=Decimal("0.05000"), term=360,
        origination_date=date(2025, 12, 10), payment_day=1,
        account_type=AcctTypeEnum.MORTGAGE,
    ))
    restate_account_opening(db.session, loan, books.day(5))
    moved = books.send(loan, 1, due_date=installment_day(loan, books.paycheck))

    assert side_on(event_of(moved.transfer), loan).bank_day == BankDay(
        books.day(1), HowKnown.WORKED_OUT,
    )
    assert money_moved.payment_of(
        leg_of(moved.transfer, loan.id),
    ).side.bank_day.civil == books.day(1)

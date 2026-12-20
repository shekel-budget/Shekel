"""What a debt strategy does with DATES: whose money is there when, and which bill takes it.

Plan step **recurrence:R16-f**, rulings **plan#4930** (one whole loan at a
time, in payoff order, each from its own contract line), **plan#4931** (money
a paid-off loan frees waits for the next loan's next bill) and **plan#4932**
(the reference is each loan paid only as billed).
``test_debt_strategy_service.py`` grades the strategies themselves on debts
that all bill on one day, where none of this can show.

Every class but the last works its figures out by hand.  The last grades whole
portfolios against :mod:`tests.oracles.debt_cascade`, which pays the same loans
a day at a time and never walks one ahead of another.

Interest is the balance x rate / 12, rounded to the cent.
"""

import random
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

# Pylint: ``shekel-private-module-import`` -- the seam publishes its what-if over
# a stored loan alone (``balance_at.loan_installments`` with an extra), so the
# one test that holds a strategy against it, over a hand-stated loan, reaches
# the seam module that runs it.
# pylint: disable-next=shekel-private-module-import
from app.services.balance_at._loan_stream import replayed_with
from app.services.debt_strategy_service import (
    AS_BILLED,
    STRATEGY_AVALANCHE,
    STRATEGY_CUSTOM,
    STRATEGY_SNOWBALL,
    StrategyRequest,
    as_billed_result,
    calculate_strategy,
)
from app.utils.dates import add_months
from app.utils.money import round_money
from tests._test_helpers import billed_debt
from tests.oracles.debt_cascade import StatedDebt, pay_day_by_day

_ZERO = Decimal("0.00")
_JAN_1 = date(2026, 1, 1)


def _money(*figures: str) -> list[Decimal]:
    """The figures as exact Decimals."""
    return [Decimal(figure) for figure in figures]


def _debt(account_id, principal, rate, level, **terms):
    """A debt made and read on :data:`_JAN_1` unless *terms* says otherwise."""
    return billed_debt(
        account_id, f"Debt {account_id}", Decimal(principal), Decimal(rate),
        Decimal(level), **{"originated": _JAN_1, "as_of": _JAN_1, **terms},
    )


def _in_order(debts, extra, as_of=_JAN_1):
    """The strategy paying *debts* off in the order given."""
    return calculate_strategy(StrategyRequest(
        debts=debts, extra_monthly=Decimal(extra), strategy=STRATEGY_CUSTOM,
        as_of=as_of, custom_order=[debt.account_id for debt in debts],
    ))


def _van_and_mortgage():
    """A van owing $300 at 0%, $200 due the 22nd, and a mortgage.

    The mortgage owes $10,000 at 12%, $500 due the 1st.
    """
    return (
        _debt(1, "300", "0", "200", payment_day=22),
        _debt(2, "10000", "0.12", "500", payment_day=1),
    )


class TestFreedMoneyWaitsForTheNextBill:
    """Ruling plan#4931: it joins the next loan's first bill on or after the day it is there."""

    #: The van pays $200 on Feb 22 and its last $100 on Mar 22, so $100 is
    #: over that day and $200 comes free each 22nd after.  The mortgage:
    #: Feb 1: 100.00 interest, 400.00 principal, 9,600.00 left.
    #: Mar 1:  96.00 interest, 404.00 principal, 9,196.00 left, and so it
    #:         stands on Mar 31: the $100 over on Mar 22 is not sent then.
    #: Apr 1:  91.96 interest; 500 + 100 pays 508.04, 8,687.96 left.
    #: May 1:  86.88 (86.8796) interest; 500 + 200 pays 613.12, 8,074.84 left.
    MORTGAGE = _money("10000.00", "9600.00", "9196.00", "8687.96", "8074.84")

    def test_it_joins_the_next_bill_and_not_the_day_it_is_free(self):
        """The van first: the mortgage has the money from Apr 1, not Mar 22."""
        van, mortgage = _van_and_mortgage()

        van_paid, mortgage_paid = _in_order([van, mortgage], "0").per_account

        assert van_paid.payoff_date == date(2026, 3, 22)
        assert van_paid.payoff_month == 2
        assert mortgage_paid.balance_timeline[:5] == self.MORTGAGE

    def test_a_loan_behind_that_clears_first_frees_its_money_the_same_way(self):
        """The mortgage first: the van clears on its own bills and frees the same money."""
        van, mortgage = _van_and_mortgage()

        result = calculate_strategy(StrategyRequest(
            debts=[van, mortgage], extra_monthly=_ZERO,
            strategy=STRATEGY_AVALANCHE, as_of=_JAN_1,
        ))

        assert [a.account_id for a in result.per_account] == [2, 1]
        mortgage_paid, van_paid = result.per_account
        assert van_paid.payoff_date == date(2026, 3, 22)
        assert mortgage_paid.balance_timeline[:5] == self.MORTGAGE

    def test_two_loans_clearing_on_one_day_free_their_money_once(self):
        """$300 paying $200 and $150 paying $100, at 0%, both clear on Mar 1.

        Mar 1: the second needs 50 of its 100, so 50 joins the first's bill:
        250 for the 100 it owes, and 150 is over.  The third loan, $2,000
        paying $100, takes 100 on Feb 1 (1,900), 100 + 150 on Mar 1 (1,650)
        and 100 + 200 + 100 on Apr 1 (1,250).  Were the second's 50 counted
        again when its own turn came, Mar 1 would leave 1,600.
        """
        result = _in_order([
            _debt(1, "300", "0", "200"),
            _debt(2, "150", "0", "100"),
            _debt(3, "2000", "0", "100"),
        ], "0")

        assert [a.payoff_date for a in result.per_account[:2]] == [
            date(2026, 3, 1), date(2026, 3, 1),
        ]
        assert result.per_account[2].balance_timeline[:4] == _money(
            "2000.00", "1900.00", "1650.00", "1250.00",
        )

    def test_the_extra_keeps_the_first_loans_day(self):
        """$100 extra, the van first: one extra each 22nd, whichever loan it reaches.

        Feb 22 the van takes 200 + 100 and is clear to the cent.  The next
        money is Mar 22's, 200 freed and 100 extra, so the mortgage's Mar 1
        bill is its own 500 (9,196.00 left) and Apr 1's is 800: 91.96
        interest, 708.04 principal, 8,487.96 left.
        """
        van, mortgage = _van_and_mortgage()

        van_paid, mortgage_paid = _in_order([van, mortgage], "100").per_account

        assert van_paid.payoff_date == date(2026, 2, 22)
        assert mortgage_paid.balance_timeline[:4] == _money(
            "10000.00", "9600.00", "9196.00", "8487.96",
        )

    def test_a_loan_goes_on_freeing_its_payment_past_its_own_term(self):
        """A one-month loan of $100 frees $100 every month after, not only while it had bills.

        The second loan: $100 of its own on Feb 1 (900), then $200 a month
        (700, 500, 300, 100) and its last $100 on Jul 1.
        """
        result = _in_order([
            _debt(1, "100", "0", "100", term=1),
            _debt(2, "1000", "0", "100"),
        ], "0")

        assert result.per_account[1].balance_timeline == _money(
            "1000.00", "900.00", "700.00", "500.00", "300.00", "100.00", "0.00",
        )
        assert result.debt_free_date == date(2026, 7, 1)


class TestWhatTheLastBillLeavesOver:
    """The contract's last bill pays what is owed; only what was ready beyond it goes on."""

    def test_money_for_the_last_bill_goes_on_with_what_it_did_not_need(self):
        """$3,000 at 5% over three months, two missed, read Mar 20, $100 extra.

        Ruling plan#4029's loan: Feb 15's and Mar 15's $1,008.34 count the day
        after the read, and Apr 15's last bill is $1,008.35, $25.03 of
        interest in all.  Ready for it is 1,008.34 + 100.00, so 99.99 goes on
        that day: the other loan takes 50.00 + 99.99, $850.01 left, and on
        May 15 has 50.00 + 1,008.34 + 100.00 for it.
        """
        as_of = date(2026, 3, 20)
        result = _in_order([
            _debt(
                1, "3000", "0.05", "1008.34", term=3, as_of=as_of,
                originated=date(2026, 1, 15),
            ),
            _debt(
                2, "1000", "0", "50", as_of=as_of, payment_day=15,
                originated=date(2026, 3, 1),
            ),
        ], "100", as_of=as_of)

        first, second = result.per_account
        assert first.payoff_date == date(2026, 4, 15)
        assert (first.total_interest, first.total_paid) == (
            Decimal("25.03"), Decimal("3025.03"),
        )
        assert second.balance_timeline == _money("1000.00", "850.01", "0.00")

    def test_a_last_bill_larger_than_what_was_ready_leaves_nothing(self):
        """$1,000 at 0% over two bills of $100, $50 extra: the last bill is $850.

        Feb 1 takes 150 (850 left) and Mar 1 closes the loan for 850, where
        150 was ready.  Nothing goes on that day, and nothing is taken from
        the other loan: it stands at 900 and 800 on its own bills, then takes
        100 + 100 freed + 50 extra on Apr 1.
        """
        first, second = _in_order([
            _debt(1, "1000", "0", "100", term=2),
            _debt(2, "1000", "0", "100"),
        ], "50").per_account

        assert first.payoff_date == date(2026, 3, 1)
        assert first.total_paid == Decimal("1000.00")
        assert second.balance_timeline[:4] == _money(
            "1000.00", "900.00", "800.00", "550.00",
        )


class TestEachLoanIsItsOwnRecord:
    """A strategy starts from the loan's contract line: its record, its rates, its escrow."""

    def test_no_extra_belongs_to_a_month_already_gone(self):
        """Two missed bills take no extra: the interest is the loan page's $25.03 either way."""
        as_of = date(2026, 3, 20)

        def interest(extra):
            """The three-month loan's interest with *extra* a month."""
            return _in_order([_debt(
                1, "3000", "0.05", "1008.34", term=3, as_of=as_of,
                originated=date(2026, 1, 15),
            )], extra, as_of=as_of).total_interest

        assert interest("0") == interest("100") == Decimal("25.03")

    def test_a_loan_a_missed_bill_clears_frees_no_month_already_gone(self):
        """$50 owed, $100 bills missed on Jan 1, Feb 1 and Mar 1, read Mar 20.

        Jan 1's bill, paid Mar 21, clears it and leaves 50.  Feb 1's and
        Mar 1's were never billed, so they free nothing.  The other loan's
        Apr 1 bill is 100 + 50 + 100 freed that day (750 left), May 1's 200.
        """
        as_of = date(2026, 3, 20)
        first, second = _in_order([
            _debt(1, "50", "0", "100", originated=date(2025, 12, 1), as_of=as_of),
            _debt(
                2, "1000", "0", "100", originated=date(2026, 3, 1), as_of=as_of,
            ),
        ], "0", as_of=as_of).per_account

        assert (first.payoff_date, first.payoff_month) == (date(2026, 3, 21), 0)
        assert first.balance_timeline[:2] == _money("50.00", "0.00")
        assert second.balance_timeline[:3] == _money("1000.00", "750.00", "550.00")

    def test_the_extra_starts_with_the_first_bill_still_to_pay(self):
        """Feb 1's $100 is already paid on Jan 20, so the first extra is Mar 1's.

        $1,000 less 100 is 900; Mar 1 takes 100 + 50, 750 left; Apr 1 600.
        """
        as_of = date(2026, 1, 20)
        paid = _in_order([_debt(
            1, "1000", "0", "100", as_of=as_of,
            paid=((date(2026, 2, 1), Decimal("100.00")),),
        )], "50", as_of=as_of).per_account[0]

        assert paid.balance_timeline[:4] == _money(
            "900.00", "900.00", "750.00", "600.00",
        )

    def test_a_recorded_rate_change_is_charged_from_its_day(self):
        """12% and $500 until Mar 15, then 6% and $400.

        Feb 1: 100.00 interest, 9,600.00 left.  Mar 1: 96.00, 9,196.00 left.
        Apr 1 at 6%: 45.98 interest, 354.02 of the 400, 8,841.98 left.
        """
        paid = _in_order([_debt(
            1, "10000", "0.12", "500",
            reprices=((date(2026, 3, 15), Decimal("0.06"), Decimal("400")),),
        )], "0").per_account[0]

        assert paid.balance_timeline[:4] == _money(
            "10000.00", "9600.00", "9196.00", "8841.98",
        )

    def test_escrow_is_neither_freed_nor_counted_as_paid(self):
        """$300 at 0% billing $100 and $40 of escrow; $100 a month is what it frees.

        Three bills pay $300.00 of debt, the escrow aside.  The other loan:
        900, 800, 700 on its own bills, then 100 + 100 a month: 500 on May 1,
        where freeing the escrow too would leave 460.
        """
        tax = SimpleNamespace(id=1, name="Tax", versions=[SimpleNamespace(
            id=1, effective_date=_JAN_1, annual_amount=Decimal("480.00"),
            is_removed=False, inflation_rate=None, created_at=None,
        )])
        first, second = _in_order([
            _debt(1, "300", "0", "100", escrow_lines=(tax,)),
            _debt(2, "1000", "0", "100"),
        ], "0").per_account

        assert first.payoff_date == date(2026, 4, 1)
        assert (first.total_interest, first.total_paid) == (
            _ZERO, Decimal("300.00"),
        )
        assert second.balance_timeline[:5] == _money(
            "1000.00", "900.00", "800.00", "700.00", "500.00",
        )

    def test_one_loans_strategy_is_the_shared_what_if(self):
        """A single on-time loan with an extra is the replay the loan page's calculator runs."""
        debt = _debt(1, "10000", "0.12", "500")

        paid = _in_order([debt], "125").per_account[0]
        what_if = replayed_with(debt.contract, Decimal("125"), _JAN_1)

        assert paid.payoff_date == what_if.payoff.due_date
        assert paid.total_interest == sum(
            outcome.interest for outcome in what_if.projected_splits
        )
        assert paid.balance_timeline[1:] == [
            outcome.balance_after for outcome in what_if.projected_splits
        ]


class TestTheReference:
    """Ruling plan#4932: each loan paid only as billed, nothing passed on."""

    def test_nothing_a_paid_off_loan_frees_is_passed_on(self):
        """The van clears on Mar 22 and the mortgage goes on at its own $500.

        Apr 1: 91.96 interest, 408.04 principal, 8,787.96 left, where the
        strategies have 8,687.96.  The loans stay in the order given.
        """
        van, mortgage = _van_and_mortgage()

        result = as_billed_result([van, mortgage], _JAN_1)

        assert result.strategy_name == AS_BILLED
        assert [a.account_id for a in result.per_account] == [1, 2]
        assert result.per_account[0].payoff_date == date(2026, 3, 22)
        assert result.per_account[1].balance_timeline[:4] == _money(
            "10000.00", "9600.00", "9196.00", "8787.96",
        )

    def test_each_loan_is_its_contract_line(self):
        """Its payoff day and its interest are the line's own, which the loan pages show."""
        debts = list(_van_and_mortgage())

        result = as_billed_result(debts, _JAN_1)

        for debt, paid in zip(debts, result.per_account, strict=True):
            assert paid.payoff_date == debt.contract.payoff.due_date
            assert paid.total_interest == sum(
                outcome.interest for outcome in debt.contract.projected_splits
            )

    def test_a_strategy_with_no_extra_still_passes_money_on(self):
        """At $0.00 extra the saving is what rolling alone does: above nothing, here."""
        debts = list(_van_and_mortgage())
        reference = as_billed_result(debts, _JAN_1)

        rolled = calculate_strategy(StrategyRequest(
            debts=debts, extra_monthly=_ZERO, strategy=STRATEGY_SNOWBALL,
            as_of=_JAN_1,
        ))

        assert rolled.total_interest < reference.total_interest
        assert rolled.total_months < reference.total_months


def _level(principal: Decimal, rate: Decimal, term: int, share: Decimal) -> Decimal:
    """*share* of a payment that clears the loan early, above any month's interest."""
    return round_money((principal / term + principal * rate / 12) * share)


def _a_portfolio(draw: random.Random) -> tuple[list[StatedDebt], date]:
    """One to five loans and a read day: late, on time, short, long and repriced alike.

    Half the portfolios bill on one or two days between them, so loans clear
    on the same day often enough to grade what happens then.
    """
    as_of = date(2026, 1, 1) + timedelta(days=draw.randrange(365))
    days = [draw.randint(1, 31) for _ in range(draw.choice([1, 2, 31, 31]))]
    debts = []
    for _ in range(draw.randint(1, 5)):
        lent = Decimal(draw.randint(5_000, 2_000_000)) / 100
        rate = Decimal(draw.choice(["0", "0.0399", "0.0725", "0.1899", "0.24"]))
        term = draw.randint(1, 48)
        originated = as_of - timedelta(days=draw.randrange(130))
        share = Decimal(draw.choice(["0.8", "1", "1.3"]))
        terms = [(originated, rate, _level(lent, rate, term, share))]
        if draw.random() < 0.4:
            changed = Decimal(draw.choice(["0.02", "0.0875", "0.2"]))
            terms.append((
                originated + timedelta(days=draw.randint(20, 400)),
                changed, _level(lent, changed, term, share),
            ))
        debts.append(StatedDebt(
            lent=lent, originated=originated,
            payment_day=draw.choice(days), term=term, terms=tuple(terms),
        ))
    return debts, as_of


def _as_the_app_takes_it(account_id: int, stated: StatedDebt, as_of: date):
    """The same loan as the strategy service is handed it."""
    (_, rate, level), *changes = stated.terms
    return billed_debt(
        account_id, f"Loan {account_id}", stated.lent, rate, level,
        originated=stated.originated, as_of=as_of, term=stated.term,
        payment_day=stated.payment_day, reprices=tuple(changes),
    )


def _month_ends(walk, as_of: date, months: int) -> list[Decimal]:
    """The oracle's balance at the read and at the end of each of *months* after it."""
    balance = walk.month_ends.get((as_of.year, as_of.month), walk.debt.lent)
    line = [walk.debt.lent]
    for ahead in range(1, months + 1):
        month = add_months(as_of.replace(day=1), ahead)
        balance = walk.month_ends.get((month.year, month.month), balance)
        line.append(balance)
    return line


class TestAgainstPayingTheLoansDayByDay:
    """Whole portfolios, against an oracle that never walks one loan ahead of another."""

    @pytest.mark.parametrize("seed", range(8))
    def test_every_figure_is_the_day_by_day_payers(self, seed):
        """50 random portfolios a seed: each loan's payoff day, interest, total and balances."""
        draw = random.Random(seed)
        for case in range(50):
            stated, as_of = _a_portfolio(draw)
            extra = Decimal(draw.choice(["0.00", "50.00", "333.33", "2500.00"]))

            result = _in_order(
                [
                    _as_the_app_takes_it(number, debt, as_of)
                    for number, debt in enumerate(stated, start=1)
                ],
                extra, as_of=as_of,
            )
            walks = pay_day_by_day(stated, extra, as_of)

            assert [
                (
                    paid.payoff_date, paid.total_interest, paid.total_paid,
                    paid.balance_timeline,
                )
                for paid in result.per_account
            ] == [
                (
                    walk.paid_off_on, walk.interest, walk.paid,
                    _month_ends(walk, as_of, result.total_months),
                )
                for walk in walks
            ], f"seed {seed} case {case}: {stated} read {as_of} with {extra}"

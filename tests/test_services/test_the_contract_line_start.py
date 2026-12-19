"""Where the contract line starts: the first installment after the record's last event.

Ruling **plan#3382** (1A), plan step **recurrence:R16-e**.  The loan's
contract line (``loan_ledger.contract_line``, the band chart's
contract end and the lever's contract reference) bills every installment from
the first one after the loan record's LAST EVENT -- its latest payment's own
due date or its latest balance assertion's date
(:func:`~app.services.loan_ledger.latest_recorded_on`) -- through the term's
last, so installment ``k`` of ``term`` leaves ``term - k + 1``.

**These graded the payoff composer's contractual forward until plan step
recurrence:R16-f** (ruling **R-R53**): ``PayoffScenarios.original_forward``,
a walk of its own seeded at a confirmed view's balance from the record's last
event (both of them the view's fields until plan task plan#4165), or at the
latest assertion when no view was supplied.
The contract line is the one replay over the loan's facts with the contract's
cash, so each case here states the FACTS that view or assertion stood for, and
the start is the contract's own rule
(:func:`~app.services.loan_ledger.contract_projections`).  The figures are the
composer's, unchanged, where the two walks agree.  They part in one place: an
installment the contract still bills after the one that clears the loan pays
into a zero balance on the contract line, where the composer's walk stopped at
the clearing row (finding **REC-539**, owned by plan#4004).

Until plan step recurrence:R16-e the start was the deleted walk 3's
(``rate_period_engine.replay_schedule``): one contractual step per payment
RECORD from the latest anchor, then the calendar month after its last row.
The two part on exactly three shapes, each pinned here against hand-worked
dates: two records paying one installment, a payment due before the loan's
day in its month, and a balance asserted before that day.

Every figure is worked by hand from the loan's terms: interest is
``round(balance x 0.06 / 12)``, a level payment's principal is ``P&I -
interest``, and the term's last installment closes the loan.
"""

import inspect
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app import ref_cache
from app.enums import InterestAccrualConventionEnum
from app.extensions import db as _db
from app.models.loan_params import LoanParams
from app.services import balance_at
from app.services.amortization_engine import RateChangeRecord
from app.services.balance_at import BalanceContext
# Pylint: ``shekel-private-module-import`` -- the seam publishes the contract
# line's projections alone (``balance_at.loan_contract_installments``), so a
# test of where the from-origination line starts over a hand-stated stream
# reaches the seam module that composes it, as ``test_the_contract_line``
# does; the line itself is the leaf's since plan task plan#4002.
# pylint: disable-next=shekel-private-module-import
from app.services.balance_at._loan_stream import origination_contract_line
from app.services.loan_ledger import (
    LoanCalendar,
    LoanCashEvent,
    LoanEventStream,
    LoanResetEvent,
    contract_line,
    latest_recorded_on,
    resolve_periods,
    with_contract_charges,
)
from app.services.loan_resolver import resolve_loan
from app.utils.money import round_money
from tests._test_helpers import (
    create_loan_account,
    create_settled_transfer,
    freeze_today,
)

_ZERO = Decimal("0.00")
_RATE = Decimal("0.06")
#: The ruling's example: $12,000.00 at 6% over 12 months.  Its level P&I is
#: round(12000 x 0.005 / (1 - 1.005^-12)) = 1,032.80.
_PRINCIPAL = Decimal("12000.00")
_PI = Decimal("1032.80")
#: After the Jan 16 and Jan 30 paychecks both pay February's installment:
#: the first faces February's charge, 12000.00 x 0.005 = 60.00, and pays
#: 1032.80 - 60.00 = 972.80 of principal; the second faces nothing and pays
#: 1032.80.  12000.00 - 972.80 - 1032.80 = 9,994.40.
_AFTER_FEBRUARY = Decimal("9994.40")
#: The contract line from 9,994.40 at 1,032.80 a month, Mar 1 - Dec 1 2026,
#: each installment's interest round(balance x 0.005) on the balance the one
#: before left (9,994.40, 9,011.57, 8,023.83, 7,031.15, 6,033.51, 5,030.88,
#: 4,023.23, 3,010.55, 1,992.80, 969.96); the tenth clears the balance.
_LINE_ROW_INTEREST = [
    Decimal("49.97"), Decimal("45.06"), Decimal("40.12"), Decimal("35.16"),
    Decimal("30.17"), Decimal("25.15"), Decimal("20.12"), Decimal("15.05"),
    Decimal("9.96"), Decimal("4.85"),
]
#: Their sum, the ruling's figure.
_LINE_INTEREST = Decimal("275.61")


def _params(
    origination=date(2026, 1, 1), payment_day=1, term=12, principal=_PRINCIPAL,
):
    """A duck-typed fixed-rate loan at 6%, due on *payment_day*: $12,000.00 unless stated."""
    return SimpleNamespace(
        origination_date=origination,
        term_months=term,
        original_principal=principal,
        payment_day=payment_day,
        is_arm=False,
        arm_first_adjustment_months=None,
        arm_adjustment_interval_months=None,
        interest_accrual_convention_id=ref_cache.interest_accrual_convention_id(
            InterestAccrualConventionEnum.MONTHLY_1_12,
        ),
    )


def _facts(params, *, payments=(), true_ups=()):
    """The loan's recorded stream, hand-stated and charged on its contract.

    The opening assertion at the amount lent on the origination day, then
    *payments* as ``(due_date, cash_moved_on, cash)`` -- the replay walks a
    payment on its own due date, in contract time -- and *true_ups* as
    ``(on_date, balance)``.  The calendar is the loan's terms at its one 6%
    rate period (:func:`~app.services.loan_ledger.resolve_periods`),
    escrowing nothing.
    """
    calendar = LoanCalendar(
        origination_date=params.origination_date,
        payment_day=params.payment_day,
        term_months=params.term_months,
        original_principal=params.original_principal,
        periods=resolve_periods(params, [RateChangeRecord(
            effective_date=params.origination_date,
            interest_rate=_RATE,
            monthly_pi=None,
        )]),
        escrow_lines=(),
    )
    return with_contract_charges(
        LoanEventStream(
            charges=(),
            payments=[
                LoanCashEvent(
                    on_date=due, cash=cash, source=None, visible_on=moved_on,
                )
                for due, moved_on, cash in payments
            ],
            resets=[
                LoanResetEvent(
                    on_date=params.origination_date,
                    balance=params.original_principal, source=None,
                    is_opening=True, is_tracking_start=False,
                ),
                *(
                    LoanResetEvent(
                        on_date=on_date, balance=balance, source=None,
                        is_opening=False, is_tracking_start=False,
                    )
                    for on_date, balance in true_ups
                ),
            ],
        ),
        calendar,
    )


def _two_february_payments(params):
    """The ruling's record: the Jan 16 and Jan 30 paychecks both pay Feb 1's installment."""
    return _facts(params, payments=(
        (date(2026, 2, 1), date(2026, 1, 16), _PI),
        (date(2026, 2, 1), date(2026, 1, 30), _PI),
    ))


class TestTheLineStartsAfterTheRecordsLastPayment:
    """The record's last payment: the line starts at the installment after its due date."""

    def test_two_records_paying_one_installment_start_the_line_a_month_after_it(self):
        """The ruling's example: February charged once, so the line starts Mar 1.

        Walk 3 counted the two February records as two months and started
        the line on Apr 1.  The record's last event is February's due date,
        so the line starts Mar 1, installment 2 of 12 (Feb 1 is installment
        1), and runs 12 - 2 + 1 = 11 installments, through Jan 1 2027.
        February's second payment paid principal ahead, so the balance clears
        on the tenth, Dec 1 2026, with the interest stated at
        :data:`_LINE_INTEREST`; Jan 1 2027 pays into the zero balance
        (finding REC-539, plan#4004), where the composer's walk stopped at
        Dec 1.  Row one, Mar 1: interest round(9994.40 x 0.005) = 49.97,
        principal 1032.80 - 49.97 = 982.83, leaving 9,011.57.
        """
        line = contract_line(
            _two_february_payments(_params()), date(2026, 2, 10),
        ).projected_splits

        assert [outcome.due_date for outcome in line] == [
            date(2026, month, 1) for month in range(3, 13)
        ] + [date(2027, 1, 1)]
        assert [outcome.interest for outcome in line[:10]] == _LINE_ROW_INTEREST
        assert sum(_LINE_ROW_INTEREST, _ZERO) == _LINE_INTEREST
        assert line[0].balance_after == Decimal("9011.57")
        assert line[9].balance_after == _ZERO
        assert (line[10].interest, line[10].balance_after) == (_ZERO, _ZERO)
        # The line is the contract's estimate, never recorded fact.
        assert all(outcome.is_projected for outcome in line)

    def test_an_off_day_event_starts_at_the_installment_closing_its_interval(self):
        """Due Mar 10 on a loan due the 22nd: the line starts Mar 22, not Apr 22.

        The payment pays the Feb 22 installment (ruling R-R109), whose
        interval Mar 22 closes; walk 3 stepped the calendar month after the
        due date.  It faces Feb 22's charge, 12000.00 x 0.005 = 60.00, and
        pays 1032.80 - 60.00 = 972.80 of principal, leaving 11,027.20, the
        on-schedule balance after installment 1.  Mar 22 is installment 2 of
        a loan from Jan 22, so the line runs 12 - 2 + 1 = 11 installments,
        the last on Jan 22 2027 closing it.
        """
        params = _params(date(2026, 1, 22), payment_day=22)
        line = contract_line(
            _facts(params, payments=(
                (date(2026, 3, 10), date(2026, 3, 10), _PI),
            )),
            date(2026, 3, 10),
        ).projected_splits

        assert line[0].due_date == date(2026, 3, 22)
        assert len(line) == 11
        assert line[-1].due_date == date(2027, 1, 22)
        assert line[-1].balance_after == _ZERO


class TestTheLineStartsAfterTheLatestAssertion:
    """The record's last assertion: a true-up, or the origination for the contract from it."""

    def test_a_balance_asserted_before_the_due_day_starts_that_months_installment(self):
        """A true-up on Mar 5 of a loan due the 22nd: the line starts Mar 22.

        Walk 3 started it Apr 22, the calendar month after the true-up.  From
        the asserted 11,000.00, Mar 22's interest is round(11000.00 x 0.005)
        = 55.00.
        """
        params = _params(date(2026, 1, 22), payment_day=22)
        line = contract_line(
            _facts(params, true_ups=((date(2026, 3, 5), Decimal("11000.00")),)),
            date(2026, 3, 5),
        ).projected_splits

        assert line[0].due_date == date(2026, 3, 22)
        assert line[0].interest == Decimal("55.00")

    def test_the_origination_starts_the_line_at_the_first_installment(self):
        """The contract from origination: Feb 1 - Jan 1 2027, all twelve.

        Row one: interest round(12000.00 x 0.005) = 60.00, principal
        1032.80 - 60.00 = 972.80, leaving 11,027.20 -- the same balance
        the first February payment leaves above.
        """
        line = origination_contract_line(_facts(_params())).projected_splits

        assert [outcome.due_date for outcome in line] == [
            date(2026, month, 1) for month in range(2, 13)
        ] + [date(2027, 1, 1)]
        assert line[0].balance_after == Decimal("11027.20")


class TestTheLineRunsTheInstallmentsLeft:
    """Installment ``k`` of ``term`` leaves ``term - k + 1``, and none past the term."""

    def test_a_start_on_the_last_installment_runs_one(self):
        """Last event Dec 1 2026: Jan 1 2027 is installment 12 of 12, one row.

        A 1,000.00 balance asserted at the last installment but one:
        interest 5.00, and the closing payment clears it, principal 1,000.00.
        """
        line = contract_line(
            _facts(_params(), true_ups=((date(2026, 12, 1), Decimal("1000.00")),)),
            date(2026, 12, 1),
        ).projected_splits

        assert [
            (outcome.due_date, outcome.interest, outcome.principal)
            for outcome in line
        ] == [
            (date(2027, 1, 1), Decimal("5.00"), Decimal("1000.00")),
        ]

    def test_a_record_past_the_term_has_no_contract_line(self):
        """Last event Jan 15 2027: Feb 1 2027 is installment 13 of 12, none left."""
        assert contract_line(
            _facts(_params(), true_ups=((date(2027, 1, 15), Decimal("1000.00")),)),
            date(2027, 1, 15),
        ).projected_splits == []


class TestTheLineStartsAfterAnEarlySettledPayment:
    """Plan step **X-an** / finding **N-187**: one cut, on the day cash moved.

    Until X-an the resolver asked whether a payment's PAY PERIOD had begun,
    while the posted ledger that seeds the projection counted the same payment
    from the day its cash moved (``loan_ledger.payment_visible_on``).  A
    payment settled EARLY -- before the paycheck period funding it opens --
    was already in the ledger's balance and was planned again, so the forward
    chart paid it twice: measured on a $300,000 / 6% / 360-month loan whose
    2026-08-01 installment is funded by the pay period opening 2026-07-31 and
    whose cash left 2026-07-30, read on 2026-07-30 the projected balance was
    $310.81 low the following month, growing to $1,789.69 at the tail.

    **Since plan step recurrence:R16-e the cut has ONE home** (ruling
    plan#3382): the walk holds the payments visible by the pass's date, and
    the record's last event is the August installment's own due date; the
    contract line starts at the installment after it.  These pinned the
    composer's forward, seeded at a confirmed view's balance, until plan step
    recurrence:R16-f moved the contract onto the one replay
    (``test_loan_resolver``'s ``TestTheReplayProjectionCutIsTheSettledDay``
    until then); they state the seven payments the view stood for.  These two
    pin what the reader sees: the line opens in September, from the balance
    seven installments leave.
    """

    PI = Decimal("1798.65")

    def _params(self):
        """$300k / 6% / 360mo from 2026-01-01, due on the 1st."""
        return _params(term=360, principal=Decimal("300000.00"))

    def _seven_payments(self):
        """The record on 2026-07-30: Feb 1 - Aug 1, each paying 1,798.65 on its due date.

        The August payment's cash moved 2026-07-30, before its installment,
        and the read is as of that day, so it is history.
        """
        return _facts(self._params(), payments=tuple(
            (
                date(2026, month, 1),
                date(2026, 7, 30) if month == 8 else date(2026, month, 1),
                self.PI,
            )
            for month in range(2, 9)
        ))

    def test_an_early_settled_payment_is_not_planned_again(self):
        """The August installment is history, so the line starts in September.

        Reading the pay period instead (07-31, still ahead of the read) left
        it in ``monthly_override``, so the committed slice opened at
        2026-08-01 and paid the installment a second time on a balance that
        already reflected it.
        """
        line = contract_line(
            self._seven_payments(), date(2026, 7, 30),
        ).projected_splits

        assert line[0].due_date == date(2026, 9, 1)

    def test_the_projected_balance_is_not_one_installment_low(self):
        """The figure the double count moved, pinned by hand.

        Walked by hand at the loan's single rate period, each installment
        accrues ``balance * 0.06 / 12`` and pays ``1798.65 - interest`` of
        principal: seven of them leave $297,877.84.  The first forward month
        is September: interest ``round(297877.84 * 0.005) = 1,489.39``,
        principal ``1798.65 - 1489.39 = 309.26``, leaving **297,568.58**.
        With the August installment re-planned the schedule reached that
        figure a month early and then kept going, so every later month read
        one installment's principal low -- $310.81 by October, $1,789.69 at
        the tail.
        """
        balance = Decimal("300000.00")
        for _ in range(7):
            interest = round_money(balance * Decimal("0.06") / Decimal("12"))
            balance = round_money(balance - (self.PI - interest))
        assert balance == Decimal("297877.84")

        walk = contract_line(self._seven_payments(), date(2026, 7, 30))
        assert walk.settled_splits[-1].balance_after == balance
        by_month = {
            (outcome.due_date.year, outcome.due_date.month): outcome.balance_after
            for outcome in walk.projected_splits
        }
        assert (2026, 8) not in by_month
        assert by_month[(2026, 9)] == Decimal("297568.58")
        assert by_month[(2026, 10)] == Decimal("297257.77")


def test_the_resolver_takes_no_payment_feed_and_no_assertion():
    """``resolve_loan`` takes the loan's rate periods and a date: no payments, no assertions.

    Its inputs' fourth field, the prepared payment feed, fed the deleted replay and
    nothing else (plan step recurrence:R16-e); a bundle without it cannot
    route a payment record back into the contract line.  Its third, the
    loan's anchor events, seeded the composer's contractual forward where no
    confirmed view was supplied, and went at plan task plan#4165 with nothing
    reading it once that forward was deleted (plan step recurrence:R16-f): the
    contract line starts after the record's last event, which the pass's walk
    holds.  The bundle itself (``LoanInputs``, the loan's params and its rate
    changes by then) went when the periods built from them began to arrive
    built (plan step recurrence:R16-f, ruling plan#3984).
    """
    assert list(inspect.signature(resolve_loan).parameters) == [
        "periods", "as_of",
    ]


class TestTheSeamCarriesTheRecordsLastEvent:
    """The worked example end to end: two paychecks settle into February's installment."""

    def _loan_with_two_february_payments(self, seed_user, seed_periods):
        """$12,000 / 6% / 12 months from 2026-01-01, paid Jan 16 and Jan 30, both due Feb 1."""
        loan = create_loan_account(
            seed_user, _db.session, name="Ruling Loan",
            principal=_PRINCIPAL, rate=_RATE, term=12,
            origination_date=date(2026, 1, 1), payment_day=1,
        )
        for period in (seed_periods[1], seed_periods[2]):
            create_settled_transfer(
                seed_user, _db.session, seed_user["account"], loan, period,
                amount=_PI, settled_on=period.start_date,
                due_date=date(2026, 2, 1),
            )
        _db.session.commit()
        return loan

    def test_the_record_ends_on_februarys_due_date_and_the_line_starts_in_march(
        self, app, db, seed_user, seed_periods, monkeypatch,
    ):
        """The walk folds 9,994.40, its last event is Feb 1, and the line starts Mar 1.

        The loan page's contract reference is the two February payments'
        record, then the contract's Mar 1 - Dec 1 at :data:`_LINE_INTEREST`
        and Jan 1 2027 into the zero balance (REC-539, plan#4004).  It read
        the resolved schedule's unconfirmed rows until plan step
        recurrence:R16-f deleted ``LoanState.schedule``, and the balance and
        the last event off the confirmed view until plan task plan#4165: the
        balance is the seam's at the read (``balance_at.positions``) and the
        last event the pass's walk's (``loan_ledger.latest_recorded_on``).
        """
        freeze_today(monkeypatch, date(2026, 2, 10))
        with app.app_context():
            assert (seed_periods[1].start_date, seed_periods[2].start_date) == (
                date(2026, 1, 16), date(2026, 1, 30),
            )
            loan = self._loan_with_two_february_payments(seed_user, seed_periods)
            ctx = BalanceContext(
                user_id=seed_user["user"].id, scenario=seed_user["scenario"],
                as_of=date(2026, 2, 10),
            )
            assert balance_at.positions(
                loan, ctx, [ctx.as_of],
            )[ctx.as_of] == _AFTER_FEBRUARY
            assert latest_recorded_on(
                ctx.loan_walk(loan).stream,
            ) == date(2026, 2, 1)
            assert len(balance_at.confirmed_view(loan, ctx).history_rows) == 2

            forward = balance_at.loan_contract_installments(loan, ctx)
            assert [outcome.due_date for outcome in forward] == [
                date(2026, month, 1) for month in range(3, 13)
            ] + [date(2027, 1, 1)]
            assert [
                outcome.interest for outcome in forward[:10]
            ] == _LINE_ROW_INTEREST
            params = _db.session.query(LoanParams).filter_by(account_id=loan.id).one()
            assert (
                params.original_principal, params.term_months, params.payment_day,
            ) == (_PRINCIPAL, 12, 1)

    def test_a_pass_dated_after_today_reads_the_record(
        self, app, db, seed_user, seed_periods, monkeypatch,
    ):
        """A read of 2026-06-01 while today is 2026-02-10 answers the same record.

        The view returned ``None`` for a pass after today until plan step
        recurrence:R16-e (ruling plan#3382).  Nothing is recorded after
        Jan 30, so the later pass folds the same 9,994.40 and the same last
        event: the seam's balance at the read, which the view carried until
        plan task plan#4165, and the pass's walk's last event.  No installment
        the plan bills from Mar 1 counts before the day after the read, so
        June 1's balance is the record's alone.
        """
        freeze_today(monkeypatch, date(2026, 2, 10))
        with app.app_context():
            loan = self._loan_with_two_february_payments(seed_user, seed_periods)
            later = BalanceContext(
                user_id=seed_user["user"].id, scenario=seed_user["scenario"],
                as_of=date(2026, 6, 1),
            )
            assert balance_at.confirmed_view(loan, later) is not None
            assert balance_at.positions(
                loan, later, [later.as_of],
            )[later.as_of] == _AFTER_FEBRUARY
            assert latest_recorded_on(
                later.loan_walk(loan).stream,
            ) == date(2026, 2, 1)

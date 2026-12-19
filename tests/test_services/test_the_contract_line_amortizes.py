"""The contract line amortizes a note as the engine's projection did (recurrence:R16-f).

*Until plan step recurrence:R16-f (ruling R-R53) a loan's contract had a walk of
its own, ``amortization_engine.project_forward``, graded in
``test_amortization_engine`` (its regression baseline and its
``TestProjectForward``).  The step deleted it: the contract is the one replay
with the contract's cash (:func:`~app.services.loan_ledger.contract_projections`),
composed by ``loan_ledger.contract_line``, and a what-if extra is
that line's own stream replayed with it (``balance_at._loan_stream.replayed_with``).
Its tests are re-cut here onto the contract line, each over the loan it
described: a loan opening at the projection's starting balance a month before
its first installment, due on its payment day, its term the projection's
months, each rate period carrying the terms entry's rate and P&I, read on its
origination day.*

Where the two walks agree -- every installment's date, interest and running
balance through the payoff, measured on both on 2026-11-14 for every case here
-- the figures are the engine's, unchanged.  They part in three ways, each a
rule of the replay's rather than a new figure:

* **An extra is principal.**  The replay's split has no extra column: a
  payment's ``principal`` is its cash and the extra less what stands
  (:func:`~app.utils.money.apply_payment_cash`), so the engine's ``principal``
  plus ``extra_payment`` is the replay's ``principal``, and the outcome's
  ``cash`` is the installment's own, the extra joining in the replay
  (``extra_per_period``).
* **The payoff installment pays its stated cash.**  What the balance and the
  charges standing leave of it is ``excess``, a refund (plan D4), where the
  engine shrank that row's payment to what closed the loan.
* **The line runs to the term's last installment.**  Past the payoff each
  installment is a refund in full into a zero balance and the last pays
  nothing (finding REC-539, plan task plan#4004), where the engine stopped at
  the payoff.  So the payoff is the first installment whose balance reaches
  zero (:func:`~app.services.balance_at.installments_payoff`), the engine's
  last row.

Three engine tests have no re-cut, their state graded elsewhere: a zero starting
balance (a retired loan, ``test_the_contract_line``'s
``test_a_retired_loan_has_no_contract_left``, and the close of a loan already
at zero, ``test_a_closing_payment_in_the_replay``), no months left (a record
past the term, ``test_a_record_past_the_last_installment_leaves_nothing_to_bill``),
and the source guard that the projection rounded through ``round_money`` alone,
which the lint gate holds for every module (``shekel-bare-money-quantize``,
W9904).

Every interest figure is the balance x rate / 12, rounded once to the cent
(:func:`~app.utils.money.installment_interest`, the monthly convention).
"""

from datetime import date
from decimal import Decimal

from app.services import balance_at
from app.services.amortization_engine import calculate_monthly_payment
# Pylint: ``shekel-private-module-import`` -- the seam publishes the contract
# line's projections over a stored loan alone
# (``balance_at.loan_contract_installments``), so the tests of the line over a
# hand-stated note reach the seam module that replays it with
# an extra, as the contract line's own tests do (``test_the_contract_line``).
# pylint: disable-next=shekel-private-module-import
from app.services.balance_at._loan_stream import replayed_with
from app.services.loan_ledger import (
    LoanCalendar,
    LoanEventStream,
    LoanLedgerWalk,
    LoanResetEvent,
    contract_line,
    replay_loan_stream,
    with_contract_charges,
)
from tests.oracles.loan_monthly_composition import rate_period

_ZERO = Decimal("0.00")


def _line(
    calendar: LoanCalendar, *, true_up: tuple[date, str] | None = None,
) -> LoanLedgerWalk:
    """The contract line of a note whose record is its opening, and *true_up* if given.

    Read on the record's last day: the origination, or the true-up's date.
    """
    resets = [LoanResetEvent(
        on_date=calendar.origination_date, balance=calendar.original_principal,
        source=None, is_opening=True, is_tracking_start=False,
    )]
    as_of = calendar.origination_date
    if true_up is not None:
        as_of = true_up[0]
        resets.append(LoanResetEvent(
            on_date=as_of, balance=Decimal(true_up[1]), source=None,
            is_opening=False, is_tracking_start=False,
        ))
    facts = with_contract_charges(
        LoanEventStream(charges=(), payments=[], resets=resets), calendar,
    )
    return contract_line(facts, as_of)


def _calendar(
    principal: str, rate: str, term: int, origination: date, level: Decimal,
    *, payment_day: int = 1, recast: tuple[date, str, Decimal] | None = None,
) -> LoanCalendar:
    """A note at *rate* paying *level*, and from *recast*'s date its rate and P&I."""
    periods = [rate_period(Decimal(rate), period_pi=level)]
    if recast is not None:
        recast_on, recast_rate, recast_pi = recast
        periods.append(rate_period(
            Decimal(recast_rate), start_date=recast_on, period_pi=recast_pi,
        ))
    return LoanCalendar(
        origination_date=origination,
        payment_day=payment_day,
        term_months=term,
        original_principal=Decimal(principal),
        periods=periods,
        escrow_lines=(),
    )


def _split(outcome) -> tuple:
    """An installment's due date, cash, interest, principal and balance after."""
    return (
        outcome.due_date, outcome.cash, outcome.interest,
        outcome.principal, outcome.balance_after,
    )


def _payoff_index(installments) -> int:
    """The index of the first installment whose balance reaches zero."""
    return next(
        index for index, outcome in enumerate(installments)
        if outcome.balance_after <= _ZERO
    )


#: $300,000.00 at 6% over 360 months from Jan 1, 2026, due the 1st.
#: M = P * [r(1+r)^n] / [(1+r)^n - 1], r = 0.005, n = 360: $1,798.65.
_LEVEL_300K = Decimal("1798.65")
_THREE_HUNDRED_K = _calendar("300000.00", "0.06", 360, date(2026, 1, 1), _LEVEL_300K)

#: $250,000.00 at 6.5% over 360 months from Jan 1, 2024, due the 1st: $1,580.17.
_LEVEL_250K = Decimal("1580.17")
_TWO_FIFTY_K = _calendar("250000.00", "0.065", 360, date(2024, 1, 1), _LEVEL_250K)


class TestTheContractAmortizesTheNote:
    """No extra: every installment pays the level P&I, and the term's last closes the loan."""

    def test_each_installment_pays_the_level_payment_and_the_last_closes(self):
        """$300,000.00 at 6%: 360 installments from Feb 1, 2026, the last on Jan 1, 2056.

        The first: interest 300,000.00 x 0.005 = $1,500.00, principal
        1,798.65 - 1,500.00 = $298.65, leaving $299,701.35.  Every installment
        but the last pays the level $1,798.65 and refunds nothing; the last
        closes the loan on what is left, $1,791.13 and its $8.96 of interest,
        $1,800.09.  *The engine's ``test_no_override_no_extra_is_contractual``;
        the figures are unchanged.*
        """
        line = _line(_THREE_HUNDRED_K).projected_splits

        assert len(line) == 360
        assert _split(line[0]) == (
            date(2026, 2, 1), _LEVEL_300K, Decimal("1500.00"),
            Decimal("298.65"), Decimal("299701.35"),
        )
        assert {(outcome.cash, outcome.excess) for outcome in line[:-1]} == {
            (_LEVEL_300K, _ZERO),
        }
        assert _split(line[-1]) == (
            date(2056, 1, 1), Decimal("1800.09"), Decimal("8.96"),
            Decimal("1791.13"), _ZERO,
        )

    def test_a_250k_note_pays_318861_58_of_interest_over_its_term(self):
        """$250,000.00 at 6.5%: $1,354.17 of interest first, $318,861.58 in all.

        The first installment, Feb 1, 2024: interest 250,000.00 x 0.065 / 12 =
        $1,354.17, principal 1,580.17 - 1,354.17 = $226.00, leaving
        $249,774.00.  The 360th closes the loan at $0.00, the principal
        repaid is the $250,000.00 lent, and the interest sums to $318,861.58.
        *The engine's ``test_standard_schedule_known_values``; the figures are
        unchanged.*
        """
        line = _line(_TWO_FIFTY_K).projected_splits

        assert len(line) == 360
        assert _split(line[0]) == (
            date(2024, 2, 1), _LEVEL_250K, Decimal("1354.17"),
            Decimal("226.00"), Decimal("249774.00"),
        )
        assert line[-1].balance_after == _ZERO
        assert sum((outcome.interest for outcome in line), _ZERO) == (
            Decimal("318861.58")
        )
        assert sum((outcome.principal for outcome in line), _ZERO) == (
            Decimal("250000.00")
        )

    def test_a_one_month_note_closes_on_its_one_installment(self):
        """$5,000.00 at 6.5% over one month: one installment, $27.08 of interest.

        Interest 5,000.00 x 0.065 / 12 = $27.0833 -> $27.08; the installment
        pays the $5,000.00 and closes the loan.  *The engine's
        ``test_one_remaining_month_schedule``; the figures are unchanged.*
        """
        line = _line(_calendar(
            "5000.00", "0.065", 1, date(2024, 1, 1),
            calculate_monthly_payment(Decimal("5000.00"), Decimal("0.065"), 1),
        )).projected_splits

        assert [_split(outcome) for outcome in line] == [(
            date(2024, 2, 1), Decimal("5027.08"), Decimal("27.08"),
            Decimal("5000.00"), _ZERO,
        )]

    def test_every_figure_is_a_decimal(self):
        """Every money figure of every installment is a ``Decimal``, never a float.

        A float in an amortization would be a precision defect in a financial
        figure.  *The engine's ``test_all_schedule_monetary_fields_are_decimal``.*
        """
        for outcome in _line(_TWO_FIFTY_K).projected_splits:
            for name in ("cash", "interest", "principal", "excess", "balance_after"):
                value = getattr(outcome, name)
                assert isinstance(value, Decimal), (
                    f"{outcome.due_date}: {name} is {type(value).__name__}"
                )


class TestARecastPaysItsPeriodsPayment:
    """A second rate period from Jan 1, 2027 at 7.5%: its rate and its P&I, verbatim.

    Jan 1's installment, due the day the rate changes, bills the old period
    and Feb 1's is the first at the new one (ruling plan#4832).  The period
    started Feb 1 until that ruling; every figure is unchanged.
    """

    _RECAST_ON = date(2027, 1, 1)

    def _recast_line(self, recast_pi: Decimal):
        """The $300,000.00 note recast on Jan 1, 2027 to 7.5% and *recast_pi*."""
        return _line(_calendar(
            "300000.00", "0.06", 360, date(2026, 1, 1), _LEVEL_300K,
            recast=(self._RECAST_ON, "0.075", recast_pi),
        )).projected_splits

    def test_the_rate_and_the_payment_change_with_the_next_installment(self):
        """Jan 1, 2027 pays $1,798.65 at 6%; Feb 1, 2027 pays $2,091.16 at 7.5%.

        After twelve installments the balance is $296,316.00.  The recast's
        derived level payment is M(296,316.00, 0.075, 348) = $2,091.16, and
        Feb 1's interest 296,316.00 x 0.075 / 12 = $1,851.975 -> $1,851.98.
        *The engine's ``test_arm_rate_change_during_projection``; the figures
        are unchanged.*
        """
        recast_pi = calculate_monthly_payment(
            Decimal("296316.00"), Decimal("0.075"), 348,
        )
        assert recast_pi == Decimal("2091.16")

        line = self._recast_line(recast_pi)
        january, february = line[11], line[12]

        assert (january.due_date, january.period.annual_rate, january.cash) == (
            self._RECAST_ON, Decimal("0.06"), _LEVEL_300K,
        )
        assert january.balance_after == Decimal("296316.00")
        assert (
            february.due_date, february.period.annual_rate,
            february.interest, february.cash,
        ) == (date(2027, 2, 1), Decimal("0.075"), Decimal("1851.98"), recast_pi)

    def test_a_recorded_recast_is_paid_verbatim(self):
        """A lender's stated $2,500.00 is what every installment after the recast pays.

        The recorded recast P&I (``RateHistory.monthly_pi``, carried on the
        period) is billed as stated, never re-derived from the balance: every
        installment from Feb 1, 2027 through the payoff pays $2,500.00 at
        7.5%.  It pays the loan off on Feb 1, 2045, the 229th installment,
        the engine's last row.  *The engine's
        ``test_recorded_recast_pi_paid_verbatim``.  That row paid $1,734.35
        there, what closed the loan; the replay pays the $2,500.00 billed and
        refunds the $765.65 it does not need (plan D4), and bills on past it
        (REC-539).*
        """
        recorded = Decimal("2500.00")
        line = self._recast_line(recorded)
        payoff = _payoff_index(line)
        through_payoff = [
            outcome for outcome in line[:payoff + 1]
            if outcome.due_date > self._RECAST_ON
        ]

        assert through_payoff
        assert {
            (outcome.cash, outcome.period.annual_rate) for outcome in through_payoff
        } == {(recorded, Decimal("0.075"))}
        assert (payoff + 1, line[payoff].due_date) == (229, date(2045, 2, 1))
        assert (line[payoff].principal + line[payoff].interest, line[payoff].excess) == (
            Decimal("1734.35"), Decimal("765.65"),
        )


class TestAWhatIfExtraIsPrincipal:
    """The line replayed with an extra a month: principal, until the balance reaches zero."""

    def test_500_a_month_pays_off_in_212_installments(self):
        """$300,000.00 with $500.00 a month: paid off on Sep 1, 2043, the 212th.

        The first: interest $1,500.00, principal 1,798.65 - 1,500.00 + 500.00
        = $798.65 (the engine's $298.65 and its $500.00 extra), leaving
        $299,201.35.  Every installment before the payoff carries the whole
        $500.00.  The 212th pays the $2,193.65 left with its $10.97 of
        interest and refunds $94.03 of its $2,298.65 (plan D4); each after it
        refunds its $1,798.65 in full into a zero balance and the term's last
        pays nothing (REC-539, plan task plan#4004).  *The engine's
        ``test_extra_monthly_only_no_override``, whose last row was the
        212th; the dates and balances are unchanged.*
        """
        extra = Decimal("500.00")
        line = replayed_with(_line(_THREE_HUNDRED_K), extra).projected_splits
        payoff = _payoff_index(line)

        assert _split(line[0]) == (
            date(2026, 2, 1), _LEVEL_300K, Decimal("1500.00"),
            Decimal("798.65"), Decimal("299201.35"),
        )
        assert (payoff + 1, line[payoff].due_date) == (212, date(2043, 9, 1))
        assert balance_at.installments_payoff(line) == date(2043, 9, 1)
        assert all(
            outcome.principal == outcome.cash - outcome.interest + extra
            for outcome in line[:payoff]
        )
        assert (
            line[payoff].interest, line[payoff].principal, line[payoff].excess,
        ) == (Decimal("10.97"), Decimal("2193.65"), Decimal("94.03"))
        assert {
            (outcome.excess, outcome.balance_after)
            for outcome in line[payoff + 1:-1]
        } == {(_LEVEL_300K, _ZERO)}
        assert line[-1].cash == _ZERO

    def test_200_a_month_on_a_30th_pays_off_on_a_leap_day(self):
        """$279,985.00 at 6% over 336 months with $200.00: paid off Feb 29, 2048.

        Originated Apr 30, 2026, due the 30th: the first installment is May
        30, 2026 and the level payment M(279,985.00, 0.005, 336) = $1,722.25.
        The 262nd installment, due the 30th clamped to February's 29th in the
        leap year 2048, clears it.  *The engine's
        ``test_hand_computed_payoff_with_extra``; the figures are unchanged.*
        """
        level = calculate_monthly_payment(Decimal("279985.00"), Decimal("0.06"), 336)
        assert level == Decimal("1722.25")
        line = replayed_with(_line(_calendar(
            "279985.00", "0.06", 336, date(2026, 4, 30), level, payment_day=30,
        )), Decimal("200.00")).projected_splits
        payoff = _payoff_index(line)

        assert line[0].due_date == date(2026, 5, 30)
        assert (payoff + 1, line[payoff].due_date) == (262, date(2048, 2, 29))
        assert line[payoff].balance_after == _ZERO

    def test_each_installment_divides_its_cash_and_extra_into_its_parts(self):
        """With $100.00 a month, each payment's parts sum to its cash and the extra.

        Through the payoff, ``interest + principal + excess`` is the
        installment's cash plus the $100.00 (the allocation keeps every cent);
        past it the loan is closed, nothing is charged and no extra joins, so
        an installment's whole cash is its refund.  *The engine's
        ``test_schedule_payment_equals_principal_plus_interest``, whose
        invariant was the payment less its extra column.*
        """
        extra = Decimal("100.00")
        line = replayed_with(_line(_TWO_FIFTY_K), extra).projected_splits
        payoff = _payoff_index(line)

        for outcome in line[:payoff + 1]:
            assert outcome.interest + outcome.principal + outcome.excess == (
                outcome.cash + extra
            ), f"{outcome.due_date}: the parts do not sum to the cash and extra"
        for outcome in line[payoff + 1:]:
            assert outcome.excess == outcome.cash, (
                f"{outcome.due_date}: a closed loan's installment is not a refund"
            )

    def test_the_balance_never_rises(self):
        """With $50.00 a month, no installment leaves more owing than the one before.

        Every installment pays at least its interest, so the balance can only
        fall, then hold at zero past the payoff.  *The engine's
        ``test_balance_monotonically_decreasing``.*
        """
        line = replayed_with(_line(_TWO_FIFTY_K), Decimal("50.00")).projected_splits

        for before, after in zip(line, line[1:]):
            assert after.balance_after <= before.balance_after, (
                f"the balance rose from {before.balance_after} on "
                f"{before.due_date} to {after.balance_after} on {after.due_date}"
            )

    def test_no_extra_is_the_line_itself(self):
        """An extra of $0.00 replays nothing: the line, and its stream's replay, unchanged.

        *The engine's ``test_zero_extra_payment_equals_default_schedule``.*
        """
        line = _line(_TWO_FIFTY_K)

        assert replayed_with(line, _ZERO) is line
        assert replay_loan_stream(
            line.stream, extra_per_period=_ZERO,
        ).projected_splits == line.projected_splits

    def test_an_extra_past_the_balance_closes_the_first_installment(self):
        """$999,999.00 a month on $250,000.00: the first installment clears it.

        Feb 1, 2024 pays the whole $250,000.00 with its $1,354.17 of interest
        and refunds the rest of its 1,580.17 + 999,999.00: $750,225.00 (plan
        D4).  *The engine's ``test_huge_extra_payment_one_month_payoff``, whose
        one row capped the extra at the balance instead; every installment after
        it is the replay's refund in full (REC-539).*
        """
        line = replayed_with(
            _line(_TWO_FIFTY_K), Decimal("999999.00"),
        ).projected_splits

        assert _payoff_index(line) == 0
        assert (
            line[0].due_date, line[0].interest, line[0].principal,
            line[0].excess, line[0].balance_after,
        ) == (
            date(2024, 2, 1), Decimal("1354.17"), Decimal("250000.00"),
            Decimal("750225.00"), _ZERO,
        )

    def test_a_payment_past_a_small_balance_refunds_the_rest(self):
        """Trued up to $1,000.00, the $1,798.65 note with $500.00 closes on Feb 1, 2026.

        The true-up on Jan 15 leaves $1,000.00 owing; Feb 1's interest is
        1,000.00 x 0.005 = $5.00, so the installment pays the $1,000.00 and
        the $5.00, $1,005.00, and refunds the rest of its 1,798.65 + 500.00:
        $1,293.65 (plan D4).  *The engine's ``test_overpayment_cap_final_row``,
        whose one row paid the $1,005.00 alone; every installment after it is
        the replay's refund in full (REC-539).*
        """
        line = replayed_with(
            _line(_THREE_HUNDRED_K, true_up=(date(2026, 1, 15), "1000.00")),
            Decimal("500.00"),
        ).projected_splits

        assert (
            line[0].due_date, line[0].interest, line[0].principal,
            line[0].excess, line[0].balance_after,
        ) == (
            date(2026, 2, 1), Decimal("5.00"), Decimal("1000.00"),
            Decimal("1293.65"), _ZERO,
        )
        assert line[0].principal + line[0].interest == Decimal("1005.00")

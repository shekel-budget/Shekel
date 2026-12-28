"""The raw target-date answer is the contract line's required extra (recurrence:R16-f).

What a loan must add each month to the payments its CONTRACT bills to be clear
by a date: the seam's one search (``balance_at._plan_fold.required_extra``)
over the loan's contract line (``loan_ledger.contract_line``),
each probe replaying the line's own stream with the candidate extra
(``balance_at._loan_stream.replayed_with``), published as
``balance_at.loan_contract_required_extra``.  The plan-aware answer is the
same search over the plan's timeline (``balance_at.loan_required_extra``).

*Until plan step recurrence:R16-f (ruling R-R53) the raw answer was the
amortization engine's own bisection of its own contract walk
(``amortization_engine.calculate_payoff_by_date``, over ``project_forward``),
graded in ``test_amortization_engine``.  Its tests are re-cut here onto the
contract line, each over the loan it described: a loan opening at the
request's balance on the request's origination, due on its payment day, its
term the request's remaining months, its one rate period carrying the
request's rate and P&I, read on its origination day.  Every figure they
pinned is unchanged, measured on both searches 2026-11-14.*

Every interest figure is the balance x rate / 12, rounded once to the cent
(:func:`~app.utils.money.installment_interest`, the monthly convention).
"""

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import NamedTuple

import pytest

from app.extensions import db
from app.services import balance_at
from app.services.amortization_engine import calculate_monthly_payment
from app.services.balance_at import BalanceContext
# Pylint: ``shekel-private-module-import`` -- the seam publishes the search
# over a stored loan alone (``balance_at.loan_contract_required_extra``), so
# the tests of the search over a hand-stated loan reach the seam modules that
# replay the line and run the search, as the contract line's own tests do
# (``test_the_contract_line``).
# pylint: disable-next=shekel-private-module-import
from app.services.balance_at._loan_stream import replayed_with
# Pylint: ``shekel-private-module-import`` -- as above: the search itself.
# pylint: disable-next=shekel-private-module-import
from app.services.balance_at._plan_fold import required_extra
from app.services.loan_ledger import (
    LoanCalendar,
    LoanEventStream,
    LoanLedgerWalk,
    LoanResetEvent,
    contract_line,
    with_contract_charges,
)
from app.services.loan_loaders import LoanAnchorFact
from tests._test_helpers import create_loan_account, first_zero_balance_due, LoanSpec
from tests.oracles.loan_monthly_composition import rate_period

_ZERO = Decimal("0.00")
_CENT = Decimal("0.01")


def _opening(origination: date, principal: Decimal) -> LoanResetEvent:
    """The loan's opening assertion, sourced from an anchor fact the fold dates by."""
    return LoanResetEvent(
        on_date=origination, balance=principal,
        source=LoanAnchorFact(
            account_id=0, anchor_date=origination, anchor_balance=principal,
            is_opening=True,
            created_at=datetime(1900, 1, 1, tzinfo=timezone.utc), event_id=0,
        ),
        is_opening=True, is_tracking_start=False,
    )


class _Terms(NamedTuple):
    """A hand-stated loan's note: what it lent, at what rate, for how long, due when."""

    principal: Decimal
    rate: Decimal
    term: int
    payment_day: int
    level: Decimal


def _calendar(terms: _Terms, origination: date) -> LoanCalendar:
    """*terms* as a loan's calendar from *origination*: one rate period, no escrow."""
    return LoanCalendar(
        origination_date=origination,
        payment_day=terms.payment_day,
        term_months=terms.term,
        periods=[rate_period(terms.rate, period_pi=terms.level)],
        escrow_lines=(),
    )


def _line(
    calendar: LoanCalendar, lent: Decimal, as_of: date,
) -> LoanLedgerWalk:
    """The contract line of a loan whose record is *lent* opening it, read *as_of*."""
    facts = with_contract_charges(
        LoanEventStream(
            charges=(), payments=[],
            resets=[_opening(calendar.origination_date, lent)],
        ),
        calendar,
    )
    return contract_line(facts, as_of)


def _search(
    line: LoanLedgerWalk, calendar: LoanCalendar, as_of: date, target: date,
) -> Decimal | None:
    """The seam's search over *line*, as ``loan_contract_required_extra`` runs it."""
    return required_extra(
        line, calendar.origination_date, as_of, target,
        lambda extra: replayed_with(line, extra, as_of),
    )


def _payoff_with(
    line: LoanLedgerWalk, extra: Decimal, as_of: date,
) -> date | None:
    """The due date *line* clears on with *extra* a month joined, read *as_of*."""
    return first_zero_balance_due(
        replayed_with(line, extra, as_of).projected_splits,
    )


#: The $200,000 / 6.5% / 360 loan the engine's locks shared, from Jan 1, 2026,
#: due the 1st: level P&I M(200000, 0.065/12, 360) = $1,264.14.
_THIRTY_YEARS_LENT = Decimal("200000")
_THIRTY_YEARS = _calendar(
    _Terms(
        _THIRTY_YEARS_LENT, Decimal("0.065"), 360, 1,
        calculate_monthly_payment(_THIRTY_YEARS_LENT, Decimal("0.065"), 360),
    ),
    date(2026, 1, 1),
)


class TestTheSearchOverTheContract:
    """The search's answers over a loan whose contract is all ahead of it."""

    @pytest.mark.parametrize("label,terms,target,expected", [
        # The engine's assert-unchanged locks (C7-4, captured 2026-05-22 from
        # the legacy ``generate_schedule`` search), each loan from Jan 1, 2026.
        (
            "basic_30yr",
            _Terms(
                Decimal("200000"), Decimal("0.065"), 360, 1,
                calculate_monthly_payment(Decimal("200000"), Decimal("0.065"), 360),
            ),
            date(2041, 1, 1), Decimal("478.08"),
        ),
        # The P&I of ORIGINAL $200,000 / 360 terms on a $150,000 balance with
        # 240 installments left: the payment a partly paid loan keeps.
        (
            "partial_paid_with_original_terms",
            _Terms(
                Decimal("150000"), Decimal("0.065"), 240, 1,
                calculate_monthly_payment(Decimal("200000"), Decimal("0.065"), 360),
            ),
            date(2038, 1, 1), Decimal("238.75"),
        ),
        (
            "15yr_target_5_percent",
            _Terms(
                Decimal("250000"), Decimal("0.05"), 360, 1,
                calculate_monthly_payment(Decimal("250000"), Decimal("0.05"), 360),
            ),
            date(2035, 6, 1), Decimal("1436.42"),
        ),
        (
            "short_horizon_payment_day_15",
            _Terms(
                Decimal("50000"), Decimal("0.04"), 120, 15,
                calculate_monthly_payment(Decimal("50000"), Decimal("0.04"), 120),
            ),
            date(2030, 1, 1), Decimal("644.88"),
        ),
        (
            "large_loan_7_percent",
            _Terms(
                Decimal("500000"), Decimal("0.07"), 360, 1,
                calculate_monthly_payment(Decimal("500000"), Decimal("0.07"), 360),
            ),
            date(2045, 1, 1), Decimal("644.46"),
        ),
    ])
    def test_the_engines_locks_are_unchanged(self, label, terms, target, expected):
        """Five loans: each answer is the figure the engine's search pinned, to the cent.

        Read on the origination day, so every installment counts on its own
        due date, as the engine's walk dated them from the first installment
        after origination.  The searches part only in their rounding: the
        engine returned the upper end of a one-cent bracket and the seam the
        least cent that reaches the target, and on these five they agree.
        """
        calendar = _calendar(terms, date(2026, 1, 1))
        line = _line(calendar, terms.principal, calendar.origination_date)

        assert _search(
            line, calendar, calendar.origination_date, target,
        ) == expected, label

    def test_the_answer_is_the_least_cent_that_reaches_the_target(self):
        """$478.08 a month clears the $200,000 loan on Jan 1, 2041; $478.07 a month later.

        The engine's regression lock's own proof (``test_achievable_target``),
        on the contract line: the answer reaches the target, and one cent less
        lands on the next installment, Feb 1, 2041.
        """
        read = _THIRTY_YEARS.origination_date
        line = _line(_THIRTY_YEARS, _THIRTY_YEARS_LENT, read)

        extra = _search(line, _THIRTY_YEARS, read, date(2041, 1, 1))

        assert extra == Decimal("478.08")
        assert _payoff_with(line, extra, read) == date(2041, 1, 1)
        assert _payoff_with(line, extra - _CENT, read) == date(2041, 2, 1)

    def test_a_twenty_year_target_round_trips(self):
        """$250,000 at 6.5% from Jan 1, 2024, due the 1st, clear by Jan 1, 2044: $283.77.

        The engine's round trip (``test_payoff_by_date_round_trip``), whose
        level P&I is $1,580.17: the searched extra fed back clears the loan
        on the target and closes it at 0.00, and a cent less does not.  The
        figure is the search's own, pinned as a regression lock; the cent
        below it is the proof it is the least.
        """
        calendar = _calendar(
            _Terms(Decimal("250000.00"), Decimal("0.065"), 360, 1, Decimal("1580.17")),
            date(2024, 1, 1),
        )
        read = calendar.origination_date
        line = _line(calendar, Decimal("250000.00"), read)

        extra = _search(line, calendar, read, date(2044, 1, 1))

        assert extra == Decimal("283.77")
        cleared = replayed_with(line, extra, read).projected_splits
        assert first_zero_balance_due(cleared) == date(2044, 1, 1)
        assert min(outcome.balance_after for outcome in cleared) == _ZERO
        assert _payoff_with(line, extra - _CENT, read) == date(2044, 2, 1)

    @pytest.mark.parametrize("target", [date(2025, 12, 1), date(2025, 1, 1)])
    def test_a_target_before_the_first_installment_is_none(self, target):
        """Before Feb 1, 2026, the loan's first installment, no extra lands in time.

        The engine's ``None`` for a target in the past (``test_target_too_soon``,
        C7-1): nothing the contract bills counts by then.
        """
        line = _line(
            _THIRTY_YEARS, _THIRTY_YEARS_LENT, _THIRTY_YEARS.origination_date,
        )

        assert _search(
            line, _THIRTY_YEARS, _THIRTY_YEARS.origination_date, target,
        ) is None

    def test_an_overdue_payoff_counts_from_the_day_it_can_be_paid(self):
        """A one-month $5,000.00 note unpaid on Feb 15: clear by the 16th, never by the 10th.

        Its one installment was due Feb 1 and closes the loan, but nothing
        paid it, so its money can move on Feb 16 at the earliest, the day
        after the read (ruling D1).  A target of Feb 10 is past the due date
        and before that day: no extra reaches it.  Read on the due date
        instead, the search would call the loan clear by Feb 10 for $0.00.
        """
        calendar = _calendar(
            _Terms(Decimal("5000.00"), Decimal("0.065"), 1, 1, Decimal("5027.08")),
            date(2026, 1, 1),
        )
        read = date(2026, 2, 15)
        line = _line(calendar, Decimal("5000.00"), read)

        assert line.payoff.due_date == date(2026, 2, 1)
        assert _search(line, calendar, read, date(2026, 2, 10)) is None
        assert _search(line, calendar, read, date(2026, 2, 16)) == _ZERO

    def test_a_target_after_the_contracts_payoff_needs_nothing(self):
        """The contract closes the loan on Jan 1, 2056, so a 2060 target needs $0.00.

        The engine's ``0.00`` (``test_target_after_standard_payoff``, C7-2):
        the term's last installment closes the loan, and nothing need be
        added to be clear by any date after it.
        """
        line = _line(
            _THIRTY_YEARS, _THIRTY_YEARS_LENT, _THIRTY_YEARS.origination_date,
        )

        assert first_zero_balance_due(line.projected_splits) == date(2056, 1, 1)
        assert _search(
            line, _THIRTY_YEARS, _THIRTY_YEARS.origination_date,
            date(2060, 1, 1),
        ) == _ZERO

    def test_a_loan_that_owes_nothing_needs_nothing(self):
        """Trued up to $0.00 on Mar 1, 2026 and read that day: $0.00 for any target.

        The engine's ``0.00`` for a zero principal (``test_zero_principal``):
        a retired loan needs no extra, whatever the contract still bills.
        """
        facts = with_contract_charges(
            LoanEventStream(
                charges=(), payments=[],
                resets=[
                    _opening(
                        _THIRTY_YEARS.origination_date,
                        _THIRTY_YEARS_LENT,
                    ),
                    LoanResetEvent(
                        on_date=date(2026, 3, 1), balance=_ZERO,
                        source=LoanAnchorFact(
                            account_id=0, anchor_date=date(2026, 3, 1),
                            anchor_balance=_ZERO, is_opening=False,
                            created_at=datetime(1900, 1, 1, tzinfo=timezone.utc),
                            event_id=1,
                        ),
                        is_opening=False, is_tracking_start=False,
                    ),
                ],
            ),
            _THIRTY_YEARS,
        )
        as_of = date(2026, 3, 1)
        line = contract_line(facts, as_of)

        assert _search(line, _THIRTY_YEARS, as_of, date(2040, 1, 1)) == _ZERO


class TestTheSearchStartsWhereTheRecordStands:
    """The search starts at the first installment after the record's last event (ruling#3382)."""

    def test_an_installment_due_later_in_the_reads_month_is_searched(self):
        """Due the 22nd, read Mar 14, clear by Mar 31: Mar 22's installment carries $1,004.17.

        $3,000.00 at 5% over three months from Jan 22, 2026, its record a
        balance of $2,004.16 on Feb 22 (Feb paid on schedule: 3,000.00 -
        995.84).  Mar 22 is the first installment after that record, so the
        contract bills it: $8.35 of interest (2,004.16 x 0.05 / 12 = 8.3507),
        and $2,004.16 + $8.35 - $1,008.34 = $1,004.17 more clears the loan on
        it.  A cent less leaves $0.01.

        *The engine's search started at the first installment after the first
        of the read's month (``first_installment_date(today.replace(day=1),
        payment_day)``), here Apr 22, whatever the record held, so it skipped
        Mar 22 and answered ``None`` for this target: no installment of its
        walk landed by Mar 31.  Measured on a production copy 2026-11-14, a
        loan due the 22nd read on the 14th lost the month's installment and
        its interest in the same way, the one cause of every figure the move
        to the contract line changed there.*
        """
        calendar = _calendar(
            _Terms(Decimal("3000.00"), Decimal("0.05"), 3, 22, Decimal("1008.34")),
            date(2026, 1, 22),
        )
        facts = with_contract_charges(
            LoanEventStream(
                charges=(), payments=[],
                resets=[
                    _opening(calendar.origination_date, Decimal("3000.00")),
                    LoanResetEvent(
                        on_date=date(2026, 2, 22), balance=Decimal("2004.16"),
                        source=LoanAnchorFact(
                            account_id=0, anchor_date=date(2026, 2, 22),
                            anchor_balance=Decimal("2004.16"), is_opening=False,
                            created_at=datetime(1900, 1, 1, tzinfo=timezone.utc),
                            event_id=1,
                        ),
                        is_opening=False, is_tracking_start=False,
                    ),
                ],
            ),
            calendar,
        )
        as_of = date(2026, 3, 14)
        line = contract_line(facts, as_of)

        extra = _search(line, calendar, as_of, date(2026, 3, 31))

        assert line.projected_splits[0].due_date == date(2026, 3, 22)
        assert extra == Decimal("1004.17")
        cleared = replayed_with(line, extra, as_of).projected_splits[0]
        assert (cleared.interest, cleared.principal, cleared.balance_after) == (
            Decimal("8.35"), Decimal("2004.16"), _ZERO,
        )
        assert replayed_with(
            line, extra - _CENT, as_of,
        ).projected_splits[0].balance_after == _CENT


class TestTheSearchStartsAfterAMissedInstallment:
    """A missed installment is billed as it stands; the extra starts with the next bill.

    The contract bills an installment nothing paid the day after the read
    (ruling#4029), and an extra tried out never joins it
    (ruling#4952, where Josh chose that over joining every unpaid bill).
    """

    #: ruling#4029's loan: $3,000.00 at 5% over three months from
    #: Jan 15, 2026, level payment $1,008.34, nothing paid.
    THREE_MONTHS = _calendar(
        _Terms(Decimal("3000.00"), Decimal("0.05"), 3, 15, Decimal("1008.34")),
        date(2026, 1, 15),
    )
    LENT = Decimal("3000.00")
    AS_OF = date(2026, 3, 20)

    def test_the_extra_starts_with_the_bill_after_the_missed_one(self):
        """Read Feb 20, clear by Mar 15: $1,004.17 a month, and a cent less leaves $0.01.

        Feb 15 is overdue and pays its $1,008.34 alone: $12.50 of interest
        (3,000.00 x 0.05 / 12) and $995.84 of principal, leaving $2,004.16.
        Mar 15 owes that and $8.35 (2,004.16 x 0.05 / 12 = 8.351), $2,012.51,
        so the extra is what its $1,008.34 is short of it.  Joined to Feb 15
        too, as until ruling#4952, $501.04 would have done.
        """
        read = date(2026, 2, 20)
        line = _line(self.THREE_MONTHS, self.LENT, read)

        extra = _search(line, self.THREE_MONTHS, read, date(2026, 3, 15))

        assert extra == Decimal("1004.17")
        cleared = replayed_with(line, extra, read).projected_splits
        assert [
            (outcome.due_date, outcome.visible_on, outcome.interest,
             outcome.principal, outcome.balance_after)
            for outcome in cleared
        ] == [
            (date(2026, 2, 15), date(2026, 2, 21), Decimal("12.50"),
             Decimal("995.84"), Decimal("2004.16")),
            (date(2026, 3, 15), date(2026, 3, 15), Decimal("8.35"),
             Decimal("2004.16"), _ZERO),
        ]
        assert replayed_with(
            line, extra - _CENT, read,
        ).projected_splits[1].balance_after == _CENT

    @pytest.mark.parametrize("target", [date(2026, 3, 21), date(2026, 4, 14)])
    def test_a_target_only_overdue_bills_reach_is_none(self, target):
        """Read Mar 20, no extra clears the loan before Apr 15's bill.

        Feb 15 and Mar 15 are both paid by Mar 21, at $1,008.34 each, and
        leave $1,004.17 owing.  Neither takes an extra, so however large it
        is nothing more is paid until Apr 15.
        """
        line = _line(self.THREE_MONTHS, self.LENT, self.AS_OF)

        assert _search(line, self.THREE_MONTHS, self.AS_OF, target) is None
        assert [
            outcome.balance_after for outcome in replayed_with(
                line, Decimal("99999.00"), self.AS_OF,
            ).projected_splits
        ] == [Decimal("2004.16"), Decimal("1004.17"), _ZERO]

    def test_the_rulings_loan_is_paid_off_by_its_target(self):
        """ruling#4952's example: clear by Jun 15, 2027 takes $708.14 a month.

        $20,000.00 at 6% over 36 months from Jan 1, 2026, level payment
        $608.44, read Mar 20 with Feb 1's and Mar 1's bills unpaid.  Paid bill
        by bill outside the app, the extra joining each bill due after the
        read, $708.14 is the least cent that clears it on Jun 1, 2027.
        Joined to the two overdue bills as well it would be $621.68.
        """
        lent = Decimal("20000.00")
        calendar = _calendar(
            _Terms(lent, Decimal("0.06"), 36, 1, Decimal("608.44")),
            date(2026, 1, 1),
        )
        line = _line(calendar, lent, self.AS_OF)

        extra = _search(line, calendar, self.AS_OF, date(2027, 6, 15))

        assert extra == Decimal("708.14")
        assert _payoff_with(line, extra, self.AS_OF) == date(2027, 6, 1)
        assert _payoff_with(line, extra - _CENT, self.AS_OF) == date(2027, 7, 1)

    def test_nothing_counts_on_the_read_day(self):
        """A target of Mar 20, the read day itself, is ``None``: the first count is Mar 21."""
        line = _line(self.THREE_MONTHS, self.LENT, self.AS_OF)

        assert _search(line, self.THREE_MONTHS, self.AS_OF, self.AS_OF) is None

    def test_the_closing_installment_needs_nothing(self):
        """A target of Apr 15, the term's last installment, is $0.00: it closes the loan."""
        line = _line(self.THREE_MONTHS, self.LENT, self.AS_OF)

        assert _search(
            line, self.THREE_MONTHS, self.AS_OF, date(2026, 4, 15),
        ) == _ZERO


class TestTheSeamsReader:
    """``balance_at.loan_contract_required_extra`` over a stored loan, off the pass."""

    def test_it_searches_the_stored_loans_contract_line_on_the_read_day(self, app, seed_user):
        """The $200,000 / 6.5% / 360 loan stored from Jan 1, 2026, read that day: $478.08.

        The search over the hand-stated loan above, reached through the
        stored loan's own record and calendar and the read pass's as-of,
        gives the same figure.
        """
        with app.app_context():
            loan = create_loan_account(
                seed_user, db.session,
                LoanSpec(
                    name="Thirty Years", principal=Decimal("200000.00"), rate=Decimal("0.06500"),
                    term=360, origination_date=date(2026, 1, 1), payment_day=1,
                ),
            )
            db.session.commit()
            ctx = BalanceContext.build(seed_user["user"].id, date(2026, 1, 1))

            assert balance_at.loan_contract_required_extra(
                loan, ctx, date(2041, 1, 1),
            ) == Decimal("478.08")

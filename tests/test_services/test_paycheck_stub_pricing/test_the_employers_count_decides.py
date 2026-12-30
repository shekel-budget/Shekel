"""Where the app and the employer disagree about the year, the stub's printed year to date
decides (step#2637; ruling#5247, finding#1595).

The three defects reproduced at the card's root-cause check (comment 2268),
each a regression case here, the Medicare surtax threshold both ways round,
and the year's Medicare count adding the wages each paycheck's charge stands
for (ruling#5485).  Each stub records its year to date, so the year's count
starts from the employer's figures (``test_the_printed_year_to_date`` states
the rule).  Health's year to date, which such a stub must record too
(step#7663), is its ``$200.00`` a paycheck so far; no figure here reads it.

**The made-up law** is the package's: federal ``$0.00``, 5% North Carolina in
2026 and 4% in 2027, Social Security 6.2% on a ``$176,100.00`` base and
Medicare 1.45%, with 0.9% over ``$200,000.00``::

    limit                 176,100.00 x 6.2%   = 10,918.20
    Medicare at the line  200,000.00 x 1.45%  =  2,900.00

A year's printed Medicare ``y`` stands for wages of ``y / 1.45%`` up to
``2,900.00`` and ``200,000 + (y - 2,900) / 2.35%`` above it.

Two owners, both paid every 14 days from 2026-01-02 (the 24th payday is
2026-11-20, then 12-04 and the 26th, 12-18; 2027's first is 2027-01-01): the
package's (``$3,060.00`` of wages, Health and Phone lines) and one of
``$9,000.00`` with no lines::

    the package's owner   SS 189.72   Medicare 44.37   state 143.00
    the $9,000.00 owner   SS 558.00   Medicare 130.50  state 450.00
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.services.balance_at import BalanceContext
from app.services.salary_paydays import paycheck_on
from tests._test_helpers import (
    add_test_pay_stub,
    make_salary_profile,
    record_test_pay_stub_year_to_date,
)

from ._helpers import _four, _law, _priced, _same_lines_stub, _taxes


_JANUARY = date(2027, 1, 1)


@pytest.fixture(name="nine_thousand")
def _nine_thousand(request, seed_user, tax_law):
    """The ``$9,000.00`` owner with no lines, on the package's law: ``{"profile": ...}``.

    ``seed_periods`` is asked for its side effect, the owner's 2026 paydays.
    """
    request.getfixturevalue("seed_periods")
    tax_law(_law())
    profile = make_salary_profile(
        seed_user, db.session, name="Big Job", pay=Decimal("9000.00"),
        pay_from=date(2026, 1, 2),
    )
    db.session.commit()
    return {"profile": profile}


def _nine_thousand_stub(owner, payday, taxes, year_to_date):
    """A ``$9,000.00`` stub printing *taxes*, recording the five *year_to_date* figures.

    *year_to_date* is ``(gross, federal, state, social security, Medicare)``.
    """
    stub = add_test_pay_stub(owner["profile"], payday, "9000.00", taxes)
    gross, *withheld = year_to_date
    record_test_pay_stub_year_to_date(stub, gross, _taxes(*withheld))
    return stub


def _the_employers_160_000(nine_thousand):
    """Comment 2268's second stub, 2026-11-20: the app past the limit and line, the employer not.

    It prints the rule's 558.00 and 130.50; its year to date stands for
    ``$160,000.00`` of wages (``9,920.00 = 6.2%`` of it, ``2,320.00 =
    1.45%``), where the app's own count of 24 paychecks is ``$216,000.00``.
    """
    _nine_thousand_stub(
        nine_thousand, date(2026, 11, 20), _taxes("0.00", "450.00", "558.00", "130.50"),
        ("160000.00", "0.00", "8000.00", "9920.00", "2320.00"),
    )


def _taxes_of(owner, days):
    """Each of *days*' paycheck taxes, in order, from one read pass's pricer."""
    ctx = BalanceContext.build(owner["profile"].user_id)
    pricer = ctx.paychecks().for_profile(owner["profile"])
    return [pricer.at(paycheck_on(ctx.calendar(), day)).taxes for day in days]


class TestTheThreeReproductions:
    """Comment 2268's three defects, priced right."""

    def test_a_december_stub_past_the_limit_leaves_january_its_social_security(self, owner):
        """1: a 2026-12-18 stub printing SS 0.00, the employer past the limit: January 189.72.

        The stub's year to date: SS 10,918.20 (the limit), Medicare 2,755.00
        (wages 190,000.00).  Hand calculation::

            12-18 own  before 10,918.20 - 0.00 = 10,918.20; the rule 189.72 is
                       more than nothing left, so the limit set the stub's 0.00
                       and it supplies no difference
            Medicare   before wages (2,755.00 - 44.37) / 1.45% = 186,940.00,
                       + 3,060.00 = 190,000.00: no surtax, so the stub's rule
                       is 44.37
            01-01      SS        min(189.72 + 0.00, 10,918.20 - 0.00)  = 189.72
                       Medicare  44.37 + 44.37 - 44.37                 =  44.37
                       state     143.00 + 114.00 - 143.00              = 114.00
                                 (2,860.00 x 4% = 114.40, to the dollar by
                                 NC-30's method since step#2682)

        Until step#2637 the app's count (25 x 189.72 = 4,743.00 before 12-18)
        left the limit unset, the stub's difference 0.00 - 189.72 was
        carried, and January was charged 0.00, owed 189.72.
        """
        stub = _same_lines_stub(
            owner, date(2026, 12, 18), "3000.00", _taxes("0.00", "143.00", "0.00", "44.37"),
        )
        record_test_pay_stub_year_to_date(
            stub, "190000.00", _taxes("0.00", "8880.00", "10918.20", "2755.00"),
            {owner["health"]: "5200.00"},
        )
        db.session.commit()
        assert _taxes_of(owner, (date(2026, 12, 18),))[0].social_security == Decimal("0.00")
        assert _four(_priced(owner, _JANUARY)) == (
            Decimal("0.00"), Decimal("114.00"), Decimal("189.72"), Decimal("44.37"),
        )

    def test_an_employer_short_of_the_limit_charges_the_rest_of_its_year(self, nine_thousand):
        """2: the app past the limit, the employer not: 558.00, 558.00, 440.20, January 558.00.

        The 2026-11-20 stub's year to date is 9,920.00 of Social Security.
        Hand calculation::

            11-20 own  before 9,920.00 - 558.00 = 9,362.00
                       min(558.00, 10,918.20 - 9,362.00 = 1,556.20)    = 558.00
            12-04      before 9,920.00:  min(558.00, 998.20)           = 558.00
            12-18      before 10,478.00: min(558.00, 440.20)           = 440.20
            01-01      2027 from nothing; the stub's limit was not set,
                       so its difference 558.00 - 558.00 = 0.00        = 558.00

        Until step#2637 the app's count had reached 10,918.20 by 11-20 (the
        20th paycheck crosses), so all three were 0.00 though the employer
        was still withholding.
        """
        _the_employers_160_000(nine_thousand)
        db.session.commit()
        later = [Decimal("558.00"), Decimal("558.00"), Decimal("440.20")]
        assert [taxes.social_security for taxes in _taxes_of(nine_thousand, (
            date(2026, 11, 20), date(2026, 12, 4), date(2026, 12, 18),
        ))] == later
        assert _priced(nine_thousand, _JANUARY).taxes.social_security == Decimal("558.00")

    def test_a_stub_fifty_cents_over_ends_each_year_at_the_limit(self, nine_thousand):
        """3: a 2026-01-02 stub printing 558.50 (``e = +0.50``): each year sums to 10,918.20.

        Its year to date is its own paycheck's.  Hand calculation, the same
        for 2026's 26 paydays and 2027's 27::

            paychecks 1-19   558.00 + 0.50                          = 558.50 each
                             19 x 558.50                            = 10,611.50
            paycheck 20      min(558.50, 10,918.20 - 10,611.50)     =    306.70
            the rest         min(558.50, 0.00)                      =      0.00
            year             10,611.50 + 306.70                     = 10,918.20

        The reproduction measured 2026 at 10,931.20 and 2027 at 10,931.70
        before step#2637 (task#5251's case).
        """
        _nine_thousand_stub(
            nine_thousand, date(2026, 1, 2), _taxes("0.00", "450.00", "558.50", "130.62"),
            ("9000.00", "0.00", "450.00", "558.50", "130.62"),
        )
        db.session.commit()
        for first, paydays in ((date(2026, 1, 2), 26), (_JANUARY, 27)):
            charged = [taxes.social_security for taxes in _taxes_of(nine_thousand, [
                first + timedelta(days=14 * k) for k in range(paydays)
            ])]
            assert charged == (
                [Decimal("558.50")] * 19 + [Decimal("306.70")]
                + [Decimal("0.00")] * (paydays - 20)
            )
            assert sum(charged) == Decimal("10918.20")


class TestTheCountStartsWhicheverStubPrices:
    """The latest stub recording its year to date starts the count, though another prices."""

    def test_a_later_stub_of_other_lines_starts_the_count_a_same_lines_stub_prices(self, owner):
        """A 2026-01-02 same-lines stub prices 11-20; a 11-06 Health-only stub starts its count.

        The 01-02 stub prints the rule (``e = 0.00``) and its own paycheck as
        its year to date.  The 11-06 stub skips Phone, so it is a stub of
        other lines and prices no paycheck carrying both lines (R-SAL42); its
        year to date is 10,788.00 of Social Security (wages 174,000.00).
        Hand calculation::

            11-20   priced by 01-02; before 10,788.00 (nothing paid since 11-06):
                    min(189.72 + 0.00, 10,918.20 - 10,788.00)      = 130.20
            12-04   before 10,918.20                               =   0.00

        Starting from the pricing stub's figures instead would read
        ``189.72 + 22 x 189.72 = 4,363.56`` before 11-20 and charge 189.72.
        """
        first = _same_lines_stub(
            owner, date(2026, 1, 2), "3000.00", _taxes("0.00", "143.00", "189.72", "44.37"),
        )
        record_test_pay_stub_year_to_date(
            first, "3060.00", _taxes("0.00", "143.00", "189.72", "44.37"),
            {owner["health"]: "200.00"},
        )
        health_only = add_test_pay_stub(
            owner["profile"], date(2026, 11, 6), "3000.00",
            _taxes("0.00", "140.00", "186.00", "43.50"),
            lines=((owner["health"], "200.00"),),
        )
        record_test_pay_stub_year_to_date(
            health_only, "174000.00", _taxes("0.00", "8600.00", "10788.00", "2523.00"),
            {owner["health"]: "4600.00"},
        )
        db.session.commit()
        november, december = _taxes_of(owner, (date(2026, 11, 20), date(2026, 12, 4)))
        assert november.stub_payday == date(2026, 1, 2)
        assert (november.social_security, december.social_security) == (
            Decimal("130.20"), Decimal("0.00"),
        )


class TestTheMedicareThresholdBothWaysRound:
    """The stub's Medicare rule is measured at the employer's surtax threshold, not the app's."""

    def test_the_employer_past_the_line_and_the_app_not(self, owner):
        """A 2026-12-18 stub printing Medicare 71.91, surtax and all: January 44.37.

        The employer has paid 250,000.00 (Medicare 2,900.00 + 50,000.00 x
        2.35% = 4,075.00; Social Security 10,918.20, the limit); the app's own
        count before 12-18 is 25 x 3,060.00 = 76,500.00.  Hand calculation::

            12-18 own  before (4,075.00 - 71.91 - 2,900.00) / 2.35%
                       = 46,940.00 over the line: the stub's rule is
                       44.37 + 3,060.00 x 0.9% (27.54)              =  71.91
            01-01      Medicare  71.91 + 44.37 - 71.91             =  44.37
                       SS        the limit set the stub's 0.00      = 189.72
                       state     as in the first case               = 114.00

        Measured at the app's count the stub's rule would be 44.37, and its
        27.54 of surtax would ride into every January paycheck: 71.91.
        """
        stub = _same_lines_stub(
            owner, date(2026, 12, 18), "3000.00", _taxes("0.00", "143.00", "0.00", "71.91"),
        )
        record_test_pay_stub_year_to_date(
            stub, "250000.00", _taxes("0.00", "11700.00", "10918.20", "4075.00"),
            {owner["health"]: "5200.00"},
        )
        db.session.commit()
        assert _taxes_of(owner, (date(2026, 12, 18),))[0].medicare == Decimal("71.91")
        assert _four(_priced(owner, _JANUARY)) == (
            Decimal("0.00"), Decimal("114.00"), Decimal("189.72"), Decimal("44.37"),
        )

    def test_the_app_past_the_line_and_the_employer_not(self, nine_thousand):
        """Comment 2268's second stub (2026-11-20, Medicare 130.50): January 130.50.

        Its year to date stands for 160,000.00 of wages; the app's own count
        before 11-20 is 23 x 9,000.00 = 207,000.00.  Hand calculation::

            11-20 own  before (2,320.00 - 130.50) / 1.45% = 151,000.00,
                       + 9,000.00 = 160,000.00: no surtax, the stub's
                       rule is 130.50
            01-01      Medicare  130.50 + 130.50 - 130.50          = 130.50

        Measured at the app's count the stub's rule would be 130.50 +
        9,000.00 x 0.9% = 211.50, and January 130.50 + 130.50 - 211.50 =
        49.50, owed 130.50.
        """
        _the_employers_160_000(nine_thousand)
        db.session.commit()
        assert _priced(nine_thousand, _JANUARY).taxes.medicare == Decimal("130.50")


class TestTheMedicareCountAddsWhatEachChargeStandsFor:
    """Each paycheck adds the wages its Medicare charge stands for, not its wages alone.

    Ruling#5485: a paycheck's Medicare is its stub's printed figure plus the
    rule's difference, so the count adds its wages plus its stub's Medicare
    difference over 1.45%, as the employer's own year to date would.
    """

    def test_a_stub_fourteen_fifty_over_crosses_the_line_two_paychecks_sooner(self, nine_thousand):
        """A 2026-01-02 stub printing Medicare 145.00 (rule 130.50): 2026-10-09 takes the surtax.

        Its difference ``145.00 - 130.50 = 14.50`` stands for ``14.50 / 1.45%
        = 1,000.00`` of wages, and its year to date is its own paycheck's
        (145.00, wages 10,000.00).  So each paycheck adds 10,000.00 and the
        k-th has ``10,000.00 x (k - 1)`` before it.  Hand calculation::

            20th, 09-25   before 190,000.00 + 9,000.00 = 199,000.00: no surtax
                          145.00 + 130.50 - 130.50                 = 145.00
            21st, 10-09   before 200,000.00: all 9,000.00 over the line
                          rule 130.50 + 9,000.00 x 0.9% (81.00)    = 211.50
                          145.00 + 211.50 - 130.50                 = 226.00
            22nd, 10-23   past the line, as the 21st               = 226.00

        Counting the wages alone, ``9,000.00 x (k - 1)``, the 21st would have
        180,000.00 before it and be charged 145.00; the line would first be
        crossed on 2026-11-06, the 23rd.
        """
        _nine_thousand_stub(
            nine_thousand, date(2026, 1, 2), _taxes("0.00", "450.00", "558.00", "145.00"),
            ("9000.00", "0.00", "450.00", "558.00", "145.00"),
        )
        db.session.commit()
        assert [taxes.medicare for taxes in _taxes_of(nine_thousand, (
            date(2026, 9, 25), date(2026, 10, 9), date(2026, 10, 23),
        ))] == [Decimal("145.00"), Decimal("226.00"), Decimal("226.00")]

"""The year's count starts from the latest stub's printed year to date (step#2637; ruling#5247,
finding#1595).

What was withheld before a paycheck is the year to date printed on the latest
switched-on stub of its year on or before it that records one, whichever
stub prices the paycheck, plus what the app charged each paycheck since; for
that stub's own paycheck, the figure less the stub's own amount.  With no
such stub, what the app charged from the year's first paycheck.  Social
Security is then::

    max(0, min(round(rate x W) + e, limit - withheld before))

**The made-up law** is the card's worked example: the package's law (5% North
Carolina in 2026, 4% in 2027, federal ``$0.00``, Medicare 1.45% and 0.9% over
``$200,000.00``) with 2026's Social Security wage base ``$184,500.00`` and
2027's ``$192,300.00``::

    limit 2026   184,500.00 x 6.2%  = 11,439.00
    limit 2027   192,300.00 x 6.2%  = 11,922.60

**The owner** here is not the package's: ``$3,000.00`` every 14 days from
2026-01-02 with no lines, so every paycheck's wages are ``$3,000.00``::

    rule        3,000.00 x 6.2%   = 186.00
    Medicare    3,000.00 x 1.45%  =  43.50
    state 2026  3,000.00 x 5%     = 150.00

Paydays ``2026-01-02 + 14k``: the 13th (k = 12) is 2026-06-19, the 22nd
(k = 21) 2026-10-23, then 11-06, 11-20, 12-04 and 12-18, the 26th and last of
2026; 2027's first is 2027-01-01.  Every stub's year-to-date figures are made
up and agree with one another: its Medicare is 1.45% of its gross, so it
stands for wages equal to that gross, which stay under ``$200,000.00`` all
year and so price no surtax.
"""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app import ref_cache
from app.enums import PaycheckLineKindEnum
from app.extensions import db
from app.services.balance_at import BalanceContext
from app.services.paycheck_calculator import (
    records_gross_and_taxes,
    records_year_to_date,
    year_to_date_stubs,
)
from app.services.salary_paydays import paycheck_on
from app.tax_law import TaxLaw
from tests._empty import EMPTY_DICT
from tests._test_helpers import (
    add_test_pay_stub,
    make_salary_profile,
    made_up_fica,
    made_up_state,
    made_up_year,
    record_test_pay_stub_year_to_date,
)

from ._helpers import _taxes


_PAYDAYS_OF_2026 = tuple(date(2026, 1, 2) + timedelta(days=14 * k) for k in range(26))


_JANUARY = date(2027, 1, 1)


def _the_cards_law():
    """The package's law with 2026's wage base 184,500.00 and 2027's 192,300.00."""
    return TaxLaw(years=tuple(
        made_up_year(
            year, fica=replace(made_up_fica(), ss_wage_base=Decimal(base)),
            states={"NC": made_up_state(Decimal(rate), Decimal("0.00"))},
        )
        for year, rate, base in (
            (2026, "0.0500", "184500.00"), (2027, "0.0400", "192300.00"),
        )
    ))


@pytest.fixture(name="plain")
def _plain(request, seed_user, tax_law):
    """The module docstring's owner on the card's law: its salary profile, committed.

    ``seed_periods`` is asked for its side effect, the owner's 2026 paydays.
    """
    request.getfixturevalue("seed_periods")
    tax_law(_the_cards_law())
    profile = make_salary_profile(
        seed_user, db.session, name="Plain Job", pay=Decimal("3000.00"),
        pay_from=date(2026, 1, 2),
    )
    db.session.commit()
    return profile


def _stub(profile, payday, social_security, year_to_date):
    """A stub of the owner's pay printing *social_security*, and its year to date.

    Federal ``0.00``, state ``150.00`` and Medicare ``43.50``, the formulas'
    figures on ``$3,000.00``.  *year_to_date* is ``(gross, social_security)``:
    federal's is ``0.00``, state's 5% and Medicare's 1.45% of the gross; or
    ``None`` for a stub that records none (one saved before the column).
    """
    stub = add_test_pay_stub(
        profile, payday, "3000.00", _taxes("0.00", "150.00", social_security, "43.50"),
    )
    if year_to_date is not None:
        gross, withheld = (Decimal(figure) for figure in year_to_date)
        record_test_pay_stub_year_to_date(stub, str(gross), _taxes(
            "0.00", str(gross * Decimal("0.05")), str(withheld),
            str(gross * Decimal("0.0145")),
        ))
    return stub


def _social_security(profile, days):
    """Each of *days*' paycheck Social Security, in order, from one read pass's pricer."""
    ctx = BalanceContext.build(profile.user_id)
    pricer = ctx.paychecks().for_profile(profile)
    return [
        pricer.at(paycheck_on(ctx.calendar(), day)).taxes.social_security for day in days
    ]


def _dollars(*runs):
    """``(count, amount string)`` runs as one list of Decimals."""
    return [Decimal(amount) for count, amount in runs for _ in range(count)]


#: Worked stub 2's year, which two cases below reach with another stub beside it.
_THE_SECOND_WORKED_YEAR = _dollars((24, "186.00"), (1, "93.00"), (1, "0.00"))


class TestTheCardsThreeWorkedStubs:
    """The spec's table, each stub's year and the January after it."""

    def test_a_stub_printing_nothing_at_the_limit_charges_nothing_until_january(self, plain):
        """2026-10-23 prints 0.00, year to date 11,439.00: 0.00 to December, January 186.00.

        Hand calculation::

            k 0-20   no stub, the app's count 20 x 186.00 = 3,720.00 at most:  186.00
            10-23    before = 11,439.00 - 0.00 = 11,439.00; the rule 186.00
                     is more than 11,439.00 - 11,439.00, so the limit set
                     the stub's figure and it supplies no difference:
                     min(186.00, 0.00)                                =    0.00
            11-06 to 12-18  before 11,439.00                          =    0.00
            01-01    2027, no stub of its year: before 0.00, e 0.00   =  186.00

        Until step#2637 the year was the app's count (3,906.00 before
        10-23), so the limit did not set the stub's 0.00, its difference
        ``0.00 - 186.00`` was carried, and January was 0.00.
        """
        _stub(plain, date(2026, 10, 23), "0.00", ("185000.00", "11439.00"))
        db.session.commit()
        assert _social_security(plain, _PAYDAYS_OF_2026) == (
            _dollars((21, "186.00"), (5, "0.00"))
        )
        assert _social_security(plain, (_JANUARY,)) == [Decimal("186.00")]

    def test_a_stub_on_the_rule_with_more_withheld_reaches_the_limit_in_december(self, plain):
        """2026-06-19 prints 186.00, year to date 9,300.00: eleven at 186.00, 93.00, then 0.00.

        Hand calculation::

            k 0-11   no stub, the app's count:                        186.00
            06-19    before 9,300.00 - 186.00 = 9,114.00
                     min(186.00, 11,439.00 - 9,114.00)              = 186.00
            k 13-23  before 9,300.00 + 186.00 per paycheck, 11,160.00
                     at most: min(186.00, 279.00)                    = 186.00
            12-04    before 11,346.00: min(186.00, 93.00)            =  93.00
            12-18    before 11,439.00                                =   0.00
            year     9,300.00 + 11 x 186.00 + 93.00                  = 11,439.00
            01-01    2027: the stub's difference 186.00 - 186.00     = 186.00

        Until step#2637 the year was the app's 26 x 186.00 = 4,836.00, never
        near the limit, so 12-04 and 12-18 were 186.00.
        """
        _stub(plain, date(2026, 6, 19), "186.00", ("150000.00", "9300.00"))
        db.session.commit()
        assert _social_security(plain, _PAYDAYS_OF_2026) == _THE_SECOND_WORKED_YEAR
        assert _social_security(plain, (_JANUARY,)) == [Decimal("186.00")]

    def test_a_stub_fifty_cents_over_ends_the_employers_year_at_the_limit(self, plain):
        """2026-10-23 prints 186.50, year to date 11,000.00: 186.50, 186.50, 66.00, then 0.00.

        Hand calculation (``e = 186.50 - 186.00 = 0.50``)::

            k 0-20   no stub:                                             186.00
            10-23    before 11,000.00 - 186.50 = 10,813.50:
                     min(186.50, 625.50)                               = 186.50
            11-06    before 11,000.00: min(186.50, 439.00)             = 186.50
            11-20    before 11,186.50: min(186.50, 252.50)             = 186.50
            12-04    before 11,373.00: min(186.50, 66.00)              =  66.00
            12-18    before 11,439.00                                  =   0.00
            year     11,000.00 + 186.50 + 186.50 + 66.00               = 11,439.00
            01-01    2027: 186.00 + 0.50                               = 186.50

        Until step#2637 12-04 and 12-18 were 186.50 each, the app's count
        being far from the limit.
        """
        _stub(plain, date(2026, 10, 23), "186.50", ("177400.00", "11000.00"))
        db.session.commit()
        charged = _social_security(plain, _PAYDAYS_OF_2026)
        assert charged == _dollars(
            (21, "186.00"), (3, "186.50"), (1, "66.00"), (1, "0.00"),
        )
        assert Decimal("11000.00") + sum(charged[22:]) == Decimal("11439.00")
        assert _social_security(plain, (_JANUARY,)) == [Decimal("186.50")]


class TestWhereTheCountStarts:
    """Which stub's printed year to date the count starts from, and from what figure."""

    def test_the_stubs_own_paycheck_starts_from_its_figure_less_its_own(self, plain):
        """2026-10-23 prints 93.00, year to date 11,439.00: its own paycheck is 93.00.

        Hand calculation::

            10-23    before 11,439.00 - 93.00 = 11,346.00; the rule 186.00 is
                     more than 93.00 left, so the limit set the stub's figure
                     and it supplies no difference:
                     min(186.00, 11,439.00 - 11,346.00)            =  93.00
            11-06 to 12-18  before 11,439.00                       =   0.00

        Starting the stub's own paycheck from its printed 11,439.00 whole
        would price it 0.00, a figure the stub itself contradicts.
        """
        _stub(plain, date(2026, 10, 23), "93.00", ("184500.00", "11439.00"))
        db.session.commit()
        assert _social_security(plain, _PAYDAYS_OF_2026[21:]) == (
            _dollars((1, "93.00"), (4, "0.00"))
        )

    def test_a_stub_whose_payday_left_the_pay_record_still_starts_the_count(self, plain):
        """A 2026-11-13 stub, no payday of the owner's (ruling R-SAL53), year to date 11,253.00.

        Hand calculation::

            k 0-22   the app's count:                                    186.00
            11-20    before 11,253.00 (nothing paid since 11-13):
                     min(186.00, 11,439.00 - 11,253.00)               = 186.00
            12-04    before 11,439.00                                 =   0.00
            12-18                                                     =   0.00

        A count that started again only on a payday would read 11-20 to
        12-18 off the app's own count (``23 x 186.00 = 4,278.00`` before
        11-20) and price them 186.00 each.
        """
        _stub(plain, date(2026, 11, 13), "186.00", ("181500.00", "11253.00"))
        db.session.commit()
        assert _social_security(plain, _PAYDAYS_OF_2026) == (
            _dollars((24, "186.00"), (2, "0.00"))
        )

    def test_a_switched_off_stub_is_not_a_start(self, plain):
        """Worked stub 2 on 06-19, and a SWITCHED-OFF 10-23 stub at the limit: stub 2's year.

        The 10-23 stub prints 186.00 with a year to date of 11,439.00; read,
        it would price every paycheck after it 0.00.  Switched off it prices
        nothing (fork 8a, "A switch on each stub"), so the count runs from
        06-19's 9,300.00 as worked stub 2's does: eleven after it at 186.00,
        12-04 at 93.00, 12-18 at 0.00.
        """
        _stub(plain, date(2026, 6, 19), "186.00", ("150000.00", "9300.00"))
        switched_off = _stub(plain, date(2026, 10, 23), "186.00", ("184500.00", "11439.00"))
        switched_off.use_for_pricing = False
        db.session.commit()
        assert _social_security(plain, _PAYDAYS_OF_2026) == _THE_SECOND_WORKED_YEAR

    def test_a_later_stub_without_its_figures_leaves_the_count_to_the_earlier(self, plain):
        """Worked stub 2 on 06-19, and a 10-23 stub recording no year to date: stub 2's year.

        The 10-23 stub prices the paychecks after it (it is the latest), but
        it records no year to date, so the count passes over it to 06-19's
        9,300.00 plus the app's paychecks since: the year of worked stub 2.
        """
        _stub(plain, date(2026, 6, 19), "186.00", ("150000.00", "9300.00"))
        _stub(plain, date(2026, 10, 23), "186.00", None)
        db.session.commit()
        assert _social_security(plain, _PAYDAYS_OF_2026) == _THE_SECOND_WORKED_YEAR

    def test_a_year_whose_stub_has_no_figures_counts_from_its_first_paycheck(self, plain):
        """Worked stub 2 recording no year to date: the app's count, 186.00 all year.

        The app's own count reaches ``25 x 186.00 = 4,650.00`` before 12-18,
        far from 11,439.00, so every paycheck is ``186.00 + 0.00``.
        """
        _stub(plain, date(2026, 6, 19), "186.00", None)
        db.session.commit()
        assert _social_security(plain, _PAYDAYS_OF_2026) == _dollars((26, "186.00"))


def _stand_in(*, gross="9000.00", taxes=("0.00", "450.00", "558.00", "130.50"),
              lines=(), one_offs=()):
    """A stand-in stub: its year-to-date gross and taxes, and its rows' kinds and years to date.

    Args:
        gross: Its year-to-date gross, or ``None``.
        taxes: Its four taxes' year to date, ``None`` for one it has not.
        lines: ``(kind member, year to date or None)`` for each line amount.
        one_offs: The same for each one-off.
    """
    def rows(kinded):
        """Stand-in rows of the two attributes the rule reads."""
        return [
            SimpleNamespace(
                paycheck_line_kind_id=ref_cache.paycheck_line_kind_id(kind),
                ytd_amount=ytd and Decimal(ytd),
            )
            for kind, ytd in kinded
        ]

    return SimpleNamespace(
        ytd_gross=gross and Decimal(gross),
        withholdings=[SimpleNamespace(ytd_amount=ytd and Decimal(ytd)) for ytd in taxes],
        line_amounts=rows(lines), one_offs=rows(one_offs),
    )


@pytest.mark.usefixtures("app")
class TestWhatCountsAsRecorded:
    """:func:`records_year_to_date`: gross, every tax, every pre-tax deduction, or none.

    Rulings ruling#5249 and ruling#7701.  :func:`records_gross_and_taxes` is
    its first half, which the stub page's note and the Taxes tab read.
    """

    _PRE_TAX = PaycheckLineKindEnum.PRE_TAX_DEDUCTION
    _PRE_FICA = PaycheckLineKindEnum.PRE_FICA_DEDUCTION
    _POST_TAX = PaycheckLineKindEnum.POST_TAX_DEDUCTION

    def test_a_gross_and_four_taxes_record_it_where_no_deduction_is_printed(self):
        """No pre-tax row to state: the five are the whole of it."""
        stub = _stand_in()
        assert records_gross_and_taxes(stub) is True
        assert records_year_to_date(stub) is True

    def test_a_missing_gross_or_any_missing_tax_records_none(self):
        """A mix is reachable only past the entry door and counts as none."""
        for stub in (
            _stand_in(gross=None), _stand_in(taxes=("0.00", "450.00", "558.00", None)),
        ):
            assert records_gross_and_taxes(stub) is False
            assert records_year_to_date(stub) is False

    @pytest.mark.parametrize("kind", [_PRE_TAX, _PRE_FICA])
    @pytest.mark.parametrize("held_as", ["lines", "one_offs"])
    def test_a_pre_tax_deduction_without_one_records_the_five_alone(self, kind, held_as):
        """Either pre-tax kind, as a line or a one-off: the gross and taxes, and not the year.

        The State Retirement beside it has its own, so it is the one row
        without that decides.
        """
        lacking = _stand_in(**{held_as: [(self._PRE_TAX, "1307.40"), (kind, None)]})
        assert records_gross_and_taxes(lacking) is True
        assert records_year_to_date(lacking) is False
        entered = _stand_in(**{held_as: [(self._PRE_TAX, "1307.40"), (kind, "0.00")]})
        assert records_year_to_date(entered) is True

    def test_a_row_of_no_pre_tax_kind_is_asked_for_none(self):
        """A post-tax line and a taxable one-off without a year to date leave it recorded."""
        stub = _stand_in(
            lines=[(self._PRE_TAX, "1307.40"), (self._POST_TAX, None)],
            one_offs=[(PaycheckLineKindEnum.TAXABLE_EARNING, None)],
        )
        assert records_year_to_date(stub) is True


@pytest.mark.usefixtures("app")
class TestWhichStubsTheCountStartsFrom:
    """:func:`year_to_date_stubs`: the one answer the count and the Taxes tab share (ruling#5247).

    A switched-on stub of the year asked that records its year-to-date
    column, by payday.  Stand-ins carry the attributes it reads.
    """

    @staticmethod
    def _stub(payday, *, on=True, recorded=True, deduction="0.00"):
        """A stand-in stub dated *payday*, one pre-tax line's year to date being *deduction*."""
        stub = _stand_in(
            lines=[(PaycheckLineKindEnum.PRE_TAX_DEDUCTION, deduction)],
            **({} if recorded else {"gross": None, "taxes": (None,) * 4}),
        )
        stub.payday, stub.use_for_pricing = payday, on
        return stub

    def test_only_switched_on_stubs_of_the_year_recording_it(self):
        """Passed over: one switched off, one recording none, one lacking a deduction's, 2027's."""
        kept = self._stub(date(2026, 3, 13))
        latest = self._stub(date(2026, 6, 19))
        stubs = [
            kept, latest,
            self._stub(date(2026, 7, 3), on=False),
            self._stub(date(2026, 7, 17), recorded=False),
            self._stub(date(2026, 7, 31), deduction=None),
            self._stub(date(2027, 1, 1)),
        ]
        assert year_to_date_stubs(stubs, 2026) == {
            date(2026, 3, 13): kept, date(2026, 6, 19): latest,
        }

    def test_none_qualifying_is_empty(self):
        """No stub of the year recording it: nothing to start from."""
        assert year_to_date_stubs([self._stub(date(2025, 12, 19))], 2026) == EMPTY_DICT

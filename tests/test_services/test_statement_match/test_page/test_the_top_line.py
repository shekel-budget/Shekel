"""How far apart the bank and Shekel are, and when the page says *All caught up*.

The Decision of 2026-12-31: caught up is no line waiting AND the two agreeing, since an item
typed twice leaves them apart with nothing left to answer.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.account import Account
from app.services.bank_agreement import AgreementDay, BankAgreement, ComparedSpan
from app.services.statement_import import RecordedRun
from app.services.statement_match._compared import comparison
from tests._made_transfers import a_card
from tests._statement_rows import a_bank_line, an_import
from tests.test_services.test_statement_match.test_page._the_page import the_page

DEC_23 = date(2026, 12, 23)
_NOTHING = Decimal("0.00")


def _day(day, bank, shekel, waiting="0.00"):
    """One day of the two records; *bank* is ``None`` where no statement says a balance."""
    return AgreementDay(
        day=day, bank_lines=_NOTHING, recorded=_NOTHING, waiting=_NOTHING, early=_NOTHING,
        caught_up=_NOTHING, asserted=_NOTHING, app_balance=Decimal(shekel),
        waiting_through=Decimal(waiting), bank_balance=None if bank is None else Decimal(bank),
    )


def _agreement(account, *days, last_record_on=None):
    """The two records of *account* over *days*."""
    first, last = days[0].day, days[-1].day
    return BankAgreement(
        account_id=account.id,
        span=ComparedSpan(
            first_day=first, last_day=last, recorded_from=first, recorded_through=last,
        ),
        books_opened_on=first - timedelta(days=1), last_record_on=last_record_on,
        runs=[RecordedRun(first, last, None, ())], days=list(days),
    )


def _checking(seed_user):
    """His checking account."""
    return db.session.get(Account, seed_user["account"].id)


class TestHowFarApart:
    """One day, the last both have a balance for."""

    def test_says_both_balances_and_the_difference(self, seed_user):
        """The bank says $2,102.14 and Shekel $2,665.42: $563.28 apart."""
        checking = _checking(seed_user)

        found = comparison(
            _agreement(checking, _day(DEC_23, "2102.14", "2665.42")), checking.account_type,
        )

        assert (found.day, found.bank.text, found.shekel.text, found.apart) == (
            DEC_23, "$2,102.14", "$2,665.42", Decimal("563.28"),
        )

    def test_is_never_negative(self, seed_user):
        """Shekel $31.34 below the bank is $31.34 apart too."""
        checking = _checking(seed_user)

        found = comparison(
            _agreement(checking, _day(DEC_23, "2102.14", "2070.80")), checking.account_type,
        )

        assert found.apart == Decimal("31.34")

    def test_goes_back_past_days_no_statement_reaches(self, seed_user):
        """Records run two days past the last balance the bank gave."""
        checking = _checking(seed_user)
        after = [DEC_23 + timedelta(days=more) for more in (1, 2)]

        found = comparison(
            _agreement(
                checking, _day(DEC_23, "100.00", "100.00"),
                *(_day(day, None, "90.00") for day in after), last_record_on=after[1],
            ),
            checking.account_type,
        )

        assert (found.day, found.later_days, found.records_through) == (DEC_23, 2, after[1])

    def test_a_card_says_what_it_owes_and_what_is_not_posted(self, seed_user):
        """The bank says $147.88 owed, Shekel $421.87, and $264.34 of it is not posted:
        421.87 - 147.88 - 264.34 = $9.65 apart."""
        card = a_card(seed_user)

        found = comparison(
            _agreement(card, _day(DEC_23, "-147.88", "-421.87", waiting="-264.34")),
            card.account_type,
        )

        assert (found.bank.text, found.shekel.text) == ("$147.88 owed", "$421.87 owed")
        assert (found.apart, found.not_posted) == (Decimal("9.65"), Decimal("264.34"))

    def test_is_nothing_where_no_day_has_both(self, seed_user):
        """No import, and one that gives no balance."""
        checking = _checking(seed_user)

        assert comparison(None, checking.account_type) is None
        assert comparison(
            _agreement(checking, _day(DEC_23, None, "100.00")), checking.account_type,
        ) is None


class TestAllCaughtUp:
    """No line waits, and the two agree."""

    @pytest.mark.parametrize("bank, line_waits, caught_up", [
        ("100.00", False, True),
        ("131.34", False, False),
        ("100.00", True, False),
        (None, False, False),
    ])
    def test_needs_both(self, seed_user, bank, line_waits, caught_up):
        """Shekel says $100.00.  An item typed twice, a line waiting, or a day nothing can
        compare is each enough not to say it."""
        if line_waits:
            a_bank_line(seed_user, an_import(seed_user), amount="-31.34", merchant="La Cocina")
        db.session.commit()

        page = the_page(seed_user, agreement=_agreement(
            _checking(seed_user), _day(DEC_23, bank, "100.00"),
        ))

        assert page.is_caught_up is caught_up

    def test_refuses_another_accounts_balances(self, seed_user):
        """A page of Checking's lines beside the card's balance would say a false difference."""
        with pytest.raises(ValueError, match="one page cannot show one account's lines"):
            the_page(seed_user, agreement=_agreement(
                a_card(seed_user), _day(DEC_23, "1.00", "1.00"),
            ))

"""How an account a typed balance only checks stands with its bank (``app.services.bank_check``).

ruling#5020 made a balance typed for Checking a check; ruling#7032 and ruling#7035 say what the
screens then show: the figure the bank should show now, and how the last check came out.

Checking opened with $1,000.00.  In the paycheck of Mar 13 there are a $200.00 bill and a
$300.00 grocery envelope, and today is Mar 20:

* the bill marked Paid: ``1,000 - 200 = 800``;
* $40.00 of groceries entered on Mar 18, which the bank has not posted: ``800 - 40 = 760``;
* so $760.00 is what the bank should show, and $735.00 typed is $25.00 less: a purchase
  nobody entered.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import AcctCategoryEnum
from app.extensions import db
from app.models.ref import AccountType
from app.services import cash_anchor_service
from app.services.balance_at import BalanceContext
from app.services.bank_check import bank_check, compared, is_old
from tests._events import bought, paid
from tests._test_helpers import (
    account_never_asserted,
    append_balance_assertion,
    create_account_of_type,
    create_envelope_txn,
    generate_row_of,
    make_expense_template,
    settle_instant_on,
)
from tests.test_services.test_statement_import._placement_builder import _seed_import

_ZERO = Decimal("0.00")
_MAR_1 = date(2026, 3, 1)
_MAR_5 = date(2026, 3, 5)
_MAR_6 = date(2026, 3, 6)
_MAR_18 = date(2026, 3, 18)
_TODAY = date(2026, 3, 20)


@pytest.fixture(name="bill")
def _bill(seed_user, seed_periods):
    """A $200.00 bill on Checking, in the paycheck Mar 13 opens."""
    return generate_row_of(
        make_expense_template(db.session, seed_user, amount="200.00", name="Power"),
        seed_periods[5],
    )


@pytest.fixture(name="groceries")
def _groceries(seed_user, seed_periods):
    """A $300.00 envelope on Checking, in the same paycheck."""
    return create_envelope_txn(
        seed_user, db.session, seed_periods[5], "Groceries", Decimal("300.00"),
    )


def _check(seed_user, account=None):
    """The check on *account*, Checking by default, on a read pass of its own."""
    db.session.commit()
    db.session.expire_all()
    return bank_check(
        seed_user["account"] if account is None else account,
        BalanceContext.build(seed_user["user"].id), seed_user["user"].settings,
    )


def _typed(account, balance, day):
    """*balance* typed for *account* for *day*, on that day."""
    append_balance_assertion(db.session, account, Decimal(balance), settle_instant_on(day))


def _own_debt(seed_user, owes):
    """An account of the owner's own debt type, neither a card nor a loan, owing *owes*."""
    db.session.add(AccountType(
        name="Store tab", user_id=seed_user["user"].id,
        category_id=ref_cache.acct_category_id(AcctCategoryEnum.LIABILITY),
    ))
    db.session.flush()
    return create_account_of_type(
        seed_user, db.session, "Store tab", "Corner store",
        anchor_balance=-Decimal(owes), observed_on=date(2026, 1, 2),
    )


class TestWhatTheBankShouldShow:
    """The figure the owner holds against his bank's available balance."""

    def test_each_act_moves_it_the_moment_it_is_done(self, seed_user, bill, groceries):
        """1,000, then 800 once the bill is Paid, then 760 once the $40.00 is entered."""
        assert _check(seed_user).shows == Decimal("1000.00")

        paid(bill)
        first = _check(seed_user)
        bought(groceries, Decimal("40.00"), _MAR_18)
        second = _check(seed_user)

        assert (first.shows, first.not_posted) == (Decimal("800.00"), _ZERO)
        assert (second.shows, second.not_posted) == (Decimal("760.00"), Decimal("40.00"))

    def test_a_purchase_the_bank_posts_leaves_it_where_it_was(self, seed_user, groceries):
        """$40.00 the bank took on Mar 18: a record now, 1,000 - 40 = $960.00, and none waits."""
        bought(groceries, Decimal("40.00"), _MAR_18, bank_day=_MAR_18)

        check = _check(seed_user)

        assert (check.shows, check.not_posted) == (Decimal("960.00"), _ZERO)

    def test_typing_a_balance_does_not_move_it(self, seed_user, bill, groceries):
        """$735.00 typed over 1,000 - 200 - 40: it is $760.00 still."""
        paid(bill)
        bought(groceries, Decimal("40.00"), _MAR_18)
        _typed(seed_user["account"], "735.00", _TODAY)

        assert _check(seed_user).shows == Decimal("760.00")


class TestHowTheLastCheckCameOut:
    """The last balance typed, beside the records for its day."""

    def test_the_same_figure_matches(self, seed_user, bill, groceries):
        """$760.00 typed: nothing apart, and nothing to look at."""
        paid(bill)
        bought(groceries, Decimal("40.00"), _MAR_18)
        _typed(seed_user["account"], "760.00", _TODAY)

        check = _check(seed_user)

        assert (check.last.day, check.last.difference) == (_TODAY, _ZERO)
        assert check.last.agrees
        assert not check.apart
        assert not check.warns

    @pytest.mark.parametrize(("typed", "difference", "side"), [
        ("735.00", "-25.00", "less"),
        ("790.00", "30.00", "more"),
    ])
    def test_another_figure_says_by_how_much(  # pylint: disable=too-many-arguments
        self, seed_user, bill, groceries, *, typed, difference, side,
    ):
        """735 - 760 = -25, "$25.00 less"; 790 - 760 = 30, "$30.00 more"."""
        paid(bill)
        bought(groceries, Decimal("40.00"), _MAR_18)
        _typed(seed_user["account"], typed, _TODAY)

        check = _check(seed_user)

        assert check.last.difference == Decimal(difference)
        assert (check.last.apart, check.last.side) == (abs(Decimal(difference)), side)
        assert check.apart
        assert check.warns
        assert not check.is_old

    def test_it_matches_once_what_was_missing_is_entered(self, seed_user, bill, groceries):
        """The forgotten $25.00 entered after $735.00 was typed: 760 - 25 = 735."""
        paid(bill)
        bought(groceries, Decimal("40.00"), _MAR_18)
        _typed(seed_user["account"], "735.00", _TODAY)
        assert _check(seed_user).apart

        bought(groceries, Decimal("25.00"), _MAR_18)

        check = _check(seed_user)
        assert check.last.agrees
        assert check.shows == Decimal("735.00")

    @pytest.mark.parametrize(
        ("typed", "side"), [("-120.00", "more owed"), ("-90.00", "less owed")],
    )
    @pytest.mark.usefixtures("seed_periods")
    def test_a_debt_says_what_is_owed(self, seed_user, typed, side):
        """$100.00 owed by the records: $120.00 typed is more owed, $90.00 is less."""
        tab = _own_debt(seed_user, "100.00")
        _typed(tab, typed, _TODAY)

        assert _check(seed_user, tab).last.side == side


class TestAFileAnswersIt:
    """Mar 6 typed for at $975.00 over $1,000.00 of records, then a bank file."""

    def _lines(self, first, last):
        """A file of the account's whose lines run from *first* to *last*."""
        return [(first, "-5.00"), (last, "-9.00")]

    @pytest.mark.usefixtures("seed_periods")
    def test_one_that_covers_its_day_ends_the_question(self, seed_user):
        """Mar 1 to Mar 18, imported since: the last check is the file's, on Mar 18."""
        checking = seed_user["account"]
        _typed(checking, "975.00", _MAR_6)
        assert _check(seed_user).apart

        _seed_import(checking, lines=self._lines(_MAR_1, _MAR_18))

        check = _check(seed_user)
        assert check.read_through == _MAR_18
        assert check.last.difference == Decimal("-25.00")
        assert not check.apart
        assert not check.warns

    @pytest.mark.usefixtures("seed_periods")
    def test_one_that_stops_short_does_not(self, seed_user):
        """Mar 1 to Mar 5 says nothing of Mar 6, so the $25.00 stands."""
        checking = seed_user["account"]
        _typed(checking, "975.00", _MAR_6)

        _seed_import(checking, lines=self._lines(_MAR_1, _MAR_5))

        check = _check(seed_user)
        assert check.read_through is None
        assert check.apart

    @pytest.mark.usefixtures("seed_periods")
    def test_the_last_day_is_any_files(self, seed_user):
        """One file answers Mar 6, and a second goes on to Mar 18: read through Mar 18."""
        checking = seed_user["account"]
        _typed(checking, "975.00", _MAR_6)
        _seed_import(checking, lines=self._lines(_MAR_1, _MAR_6), file_name="first.csv")
        _seed_import(
            checking, lines=self._lines(date(2026, 3, 7), _MAR_18), file_name="second.csv",
        )

        assert _check(seed_user).read_through == _MAR_18

    @pytest.mark.usefixtures("seed_periods")
    def test_a_balance_typed_after_it_asks_again(self, seed_user):
        """The file is in, and $980.00 is typed for Mar 6 after it: $20.00 less."""
        checking = seed_user["account"]
        _seed_import(checking, lines=self._lines(_MAR_1, _MAR_18))
        db.session.commit()

        cash_anchor_service.apply_anchor_true_up(
            account=checking, new_balance=Decimal("980.00"), observed_on=_MAR_6,
        )

        check = _check(seed_user)
        assert check.read_through is None
        assert check.last.difference == Decimal("-20.00")


class TestAnOldCheck:
    """Older than the days in the owner's settings, 14 unless he says otherwise."""

    @pytest.mark.parametrize(("days", "allowed", "old"), [
        (14, 14, False), (15, 14, True), (3, 2, True), (30, 30, False),
    ])
    def test_the_day_after_the_last_allowed_is_old(self, seed_user, days, allowed, old):
        """Exactly the allowed days ago is not old yet; one more is."""
        settings = seed_user["user"].settings
        settings.anchor_staleness_days = allowed

        assert is_old(_TODAY - timedelta(days=days), settings, _TODAY) is old

    @pytest.mark.parametrize(("day", "old"), [
        (_MAR_6, False), (_MAR_5, True),
    ])
    def test_an_owner_with_no_settings_has_14(self, day, old):
        """Mar 6 is 14 days before Mar 20, and Mar 5 is 15."""
        assert is_old(day, None, _TODAY) is old

    @pytest.mark.usefixtures("seed_periods")
    def test_a_match_grows_old(self, seed_user):
        """$1,000.00 matched on Mar 5, 15 days ago: nothing apart, and a warning."""
        _typed(seed_user["account"], "1000.00", _MAR_5)

        check = _check(seed_user)

        assert check.is_old
        assert check.warns
        assert not check.apart

    @pytest.mark.usefixtures("seed_periods")
    def test_a_file_grows_old_by_its_own_last_day(self, seed_user):
        """It answered a balance for Mar 1 and stops at Mar 5: 15 days ago, so a warning."""
        checking = seed_user["account"]
        _typed(checking, "1000.00", _MAR_1)
        _seed_import(checking, lines=[(_MAR_1, "-5.00"), (_MAR_5, "-9.00")])

        check = _check(seed_user)

        assert check.read_through == _MAR_5
        assert check.warns


class TestWhereThereIsNoCheck:
    """A balance typed there is the balance, or nobody has typed one."""

    @pytest.mark.parametrize("kind", ["Credit Card", "HYSA", "Money Market"])
    @pytest.mark.usefixtures("seed_periods")
    def test_the_accounts_a_typed_balance_sets(self, seed_user, kind):
        """Neither what the bank should show nor a comparison: ``None`` from each."""
        account = create_account_of_type(
            seed_user, db.session, kind, f"{kind} here",
            anchor_balance=Decimal("-100.00"), observed_on=date(2026, 1, 2),
        )

        assert _check(seed_user, account) is None
        assert compared(
            account, BalanceContext.build(seed_user["user"].id), Decimal("-90.00"), _TODAY,
        ) is None

    @pytest.mark.usefixtures("seed_periods")
    def test_one_nobody_has_typed_for(self, seed_user):
        """No balance was ever typed, so there is no check to speak of."""
        account = account_never_asserted(
            seed_user, db.session, opening_equity=Decimal("500.00"),
        )

        assert _check(seed_user, account) is None


def test_a_balance_for_a_past_day_is_held_against_that_day(seed_user, bill, groceries):
    """$1,000.00 typed on Mar 20 for Mar 6, before the bill and the $40.00: they match.

    Against today's 760.00 it would read $240.00 more.
    """
    paid(bill)
    bought(groceries, Decimal("40.00"), _MAR_18)
    db.session.commit()

    then = compared(
        seed_user["account"], BalanceContext.build(seed_user["user"].id),
        Decimal("1000.00"), _MAR_6,
    )

    assert (then.day, then.difference, then.agrees) == (_MAR_6, _ZERO, True)

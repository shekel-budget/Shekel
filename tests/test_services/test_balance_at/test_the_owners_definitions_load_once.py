"""The estimate loads the owner's definitions once and walks them at once (card step#4524).

Past the last saved paycheck an account's balance follows the recurring
definitions on it.  Each account loaded its own and asked of each alone which
occurrences a saved row answers, so a page ran statements in proportion to
the owner's definitions and accounts (finding#4525).  The read pass now
holds one load and one walk for the owner
(:mod:`app.services.balance_at._owner_definitions`, ruling#4626), and
these cases pin what that delivers and what it must not change:

* the estimate runs the same statements for two of each kind of definition as
  for eight, over one account and over two;
* a second account in the pass loads no definition and asks no claim;
* accounts that share no definition load what pricing theirs reads once
  between them, the owner's load asking the amount model for every
  definition at once (ruling#4826);
* a definition that cannot be priced refuses only a read of an account it is
  on, though every read walks it;
* another owner's definitions are never loaded, the owner filter being the
  one thing that keeps them out now that no account's filter does.

**The schedule every case reads**, the ``seed_periods`` fixture: ten saved
biweekly paychecks from 2026-01-02, so the saved horizon is 2026-05-21, and
the projected paydays 05-22, 06-05 and 06-19 through :data:`_LAST_DAY`.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.exceptions import AmountUnresolvable
from app.extensions import db
from app.models.account import Account
from app.services.balance_at import BalanceContext, cash_daily_balance_series
from app.services.balance_at._owner_definitions import (
    owed_past_the_schedule,
    owner_definitions,
)
from tests._test_helpers import (
    capture_sql_statements,
    create_savings_account,
    make_expense_template,
    make_transfer_template,
)

_AS_OF = date(2026, 3, 1)

_LAST_DAY = date(2026, 6, 30)

# The projected paydays through _LAST_DAY: the last saved one, 05-08, + 14
# days is 05-22, then 06-05 and 06-19.
_PROJECTED_PAYDAYS = [date(2026, 5, 22), date(2026, 6, 5), date(2026, 6, 19)]


def _add_definitions(seed_user, savings, first, count):
    """Add *count* $10.00 bills and *count* $20.00 transfers to *savings*, every payday.

    Names are numbered from *first*, so a second call does not repeat one.
    Committed, so a read loads each afresh.
    """
    for number in range(first, first + count):
        make_expense_template(
            db.session, seed_user, amount="10.00", name=f"Bill {number}",
        )
        transfer = make_transfer_template(
            db.session, seed_user, savings, amount="20.00",
        )
        # The builder names every transfer "To Savings", which is unique per
        # owner, so each is renamed before the next is flushed.
        transfer.name = f"To Savings {number}"
        db.session.flush()
    db.session.commit()


def _moves(account, ctx):
    """Return ``{day: change from the day before}`` past the horizon through _LAST_DAY."""
    series = cash_daily_balance_series(
        account, ctx, _AS_OF + timedelta(days=1), _LAST_DAY,
    )
    days = list(series)
    return {
        today: series[today] - series[yesterday]
        for yesterday, today in zip(days, days[1:])
        if series[today] != series[yesterday]
    }


def _read(account_ids):
    """Read each account past the horizon on one fresh pass, as a request would.

    Every row the session holds is expired first, so nothing an earlier read
    loaded is free to this one; the accounts themselves are then loaded, as a
    page loads the accounts it lists.

    Returns:
        ``(each account's moves, the statements the reads ran)``.
    """
    db.session.expire_all()
    accounts = [
        db.session.query(Account).filter_by(id=account_id).one()
        for account_id in account_ids
    ]
    ctx = BalanceContext.build(accounts[0].user_id, _AS_OF)
    ctx.calendar()
    moves, statements = capture_sql_statements(
        lambda: [_moves(account, ctx) for account in accounts],
    )
    return moves, [statement for statement, _parameters in statements]


def _reads_of(table, statements):
    """Return how many of *statements* select from ``budget.<table>`` first."""
    return sum(f"\nFROM budget.{table} " in statement for statement in statements)


class TestTheStatementsDoNotGrowWithTheDefinitions:
    """Two of each kind of definition and eight of each: the same statements."""

    @pytest.mark.parametrize("both_accounts", [False, True])
    @pytest.mark.usefixtures("seed_periods")
    def test_two_of_each_and_eight_of_each_run_the_same_statements(self, seed_user, both_accounts):
        """Checking alone, then checking and savings on one pass.

        Each payday checking loses $10.00 a bill and $20.00 a transfer, and
        savings gains $20.00 a transfer.  With two of each that is -$60.00
        and +$40.00; with eight of each -$240.00 and +$160.00, on each of the
        three projected paydays and no other day.
        """
        savings_id = create_savings_account(
            seed_user, db.session, "Savings", Decimal("0.00"),
        ).id
        account_ids = [seed_user["account"].id]
        if both_accounts:
            account_ids.append(savings_id)
        savings = db.session.get(Account, savings_id)
        _add_definitions(seed_user, savings, 0, 2)
        few_moves, few = _read(account_ids)
        _add_definitions(seed_user, savings, 2, 6)

        many_moves, many = _read(account_ids)

        assert few_moves == [
            dict.fromkeys(_PROJECTED_PAYDAYS, change)
            for change in (Decimal("-60.00"), Decimal("40.00"))
        ][:len(account_ids)]
        assert many_moves == [
            dict.fromkeys(_PROJECTED_PAYDAYS, change)
            for change in (Decimal("-240.00"), Decimal("160.00"))
        ][:len(account_ids)]
        assert len(many) == len(few), "\n\n".join(many)

    @pytest.mark.usefixtures("seed_periods")
    def test_a_second_account_loads_no_definition_and_asks_no_claim(self, seed_user):
        """Two reads of each kind of definition and one claim read of each table.

        Read checking alone, then checking and savings: the definitions are
        read twice either way, by the owner's load and by the amount model's
        one load of what pricing them reads (ruling#4826), and the
        claims once.  A claim read names its occurrences through ``unnest``
        as ``definition_id``, which no other statement does.

        This case alone cannot see a second account's pricing load: savings'
        definitions are the transfers checking's read already loaded.
        :meth:`test_accounts_that_share_no_definition_load_their_inputs_once`
        is the case that can.
        """
        savings = create_savings_account(
            seed_user, db.session, "Savings", Decimal("0.00"),
        )
        savings_id = savings.id
        _add_definitions(seed_user, savings, 0, 3)
        for account_ids in (
            [seed_user["account"].id], [seed_user["account"].id, savings_id],
        ):
            _moves_read, statements = _read(account_ids)

            assert _reads_of("transaction_templates", statements) == 2
            assert _reads_of("transfer_templates", statements) == 2
            assert sum(
                "definition_id" in statement for statement in statements
            ) == 2

    @pytest.mark.usefixtures("seed_periods")
    def test_accounts_that_share_no_definition_load_their_inputs_once(self, seed_user):
        """Two savings accounts, each with its own bill and transfer: no read grows.

        Neither account's definitions are the other's, so pricing the first
        loads nothing the second needs.  The owner's load asks the amount
        model to load what pricing every definition reads, at once
        (ruling#4826), so each table is read twice, by that load and by the
        owner's load itself, whether the pass reads the first account alone
        or both.  Were each account's pricing to load its own inputs, the
        second account would read each table once more.

        Each payday the first gains $20.00 - $5.00 = +$15.00, and the second
        $30.00 - $7.00 = +$23.00.
        """
        accounts = [
            create_savings_account(
                seed_user, db.session, f"Savings {letter}", Decimal("0.00"),
            )
            for letter in ("A", "B")
        ]
        for account, letter, fee, saved in zip(
            accounts, ("A", "B"), ("5.00", "7.00"), ("20.00", "30.00"),
            strict=True,
        ):
            make_expense_template(
                db.session, seed_user, amount=fee, name=f"Fee {letter}",
                account=account,
            )
            transfer = make_transfer_template(
                db.session, seed_user, account, amount=saved,
            )
            # The builder names every transfer "To Savings", unique per owner.
            transfer.name = f"To Savings {letter}"
            db.session.flush()
        account_ids = [account.id for account in accounts]
        db.session.commit()

        for count in (1, 2):
            moves, statements = _read(account_ids[:count])

            assert moves == [
                dict.fromkeys(_PROJECTED_PAYDAYS, change)
                for change in (Decimal("15.00"), Decimal("23.00"))
            ][:count]
            assert _reads_of("transaction_templates", statements) == 2
            assert _reads_of("transfer_templates", statements) == 2


class TestTheWalkIsTheOwnersAndThePriceIsTheReaders:
    """Every read walks every definition; only a read that reaches one prices it."""

    @pytest.mark.usefixtures("seed_periods")
    def test_a_definition_with_no_price_refuses_only_its_own_accounts_read(self, seed_user):
        """A bill with an empty price series refuses checking's read and not savings'.

        The series is emptied behind the price door, which no page does.  The
        bill's written row would refuse, and so does checking past the
        horizon.  Savings' read walks the bill too and
        reaches only the transfer: +$20.00 on each projected payday.
        """
        savings = create_savings_account(
            seed_user, db.session, "Savings", Decimal("0.00"),
        )
        make_transfer_template(db.session, seed_user, savings, amount="20.00")
        unpriced = make_expense_template(db.session, seed_user, name="Unpriced")
        for version in list(unpriced.amount_versions):
            db.session.delete(version)
        db.session.commit()
        ctx = BalanceContext.build(seed_user["user"].id, _AS_OF)

        assert _moves(savings, ctx) == dict.fromkeys(
            _PROJECTED_PAYDAYS, Decimal("20.00"),
        )
        assert [
            unwritten.days.occurrence for unwritten in owed_past_the_schedule(
                unpriced, ctx, through=_LAST_DAY,
            )
        ] == _PROJECTED_PAYDAYS
        with pytest.raises(AmountUnresolvable):
            _moves(seed_user["account"], ctx)

    @pytest.mark.usefixtures("seed_periods")
    def test_a_farther_ask_walks_on_and_a_nearer_one_is_cut_at_its_day(self, seed_user):
        """Through 06-10, then through 06-30, then through 05-30.

        The paydays by each day: 05-22 and 06-05; then 06-19 as well; then
        05-22 alone, read off the longer walk the pass still holds.
        """
        rent = make_expense_template(db.session, seed_user, name="Rent")
        db.session.commit()
        ctx = BalanceContext.build(seed_user["user"].id, _AS_OF)

        def owed(through):
            """Return Rent's occurrence dates through *through*, and the day walked to."""
            return (
                [
                    unwritten.days.occurrence for unwritten in
                    owed_past_the_schedule(rent, ctx, through=through)
                ],
                owner_definitions(ctx).through,
            )

        assert owed(date(2026, 6, 10)) == (
            _PROJECTED_PAYDAYS[:2], date(2026, 6, 10),
        )
        assert owed(_LAST_DAY) == (_PROJECTED_PAYDAYS, _LAST_DAY)
        assert owed(date(2026, 5, 30)) == (_PROJECTED_PAYDAYS[:1], _LAST_DAY)


class TestTheLoadIsTheOwnersAlone:
    """The owner-wide load holds the pass's owner's definitions and no one else's."""

    @pytest.mark.usefixtures("seed_periods", "seed_second_periods")
    def test_another_owners_bill_and_transfer_are_never_loaded(self, seed_user, seed_second_user):
        """Owner 2's bill and transfer stay out of owner 1's load and figures.

        Before the load was the owner's, each account loaded the definitions
        on it, already its owner's; now the owner filter alone keeps another
        owner's out.  Both owners hold a recurring bill and a recurring
        transfer to a savings account.  Owner 1's load holds only owner 1's
        two, and owner 1's figures are owner 1's alone: each projected payday
        checking loses $10.00 (the bill) + $20.00 (the transfer) = $30.00 and
        savings gains $20.00.  Owner 2's $99.00 and $77.00 move nothing here.
        """
        savings = create_savings_account(
            seed_user, db.session, "Savings", Decimal("0.00"),
        )
        bill = make_expense_template(
            db.session, seed_user, amount="10.00", name="Bill",
        )
        transfer = make_transfer_template(
            db.session, seed_user, savings, amount="20.00",
        )
        their_savings = create_savings_account(
            seed_second_user, db.session, "Savings", Decimal("0.00"),
        )
        make_expense_template(
            db.session, seed_second_user, amount="99.00", name="Bill",
        )
        make_transfer_template(
            db.session, seed_second_user, their_savings, amount="77.00",
        )
        db.session.commit()
        ctx = BalanceContext.build(seed_user["user"].id, _AS_OF)

        held = owner_definitions(ctx)

        assert [template.id for template in held.transactions] == [bill.id]
        assert [template.id for template in held.transfers] == [transfer.id]
        assert _moves(seed_user["account"], ctx) == dict.fromkeys(
            _PROJECTED_PAYDAYS, Decimal("-30.00"),
        )
        assert _moves(savings, ctx) == dict.fromkeys(
            _PROJECTED_PAYDAYS, Decimal("20.00"),
        )

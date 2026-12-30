"""The seam's one definition walk (plan step C9, task#3939).

:func:`app.services.balance_at._definition_walk.unwritten_occurrences_each` is
what a generate pass would write for each recurring definition and has not: each
occurrence placed on the paycheck its row would live in, less any a row of the
definition answers in any state, each dated as its row would be.  The loan's
estimated tier walks every paycheck, saved or projected (ruling R-R64), and
the cash tier walks projected paychecks only (ruling#3932).  The loan's
figures are graded by the loan suite (``test_loan_plan_sums_definitions.py``
and its siblings), which this extraction must leave green; this file grades
what the walk now does that it did not: a TRANSACTION template, the
projected-only walk, and (card step#4524) a batch of definitions walked at
once, each answered as if it were walked alone.  A case about one
definition walks it as a batch of one.

**The schedule every case reads**, the ``seed_periods`` fixture: ten saved
biweekly paychecks from 2026-01-02 (01-02, 01-16, 01-30, 02-13, 02-27, 03-13,
03-27, 04-10, 04-24, 05-08), so the saved horizon is 2026-05-21.  The projected
paydays continue at the same cadence: 05-22, 06-05 and 06-19 before
:data:`_THROUGH`.  The checking account's books open in 2024 and a savings
account made here opens on 2026-01-01, the day before the first payday
(measured), so the books floor drops no occurrence here.
"""

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services import transaction_service
from app.services._template_rows import row_selector_for
from app.services.balance_at import BalanceContext
from app.services.balance_at._definition_walk import (
    WalkedPaychecks,
    unwritten_occurrences_each,
)
from tests._test_helpers import (
    bare_expense_template,
    capture_sql_statements,
    create_loan_with_a_late_opening_record,
    create_savings_account,
    generate_row_of,
    generate_transfer_of,
    make_cadence_rule,
    make_expense_template,
    make_transfer_template,
)
from tests.oracles.recurrence_baseline import MONTHLY

# The last day every walk here covers: past the horizon by the three projected
# paydays 05-22, 06-05 and 06-19.
_THROUGH = date(2026, 6, 30)

# The ten saved paydays, 2026-01-02 + 14 days each.
_SAVED_PAYDAYS = [date(2026, 1, 2) + timedelta(days=14 * n) for n in range(10)]

# The projected paydays through _THROUGH: 05-08 + 14 = 05-22, then 06-05, 06-19.
_PROJECTED_PAYDAYS = [date(2026, 5, 22), date(2026, 6, 5), date(2026, 6, 19)]

# The read pass's as-of.  The walk takes no bound from it: an occurrence before
# it is "not generated yet" for the loan (ruling R-R64), so 03-01 sits inside
# the saved schedule to show both halves are walked regardless.
_AS_OF = date(2026, 3, 1)


def _occurrences(template, paychecks):
    """Return the occurrence dates *template*'s walk names through _THROUGH."""
    ctx = BalanceContext.build(template.user_id, _AS_OF)
    return [
        unwritten.days.occurrence
        for unwritten in unwritten_occurrences_each(
            [template], ctx, through=_THROUGH, paychecks=paychecks,
        )[0]
    ]


class TestWhichPaychecksTheWalkPlacesOn:
    """The caller states which paychecks it walks."""

    @pytest.mark.usefixtures("seed_periods")
    def test_the_loan_walks_every_paycheck_and_the_cash_tier_only_projected_ones(self, seed_user):
        """An every-paycheck bill with no rows, walked both ways.

        Hand count: the rule fires on every payday from the opening one, and
        no row answers any of them.  Every paycheck, saved or projected, is the
        ten saved paydays and the three projected ones, thirteen in all.
        Projected paychecks alone are the last three, 05-22, 06-05 and 06-19:
        nothing on or before the horizon (2026-05-21).
        """
        template = make_expense_template(db.session, seed_user, amount="100.00")
        db.session.commit()

        assert _occurrences(template, WalkedPaychecks.SAVED_OR_PROJECTED) == (
            _SAVED_PAYDAYS + _PROJECTED_PAYDAYS
        )
        assert _occurrences(template, WalkedPaychecks.PROJECTED) == _PROJECTED_PAYDAYS

    @pytest.mark.usefixtures("seed_periods")
    def test_each_occurrence_is_dated_as_its_row_would_be(self, seed_user):
        """A monthly bill on the 15th is due on the 15th, in the paycheck holding it.

        A calendar cadence funded by the paycheck containing it is due on the
        occurrence itself (ruling R-R94), not on the payday.  Hand count
        through 2026-06-30: the 15th of each month January through June, six in all, of
        which only 06-15 falls past the horizon, in the projected paycheck
        06-05 .. 06-18.  So the projected walk names one occurrence, due
        2026-06-15, on the paycheck that opens 2026-06-05.  A walk that dated
        the row on its payday would read 06-05.
        """
        template = bare_expense_template(db.session, seed_user, name="Gym")
        make_cadence_rule(template, MONTHLY, fires_on_day=15)
        db.session.commit()
        ctx = BalanceContext.build(seed_user["user"].id, _AS_OF)

        every = unwritten_occurrences_each(
            [template], ctx,
            through=_THROUGH, paychecks=WalkedPaychecks.SAVED_OR_PROJECTED,
        )[0]
        projected = unwritten_occurrences_each(
            [template], ctx, through=_THROUGH, paychecks=WalkedPaychecks.PROJECTED,
        )[0]

        assert [unwritten.days.due_date for unwritten in every] == [
            date(2026, month, 15) for month in range(1, 7)
        ]
        assert [
            (unwritten.days.due_date, period.start_date, period.is_projected)
            for unwritten in projected for period in unwritten.paychecks
        ] == [(date(2026, 6, 15), date(2026, 6, 5), True)] * 2


def _a_bill_with_a_month_deleted(seed_user, period):
    """A $100.00 bill every paycheck, its row in *period* deleted by its owner."""
    template = make_expense_template(db.session, seed_user, amount="100.00")
    row = generate_row_of(template, period)
    db.session.commit()
    transaction_service.delete_transaction(row, seed_user["user"].id)
    db.session.commit()
    return template


class TestARowOfTheDefinitionAnswersItsOccurrence:
    """Every state of a row answers its occurrence, in the definition's own table."""

    def test_a_transaction_templates_rows_answer_in_the_transactions_table(
        self, seed_user, seed_periods,
    ):
        """A deleted month and a live row each take their occurrence out of the walk.

        The every-paycheck bill's row in period 3 (payday 02-13) is generated
        and then DELETED through the delete door, and its row in period 5
        (03-13) is generated and left.  The deleted month is a record on the bill (step#5217),
        which an estimate must not plan again any more than a pass.  Hand count: the thirteen
        paydays less 02-13 and 03-13 is eleven.  A walk that asked the
        transfers table for a transaction template's rows would not find the live one
        and read twelve.
        """
        template = _a_bill_with_a_month_deleted(seed_user, seed_periods[3])
        generate_row_of(template, seed_periods[5])
        db.session.commit()

        expected = [
            payday for payday in _SAVED_PAYDAYS + _PROJECTED_PAYDAYS
            if payday not in (date(2026, 2, 13), date(2026, 3, 13))
        ]
        assert _occurrences(template, WalkedPaychecks.SAVED_OR_PROJECTED) == expected

    def test_a_transfer_templates_rows_answer_in_the_transfers_table(
        self, seed_user, seed_periods,
    ):
        """A generated transfer takes its occurrence out of the walk.

        The every-paycheck transfer to savings has its row in period 2 (payday
        01-30).  Hand count: every paycheck is the thirteen paydays less 01-30,
        twelve; projected paychecks alone are still the three, since no row
        can answer a paycheck the saved schedule does not hold.
        """
        savings = create_savings_account(
            seed_user, db.session, "Savings", Decimal("0.00"),
        )
        template = make_transfer_template(db.session, seed_user, savings)
        generate_transfer_of(template, seed_periods[2])
        db.session.commit()

        assert _occurrences(template, WalkedPaychecks.SAVED_OR_PROJECTED) == [
            payday for payday in _SAVED_PAYDAYS + _PROJECTED_PAYDAYS
            if payday != date(2026, 1, 30)
        ]
        assert _occurrences(template, WalkedPaychecks.PROJECTED) == _PROJECTED_PAYDAYS


class TestABatchOfDefinitions:
    """Many definitions walked at once, each answered as if it were walked alone."""

    @pytest.mark.parametrize("paychecks", list(WalkedPaychecks))
    def test_each_definition_keeps_its_own_cadence_rows_and_books(
        self, seed_user, seed_periods, paychecks,
    ):
        """Rent, Gym, a savings transfer and a loan payment in one batch.

        Hand count over the thirteen paydays (ten saved, three projected),
        each definition by what is its own:

        * Rent, every paycheck, its 02-13 month deleted: twelve saved and
          projected paydays, 02-13 not among them.
        * Gym, monthly on the 15th, no rows: 01-15 .. 06-15, six, of which
          only 06-15 is past the horizon (2026-05-21).
        * Top up Savings, every paycheck, its 01-30 transfer written: twelve,
          01-30 not among them.
        * The payment into a loan that began 2026-03-20: the paydays after
          that day, 03-27 .. 05-08 and the three projected.  The loan's
          opening RECORD says 2026-05-30, which would keep 06-05 and 06-19
          alone, and no other definition's accounts start later than
          2026-01-01, so a batch that shared one floor would move the others.

        Rent's and the transfer's answered paychecks differ, so a batch that
        read one definition's claims for another would misplace either.  The
        projected walk keeps each list's days past the horizon.
        """
        rent = _a_bill_with_a_month_deleted(seed_user, seed_periods[3])
        gym = bare_expense_template(db.session, seed_user, name="Gym")
        make_cadence_rule(gym, MONTHLY, fires_on_day=15)
        savings = create_savings_account(
            seed_user, db.session, "Savings", Decimal("0.00"),
        )
        to_savings = make_transfer_template(db.session, seed_user, savings)
        generate_transfer_of(to_savings, seed_periods[2])
        loan = create_loan_with_a_late_opening_record(
            seed_user, db.session, principal=Decimal("5000.00"),
            originated=date(2026, 3, 20), recorded=date(2026, 5, 30),
        )
        to_savings.name = "Top up Savings"
        payment = make_transfer_template(db.session, seed_user, loan)
        db.session.commit()
        every_payday = _SAVED_PAYDAYS + _PROJECTED_PAYDAYS
        expected = [
            [day for day in every_payday if day != date(2026, 2, 13)],
            [date(2026, month, 15) for month in range(1, 7)],
            [day for day in every_payday if day != date(2026, 1, 30)],
            [day for day in every_payday if day > date(2026, 3, 20)],
        ]
        if paychecks is WalkedPaychecks.PROJECTED:
            expected = [
                [day for day in days if day >= _PROJECTED_PAYDAYS[0]]
                for days in expected
            ]
        definitions = [rent, gym, to_savings, payment]

        walked = unwritten_occurrences_each(
            definitions, BalanceContext.build(seed_user["user"].id, _AS_OF),
            through=_THROUGH, paychecks=paychecks,
        )

        assert [
            [unwritten.days.occurrence for unwritten in occurrences]
            for occurrences in walked
        ] == expected
        assert [
            {unwritten.key.definition_id for unwritten in occurrences}
            for occurrences in walked
        ] == [{definition.id} for definition in definitions]
        # The same records, paycheck and due date included, as each
        # definition walked alone on a pass of its own.
        assert walked == [
            unwritten_occurrences_each(
                [definition],
                BalanceContext.build(seed_user["user"].id, _AS_OF),
                through=_THROUGH, paychecks=paychecks,
            )[0]
            for definition in definitions
        ]

    @staticmethod
    def _statements_for(seed_user, first, count):
        """Add *count* bills and *count* transfers, each into a savings account of its own.

        Then walk every definition the owner has in one batch, each read
        fresh first, as a page's own load leaves it.  Names are numbered from
        *first*, so a second call does not repeat one.

        Returns:
            The SQL statements the walk ran.
        """
        for number in range(first, first + count):
            make_expense_template(
                db.session, seed_user, amount="10.00", name=f"Bill {number}",
            )
            transfer = make_transfer_template(
                db.session, seed_user, create_savings_account(
                    seed_user, db.session, f"Savings {number}", Decimal("0.00"),
                ),
            )
            transfer.name = f"To Savings {number}"
        db.session.commit()
        user_id = seed_user["user"].id
        db.session.expire_all()
        definitions = [
            *db.session.query(TransactionTemplate).filter_by(user_id=user_id),
            *db.session.query(TransferTemplate).filter_by(user_id=user_id),
        ]
        ctx = BalanceContext.build(user_id, _AS_OF)
        ctx.calendar()

        walked, statements = capture_sql_statements(
            lambda: unwritten_occurrences_each(
                definitions, ctx,
                through=_THROUGH, paychecks=WalkedPaychecks.PROJECTED,
            ),
        )

        assert [
            [unwritten.days.occurrence for unwritten in occurrences]
            for occurrences in walked
        ] == [_PROJECTED_PAYDAYS] * len(definitions)
        return [statement for statement, _parameters in statements]

    @pytest.mark.usefixtures("seed_periods")
    def test_the_walk_reads_the_openings_once_and_each_table_once(self, seed_user):
        """Three statements for two definitions of each kind, and three for eight.

        The opening records of every account the batch moves money in, the
        bills' rows and the transfers' rows: one statement each.  The
        accounts are loaded with the definitions, and none of them is a loan,
        so neither is read again.  Walked one at a time, eight bills and
        eight transfers into eight accounts are sixteen claim reads and nine
        openings.
        """
        assert len(self._statements_for(seed_user, 0, 2)) == 3
        statements = self._statements_for(seed_user, 2, 6)

        assert len(statements) == 3, statements
        for table in ("account_openings", "transactions", "transfers"):
            assert sum(
                f"FROM budget.{table} " in statement for statement in statements
            ) == 1, table

    @pytest.mark.usefixtures("seed_periods")
    def test_one_definition_named_twice_is_refused(self, seed_user):
        """A batch answers each definition once, and says which was repeated."""
        rent = make_expense_template(db.session, seed_user, name="Rent")
        db.session.commit()

        with pytest.raises(ValueError, match=f"template {rent.id} was asked about twice"):
            unwritten_occurrences_each(
                [rent, rent],
                BalanceContext.build(seed_user["user"].id, _AS_OF),
                through=_THROUGH, paychecks=WalkedPaychecks.PROJECTED,
            )


class TestTheTableIsClosed:
    """A value of neither kind is refused rather than given a table."""

    def test_a_value_that_is_no_definition_is_refused(self):
        """Neither table is guessed for an object that is not a template.

        Answering with either would query the wrong rows silently, and a row
        the claim check cannot see is an occurrence generated twice.
        """
        with pytest.raises(
            TypeError, match="SimpleNamespace is not a recurring definition",
        ):
            row_selector_for(SimpleNamespace(id=1), scenario_id=1)

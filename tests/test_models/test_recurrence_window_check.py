"""
Shekel Budget App -- a closing date never preceded the first occurrence (recurrence:R7d-g)

One fact there was on ``budget.recurrence_rules`` (finding **D35**, ruling **R-R80**,
migration ``bf50951a3599``)::

    ck_recurrence_rules_valid_window
        end_date IS NULL OR end_date >= starts_on

**It stood until step#5218**, whose migration ``b3e7d14a9c52`` keeps every set of dates a
schedule has had in a table of their own, so the two columns are no longer in one row.
The write door refuses the pair before it writes, as it did in front of the CHECK
(``EmptyAuthoredWindowError``, graded by ``test_recurrence_authoring``).  What is graded
here is the MIGRATION, which every database older than it still passes through.

Drafted for plan step R7c-b and HELD BACK on a developer ruling (2026-08-15)
because the two columns then held two KINDS of fact -- what an owner authors,
and the derived payoff ten chokepoints wrote for a loan payment, where a loan
cleared before its first installment inverts the pair honestly.  R7d-g deleted
the writers, so every stored pair was an owner's word.

Driven over this test's private clone: its ``upgrade``
NULLs exactly the rows ruling **R-R80** names -- the standing payment of a
configured loan and an ARCHIVED transfer into one -- and leaves a second
active transfer's owner-authored stop and a count bound alone; its
``downgrade`` drops the CHECK and restores nothing.  The refusal the upgrade
makes on a row step 1 does not clear is FIRED here rather than left as the
one path a green suite never runs: a second transfer's inverted pair (planted
with the CHECK down) fails the ``ALTER TABLE`` whole and the rollback takes
step 1's NULLs back with it.
"""
from datetime import date
from decimal import Decimal
from unittest.mock import patch

import pytest
import sqlalchemy
from alembic import op
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

from app.extensions import db
from app.models.transfer_template import TransferTemplate
from app.services.balance_at import BalanceContext, is_standing_loan_payment
from app.utils.dates import display_today
from tests._test_helpers import (
    create_loan_account,
    load_migration_module,
    LoanSpec,
    make_cadence_rule,
    make_loan_payment_template,
    put_the_terms_back_on_the_rule,
    state_template_price,
    with_the_archive_flag_back,
)
from tests.oracles.recurrence_baseline import MONTHLY

_CONSTRAINT = "ck_recurrence_rules_valid_window"
_MIGRATION = load_migration_module(
    "bf50951a3599_the_closing_bound_is_the_owners_word.py",
)


def _constraint_is_bound():
    """Return whether the CHECK exists on ``budget.recurrence_rules`` right now."""
    return bool(db.session.execute(sqlalchemy.text(
        "SELECT EXISTS ("
        "  SELECT 1 FROM pg_constraint c"
        "  JOIN pg_class t ON t.oid = c.conrelid"
        "  JOIN pg_namespace n ON n.oid = t.relnamespace"
        "  WHERE n.nspname = 'budget' AND t.relname = 'recurrence_rules'"
        "    AND c.contype = 'c' AND c.conname = :name"
        ")"
    ), {"name": _CONSTRAINT}).scalar())


def _run(step):
    """Drive one of the migration's steps over this test's own connection.

    The idiom ``test_template_row_needs_due_date`` established: Alembic's
    ``op`` proxy needs an operations context, and ``op.get_bind`` is patched so
    a step that asks for the bind gets the session's connection rather than a
    second one.  The caller commits or rolls back.
    """
    connection = db.session.connection()
    ctx = MigrationContext.configure(connection=connection)
    with Operations.context(ctx):
        with patch.object(op, "get_bind", return_value=connection):
            step()


def _set_columns(rule_id, **columns):
    """Set closing-bound columns on a rule by id with one UPDATE, and commit."""
    db.session.execute(sqlalchemy.text(
        "UPDATE budget.recurrence_rules SET "
        + ", ".join(f"{name} = :{name}" for name in columns) + " WHERE id = :rule_id"
    ), {**columns, "rule_id": rule_id})
    db.session.commit()


def _end_of(rule_id):
    """``(end_date, max_occurrences)`` as the rule stores them."""
    return tuple(db.session.execute(sqlalchemy.text(
        "SELECT end_date, max_occurrences FROM budget.recurrence_rules WHERE id = :rule_id"
    ), {"rule_id": rule_id}).one())


def _below_the_revision():
    """Step down to where the revision's own ``downgrade`` leaves the table: no CHECK.

    ``b3e7d14a9c52`` (step#5218) goes first: it dropped the CHECK for good and moved
    ``starts_on``, one of the two columns it compared, off the rule.  Every definition a
    case needs is made before this, since no rule is read through the app after it.
    """
    put_the_terms_back_on_the_rule(db.session)
    assert _constraint_is_bound()
    _run(_MIGRATION.downgrade)
    db.session.commit()
    assert not _constraint_is_bound()


def _loan_with_three_definitions(seed_user):
    """Return ``(standing, second, archived)``: three recurring transfers into one loan.

    The R-R80 predicate's three classes on one loan, each holding a stored
    stop the CHECK admits: the STANDING payment (oldest active; the sync
    wrote its column), a SECOND active transfer (its owner's word), and an
    ARCHIVED one (a former payment whose column the sync wrote while it was
    active).  Built bare enough that the names are unique per owner.
    """
    loan = create_loan_account(
        seed_user, db.session,
        LoanSpec(
            name="Predicate Loan", principal=Decimal("12000.00"), rate=Decimal("0.05000"), term=24,
            origination_date=date(2026, 1, 1),
        ),
    )
    standing = make_loan_payment_template(db.session, seed_user, loan)
    standing.name = "Standing payment"
    db.session.flush()
    second = TransferTemplate(
        user_id=seed_user["user"].id,
        newest_from_account_id=seed_user["account"].id,
        newest_to_account_id=loan.id,
        name="Second transfer",
    )
    archived = TransferTemplate(
        user_id=seed_user["user"].id,
        newest_from_account_id=seed_user["account"].id,
        newest_to_account_id=loan.id,
        name="Archived payment",
        archived_on=display_today(),
    )
    db.session.add_all([second, archived])
    db.session.flush()
    state_template_price(second, Decimal("50.00"))
    state_template_price(archived, Decimal("500.00"))
    make_cadence_rule(second, MONTHLY, fires_on_day=1)
    make_cadence_rule(archived, MONTHLY, fires_on_day=1)
    db.session.commit()
    return standing, second, archived


class TestTheMigrationRoundTrips:
    """``bf50951a3599``'s two steps, driven over this test's own clone."""

    @pytest.mark.usefixtures("seed_periods")
    def test_the_upgrade_nulls_the_ruled_set_and_binds_and_the_downgrade_drops_only_the_check(
        self, app, seed_user,
    ):
        """Down, plant one row per R-R80 class, up, and grade what each holds.

        The standing payment's and the archived transfer's stops go; the
        second transfer's owner-authored stop and a count bound stay.  The
        predicate is graded on the ROWS rather than on the rowcount alone:
        a mutation widening it to every transfer into a loan erases the
        second's stop, one narrowing it to active rows leaves the archived
        cache, and each reads red here.
        """
        with app.app_context():
            standing, second, archived = _loan_with_three_definitions(seed_user)
            assert is_standing_loan_payment(
                standing, BalanceContext.build(seed_user["user"].id),
            ), "precondition: the standing payment is the one the sync wrote for"
            # A second loan whose standing payment carries a COUNT: not a
            # cache (the writers never wrote one), so it stays.
            counted_loan = create_loan_account(
                seed_user, db.session,
                LoanSpec(
                    name="Counted Loan", principal=Decimal("6000.00"), rate=Decimal("0.05000"),
                    term=12, origination_date=date(2026, 1, 1),
                ),
            )
            counted = make_loan_payment_template(
                db.session, seed_user, counted_loan,
            )
            counted.name = "Counted payment"
            db.session.commit()
            standing_id, second_id, archived_id, counted_id = (
                template.recurrence_rule.id
                for template in (standing, second, archived, counted)
            )
            _below_the_revision()
            _set_columns(standing_id, end_date=date(2028, 1, 1))
            _set_columns(second_id, end_date=date(2027, 6, 1))
            _set_columns(archived_id, end_date=date(2027, 9, 1))
            _set_columns(counted_id, max_occurrences=6)

            _run(with_the_archive_flag_back(_MIGRATION.upgrade))
            db.session.commit()

            assert _constraint_is_bound()
            assert _end_of(standing_id) == (None, None), (
                "the standing payment's cache survived the migration"
            )
            assert _end_of(archived_id) == (None, None), (
                "the archived transfer's cache survived the migration"
            )
            assert _end_of(second_id) == (date(2027, 6, 1), None), (
                "a second transfer's owner-authored stop was erased"
            )
            assert _end_of(counted_id) == (None, 6)

            _run(_MIGRATION.downgrade)
            db.session.commit()
            assert not _constraint_is_bound()
            assert _end_of(standing_id) == (None, None), (
                "the downgrade restored a cache it cannot know"
            )
            assert _end_of(second_id) == (date(2027, 6, 1), None)

            _run(with_the_archive_flag_back(_MIGRATION.upgrade))
            db.session.commit()
            assert _constraint_is_bound()

    @pytest.mark.usefixtures("seed_periods")
    def test_the_upgrade_refuses_a_pair_its_first_step_does_not_clear(self, app, seed_user):
        """A second transfer's inverted pair fails the ALTER TABLE whole.

        Planted with the CHECK down, on the one class step 1 leaves alone.
        The upgrade's UPDATE runs first and NULLs the standing payment's
        stop; the ALTER TABLE then refuses, and the rollback must take that
        NULL back with it -- a half-applied migration would be the standing
        payment's cache gone with no CHECK to show for it.
        """
        with app.app_context():
            standing, second, _archived = _loan_with_three_definitions(seed_user)
            standing_id, second_id = standing.recurrence_rule.id, second.recurrence_rule.id
            before_its_start = second.recurrence_rule.newest.starts_on - date.resolution
            _below_the_revision()
            _set_columns(standing_id, end_date=date(2028, 1, 1))
            _set_columns(second_id, end_date=before_its_start)

            with pytest.raises(sqlalchemy.exc.IntegrityError) as exc:
                _run(with_the_archive_flag_back(_MIGRATION.upgrade))
            assert _CONSTRAINT in str(exc.value)
            db.session.rollback()
            assert not _constraint_is_bound(), (
                "a refused upgrade must leave the constraint unbound"
            )
            assert _end_of(standing_id) == (date(2028, 1, 1), None), (
                "a refused upgrade must take its first step's NULLs back"
            )

            # Repair the planted pair the way the owner would, and the
            # upgrade binds.
            _set_columns(second_id, end_date=None)
            _run(with_the_archive_flag_back(_MIGRATION.upgrade))
            db.session.commit()
            assert _constraint_is_bound()

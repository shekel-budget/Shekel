"""What the card payments' tests plant, run and read.

**A payment is planted as the two banks record it** (:class:`Statements`):
the card's statement (an import of ``capital_one_card_ofx``) shows money
arriving under Capital One's own name for a payment, and checking's (an import
of ``secu_checking_csv``) shows the same figure leaving, filed under SECU's own
category for a line that paid another account the owner holds.  The lines are
built through the ORM by the statement builders
(``tests.test_services.test_statement_match._builders``), as an import records
them, so no door under test builds its own fixture.

**The migration runs below step#1034's column drop.**  The suite's database
is built by the whole chain over no rows, and ``b7bf7238c785`` then drops the
old Credit shape's columns, which this revision's statements still name.  So
each case steps down through it first (``below_the_old_credit_drop``, every
module's ``pytestmark``), plants the lines there and runs this revision's
``upgrade`` again (:func:`upgrade`), or drives one of its module-level acts
directly.  **Three later changes are put back for the write alone**, since the
doors the twin below is made through read today's columns
(:func:`the_columns_it_knew`): step#1038's ``f1a6c93e7b20`` renamed the flag this
revision writes on ``budget.statement_matches``, step#5217's ``fbd22e3dc59d``
dropped the one it writes and reads on ``budget.transfer_templates``, and
step#7250's ``a7c41e9b5d20`` requires one on a match that it never knew.

**The calendar** is ``seed_periods``': paydays Jan 2, Jan 16, Jan 30 2026 and on
to May 8, every one in the past.  The owner's card (:func:`tests._cards.add_card`)
and Checking open their books before the first of them.

**The twin** (:func:`a_twin`) is the same payment made through the doors that
write that fact today: the one-time definition, its price and its transfer
(``one_time_transfer.place_one_time_transfer``, the one producer of the three),
then each statement's line matched to it (``statement_match.accept_match``).
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.enums import StatementSourceEnum
from app.extensions import db
from app.models.account import Account
from app.models.statement_import import StatementImport
from app.models.transfer import Transfer
from app.services.one_time_transfer import (
    OneTimeTransferToPlace,
    place_one_time_transfer,
)
from app.services.pay_calendar import calendar_for
from app.services.statement_match import accept_match
from tests._test_helpers import load_migration_module, run_migration_callable

# Pylint: ``shekel-private-module-import`` -- the one way a test stages a bank
# line, a scope and an accepted match as the app does (``tests._matched_payment``'s).
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_scope,
    a_submission,
    an_import,
)

#: The revision under test.
M = load_migration_module("078c307c3932_the_real_card_payments_become_transfers.py")

#: step#1038's rename of ``budget.statement_matches``' flag, whose old name the
#: revision under test writes.
_THE_RENAME = load_migration_module(
    "f1a6c93e7b20_the_no_press_flag_says_filed_at_import.py"
)

#: step#5217's drop of ``budget.transfer_templates.is_active`` for the day it was archived.
_THE_ARCHIVE_DAY = load_migration_module(
    "fbd22e3dc59d_a_definition_keeps_the_day_it_was_archived.py"
)

#: step#7250's column on a match: which of its records takes the rest of its line.
_THE_REST = load_migration_module(
    "a7c41e9b5d20_a_match_names_the_record_that_takes_the_rest.py"
)

#: What Capital One names a payment made to its card, one of the words its
#: statement is read by (``_vocabulary.SOURCE_WORDS``).
CARD_PAYMENT = "CAPITAL ONE MOBILE PYMT"

#: SECU's category for a line that paid another account the owner holds,
#: verbatim (``_vocabulary.SOURCE_WORDS``).
PAID_AN_ACCOUNT = "Financial Services/Credit Card Payment"

JAN_8 = date(2026, 1, 8)
JAN_12 = date(2026, 1, 12)
SIX_TWELVE = Decimal("612.40")


def card_statement(seed_user, card):
    """The card's statement: one import of Capital One's OFX, flushed."""
    return an_import(
        seed_user, account=card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
    )


def checking_statement(seed_user, account=None):
    """Checking's (or *account*'s) statement: one import of SECU's CSV, flushed."""
    return an_import(
        seed_user, account=account, source=StatementSourceEnum.SECU_CHECKING_CSV,
    )


@dataclass(frozen=True)
class Statements:
    """One owner's two statements: the card's, and the account that paid it.

    Attributes:
        owner: The ``seed_user``-shaped fixture dict of the owner.
        card: The import that shows the card's lines, or ``None`` for an
            owner holding no card.
        paying: The import that shows the paying account's lines.
    """

    owner: dict
    card: StatementImport | None
    paying: StatementImport

    @classmethod
    def of(cls, seed_user, card: Account, paying: Account | None = None) -> "Statements":
        """*card*'s Capital One statement and *paying*'s SECU one (Checking's by default)."""
        return cls(
            owner=seed_user, card=card_statement(seed_user, card),
            paying=checking_statement(seed_user, paying),
        )

    def card_shows(self, amount, on, *, merchant=CARD_PAYMENT, sequence=0):
        """The card statement's line of *amount* (signed, money in positive) on *on*, flushed.

        Named *merchant*, a payment to the card by default.
        """
        return a_bank_line(
            self.owner, self.card, amount=str(amount), posted_on=on,
            description=merchant, merchant=merchant, sequence_in_group=sequence,
        )

    def paying_shows(self, amount, on, *, category=PAID_AN_ACCOUNT, sequence=0):
        """The paying statement's line of *amount* (signed, money out negative) on *on*, flushed.

        Filed under *category*, SECU's for paying another account by default.
        """
        return a_bank_line(
            self.owner, self.paying, amount=str(amount), posted_on=on,
            description="CAPITAL ONE ONLINE PMT", merchant="CAPITAL ONE",
            source_category=category, sequence_in_group=sequence,
        )

    def payment(self, figure=SIX_TWELVE, *, card_on=JAN_8, paid_on=JAN_12, sequence=0):
        """One payment of *figure* both statements show; ``(card line, paying line)``, committed.

        Args:
            figure: The payment, unsigned.
            card_on: The day the card shows it arriving.
            paid_on: The day the paying account shows it leaving.
            sequence: Each line's ordinal, for a second line of one day and figure.
        """
        card_line = self.card_shows(figure, card_on, sequence=sequence)
        paying_line = self.paying_shows(-figure, paid_on, sequence=sequence)
        db.session.commit()
        return card_line, paying_line


def a_twin(statements: Statements, period, lines, name: str) -> Transfer:
    """The payment *lines* show, made through the doors; return its transfer, committed.

    The one-time definition, its first price the card line's figure with no
    date, and its transfer, due on the paying line's day in *period*
    (``place_one_time_transfer``); then the paying line matched to its side on
    the paying account's statement, which settles it, and the card's line to
    its side on the card's (``accept_match``).

    Args:
        statements: The owner's two statements, which showed *lines*.
        period: The saved paycheck holding the paying line's day.
        lines: ``(card line, paying line)``, as :meth:`Statements.payment` returns.
        name: The definition's name.
    """
    seed_user = statements.owner
    card = db.session.get(Account, statements.card.account_id)
    paying = db.session.get(Account, statements.paying.account_id)
    card_line, paying_line = lines
    transfer = place_one_time_transfer(
        OneTimeTransferToPlace(
            user_id=seed_user["user"].id, from_account_id=paying.id,
            to_account_id=card.id, name=name, amount=card_line.amount,
            category_id=None,
        ),
        calendar_for(seed_user["user"].id).period_by_id(period.id),
        scenario_id=seed_user["scenario"].id,
        due_date=paying_line.posted_on,
    )
    db.session.commit()
    for account, line in ((paying, paying_line), (card, card_line)):
        scope = a_scope(seed_user, account)
        accept_match(a_submission(scope, lines=[line], transfers=[transfer]), scope)
        db.session.commit()
    return transfer


def refused(match):
    """Assert the conversion's refusals refuse, the message matching *match*."""
    with pytest.raises(RuntimeError, match=match):
        M.refuse_unpairable(db.session.connection())


def admitted():
    """Assert every refusal of the conversion passes."""
    assert M.refuse_unpairable(db.session.connection()) is None


def the_columns_it_knew():
    """Put back what this revision's statements name, and take off what they do not, committed.

    By the later revisions' own ``downgrade``, newest first, so what this one meets is the
    schema as it left it.  No definition is read through its model until they are gone again.
    """
    run_migration_callable(_THE_REST.downgrade, db.session)
    run_migration_callable(_THE_ARCHIVE_DAY.downgrade, db.session)
    run_migration_callable(_THE_RENAME.downgrade, db.session)


def upgrade():
    """Run the revision's ``upgrade`` on the test connection, committed; expire the session.

    With the columns it names back for the write and today's after it, as a deploy runs the
    four, so the case reads through today's models on either side.
    """
    the_columns_it_knew()
    for step in (M, _THE_RENAME, _THE_ARCHIVE_DAY, _THE_REST):
        run_migration_callable(step.upgrade, db.session)
    db.session.expire_all()


def scalar(statement, **params):
    """Run one SELECT and return its one value."""
    return db.session.execute(text(statement), params).scalar()


def database_today():
    """The owner's civil today by the DATABASE's clock, which the migration reads."""
    return scalar("SELECT (now() AT TIME ZONE 'America/New_York')::date")


def a_line(line, account_name):
    """How a refusal names *line* on the account called *account_name*."""
    return (
        f"line {line.id} on {account_name}, posted {line.posted_on}, {line.amount}"
    )


def transfers_into(card):
    """The ids of the transfers into *card*, by id, by SQL."""
    return db.session.execute(text(
        "SELECT id FROM budget.transfers WHERE to_account_id = :card ORDER BY id"
    ), {"card": card.id}).scalars().all()

"""The lines, the rows and the readings every module of this package shares."""

from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import sqlalchemy

from app.enums import StatementSourceEnum
from app.extensions import db
from app.models.statement_match import StatementMatchCreation
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.models.transaction_template import TransactionTemplate
from app.services import balance_at
from app.services.balance_at import BalanceContext
from app.services.statement_match import (
    CreationBars,
    IncomeCreation,
    LinePipeline,
)
from app.services.statement_match._vocabulary import FiledMerchants
from tests._card_items import run_below_the_card_items
from tests._filed_lines import add_income
from tests._statement_rows import a_bank_line, a_rule, an_import
from tests._test_helpers import (
    load_migration_module,
    with_the_bill_rows_day_back,
    with_the_envelope_flag_back,
    with_the_version_of_what_a_match_made,
)

_MIGRATION = load_migration_module(
    "d98d419b349b_a_cards_cash_back_one_offs_are_its_redemptions.py",
)

#: Step#7250's revision: a match names one of its members, so a case that moves
#: one between matches, which this revision met and no door makes, undoes it first.
_THE_REST = load_migration_module(
    "a7c41e9b5d20_a_match_names_the_record_that_takes_the_rest.py",
)

#: Capital One's two names for cash back, off the real files.
_CASH_BACK = ("CASH BACK", "CREDIT-CASH BACK REWARD")
_STORE = "Corner Market"

#: What the card is opened owing.
_OWED = Decimal("-800.00")


def _run(step):
    """Run this migration's *step*, which writes columns three later revisions dropped."""
    _run_where_records_keep_versions(with_the_version_of_what_a_match_made(step))


def _run_where_records_keep_versions(step):
    """Run *step* as :func:`_run` does, on a database already below step#7253's revision."""
    run_below_the_card_items(
        with_the_bill_rows_day_back(with_the_envelope_flag_back(step)), db.session,
    )


def _day(seed_user, offset):
    """Return a day *offset* days into the seeded paycheck."""
    return seed_user["bootstrap_period"].start_date + timedelta(days=offset)


def _line(seed_user, account, merchant, amount, offset):
    """Stage and commit one line on *account*'s card download, *offset* days in.

    The bank's description is the merchant's name with a reference after it,
    so a reader that took one for the other names the wrong words.
    """
    line = a_bank_line(
        seed_user,
        an_import(
            seed_user, account, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
        ),
        amount=amount, posted_on=_day(seed_user, offset),
        description=f"{merchant} REF{offset:04d}", merchant=merchant,
    )
    db.session.commit()
    return line


def _add_to_its_match(entry_id, line):
    """Add *line* to the match naming entry *entry_id*, as a hand-built group does.

    Staged in SQL: the shape a group of several lines has, beside the
    import's one-line match.
    """
    db.session.execute(sqlalchemy.text(
        "INSERT INTO budget.statement_match_members "
        "(match_id, account_id, bank_statement_line_id) "
        "VALUES (:match, :account, :line)"
    ), {
        "match": _match_of(entry_id), "account": line.account_id,
        "line": line.id,
    })
    db.session.commit()


def _as_before_the_ruling(seed_user, account, line):
    """Record *line* as the import did before step#1038; return the row.

    The old routing for this one call (the module docstring says why it is
    production's): no line redeems cash back, and money nobody answered for
    is income, so the income door mints a one-off of its own.  The rule is
    switched off where it is stated, because the match writer reads it there
    too and refuses this shape since task#6256.
    """
    with patch.object(FiledMerchants, "redeems_cash_back", return_value=False), \
            patch.object(CreationBars, "unclaimed_money_in", LinePipeline.INCOME):
        recorded = add_income(
            seed_user, IncomeCreation(line_id=line.id), account=account,
        )
    db.session.commit()
    return db.session.get(Transaction, recorded.transaction_id)


def _filed_as_income(seed_user, account, line, merchant):
    """Answer *merchant*'s deposits as Salary income, then record *line*; return the row.

    The owner's income answer for a merchant (ruling R-HT(a)), which files a
    deposit as a one-off under that category, on a card as anywhere.
    """
    a_rule(
        seed_user, merchant, account=account,
        income_category_id=seed_user["categories"]["Salary"].id,
    )
    db.session.commit()
    return _as_before_the_ruling(seed_user, account, line)


def _redeemed(seed_user, card, line):
    """Record *line* as the import does now; return the redemption it wrote."""
    recorded = add_income(seed_user, IncomeCreation(line_id=line.id), account=card)
    db.session.commit()
    return db.session.query(TransactionEntry).filter_by(
        transaction_id=recorded.transaction_id, purchased_on=line.posted_on,
        amount=-line.amount,
    ).one()


def _payment_of(row_id):
    """Return the id of one-off *row_id*'s one entry, its settlement record.

    By SQL, since a case asks it below ``a7c41e9b5d20``, whose column the model's SELECT reads
    (step#7250).
    """
    return db.session.execute(sqlalchemy.text(
        "SELECT id FROM budget.transaction_entries WHERE transaction_id = :id"
    ), {"id": row_id}).scalar_one()


def _match_of(entry_id):
    """Return the id of the match naming entry *entry_id*."""
    return db.session.execute(sqlalchemy.text(
        "SELECT match_id FROM budget.statement_match_members "
        "WHERE transaction_entry_id = :id"
    ), {"id": entry_id}).scalar_one()


def _balance(seed_user, account):
    """Return what the books say *account* holds, two days after the last line."""
    day = _day(seed_user, 9)
    return balance_at.balance_at(
        account,
        BalanceContext(
            user_id=seed_user["user"].id,
            scenario=seed_user["scenario"], as_of=day,
        ),
        day,
    )


def _columns(table, key, *, leaving):
    """Return *table*'s row *key* as a dict of its columns but *leaving*, read fresh."""
    row = db.session.execute(sqlalchemy.text(
        f"SELECT * FROM budget.{table} WHERE id = :id"
    ), {"id": key}).mappings().one()
    return {name: value for name, value in row.items() if name not in leaving}


#: What two rows holding the same fact may differ by: their keys, their
#: counters and the moments they were written.
_KEYS = frozenset({
    "id", "account_id", "template_id", "transaction_id", "version_id",
    "created_at", "updated_at",
})

#: What neither direction may write on a movement: everything but the shape
#: the two directions exist to change.
_THE_SHAPE = frozenset({
    "transaction_id", "amount", "description", "covers_settlement",
    "figure_source_id", "version_id", "updated_at",
})


def _kept(entry_id):
    """Return what entry *entry_id* holds that no direction may move, read fresh."""
    db.session.expire_all()
    return {
        **_columns("transaction_entries", entry_id, leaving=_THE_SHAPE),
        "match": _match_of(entry_id),
    }


def _made_by(match_id):
    """Return what act *match_id* records it made: ``(row, entry, changed by hand)`` each."""
    return {
        (made.transaction_id, made.transaction_entry_id, made.changed_by_hand_at is not None)
        for made in db.session.query(StatementMatchCreation).filter_by(
            match_id=match_id,
        )
    }


def _written(entry_id):
    """Return entry *entry_id*, its row, and its definition, but for their keys.

    What an act wrote, comparable across two cards and across a round trip.
    """
    db.session.expire_all()
    entry = db.session.get(TransactionEntry, entry_id)
    row = entry.transaction
    return {
        "entry": _columns("transaction_entries", entry_id, leaving=_KEYS),
        "row": _columns("transactions", row.id, leaving=_KEYS),
        "definition": _columns(
            "transaction_templates", row.template_id, leaving=_KEYS,
        ),
        "series": _versions(row.template_id),
        "made": {
            (made_row is not None, made_entry is not None)
            for made_row, made_entry, _ in _made_by(_match_of(entry_id))
        },
    }


def _whole(row_id):
    """Return every column of row *row_id* and of its definition, read fresh."""
    db.session.expire_all()
    row = db.session.execute(sqlalchemy.text(
        "SELECT * FROM budget.transactions WHERE id = :id"
    ), {"id": row_id}).mappings().one()
    definition = db.session.execute(sqlalchemy.text(
        "SELECT * FROM budget.transaction_templates WHERE id = :id"
    ), {"id": row["template_id"]}).mappings().one()
    versions = db.session.execute(sqlalchemy.text(
        "SELECT effective_date, amount FROM budget.template_amount_versions "
        "WHERE transaction_template_id = :id ORDER BY effective_date"
    ), {"id": row["template_id"]}).all()
    return dict(row), dict(definition), versions


def _versions(template_id):
    """Return a definition's price series as ``(day, amount)``, oldest first."""
    return db.session.execute(sqlalchemy.text(
        "SELECT effective_date, amount FROM budget.template_amount_versions "
        "WHERE transaction_template_id = :id ORDER BY effective_date"
    ), {"id": template_id}).all()


def _one_off_of(row):
    """Return *row*'s definition, asserting it is a one-off holding only it."""
    definition = db.session.get(TransactionTemplate, row.template_id)
    assert definition.recurs is False
    assert [one.id for one in definition.transactions] == [row.id]
    return definition

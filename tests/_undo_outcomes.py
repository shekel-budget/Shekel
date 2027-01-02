"""What an undo does to each thing, as a test says it, and an undo that is refused."""

from datetime import timedelta
from decimal import Decimal

from app.extensions import db
from app.models.transaction import Transaction
from app.services.statement_match import (
    Consent,
    NewEnvelope,
    PurchaseCreation,
    ReviewedBatch,
    UndoPlan,
    accept_match,
    apply_reviewed,
)
from tests._filed_lines import answered
from tests._match_submission import a_submission
from tests._planned_rows import account_with_planned_rows
from tests._plans import day_of
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import restate_account_opening


def outcomes(plan: UndoPlan):
    """Return ``{what becomes of it: [(its name, what the account recorded of it)]}``.

    Only the headings that hold something, each in the plan's order.

    Args:
        plan: What an undo would do, or did.
    """
    found = {}
    for item in plan.items:
        found.setdefault(item.afterwards, []).append((item.name, item.amount))
    return found


def an_envelope_filled_from(seed_user, *shown):
    """File several lines of one import into one new envelope, Store B, in one press.

    Args:
        seed_user: The seeded user bundle.
        *shown: ``(amount, day)`` of each line, the amount what was spent, as a string, and
            the day how many days into the paycheck the bank posted it.

    Returns:
        ``(envelope, statement, lines)``, the lines in the order asked for.  Committed.
    """
    statement = an_import(seed_user)
    lines = [
        a_bank_line(
            seed_user, statement, amount=f"-{amount}", posted_on=day_of(seed_user, day),
            description=f"STORE B {amount}", sequence_in_group=ordinal,
        )
        for ordinal, (amount, day) in enumerate(shown)
    ]
    db.session.commit()
    scope = a_scope(seed_user)
    answer = NewEnvelope(
        name="Store B", category_id=seed_user["categories"]["Groceries"].id,
    )
    filed = apply_reviewed(
        ReviewedBatch(
            transfers=(), skips=(), consent=Consent.TICKED, matches=(), incomes=(),
            creations=answered(scope, *(
                PurchaseCreation(line_id=line.id, new_envelope=answer) for line in lines
            )),
        ),
        scope,
    )
    db.session.commit()
    assert not filed.refused, [one.reason for one in filed.refused]
    return db.session.query(Transaction).filter_by(name="Store B").one(), statement, lines


def a_match_that_may_not_be_undone(seed_user, seed_periods):
    """Match a $10.00 rent to its line, then open its account's books on the day it is due.

    Only the match said the rent was paid, so an undo would leave it waiting to be paid, on
    books that already hold everything up to that day (ruling R-PC97).

    Returns:
        ``(account, line, bill, act)``: the account, the -$10.00 line of the day after the
        rent is due, the bill, and what the match did.  Committed.
    """
    account, rows = account_with_planned_rows(seed_user, seed_periods)
    bill = min(rows, key=lambda row: row.due_date)
    line = a_bank_line(
        seed_user, an_import(seed_user, account), amount=str(Decimal("-10.00")),
        posted_on=bill.due_date + timedelta(days=1),
    )
    db.session.commit()
    scope = a_scope(seed_user, account)
    act = accept_match(
        a_submission(scope, line=line, transactions=[bill]), scope, filed_at_import=False,
    )
    db.session.commit()
    restate_account_opening(db.session, account, bill.due_date)
    db.session.commit()
    return account, line, bill, act

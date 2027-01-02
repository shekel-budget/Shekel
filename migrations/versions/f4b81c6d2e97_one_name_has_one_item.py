"""one name has one item

Revision ID: f4b81c6d2e97
Revises: 8c3f5a7e19d4
Create Date: 2027-01-02

step#6532, task#8012, task#8073 and task#8076 (ruling#6571, ruling#8003, ruling#8004,
ruling#8075)::

    joined_items              NEW, audited, one row for each item that goes
    transaction_templates     57 items of 21 names become 21, on the 2027-01-01 copy
    ex_transaction_templates_one_item_of_a_name  NEW
    transactions              2 bank charges' own rows go, each charge a payment of its bill

Review: Josh, 2027-01-01 -- APPROVED (ruling#8004, "6 yes"): the 57 items under 21 names
he was shown become 21, and a rule allows one item to a name.  Approved to be run on a
copy of production first, and to stop if any balance, paycheck total or amount left moves.

Review: Josh, 2027-01-02 -- APPROVED (ruling#8075, "2A"): the two bank charges he was asked
about become second payments of their bills, each with its amount, day and bank match, and the
two rows planned at $0.00 that held them go.  To stop if any balance or paycheck total moves,
or any amount left but what those two rows were over by.

**Why.**  One thing could be two items of one name, so it had two rows on the Budget grid
and its leftover money was split.  Every door finds the item of a name before it makes one
(task#8009) and a save that would make a second asks (task#8011), so what is left is the
doubles already stored, and the rule that no more are.

**One name** is one owner, account, direction, category and name, capitals and extra
spaces aside (``app/services/item_of_a_name.py``).

What it does
------------

1. Finds each name more than one item has.  **It stops at one he was not shown**, and at
   one this cannot join: two items that both repeat; one Shekel runs itself; an unpaid
   purchase that would change account or turn from a bill into spending money or back;
   in a paycheck where the joined row is a bill, money carried or a purchase no bank line
   shows, which has no day a payment could take; an item that goes with a history of its
   own.  None is on the copy.
2. Picks the one that stays: the one that repeats, else the newest.  One name keeps its
   older item, a bill, since the newer was made to hold the bank's second charge of it.
3. Moves every purchase of the others to it, with the merchants' answers that name them.
   Each keeps its amount, its account, its day, its payments and its bank match.
4. **Keeps what an earlier paycheck said about money left over** (a Decision on
   step#6532, as where he joins two himself, ``app/services/item_join.py``): the one that
   stays speaks from the first paycheck it has anything in.  One name there gains one
   dated answer by it.
5. **Calls a bank charge its row's payment where the joined row is a bill** (a Decision on
   step#6532): a bill holds payments and no purchases.  On the copy these are the two of 6.
6. **Makes two of them second payments of their bills** (ruling#8075).  Each stood in a
   paycheck beside the bill it was the rest of, in spending money planned at $0.00.  What is
   left is what the app writes of a bill's second charge (``transaction_service.pay_further``,
   step#8039).  It stops where one no longer stands beside one Paid bill.
7. Shows the joined row to his companion where any of its items was shown (ruling#8003).
8. **Keeps which item each that goes is in now** (a Decision on step#6532,
   ``app/models/joined_item.py``): a forecast written down names an item by its number and
   is never edited, so without it How close would list a joined row twice.
9. Adds the rule, asked as a transaction ends, since a join he makes himself is the last
   part of the save that gives the name.

**No balance and no paycheck total moves, nor any amount left but those two**, which the
release's comparison on a copy of production shows.

**The downgrade** drops the rule and ``joined_items``, which the older code has no reader
of.  The joined items stay one: nothing on them says which item a purchase came from, the
older code reads an item of several purchases, and every figure is as it was.  The two
charges stay their bills' payments, and the older code reads a bill of several.
``system.audit_log`` holds each row as it stood before, and each row of ``joined_items``.
Going back past this card is a restore all the same: 2 of the joined items hold several
purchases in one paycheck on the copy, and ``d27c9e41b6f0``'s downgrade stops at them.
"""

from collections import namedtuple

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "f4b81c6d2e97"
down_revision = "8c3f5a7e19d4"
branch_labels = None
depends_on = None

_RULE = "ex_transaction_templates_one_item_of_a_name"
_JOINED = "joined_items"

#: Every item under the 21 names he was shown, by its id on production: a name is his to
#: join where one of these has it, so an item added to one since is joined with the rest.
SHOWN = frozenset({
    19, 20, 21, 23, 24, 33, 40, 41, 44, 48, 54, 55, 57, 59, 60, 63, 76, 79, 80, 81, 83, 84,
    85, 86, 87, 88, 89, 90, 91, 97, 98, 99, 100, 101, 102, 103, 111, 113, 114, 115, 116,
    117, 118, 125, 127, 131, 132, 137, 138, 141, 142, 143, 145, 148, 149, 150, 151,
})
#: The one that stays though a newer one has its name.
OLDER_STAYS = frozenset({57})
#: The bank charges he approved as second payments of their bills, by the row each was filed in.
SECOND_PAYMENTS = frozenset({3109, 3113})

#: A name as two are compared (``app/utils/names.py``).
_AS_COMPARED = r"lower(btrim(regexp_replace({}, '\s+', ' ', 'g')))"

# In SQL: Alembic's own call takes columns alone, and two of these are expressions.
_ADD_THE_RULE = (
    f"ALTER TABLE budget.transaction_templates ADD CONSTRAINT {_RULE} "
    "EXCLUDE USING btree (user_id WITH =, account_id WITH =, transaction_type_id WITH =, "
    f"coalesce(category_id, 0) WITH =, {_AS_COMPARED.format('name')} WITH =) "
    "DEFERRABLE INITIALLY DEFERRED"
)

_ONE_NAME = (
    "item.user_id, item.account_id, item.transaction_type_id, item.category_id, "
    f"{_AS_COMPARED.format('item.name')}"
)
_DOUBLED = (
    "SELECT array_agg(item.id ORDER BY item.id DESC) FROM budget.transaction_templates item "
    f"GROUP BY {_ONE_NAME} HAVING count(*) > 1 ORDER BY min(item.id)"
)
_ITEMS = """
SELECT item.id, item.leftover_answer_id AS answer_id,
    EXISTS (SELECT 1 FROM budget.recurrence_rules rule
            WHERE rule.transaction_template_id = item.id) AS repeats,
    item.takes_one_time_expenses OR item.tax_return_kind_id IS NOT NULL
        OR EXISTS (SELECT 1 FROM budget.card_items card
                   WHERE card.transaction_template_id = item.id)
        OR EXISTS (SELECT 1 FROM salary.salary_profiles job
                   WHERE job.template_id = item.id) AS runs_itself,
    EXISTS (SELECT 1 FROM budget.bill_ended_accounts ended
            WHERE ended.transaction_template_id = item.id)
        OR EXISTS (SELECT 1 FROM budget.leftover_answer_changes change
                   WHERE change.transaction_template_id = item.id)
        OR EXISTS (SELECT 1 FROM budget.paycheck_leftover_choices choice
                   WHERE choice.transaction_template_id = item.id)
        OR EXISTS (SELECT 1 FROM budget.deleted_occurrences deleted
                   WHERE deleted.transaction_template_id = item.id)
        OR EXISTS (SELECT 1 FROM budget.template_amount_versions price
                   WHERE price.transaction_template_id = item.id) AS has_a_history
FROM budget.transaction_templates item WHERE item.id = ANY(:ids)
"""
_CHANGES = (
    "SELECT effective_date, leftover_answer_id FROM budget.leftover_answer_changes "
    "WHERE transaction_template_id = :id ORDER BY effective_date"
)
_PLANS = """
SELECT plan.id, paycheck.start_date AS payday, plan.is_deleted,
    NOT (status.is_settled OR status.excludes_from_balance) AS is_unpaid,
    plan.rolled_into_id IS NOT NULL OR EXISTS (
        SELECT 1 FROM budget.transactions source WHERE source.rolled_into_id = plan.id
    ) AS is_carried,
    EXISTS (SELECT 1 FROM budget.financial_event_shares share
            WHERE share.transaction_id = plan.id AND share.is_purchase) AS holds_purchases,
    EXISTS (SELECT 1 FROM budget.financial_event_shares share
            JOIN budget.financial_event_sides side ON side.event_id = share.event_id
            WHERE share.transaction_id = plan.id AND share.is_purchase
            AND side.match_id IS NULL) AS holds_one_no_line_shows
FROM budget.transactions plan
JOIN budget.pay_periods paycheck ON paycheck.id = plan.pay_period_id
JOIN ref.statuses status ON status.id = plan.status_id
WHERE plan.template_id = :id ORDER BY paycheck.start_date, plan.id
"""
_ENDED_ACCOUNTS = (
    "SELECT count(*) FROM budget.bill_ended_accounts WHERE transaction_template_id = :id"
)

#: A bill's purchases become its payments: the close an envelope has goes with them.
_PAYMENTS = (
    "UPDATE budget.financial_event_shares SET is_purchase = FALSE "
    "WHERE transaction_id = ANY(:plans) AND is_purchase",
    "UPDATE budget.transactions SET closed_on = NULL WHERE id = ANY(:plans)",
)
#: The bills a charge planned at nothing stands beside: Paid, and from the account it is on.
_BESIDE = """
SELECT bill.id
FROM budget.transactions plan
JOIN budget.transactions bill ON bill.template_id = plan.template_id
    AND bill.pay_period_id = plan.pay_period_id AND bill.scenario_id = plan.scenario_id
    AND bill.id <> plan.id AND bill.estimated_amount IS DISTINCT FROM 0 AND NOT bill.is_deleted
JOIN ref.statuses status ON status.id = bill.status_id AND status.is_settled
WHERE plan.id = :plan AND plan.estimated_amount = 0 AND EXISTS (
    SELECT 1 FROM budget.financial_event_shares charge
    JOIN budget.financial_event_sides taken ON taken.event_id = charge.event_id
    JOIN budget.financial_event_sides paid ON paid.account_id = taken.account_id
    JOIN budget.financial_event_shares payment ON payment.event_id = paid.event_id
    WHERE charge.transaction_id = plan.id AND payment.transaction_id = bill.id)
"""
#: What a row held becomes its bill's.  The row goes, and with it the match's word that it made
#: the row; its word that it made the charge stays.
_A_SECOND_PAYMENT = (
    "UPDATE budget.financial_event_shares SET transaction_id = :bill WHERE transaction_id = :plan",
    "DELETE FROM budget.transactions WHERE id = :plan",
    "UPDATE budget.transactions SET version_id = version_id + 1 WHERE id = :bill",
)
_MOVE = (
    "UPDATE budget.transactions plan SET template_id = stays.id, name = stays.name, "
    "version_id = plan.version_id + 1 "
    "FROM budget.transaction_templates stays "
    "WHERE stays.id = :stays AND plan.template_id = ANY(:go)",
    "UPDATE budget.merchant_rules SET template_id = :stays WHERE template_id = ANY(:go)",
    "UPDATE budget.transaction_templates stays SET version_id = stays.version_id + 1, "
    "companion_visible = (SELECT bool_or(item.companion_visible) "
    "FROM budget.transaction_templates item "
    "WHERE item.id = stays.id OR item.id = ANY(:go)) WHERE stays.id = :stays",
    f"INSERT INTO budget.{_JOINED} (gone_item_id, transaction_template_id) "
    "SELECT gone, :stays FROM unnest(CAST(:go AS integer[])) AS gone ORDER BY gone",
    "DELETE FROM budget.transaction_templates WHERE id = ANY(:go)",
)
_ANSWERS = (
    "DELETE FROM budget.leftover_answer_changes WHERE transaction_template_id = :id",
    "UPDATE budget.transaction_templates SET leftover_answer_id = :answer WHERE id = :id",
)
_CHANGE = (
    "INSERT INTO budget.leftover_answer_changes "
    "(transaction_template_id, transaction_type_id, effective_date, leftover_answer_id) "
    "SELECT id, transaction_type_id, :day, :answer FROM budget.transaction_templates "
    "WHERE id = :id"
)

#: What an item says of money left over: its first answer, then each change ``(day, answer)``.
Said = namedtuple("Said", ("first", "changes"))


def _on(said, payday):
    """Return the answer *said* gives for the paycheck starting *payday*."""
    answer = said.first
    for day, changed_to in said.changes:
        if day <= payday:
            answer = changed_to
    return answer


def _joined(said, since, was, plans):
    """Return *said* with what an item that goes *was*, kept before *since*.

    Args:
        said: What the one that stays says, which speaks from *since* on.
        since: The first paycheck the one that stays has anything in, or ``None``.
        was: The one answer of the item that goes.
        plans: Its plans.
    """
    if since is None or all(
        _on(said, plan.payday) == was for plan in plans if plan.payday < since
    ):
        return said
    then = _on(said, since)
    later = tuple(change for change in said.changes if change[0] > since)
    return Said(was, (((since, then),) if then != was else ()) + later)


def _stop(ids, why):
    """Stop the upgrade at the items *ids*, which share a name, saying *why*."""
    raise RuntimeError(
        f"items {sorted(ids)} share a name and are not joined: {why}.  Settle them by hand "
        "(rename one on its page), then run this again."
    )


def _picked(items):
    """Return the item of one name that stays and those that go, the newest first."""
    ids = [item.id for item in items]
    if not SHOWN & set(ids):
        _stop(ids, "it is none of the names approved on 2027-01-01")
    repeat = [item for item in items if item.repeats]
    if len(repeat) > 1:
        _stop(ids, "more than one of them repeats")
    if any(item.runs_itself for item in items):
        _stop(ids, "Shekel runs one of them itself")
    older = [item for item in items if item.id in OLDER_STAYS]
    stays = (repeat or older or items)[0]
    go = [item for item in items if item is not stays]
    if any(item.has_a_history for item in go):
        _stop(ids, "one that would go has a history of its own")
    return stays, go


def _said_once_joined(said, stays, go, plans):
    """Return what the joined row says of money left over, the others joined one by one.

    Args:
        said: What the one that stays says.
        stays: That item.
        go: The others, the newest first.
        plans: Each item's plans, by its id.
    """
    since = min((plan.payday for plan in plans[stays.id]), default=None)
    for item in go:
        said = _joined(said, since, item.answer_id, plans[item.id])
        days = [plan.payday for plan in plans[item.id]] + ([] if since is None else [since])
        since = min(days, default=None)
    return said


def _becomes_a_payment(plan, is_pooled, would_change):
    """Return whether what *plan* holds is its row's payment once joined, or why it can't be.

    Args:
        plan: A plan of an item that goes.
        is_pooled: Whether the joined row is spending money in its paycheck.
        would_change: Whether joining turns it, or puts it on another account.

    Returns:
        ``(whether, why not)``, the second ``None`` where it can be joined.
    """
    if plan.is_unpaid and (plan.is_deleted or would_change):
        return False, f"plan {plan.id} is unpaid and would change by it"
    if plan.is_carried and not is_pooled:
        return False, f"plan {plan.id} holds money carried, and would be a bill"
    if plan.holds_one_no_line_shows and not is_pooled:
        return False, f"plan {plan.id} would be a bill, and no bank line shows a purchase in it"
    return plan.holds_purchases and not is_pooled, None


def _payments(connection, stays, go, plans, said):
    """Return the plans whose purchases become payments, having checked that all can move.

    Args:
        connection: The migration's connection.
        stays: The item that stays.
        go: The others.
        plans: Each item's plans, by its id.
        said: What the joined row says of money left over.
    """
    pooled = set(connection.scalars(sa.text(
        "SELECT id FROM ref.leftover_answers WHERE is_pooled"
    )))
    has_moved = connection.scalar(sa.text(_ENDED_ACCOUNTS), {"id": stays.id}) > 0
    payments = []
    for item in go:
        for plan in plans[item.id]:
            is_pooled = _on(said, plan.payday) in pooled
            becomes, why_not = _becomes_a_payment(plan, is_pooled, (
                has_moved or is_pooled != (item.answer_id in pooled)
            ))
            if why_not is not None:
                _stop([stays.id, *(one.id for one in go)], why_not)
            if becomes:
                payments.append(plan.id)
    return payments


def _pay_its_bill_further(connection, plan_id, ids):
    """Make what the plan *plan_id* holds a payment of the Paid bill beside it, and delete it.

    Args:
        connection: The migration's connection.
        plan_id: One of :data:`SECOND_PAYMENTS`, in the joined row.
        ids: The items that were joined.
    """
    bills = connection.scalars(sa.text(_BESIDE), {"plan": plan_id}).all()
    if len(bills) != 1:
        _stop(ids, f"plan {plan_id} is no longer a charge planned at nothing beside one paid bill")
    for statement in _A_SECOND_PAYMENT:
        connection.execute(sa.text(statement), {"plan": plan_id, "bill": bills[0]})


def _join(connection, items):
    """Put every purchase of one name's items in the one that stays, and delete the others.

    Args:
        connection: The migration's connection.
        items: The items of the name, the newest first.
    """
    stays, go = _picked(items)
    plans = {
        item.id: connection.execute(sa.text(_PLANS), {"id": item.id}).all() for item in items
    }
    began = Said(stays.answer_id, tuple(
        tuple(change) for change in connection.execute(sa.text(_CHANGES), {"id": stays.id})
    ))
    said = _said_once_joined(began, stays, go, plans)
    payments = _payments(connection, stays, go, plans, said)
    for statement in _PAYMENTS:
        connection.execute(sa.text(statement), {"plans": payments})
    if said != began:
        for statement in _ANSWERS:
            connection.execute(sa.text(statement), {"id": stays.id, "answer": said.first})
        for day, answer in said.changes:
            connection.execute(
                sa.text(_CHANGE), {"id": stays.id, "day": day, "answer": answer},
            )
    for statement in _MOVE:
        connection.execute(
            sa.text(statement), {"stays": stays.id, "go": [item.id for item in go]},
        )
    for plan_id in sorted(SECOND_PAYMENTS & set(payments)):
        _pay_its_bill_further(connection, plan_id, [item.id for item in items])


def _keep_what_each_became():
    """Create the audited table that says which item each that is gone is in."""
    op.create_table(
        _JOINED,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("gone_item_id", sa.Integer(), nullable=False),
        sa.Column("transaction_template_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True),
            server_default=sa.text("now()"), nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["transaction_template_id"], ["budget.transaction_templates.id"],
            name="fk_joined_items_transaction_template_id", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("gone_item_id", name="uq_joined_items_gone_item_id"),
        schema="budget",
    )
    op.execute(
        f"CREATE TRIGGER audit_{_JOINED} "
        f"AFTER INSERT OR UPDATE OR DELETE ON budget.{_JOINED} "
        f"FOR EACH ROW EXECUTE FUNCTION system.audit_trigger_func()"
    )


def upgrade():
    """Join the items that share a name, and let no two share one from here on."""
    _keep_what_each_became()
    connection = op.get_bind()
    for ids in connection.scalars(sa.text(_DOUBLED)).all():
        items = {item.id: item for item in connection.execute(sa.text(_ITEMS), {"ids": ids})}
        _join(connection, [items[one] for one in ids])
    op.execute(_ADD_THE_RULE)


def downgrade():
    """Let two items share a name again.  Those joined stay joined."""
    op.drop_constraint(_RULE, "transaction_templates", schema="budget")
    op.drop_table(_JOINED, schema="budget")

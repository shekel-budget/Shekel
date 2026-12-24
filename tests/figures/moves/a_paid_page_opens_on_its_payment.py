"""step#6229: a paid item's own page opens on its payment, and an unpaid item keeps none.

**ruling#6495** gave the page its order, and no figure of a balance, a grid cell, a ledger or a
report moves.  What a paid item's page says, amount by amount:

1. what its Undo button asks first: the payment that goes, the plan it goes back to (a transfer's
   names none) and the bank line that is freed, or the one other items keep.  An envelope closed
   from its purchases names what it would hold back again, where something is left, and again
   what it carried into a later one, which comes back out.  Where the undo is refused, nothing: a
   leftover spent in a paid envelope (ruling#3977), and a card's Cash back row (step#1038);
2. the amount box, what a card's payoff asks beside it, the bank line under it, and the $0.00 that
   unmatches it, which a row put on a card from another account is not offered;
3. the planned amount, as text, and what each earlier envelope carried into it;
4. what the page ended with before, its delete question: the panel above it is all that changed,
   so a line other items keep is not in it.

**ruling#6497** deletes the payment records that items set back and then cancelled had kept, so
such an item's pages no longer say the old amount.

A list's offer no longer says whether its tick closes an envelope: its kind says so.

Not stated here, so a run on a dump holding one fails on that item's page: a card the undo would
leave in credit, an item closed at $0.00 that is no envelope, an undo refused because the item is
due on or before its account's opening, a bill's bank line worded with an amount in it, and a
transfer whose bank line other items keep.
"""

from collections import defaultdict
from decimal import Decimal

from tests.figures.names import figures_text, plan_name

#: Each paid item no screen has deleted, a row's account beside it.
_PAID = """
SELECT {item}.id, {account} FROM budget.{table} {item}
JOIN ref.statuses s ON s.id = {item}.status_id
WHERE s.is_settled AND NOT {item}.is_deleted
"""
_PAID_ROWS = _PAID.format(item="t", table="transactions", account="t.account_id")
_PAID_TRANSFERS = _PAID.format(item="x", table="transfers", account="x.from_account_id")
#: Each payment record, with the item it is of.  A transfer states its amount for both its sides.
_PAYMENTS = """
SELECT e.id, e.transaction_id, x.id, coalesce(e.amount, x.settled_figure), e.account_id
FROM budget.transaction_entries e
LEFT JOIN budget.transfers x ON x.id = coalesce(e.expense_transfer_id, e.income_transfer_id)
WHERE e.covers_settlement ORDER BY e.id
"""
#: Each bank line whose match names one payment and nothing else of the app's, so that it is freed
#: with it.  A match naming two payments of one transfer would be freed too, and none can: its
#: sides are on two accounts, and a match is on one.
_FREED = """
SELECT min(m.transaction_entry_id), array_agg(l.amount ORDER BY l.posted_on, l.id)
FROM budget.statement_match_members m
LEFT JOIN budget.bank_statement_lines l ON l.id = m.bank_statement_line_id
GROUP BY m.match_id HAVING count(m.transaction_entry_id) = 1
"""
#: Each payment whose match names something else of the app's too, with the match's bank lines:
#: they stay matched to the rest.  A payment is in one match at most.
_SHARED = """
SELECT payment.transaction_entry_id, array_agg(l.amount ORDER BY l.posted_on, l.id)
FROM budget.statement_match_members payment
JOIN budget.statement_match_members m ON m.match_id = payment.match_id
JOIN budget.bank_statement_lines l ON l.id = m.bank_statement_line_id
WHERE EXISTS (
    SELECT FROM budget.statement_match_members other
    WHERE other.match_id = payment.match_id
    AND other.transaction_entry_id <> payment.transaction_entry_id
)
GROUP BY payment.transaction_entry_id
"""
#: Each envelope whose leftover went into a later one that still counts, and whether that is paid.
_CARRIED_ON = """
SELECT t.id, s.is_settled FROM budget.transactions t
JOIN budget.transactions later ON later.id = t.rolled_into_id AND NOT later.is_deleted
JOIN ref.statuses s ON s.id = later.status_id AND NOT s.excludes_from_balance
"""
#: Each row of a card's Cash back item.
_CASH_BACK = """
SELECT t.id FROM budget.transactions t
JOIN budget.card_cash_back_items c ON c.transaction_template_id = t.template_id
"""
_NO_AMOUNT = "no amount"


def expected(figures, records):
    """Return *figures* with each paid item's page in its new order, and no kept amount."""
    becomes = {
        name: value for name, value in figures.items()
        if not name.endswith("/settle/closes_envelope")
    }
    of_rows, of_transfers = _payments(records)
    paid = dict(records.execute(_PAID_ROWS))
    # Whether an envelope's leftover has gone where no undo brings it back.  Cash back has none.
    spent = {row: True for (row,) in records.execute(_CASH_BACK)}
    spent |= dict(records.execute(_CARRIED_ON))
    for row, account in paid.items():
        name = f"page/transactions/{plan_name(row)}/full-edit"
        plan = _plan(figures, row)
        becomes[name] = _text(
            _payment_page(plan, of_rows[row], account) if of_rows[row]
            else _envelope_page(plan, _amounts(figures[name]), spent.get(row)))
    for transfer, account in records.execute(_PAID_TRANSFERS):
        name = f"page/transfers/transfer-{transfer}/full-edit"
        becomes[name] = _text(_transfer_page(
            Decimal(figures[f"plan/transfer-{transfer}-on-{account}/budgeted"]),
            of_transfers[transfer], _amounts(figures[name]),
        ))
    for row in of_rows.keys() - paid.keys():
        _forget_the_kept_amount(becomes, row, of_rows[row][0][0])
    return becomes


def _payments(records):
    """Return each row's payments, then each transfer's.

    Each is its amount, its account, the bank lines it frees and those other items keep.
    """
    freed = {
        entry: [amount for amount in lines if amount is not None]
        for entry, lines in records.execute(_FREED)
    }
    shared = dict(records.execute(_SHARED))
    of_rows, of_transfers = defaultdict(list), defaultdict(list)
    for entry, row, transfer, amount, account in records.execute(_PAYMENTS):
        payment = (amount, account, freed.get(entry, []), shared.get(entry, []))
        (of_transfers[transfer] if row is None else of_rows[row]).append(payment)
    return of_rows, of_transfers


def _plan(figures, row):
    """Return what *row* was planned at: its own amount, any carried into it, and what is left."""
    plan = f"plan/{plan_name(row)}/"
    carried = [
        Decimal(value) for name, value in figures.items()
        if name.startswith(f"{plan}carried-from-") and Decimal(value)
    ]
    whole = Decimal(figures[f"{plan}budgeted"])
    return whole - sum(carried), carried, Decimal(figures.get(f"{plan}left", whole))


def _payment_page(plan, payments, account):
    """Return what a paid row's page says of the one payment it holds."""
    own, carried, _ = plan
    (amount, paid_from, lines, shared), = payments
    unsigned = [abs(line) for line in [*lines, *shared]]
    zero = [Decimal(0)] if unsigned and paid_from == account else []
    return [
        amount, own + sum(carried), *unsigned, amount, *unsigned, *zero,
        own, *carried, amount, *lines,
    ]


def _envelope_page(plan, before, spent):
    """Return what the page of an envelope closed from its purchases says, *before* what it said.

    *spent* is whether the later envelope it carried into is paid, or None where it carried
    nothing on.  The old page said the plan in two boxes, the carried amounts between them, then
    what a delete would take out of the later one.
    """
    own, carried, left = plan
    ends = before[2 + len(carried):]
    if left <= 0 or spent:
        return [own, *carried, *ends]
    if spent is None:
        return [left, own, *carried, *ends]
    return [left, left, own, *carried, *ends[1:]]


def _transfer_page(planned, payments, before):
    """Return what a paid transfer's page says, *before* what it said.

    One amount, either side's bank line, and beside the box what a card's payoff asks of the
    balance typed for the card.  The old page ended with that, after the plan in two boxes, the
    amount box and, where a bank line is matched, the $0.00 and each line as the bank words it,
    which can hold a number of its own.
    """
    amount = payments[0][0]
    lines = [line for _, _, freed, _ in payments for line in freed]
    unsigned, zero = [abs(line) for line in lines], [Decimal(0)] if lines else []
    ends = iter(before[3 + len(zero):])
    while lines:
        said = next(ends)
        if said in lines:
            lines.remove(said)
    return [amount, *unsigned, amount, *ends, *unsigned, *zero, planned]


def _forget_the_kept_amount(becomes, row, kept):
    """Take *kept*, an unpaid *row*'s old payment, off its own pages where it is not its plan's."""
    planned = becomes.get(f"plan/{plan_name(row)}/budgeted")
    if planned is None or Decimal(planned) == kept:
        return
    for name in becomes:
        if name.startswith(f"page/transactions/{plan_name(row)}/"):
            becomes[name] = _text(
                [amount for amount in _amounts(becomes[name]) if amount != kept])


def _amounts(said):
    """Return the amounts of one page's figure, in order."""
    return [] if said == _NO_AMOUNT else [Decimal(amount) for amount in said.split(", ")]


def _text(amounts):
    """Return *amounts* as a page's figure."""
    return figures_text(amounts) or _NO_AMOUNT

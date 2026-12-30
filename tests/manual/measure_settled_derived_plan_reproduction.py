"""Does the live derivation REPRODUCE the plan the amount-source cutovers deleted?

The evidence behind the ``/analytics/spending`` fix of 2026-09-05.  The cutovers
(``d7b2e6c1a483`` salary, ``c8f3a5d2e714`` template, ``c9a4e7b21d58`` transfer
shadow) declare a row's plan DERIVED and empty ``estimated_amount``.  The
spending report's surprises list wants a SETTLED row's plan, so the question
that decides whether routing it to ``resolve_transaction_amount`` is faithful or
merely quiet is: for the settled rows those cutovers emptied, does the resolver
answer what the column used to hold?

**The pre-cutover figure comes from ``system.audit_log``, and that is exact
rather than reconstructed.**  ``budget.transactions`` is an audited table and the
trigger is per-ROW on UPDATE, so each cutover's raw ``op.execute`` wrote an audit
row whose ``old_data->>'estimated_amount'`` IS the figure it deleted.  The
declared set is identified by ``changed_fields`` being exactly
``{amount_source_id,estimated_amount}`` -- the pair only a cutover writes.

**IT PARTITIONS BY RULE AND BY TYPE, AND THE PARTITION IS THE POINT.**  A first
pass of this measurement reported "109 of 109 settled EXPENSE rows reproduce"
and that headline was WRONG twice over: 109 was the count over EVERY settled
declared row, income included, and stating it as an expense denominator inflated
the population the spending report actually reads by every income row that
happened to agree.  An adversarial review caught it by reconciling against the
three cutovers' own censuses (350 + 59 + 525 = 934 declared) and showing the
expense subset could not exceed 97.  A denominator that mixes populations reads
as MORE thorough, which is why the per-rule and per-type counts are printed
rather than summarised -- the sibling ``verify_amount_resolver.py`` records the
same trap in its stronger form, where an agreement oracle over rows whose answer
IS the stored column cannot fail at all.

Usage::

    LC_ALL=C.UTF-8 DATABASE_URL=postgresql://... PYTHONPATH=. python \\
        tests/manual/measure_settled_derived_plan_reproduction.py

It serves no request, so it builds the deploy's configuration
(:data:`app.config.DEPLOY`), which writes nothing at boot and asks for
``DATABASE_URL`` alone.

Prints one line per (rule, type) cell plus every row that does not reproduce.

Each row is asked of the set door, ``cash_ledger.amounts_by_key``, alone (a set
of one, so one row's refusal is still that row's result) since
step#4093 (ruling#4123: callers price a set); it asked
``resolve_transaction_amount`` until then.
"""

import os
import sys
from collections import defaultdict
from datetime import date
from decimal import Decimal

sys.path.insert(0, os.getcwd())

# Pylint: ``wrong-import-position`` -- these must follow the path bootstrap
# above; there is no import order that resolves ``app`` before it runs.
# pylint: disable=wrong-import-position
from app import create_app, db
from app.enums import TxnTypeEnum
from app import ref_cache
from app.exceptions import AmountUnresolvable, UnsupportedStateError
from app.models import Transaction
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import (
    amounts_by_key,
    derived_amount_basis,
    amount_rule,
)
from app.utils.money import round_money

#: The pair of columns only an amount-source cutover writes together.
_DECLARED = "{amount_source_id,estimated_amount}"


def _declared_rows() -> list:
    """Return each settled row a cutover emptied, with the plan the audit log kept of it."""
    return db.session.execute(db.text(
        "SELECT a.row_id, a.old_data->>'estimated_amount' AS old_plan, "
        "       t.transaction_type_id, t.status_id, t.name "
        "  FROM system.audit_log a "
        "  JOIN budget.transactions t ON t.id = a.row_id "
        " WHERE a.table_name = 'transactions' "
        "   AND a.changed_fields::text = :declared "
        "   AND t.closed_on IS NULL "
        "   AND EXISTS (SELECT 1 FROM budget.financial_event_shares s "
        "               WHERE s.transaction_id = t.id) "
        " ORDER BY a.row_id"
    ), {"declared": _DECLARED}).mappings().all()


def _bases() -> dict:
    """Return the basis each owner's rows are priced from, by the owner's id."""
    owners = db.session.execute(db.text(
        "SELECT DISTINCT user_id FROM budget.accounts ORDER BY user_id"
    )).scalars().all()
    return {
        uid: derived_amount_basis(
            uid, BalanceContext.build(uid, as_of=date.today()).scenario_id,
        )
        for uid in owners
    }


def _difference(rec, txn, basis) -> "tuple[str, str] | None":
    """Return what *rec*'s row held and what it answers now, or ``None`` where they agree.

    A refusal is a RESULT here, not a crash: the two the resolver documents are
    recorded, and anything else is a defect that stops the measurement.
    """
    try:
        resolved = amounts_by_key([txn], basis)[txn.id]
    except (AmountUnresolvable, UnsupportedStateError) as exc:
        return rec["old_plan"], f"REFUSED {type(exc).__name__}"
    got = round_money(resolved)
    want = (round_money(Decimal(rec["old_plan"]))
            if rec["old_plan"] is not None else None)
    if want is not None and got == want:
        return None
    return str(want), str(got)


def _report(rows, cells: dict) -> None:
    """Print one line per (rule, type) cell, then every row that does not reproduce."""
    print(f"settled declared rows: {len(rows)}\n")
    print(f"{'rule':<14}{'type':<10}{'reproduces':>11}{'differs':>9}")
    for key in sorted(cells):
        cell = cells[key]
        print(f"{key[0]:<14}{key[1]:<10}{cell['same']:>11}"
              f"{len(cell['differ']):>9}")
    exp_same = sum(c["same"] for k, c in cells.items() if k[1] == "expense")
    exp_diff = sum(len(c["differ"]) for k, c in cells.items()
                   if k[1] == "expense")
    print(f"\nEXPENSE (what the spending report reads): "
          f"{exp_same} reproduce / {exp_same + exp_diff} total")
    for key in sorted(cells):
        for bad in cells[key]["differ"]:
            print(f"  DIFFERS {key}: txn {bad[0]} {bad[1]!r} "
                  f"stored {bad[2]} -> {bad[3]}")


def main() -> int:
    """Measure and print the partition.  Returns a process exit code."""
    app = create_app("deploy")
    with app.app_context():
        rows = _declared_rows()
        expense_id = ref_cache.txn_type_id(TxnTypeEnum.EXPENSE)
        bases = _bases()
        cells: dict = defaultdict(lambda: {"same": 0, "differ": []})
        for rec in rows:
            txn = db.session.get(Transaction, rec["row_id"])
            kind = ("expense" if txn.transaction_type_id == expense_id
                    else "income")
            cell = cells[(amount_rule(txn).value, kind)]
            difference = _difference(rec, txn, bases[txn.account.user_id])
            if difference is None:
                cell["same"] += 1
            else:
                cell["differ"].append((rec["row_id"], rec["name"], *difference))
        _report(rows, cells)
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""
Shekel Budget App -- Cash ledger: each amount rule's answer for one row.

The arms behind :mod:`._amount_source`'s TOTAL dispatch (ruling **R-FI**, plan
step **X-au-b**): one answer per :class:`~._amount_rule.AmountRule` for each of
the two row tables, and the two tables that key them, :data:`_RULE_ANSWERS` for
a transaction and :data:`_TRANSFER_RULE_ANSWERS` for a transfer.  Which rule a
row takes is :mod:`._amount_rule`'s; the doors that ask, refuse in a set and add
a carry are :mod:`._amount_source`'s.  Each arm takes the row and the read
pass's :class:`~._amount_basis.AmountBasis` and returns the row's amount, or
raises :class:`~app.exceptions.AmountUnresolvable` where its rule has no answer.

**A rule that prices a row by its DEFINITION is not written here** (step#5219, a
Decision on it): what the row says is gathered into the value an occurrence with no row
is priced by (:meth:`._definition_cash.DefinitionRow.of_record`), and the one table of
those rules answers both.  What is here is what only a saved row has: a figure typed on
it, and a card's worked-out payment, which the card's balance prices.

Split out of :mod:`._amount_source` when the merge of ``dev`` at task#5011
took it past the 1,000-line ceiling.  The seam is the dispatch itself: the
doors read these two tables and nothing else here, and nothing here reads a
door, so the dependency runs one way.

Boundary discipline (``CLAUDE.md`` Architecture / B6-01): plain data and ORM
rows in, ``Decimal`` out; no Flask import, no writes.
"""

from __future__ import annotations

from decimal import Decimal

from app.exceptions import AmountUnresolvable
from app.models.transfer import Transfer

from ._amount_basis import AmountBasis
from ._amount_rule import AmountRule
from ._definition_cash import DefinitionRow, _definition_cash


def _own_figure(amount, kind: str, row_id: int) -> Decimal:
    """Return a row's OWN stored figure, refusing a row that carries none.

    The OWN arm shared by rule 1 (:func:`_own_answer`) and by
    :func:`~._amount_source._resolve_transfer_amount`, exactly as
    :func:`~._definition_cash._stated_amount` is the shared SERIES arm, so
    neither pair can come to disagree about what "the row's own figure" means.

    The refusal in it is the amount model's TOTALITY contract rather than
    defensive padding: a resolver that can answer ``None`` for a row is not
    total, and every other rule beside it raises rather than returning one.  It
    is unreachable on the DATA -- no row that owns its amount has a NULL column
    -- and what keeps it that way is ``ck_transactions_amount_ownership`` (plan
    step X-au-c1): a row that owns its amount must store one.  A row that reaches
    here with no figure has that CHECK broken, and substituting a zero would
    remove real money from a balance in silence.

    **IT LIVED IN :mod:`app.services.row_valuation` UNTIL PLAN STEP X-bx, AND
    IT MOVED HERE BECAUSE THAT IS WHERE ITS CALLERS ENDED UP.**  Two steps took
    it there, and this is the one home for both, because they are one story
    about one leaf.  It was public in that producer-free module to serve two
    accessors that answered "what is this row's plan" from the
    ``estimated_amount`` column, each a SECOND spelling of the question this
    module answers: X-bu deleted ``owned_amount``, whose refusal parted from the
    resolver on a row a cutover had declared DERIVED and returned 500 from
    ``/analytics/spending`` on production-shaped data (**BAL-462**), and X-bx
    deleted the fall-through of ``owned_contribution`` -- now
    :func:`~app.services.row_valuation.settled_contribution`, renamed for the
    assertion that survived (**BAL-465**).  That left both remaining callers
    inside this file, so the leaf follows them and is PRIVATE -- which also
    takes a public name out of the balance fence rather than moving it to a
    second ruling (``shekel_checkers/_fence_rulings``).  X-bu's entry in
    :func:`_own_answer` said this refusal was not unrepresentable, only
    unexposed; what X-bx made unrepresentable is a public one-token answer to
    the plan question anywhere below this module.  What it still refuses is a
    broken CHECK, never a reader.

    Args:
        amount: The row's stored amount column.
        kind: ``"transaction"`` or ``"transfer"``, for the refusal message.
        row_id: The row's id, named in the refusal.

    Returns:
        The stored figure.

    Raises:
        AmountUnresolvable: When the row owns its amount and stores none.
    """
    if amount is None:
        raise AmountUnresolvable(
            f"{kind.capitalize()} {row_id} owns its amount and carries none. "
            "A row whose amount is its OWN must store it -- that pairing is "
            "ck_transactions_amount_ownership -- so this row was written "
            "around the CHECK. There is deliberately no substitute figure: "
            "answering zero would take real money out of a balance without "
            "saying so."
        )
    return amount


def _own_answer(txn, _basis: AmountBasis) -> Decimal:
    """Rule 1: the row states its own figure.

    Takes the basis it does not read, because every rule answers through ONE
    signature -- which is what lets the dispatch below be a mapping keyed on the
    rule rather than a special case per rule.

    **NO READER OUTSIDE THE AMOUNT MODEL ASKS THE PLAN COLUMN**, and plan steps
    X-bu and X-bx are jointly what made that true; :func:`_own_figure` carries
    the account of how, because it is the leaf both steps were about.  What
    belongs here is the consequence: this arm is the ONE place a transaction's
    plan column is read, :func:`~._amount_source._resolve_transfer_amount` is
    the one place the transfer column is, and the two spell it identically so
    the tables read alike.  X-bu's entry here recorded the arm as one of TWO
    copies with nothing holding them in step; X-bx deleted the other rather
    than re-pointing it, so the caveat is discharged rather than merely
    restated.

    Args:
        txn: The transaction being priced.

    Returns:
        The row's stored ``estimated_amount``.

    Raises:
        AmountUnresolvable: When the row owns its amount and carries none, which
            is ``ck_transactions_amount_ownership`` broken rather than a state
            the model represents.  See :func:`_own_figure`.
    """
    return _own_figure(txn.estimated_amount, "transaction", txn.id)


def _definition_answer(record, basis: AmountBasis) -> Decimal:
    """Rules 3, 4 and 6: a saved row is worth what its definition says such a row costs.

    Gathered from the row and priced by the table an occurrence with no row is priced by
    (:func:`._definition_cash._definition_cash`), so no figure moves when a row is saved.

    Args:
        record: The row or transfer, which declares its definition.
        basis: The read pass's basis.

    Returns:
        What it is worth.

    Raises:
        AmountUnresolvable: See :func:`._definition_cash._definition_cash`.
    """
    return _definition_cash(
        DefinitionRow.of_record(record), lambda: basis, subject=_named(record),
    )


def _paycheck_answer(txn, basis: AmountBasis) -> Decimal:
    """Rule 2: a saved paycheck is worth what its salary profile pays for the paycheck it is in.

    :func:`_definition_answer` with the row's paycheck found, which this rule alone reads:
    finding it works the owner's calendar out, and no other rule's row should.

    Args:
        txn: The paycheck's row.
        basis: The read pass's basis; its ``salary`` derivation finds the paycheck and
            prices it.

    Returns:
        The live net pay.

    Raises:
        AmountUnresolvable: See :func:`._definition_cash._paycheck_cash`.
        UnsupportedStateError: See :func:`._definition_cash._paycheck_cash`.
    """
    paycheck = basis.salary.saved_paycheck(txn.pay_period_id)
    return _definition_cash(
        DefinitionRow.of_record(txn, paycheck), lambda: basis, subject=_named(txn),
    )


def _named(record) -> str:
    """Return what a refusal calls *record*: ``"Transaction 12"`` or ``"Transfer 12"``."""
    kind = "Transfer" if isinstance(record, Transfer) else "Transaction"
    return f"{kind} {record.id}"


def _transfer_own_answer(xfer, _basis: AmountBasis) -> Decimal:
    """Rule 1, on a transfer: the row states its own figure.

    The transfer entry of the same arm :func:`_own_answer` is for a
    transaction, spelling it identically over the other table's column so the
    two cannot come to disagree about what "the row's own figure" means
    (:func:`_own_figure` carries the argument).

    Takes the basis it does not read, because every rule answers through ONE
    signature -- which is what lets the transfer dispatch be a mapping keyed on
    the rule rather than three special cases.

    Args:
        xfer: The transfer being priced.

    Returns:
        The transfer's stored figure.

    Raises:
        AmountUnresolvable: See :func:`_own_figure`.
    """
    return _own_figure(xfer.amount, "transfer", xfer.id)


def _card_payment_answer(xfer, basis: AmountBasis) -> Decimal:
    """Rule 5: a card's worked-out payment is worth what the card works out.

    **The answer is the read pass's, and this arm holds no rule of its own**
    (plan step ``credit_card:CC-6``): the price is a balance's, so it is worked
    out where balances are (``balance_at._card_payment``) and reaches every
    reader here, so checking's leg, the card's leg, the grid cell and the
    popover read one figure.  **The owner's typed figure never reaches this
    arm**: a typed-over row declares no relation, so rule 1 answers it.

    **Two refusals, neither a fallback.**  A basis from another scenario would
    answer from another scenario's rows with nothing to say so, which is the
    check :func:`resolve_transaction_amount` makes for the same reason.  And a
    basis no read pass built has nothing to ask: there is no figure to
    substitute, because this definition stores none (ruling#2667).

    Args:
        xfer: The worked-out payment's transfer.
        basis: The read pass's basis, whose ``card_payments`` answers.

    Returns:
        The payment's price.

    Raises:
        AmountUnresolvable: When *basis* prices another scenario, or holds no
            read pass.
    """
    if xfer.scenario_id != basis.scenario_id:
        raise AmountUnresolvable(
            f"Transfer {xfer.id} is in scenario {xfer.scenario_id} and this "
            f"AmountBasis prices scenario {basis.scenario_id}. A card works out "
            "its payment from one scenario's rows, so resolving it here would "
            "price it from another's. Build the basis for the scenario you "
            "are pricing."
        )
    if basis.card_payments is None:
        raise AmountUnresolvable(
            f"Transfer {xfer.id} is a card's worked-out payment and this "
            "AmountBasis holds no read pass, so nothing can work it out: the "
            "price is read off the card's balance. Price it through "
            "BalanceContext.amounts(). The definition stores no figure to "
            "fall back to."
        )
    return basis.card_payments(xfer)


# The TOTAL dispatch: one answer per rule, keyed by the rule itself.  A mapping
# rather than a chain of ``if``s so that adding a member to :class:`AmountRule`
# without an answer for it raises at the lookup instead of falling through to
# whichever branch happens to be last -- which is how a three-rule dispatch
# silently becomes a two-rule one.
# ``tests/test_services/test_amount_source/test_which_rule_prices_a_row.py``
# grades the table against the enum, so the completeness is a predicate rather
# than a comment.
_RULE_ANSWERS = {
    AmountRule.OWN: _own_answer,
    AmountRule.SALARY: _paycheck_answer,
    AmountRule.TEMPLATE: _definition_answer,
    AmountRule.TAX_RETURN: _definition_answer,
}

# The same table for the OTHER row table, and the two are what make the six
# rules total across both.  A transfer takes rule 1, 3, 4 or the card's; a
# transaction takes rule 1, 2, 3 or the tax return's, rule 4 having stopped being a shadow rule at
# plan step X-au-f-2 (ruling **R-BAL10**).
# ``tests/test_services/test_amount_source/test_which_rule_prices_a_row.py``
# grades the UNION of the two against the enum -- so a rule with an answer in
# neither table is caught -- and each table's own key set besides, so a member
# added to :class:`AmountRule` has to arrive with a decision about BOTH rather
# than defaulting into one.
_TRANSFER_RULE_ANSWERS = {
    AmountRule.OWN: _transfer_own_answer,
    AmountRule.TEMPLATE: _definition_answer,
    AmountRule.LOAN_PAYMENT: _definition_answer,
    AmountRule.CARD_PAYMENT: _card_payment_answer,
}

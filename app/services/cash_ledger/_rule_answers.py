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

from ._amount_basis import AmountBasis
from ._amount_rule import AmountRule
from ._definition_cash import (
    DefinitionRow,
    _loan_payment_cash_from,
    _stated_amount,
)


def _own_figure(amount, kind: str, row_id: int) -> Decimal:
    """Return a row's OWN stored figure, refusing a row that carries none.

    The OWN arm shared by rule 1 (:func:`_own_answer`) and by
    :func:`~._amount_source._resolve_transfer_amount`, exactly as
    :func:`~._definition_cash._stated_amount` is the shared SERIES arm -- one
    per column the two tables carry, so neither pair can come to disagree
    about what "the row's own figure" means.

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


def _salary_answer(txn, basis: AmountBasis) -> Decimal:
    """Rule 2: a paycheck is worth what its salary profile pays for that period.

    Delegates to :func:`app.services.salary_row_pricing.salary_net_for` over
    the pass's :class:`~app.services.salary_row_pricing.SalaryPricing`, which
    since
    plan step **X-au-d** is the only producer of a ROW's amount: generation
    used to write a second copy of this derivation into ``estimated_amount``
    and it now declares the row instead.

    *That is the narrow claim and it is the true one.*  An adversarial review
    of X-au-d refuted the wider one this paragraph used to make -- that it is
    the only producer of the FIGURE -- because ``routes/salary/views`` and
    ``routes/salary/cockpit`` each built the same ``project_salary`` call over
    the same calendar to render their own breakdowns, so the derivation was
    written three times.  **That was finding N-443 and plan step salary:R14-a
    closed it**: all three now call
    :class:`app.services.income_service.ProfilePaychecks`.  The wider claim
    is still NOT true and a second adversarial review caught this sentence
    making it: ``tax_withholding_service`` and ``tax_report_service``
    derive breakdowns of their own over a single tax YEAR.  What R14-a
    made single is the CALENDAR-WIDE projection; what this function owns
    is still only the narrow claim -- what a ROW's amount is.

    **The refusal narrowed at that step and is stated as it now is.**  It
    fired where the app held two answers: the read-time producer scoped its
    profile lookup by SCENARIO while generation's own took the first active
    profile whatever its scenario, so a template driven by profiles in two
    scenarios was priced by one at write time and by another -- or by none --
    at read time.  There is no write-time resolution left to disagree with.
    What still refuses: no ACTIVE profile in the ROW's scenario names its
    template, the profile's projection does not cover the row's pay period, or
    the row is an EXPENSE on a salary-linked template
    (``salary_net_for`` takes income only).  Zero such rows on the 2026-08-12
    production clone and zero on the 2026-09-02 one.

    **It reads no STATUS, and that is plan step X-au-c2b's split.**  The map it
    used to index was built by a read-time repair, which filtered to Projected
    non-overridden rows -- so a Cancelled or hand-priced paycheck was refused
    here for a reason that has nothing to do with what a paycheck is worth.
    Pricing asks the definition; whether a row still counts is finding
    **N-262**'s separate question, answered above this rule by
    ``row_valuation.fixed_contribution``.  *That repair is deleted as of plan
    step X-au-d, so the split it protected is now simply the shape of the
    model: there is one producer and it reads no status.*

    **A HAND-PRICED paycheck never reaches this rule**, and that is what makes
    the status-blindness safe rather than merely tidy.  The edit doors state a
    typed figure through ``amount_ownership.state_own_amount``, which clears
    the declaration -- so such a row is OWN and rule 1 answers it.  ``is_override``
    decides nothing here (finding **N-262**): a row whose PERIOD alone was
    moved carries that flag and stays derived, which is why moving a paycheck
    re-prices it for the paycheck it was moved into.

    Args:
        txn: The salary income row being priced.
        basis: The read pass's basis; its ``salary`` derivation holds the
            answer, keyed on the row's template and pay period.

    Returns:
        The live net pay for the row's period.

    Raises:
        AmountUnresolvable: When the live recompute has no answer for this row.
        UnsupportedStateError: The row's profile is in a state the tax law
            does not list (plan step salary:X-at-3), from the pricer.
    """
    # Pylint: ``import-outside-toplevel`` -- the paycheck / tax stack stays off
    # this module's load path, the same reason ``amount_basis`` imports it at
    # call time (finding N-267).
    # pylint: disable=import-outside-toplevel
    from app.services.salary_row_pricing import salary_net_for
    net = salary_net_for(txn, basis.salary)
    if net is None:
        raise AmountUnresolvable(
            f"Transaction {txn.id} is priced by a salary profile and the live "
            "recompute answered nothing for it. Either no ACTIVE profile names "
            "its template in this row's scenario -- generation resolves the "
            "profile without scoping by scenario and the recompute scopes by "
            "it, so the two can disagree -- or the profile's projection does "
            "not cover this row's pay period, or the row is an expense on a "
            "salary template. The stored figure is not a fallback: it is the "
            "cache this rule exists to stop reading."
        )
    return net


def _template_answer(txn, _basis: AmountBasis) -> Decimal:
    """Rule 3: a recurring row is worth what its definition states on the day it is priced.

    That is its due date, but for one a card dated later
    (:attr:`~app.models._due_date.DueDatedMixin.priced_on`).

    Read off the price series the row names (``Transaction.series_number``), so a bill
    an old schedule left due keeps that schedule's price (**ruling#4960**).

    Takes the basis it does not read: the price series is a STORED fact
    resolved per row, not a live recompute that has to be batched.

    Args:
        txn: The template-generated row being priced.

    Returns:
        The definition's stated amount as of that day.

    Raises:
        AmountUnresolvable: See :func:`_stated_amount`.
    """
    return _stated_amount(
        txn.template, txn.priced_on, f"Transaction {txn.id}",
        series_number=txn.series_number, to_account_id=None,
    )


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


def _transfer_template_answer(xfer, _basis: AmountBasis) -> Decimal:
    """Rule 3, on a transfer: its definition states the price on the day it is priced.

    The transfer entry of :func:`_template_answer`'s arm, through the same
    shared producer (:func:`_stated_amount`), so a transfer and a transaction
    generated by definitions of the two kinds resolve their series the same
    way.

    Takes the basis it does not read: a price series is a STORED fact resolved
    per row, not a live recompute that has to be batched.

    Args:
        xfer: The template-generated transfer being priced.

    Returns:
        The definition's stated amount as of
        :attr:`~app.models._due_date.DueDatedMixin.priced_on`.

    Raises:
        AmountUnresolvable: See :func:`_stated_amount`.
    """
    return _stated_amount(
        xfer.template, xfer.priced_on, f"Transfer {xfer.id}",
        series_number=xfer.series_number, to_account_id=xfer.to_account_id,
    )


def _loan_payment_cash(xfer, basis: AmountBasis) -> Decimal:
    """Rule 4: a loan payment's transfer is worth what the loan says it costs.

    **THE CASH THAT LEAVES THE BANK, stated ONCE** (ruling **R-BAL10**, plan
    step X-au-f-2).  Two arms, one per MODE, and the mode is read off the
    settings row (``recurring_transfer_query.loan_payment_config``) rather than
    inferred from which map the row turned up in:

    * **derive mode** -- the cash is P&I plus the escrow in effect on the
      installment's own DUE date plus any standing extra, which
      ``LoanPricing.derive_cash`` computes from the loan's own resolution.  A
      ``None`` there means the loan would not resolve, and that REFUSES;
    * **manual mode** -- the operator owns the base cash, which is a STATED
      amount, so it is the definition's series (rule 3's arm, shared) plus the
      standing extra.

    **The standing extra is part of BOTH arms and lives on neither leg.**  It
    was added at the SHADOW before this step, which, once every leg reads its
    parent's figure (the read half of ruling **R-JM**, structural since plan
    step ``X-bi-6-1``), would give an owner who typed ``$1,325.00`` legs worth
    ``$1,425.00`` (manual) or ``$1,610.95`` (derive) -- the ``$174.10`` shape
    R-JM makes unrepresentable, and the reason R-BAL10 rejected keeping the
    base at the parent and the extra at the leg.  Worked, on P&I ``$1,400.00`` + escrow
    ``$110.95`` + extra ``$100.00``: parent and both legs ``$1,610.95``.

    **ONE ``round_money`` boundary per arm, over the WHOLE sum** (ruling
    **E-26**).  The derive arm sums three terms and rounds once inside
    :func:`._loan_installment._installment_cash`; the manual arm sums two and
    rounds here.  Composing either as a round of a round double-rounds, which
    is how a cutover advertised as byte-identical parts from its predecessor by
    a cent.

    **The derive arm reads no STATUS, and that is plan step X-au-c2b's split.**
    The map it used to index was built by the read-time repair, which filtered to
    Projected non-overridden shadows -- so a Cancelled or hand-priced loan
    payment was refused here as though its LOAN would not resolve, which is a
    different and alarming statement.  Whether a row still counts is finding
    **N-262**'s separate question, answered above this rule rather than inside
    it.

    **The mode is read rather than inferred, and an adversarial review is why.**
    The first draft answered "the live map when it has an entry, else the
    parent's series", which made a manual payment resolve TWO different ways:
    ``LoanPricing.live_cash`` priced a manual payment from
    ``shadow.estimated_amount + extra``, so a payment with a standing extra was
    answered from the stored column while the same payment without one was
    answered from its series.  On a shadow whose cache had drifted from its
    definition the two disagreed -- ``$1,400.00`` against ``$1,450.00`` on the
    review's reproduction -- and the arm that won was the one reading the column
    ruling R-FI exists to stop reading.  Neither arm reads a stored figure now.

    **The derive arm reads no wall clock, and plan step X-au-g-2b is what
    closed the last read.**  :class:`._loan_pricing.LoanPricing` pinned
    ``date.today()`` when the basis was built and resolved every payment's P&I
    against it -- finding **N-40** -- while the escrow beside it in the same
    sum already resolved on the payment's own due date.  Ruling **R-IJ** put
    both on the installment (as ruling D5 had put the escrow), so the
    derivation takes no date and the whole package makes no clock call --
    an AST census over every module in it, asserted by
    ``test_amount_source.test_which_rule_prices_a_row``'s
    ``TestTheAmountModelReadsNoClock``.

    **Only a seeded loan grades it, whatever a database holds**: the
    production harness, ``tests/manual/verify_amount_resolver.py``, resolves
    transaction rows alone, and this rule prices a TRANSFER.

    Args:
        xfer: The loan-payment transfer being priced.  Its ``due_date`` and its
            ``pay_period`` date the installment -- the parent's columns, which
            every leg reads rather than holds
            (:class:`~app.services.transfer_legs.TransferLeg`'s ``due_date``
            and ``pay_period``).
        basis: The read pass's basis; its ``loans`` derivation resolves the
            destination loan and holds its escrow history.

    Returns:
        The transfer's live cash.

    Raises:
        AmountUnresolvable: When a DERIVE-mode payment's loan will not resolve,
            or when a MANUAL payment's definition states no price.
    """
    return _loan_payment_cash_from(
        DefinitionRow(
            template=xfer.template,
            due_date=xfer.due_date,
            period_start=xfer.pay_period.start_date,
            to_account_id=xfer.to_account_id,
            series_number=xfer.series_number,
        ),
        basis, subject=f"Transfer {xfer.id}",
    )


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
    AmountRule.SALARY: _salary_answer,
    AmountRule.TEMPLATE: _template_answer,
}

# The same table for the OTHER row table, and the two are what make the five
# rules total across both.  A transfer takes rule 1, 3, 4 or the card's; a
# transaction takes rule 1, 2 or 3, rule 4 having stopped being a shadow rule at
# plan step X-au-f-2 (ruling **R-BAL10**).
# ``tests/test_services/test_amount_source/test_which_rule_prices_a_row.py``
# grades the UNION of the two against the enum -- so a rule with an answer in
# neither table is caught -- and each table's own key set besides, so a member
# added to :class:`AmountRule` has to arrive with a decision about BOTH rather
# than defaulting into one.
_TRANSFER_RULE_ANSWERS = {
    AmountRule.OWN: _transfer_own_answer,
    AmountRule.TEMPLATE: _transfer_template_answer,
    AmountRule.LOAN_PAYMENT: _loan_payment_cash,
    AmountRule.CARD_PAYMENT: _card_payment_answer,
}

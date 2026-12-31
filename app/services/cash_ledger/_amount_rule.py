"""
Shekel Budget App -- Cash ledger: WHICH RULE prices one row.

**The DECLARATION, and the refinement that picks between the rules it admits**
-- the half of ruling **R-FI**'s dispatch that classifies, split from the half
that answers (:mod:`._amount_source`) at plan step **X-au-f-2**, which took
that module past ``max-module-lines``.  The cut is by tier and it is the seam
the sibling's docstring already draws: *ownership is DECLARED and the
refinement is READ, and the split between the two is the design*.  Nothing here
resolves a figure, reads a price series or touches a live producer; it answers
which of the six rules owns a row's amount and nothing else.

**The alternative was shaving prose, and this project has already ruled against
it**: *"three lines of headroom is not a design, and the structural answer is a
package with one private leaf per verb"* (``transaction_service`` package
docstring), restated by :mod:`._amount_basis` when the same ceiling forced the
same choice at plan step X-au-j.

**TWO ROW TABLES, two classifiers, and neither takes all six rules.**
:func:`amount_rule` classifies a ``budget.transactions`` row and can answer
rules 1, 2, 3 and the tax return's; :func:`transfer_amount_rule` classifies a
``budget.transfers`` row and can answer rules 1, 3, 4 and the card's.  Rule 2
needs a salary profile, which names a TRANSACTION template, and rule 4 belongs
to the TRANSFER classifier since ruling **R-BAL10** (it was a shadow rule until
plan step X-au-f-2), as the card's rule has since it arrived (plan step
``credit_card:CC-6``).  An earlier fifth rule, *= my parent*, priced a
transfer's two shadow rows from their transfer; plan step
``balance:X-bi-6-4d-2`` deleted the shadows (ruling **R-BAL166**), and plan
step ``balance:X-bi-6-5`` deleted the rule with the ``parent_transfer``
relation that declared it.

**And ONE reading of a transfer DEFINITION** (ruling#4548):
:func:`transfer_definition_rule` says which of the card's rule, rule 4 or
rule 3 prices a definition's rows, and every reader that prices a transfer
definition asks it.  The transfer classifier asks it of a row's template, the
estimate's pricer (:func:`._definition_cash.definition_cash_by_row`) of an
occurrence no row answers yet, and the Recurring and savings pages' pricer
(``definition_price.todays_price``) of the definition on the read
pass's day.  Until that ruling each of the three decided it its own way, and
plan step ``credit_card:CC-6`` taught the card's rule to two of them.  The
estimate's was the one left, so it sent a card's payment past the last saved
paycheck to rule 3, which refused it as a derived amount without naming the
card.

Nothing here imports from :mod:`._amount_source`, so the split introduces no
cycle: this module is strictly below it.  Boundary discipline (``CLAUDE.md``
Architecture / B6-01): ORM rows in, an :class:`AmountRule` out; no Flask
import, no writes, no query of its own.
"""

from enum import Enum

from app import ref_cache
from app.enums import AmountSourceEnum
from app.models.transfer_template import TransferTemplate
from app.services import amount_ownership, template_amount_service


class AmountRule(Enum):
    """Which of ruling R-FI's sources a row's amount comes from.

    The dispatch key.  An explicit enum rather than a pair of link tests, because
    the rules are not a partition over the links -- see :mod:`._amount_source`'s
    docstring for the subset relations (rules 2 and 4, the card's and the tax
    return's are each a subset of rule 3) that make the refinement order load-bearing; they stayed
    there when this module was split from it.

    **It is NOT what the ``amount_source_id`` column stores, and a first draft of
    this docstring said it was.**  That column names the RELATION that prices a
    row -- its definition (:class:`app.enums.AmountSourceEnum`) -- and the
    refinement between TAX_RETURN, SALARY
    and TEMPLATE for a transaction, or between LOAN_PAYMENT and TEMPLATE for a
    transfer, is a property of the DEFINITION rather than of the row, resolved
    live here.  Storing the rule
    would put a definition-level fact on every generated row, where two live
    routes falsify it (ruling **R-FK**, plan step X-au-c1).

    **The OWN member is the one that IS the column** (finding **N-262**, closed
    at plan step X-au-c2): a row owns its amount exactly when it carries no
    source, which is the same NULL-ness ``ck_transactions_amount_ownership``
    pairs with carrying a figure.  Before that leaf this member was inferred from
    ``is_override`` and from having left Projected -- states the CHECK cannot see
    -- so the schema and this dispatch could disagree about the same row.  The
    status gate now sits ABOVE the resolver rather than inside it: an excluded row
    is worth ``$0.00`` whatever prices it, and asking a Projected-only producer
    about a Cancelled row is how that used to become a refusal
    (:func:`app.services.cash_ledger.contributed_amount`).
    """

    OWN = "own"
    SALARY = "salary"
    TEMPLATE = "template"
    LOAN_PAYMENT = "loan_payment"
    CARD_PAYMENT = "card_payment"
    TAX_RETURN = "tax_return"


def amount_rule(txn) -> AmountRule:
    """Return which of R-FI's rules owns *txn*'s amount.

    **One question to the COLUMN, then one to the DEFINITION.**  A row that
    carries no ``amount_source_id`` owns its figure and is priced by rule 1
    (:func:`app.services.amount_ownership.owns_its_amount`, the NULL test the
    ownership CHECK is written over, which the amount model's price-input
    check asks too: ``_input_graph._names_its_pricing_relation``); a
    row that carries one names the RELATION that prices it, and the refinement
    inside a definition -- TAX_RETURN, SALARY or TEMPLATE -- is read live off
    the definition itself.  The refinement order is the rule: the first two are
    tested before TEMPLATE because each names an ordinary transaction
    template, and testing them the other way round would place every paycheck
    as a template row.  A loan payment's rule 4 is the TRANSFER classifier's
    since ruling **R-BAL10** (:func:`transfer_amount_rule`).

    **Nothing here reads ``is_override``, ``is_projected`` or ``is_deleted``, and
    that is finding N-262's fix** (plan step X-au-c2).  Those three are facts
    about whether a row COUNTS and about who last touched it, not about who owns
    its figure, and inferring ownership from them let four live doors write a row
    ``ck_transactions_amount_ownership`` admits and this dispatch refused -- the
    module docstring names all four.  What replaced them is the one statement of
    ownership the model has.  Two consequences worth stating because they used to
    be arms:

    * a row a human RE-PRICED owns its figure because the write door CLEARS its
      source and stores the typed amount, not because ``is_override`` is set --
      so the flag can go on carrying its other three facts (finding **N-238**,
      plan step X-au-h) without touching pricing;
    * a SETTLED row is priced by this dispatch like any other, because plan step
      X-au-c3 writes NO plan column at a settle -- what moved is recorded beside
      the plan, not into it.  No money reader asks this about a settled row:
      ``row_valuation.fixed_contribution`` answers from the record first, and the
      dispatch is reached only for a row whose money has not moved.

    **Soft deletion does not change the answer, deliberately.**  Being deleted is
    a statement about whether the row counts, and making it flip the rule would
    force ``amount_source_id`` to be REWRITTEN on every delete and restore -- a
    derived column beside a second writer, the shape this arc exists to remove.
    A deleted derived row resolves like any other and contributes nothing either
    way; the backfill's refusal to MINE a deleted row (migration
    ``a9d3c15e7f42``) is a question about evidence, not about ownership.

    Args:
        txn: The :class:`~app.models.transaction.Transaction` to classify.  Its
            ``template`` relationship is read only when it DECLARES that
            relation, so an undeclared row costs no lazy load at all.

    Returns:
        The :class:`AmountRule` that prices this row.

    Raises:
        KeyError: When the row names a relation this dispatch has no rule for.
            Unreachable through the FK, which admits only the seeded
            :class:`~app.enums.AmountSourceEnum` members; it is how a member
            ADDED without a rule beside it fails loudly instead of falling
            through to whichever branch happened to be last.
    """
    if amount_ownership.owns_its_amount(txn):
        return AmountRule.OWN
    return _RELATION_RULES[_declared_relation(txn.amount_source_id)](txn)


def _declared_relation(source_id: int) -> AmountSourceEnum:
    """Return the :class:`~app.enums.AmountSourceEnum` member *source_id* names.

    The id-to-member direction ``ref_cache`` does not publish, because every
    other consumer of a ref table compares a stored id against a cached one and
    needs no reverse map.  This dispatch is the exception: it branches on WHICH
    relation a row declared, so it must turn the stored id back into the member
    the rules are written against.  Derived from ``ref_cache.amount_source_id``
    rather than from a second query, so the two directions cannot disagree.

    Args:
        source_id: A row's stored ``amount_source_id`` (never ``None`` -- the
            caller has already tested for the OWN state).

    Returns:
        The member that id names.

    Raises:
        KeyError: When no member maps to *source_id*.  The FK to
            ``ref.amount_sources`` makes that unreachable for a seeded database.
    """
    return {
        ref_cache.amount_source_id(member): member
        for member in AmountSourceEnum
    }[source_id]


def _rule_within_definition(txn) -> AmountRule:
    """Refine the TEMPLATE relation into the tax return's rule, rule 2 or rule 3.

    A definition prices its rows through the tax return it names, through a
    salary profile that names it or through its own effective-dated series, and
    which of them is a fact about the DEFINITION read at this moment --
    archiving the profile is what moves a template from the second to the third.

    ``template is None`` beside a declared relation is TEMPLATE, and that answer
    REFUSES one tier down (:func:`_stated_amount`).  The guard is an ORM
    state, not a stored one: a row whose definition was deleted in this
    session before the flush still WAS generated by one, and asking the
    salary predicate about ``None`` would raise ``AttributeError`` -- an
    unhandled crash where every other unanswerable shape here raises the arc's
    own refusal.  Found by an adversarial review at plan step X-au-b.  Since
    plan step ``balance:X-bi-7d-2`` the database cannot STORE the pairing
    (``fk_transactions_template_id`` is ON DELETE RESTRICT), so the flush
    that would have nulled the link is refused instead; the in-session
    window before it is what this guard still covers.

    Args:
        txn: A row declaring :attr:`~app.enums.AmountSourceEnum.TEMPLATE`.

    Returns:
        :attr:`AmountRule.TAX_RETURN`, :attr:`AmountRule.SALARY` or
        :attr:`AmountRule.TEMPLATE`.
    """
    return definition_rule(txn.template, None)


def definition_rule(template, to_account_id: int | None) -> AmountRule:
    """Return which rule prices a row of *template*, saved or not.

    The readings of a definition put together: a bill's or an income's is the tax return's
    where it names one (``template_amount_service.is_tax_return_template``, a column of its
    own, so it is asked first), rule 2 where a profile drives it
    (:func:`is_paycheck_definition`) and rule 3 where neither does, and a transfer's is
    :func:`transfer_definition_rule`'s.  Both row classifiers refine by it and
    ``definition_cash_by_row`` dispatches on it, so a row is priced by the same rule before it
    is saved and after.  The Recurring page's figure for one of an item today dispatches on it
    too (``definition_price.todays_price``).

    Args:
        template: The definition, whose kind says which of the two it is; ``None`` for a row
            whose definition was deleted in this session, which rule 3 refuses.
        to_account_id: The account a transfer's row pays into; ``None`` for a bill or income,
            which pays into none.

    Returns:
        Any :class:`AmountRule` but :attr:`AmountRule.OWN`, a figure no definition has.
    """
    if isinstance(template, TransferTemplate):
        return transfer_definition_rule(template, to_account_id)
    if template_amount_service.is_tax_return_template(template):
        return AmountRule.TAX_RETURN
    return (
        AmountRule.SALARY if is_paycheck_definition(template) else AmountRule.TEMPLATE
    )


def is_paycheck_definition(template) -> bool:
    """Return whether *template* is a paycheck definition, priced by rule 2.

    The template half of :func:`_rule_within_definition`, and the ONE
    reading of the salary refinement (plan step ``pay_calendar:C9``,
    task#3940), the twin of :func:`is_loan_payment_definition`: the row
    classifier asks it of its template, and the balance seam's estimate asks
    it of a definition whose row does not exist yet
    (:func:`._definition_cash.definition_cash_by_row`), so the
    two decide rule 2 the same way by construction.

    Args:
        template: A transaction template, or ``None`` for a row whose
            definition was deleted in this session (see
            :func:`_rule_within_definition`).

    Returns:
        ``True`` when an active salary profile drives the definition's
        amounts.
    """
    return (
        template is not None
        and template_amount_service.is_salary_linked_template(template)
    )


def _rule_within_transfer_definition(xfer) -> AmountRule:
    """Refine a TRANSFER's TEMPLATE relation into the card's rule, rule 4 or rule 3.

    The transfer twin of :func:`_rule_within_definition`: a row declaring its
    definition is priced by whichever rule prices that definition's rows, so
    it asks the one reading of the definition (:func:`transfer_definition_rule`,
    ruling#4548) of its own template.  A typed-over row never arrives
    here, because it declares no relation at all.

    Args:
        xfer: A :class:`~app.models.transfer.Transfer` declaring
            :attr:`~app.enums.AmountSourceEnum.TEMPLATE`.

    Returns:
        :attr:`AmountRule.CARD_PAYMENT`, :attr:`AmountRule.LOAN_PAYMENT` or
        :attr:`AmountRule.TEMPLATE`.
    """
    return definition_rule(xfer.template, xfer.to_account_id)


def transfer_definition_rule(template, to_account_id: int | None) -> AmountRule:
    """Return which of the card's rule, rule 4 or rule 3 prices *template*'s row into an account.

    **The ONE reading** (ruling#4548), and the one place the two
    settings-row tests are composed: the transfer classifier asks it of a
    row's template (:func:`_rule_within_transfer_definition`), the estimate's
    pricer of an occurrence no row answers yet
    (:func:`._definition_cash.definition_cash_by_row`), and the Recurring and
    savings pages' pricer of the definition on the read pass's day
    (``definition_price.todays_price``), so a definition's rows, its
    estimate and its figure on those pages cannot be priced by two rules.
    Each pricer dispatches on the answer through a table keyed by the rule,
    and the suite grades each table against the rules this answers
    (``tests/test_services/test_amount_source/test_which_rule_prices_a_row.py``),
    so a fourth kind arrives at all three or fails there.

    A fact about the DEFINITION, read at this moment.  Ruling **R-FK** is why
    it stays a live read: ``routes/loan/payment_transfer.track_payment``
    flips a payment into derive mode in one click, so a stored rule would
    name a producer that no longer answers.

    * **The card's rule** (plan step ``credit_card:CC-6``): a definition
      carrying card-payment settings has its rows worked out inside the
      card's balance (:func:`is_card_payment_definition`).
    * **Rule 4** (ruling **R-BAL10**, plan step X-au-f-2): a definition
      carrying loan-payment settings.  Both of its modes are transfer-level
      answers: derive mode is the contract's cash on the installment's own
      due date, manual mode the definition's dated series price, and BOTH
      carry the standing ``extra_principal`` because it is part of the cash
      that leaves the bank.  A payment in EITHER mode takes rule 4 -- the
      mode picks the arm, not the rule -- which is why the test is
      :func:`is_loan_payment_definition` (a settings row exists) rather than
      ``derive_from_loan``.  Only a row into the loan is one
      (:func:`is_before_its_loan`, step#5218).
    * **Rule 3** otherwise: the definition's own effective-dated series.  A
      transfer into a card with no settings row is one of these, a fixed
      payment or an extra one (ruling#2666).

    Each settings test is asked before rule 3 because each names a subset of
    the definitions rule 3 would otherwise take.  The card's is asked first,
    as the row classifier asked it before this reading was lifted out of it.
    No door writes both settings rows on one definition: the loan's doors
    write a loan payment's onto a transfer into the loan
    (``routes/loan/payment_transfer``), the card's write a card payment's
    onto a transfer into a revolving card (``card_payoff``), and
    ``ck_account_types_revolving_is_plain`` keeps those two kinds apart.
    **The database does not refuse the pair**: its triggers hold a card
    payment's settings to a transfer into a card
    (:mod:`app.card_only_infrastructure`), but nothing holds a loan
    payment's to a transfer into a loan, so a loan payment's settings row
    committed on a card's definition stands (plan step ``credit_card:CC-6``'s
    review did it; finding#4587, owned by step#2311, which
    keys the settings row to its loan), and such a definition prices by
    the card's rule, asked first.

    **Kind-agnostic, for the reason both predicates give**: a transaction
    template carries neither settings row and reads rule 3, which is what
    ``todays_price`` asks for a definition no paycheck prices.  ``None``,
    the template of a transfer whose definition was deleted in this session,
    reads rule 3 too, and rule 3 refuses it one tier down.

    Args:
        template: A transfer template, a transaction template, or ``None``.
        to_account_id: The account the row being priced pays into, or ``None``
            for a transaction template's, which pays into none.

    Returns:
        :attr:`AmountRule.CARD_PAYMENT`, :attr:`AmountRule.LOAN_PAYMENT` or
        :attr:`AmountRule.TEMPLATE`.
    """
    if is_card_payment_definition(template):
        return AmountRule.CARD_PAYMENT
    if is_loan_payment_definition(template) and not is_before_its_loan(
        template, to_account_id,
    ):
        return AmountRule.LOAN_PAYMENT
    return AmountRule.TEMPLATE


def transfer_amount_rule(xfer) -> AmountRule:
    """Return which of R-FI's rules owns *xfer*'s amount.

    The TRANSFER twin of :func:`amount_rule`, and it asks the two questions in
    the same order for the same reasons: the ``amount_source_id`` COLUMN says
    whether the row owns its figure or names the relation that prices it, and
    the refinement WITHIN a declared relation is read live off the definition
    (:func:`_rule_within_transfer_definition`).

    **Four of the six rules can apply here and two cannot.**  A transfer
    takes rule 1 (its own figure), rule 3 (its definition's dated series),
    rule 4 (a loan payment's cash, since plan step X-au-f-2 -- ruling
    **R-BAL10**) or the card's (a card's worked-out payment, since plan step
    ``credit_card:CC-6``).  It cannot take rule 2, which prices a paycheck and
    needs a salary profile naming a TRANSACTION template, nor the tax return's,
    which a transaction template alone can name.  The other table's
    classifier takes neither rule 4 nor the card's.

    Args:
        xfer: The :class:`~app.models.transfer.Transfer` to classify.  Its
            ``template`` relationship is read only when it DECLARES one, so an
            undeclared transfer costs no lazy load at all.

    Returns:
        The :class:`AmountRule` that prices this transfer.

    Raises:
        KeyError: When the row names a relation this dispatch has no rule for,
            exactly as :func:`amount_rule` does and for the same reason.
    """
    if amount_ownership.owns_its_amount(xfer):
        return AmountRule.OWN
    return _TRANSFER_RELATION_RULES[
        _declared_relation(xfer.amount_source_id)
    ](xfer)


def is_loan_payment_definition(template) -> bool:
    """Return whether *template* is a loan-payment definition.

    The ONE reading of the settings-row test (plan step **R16-b-2**, ruling
    **R-R67**): a
    :class:`~app.models.loan_payment_settings.LoanPaymentSettings` row hangs
    off the definition (decision B), the fact :mod:`._loan_pricing` keys its
    live-derive machinery on.  Read live off the relationship rather than
    remembered, so a template switched between modes changes rule at that
    moment.  Which rule prices a definition composes it with the card's test
    in one place (:func:`transfer_definition_rule`, ruling#4548), which
    the row classifier, the estimate and the Recurring page all ask, so they
    decide rule 4 the same way by construction.  A reader asking only whether
    a definition is a loan payment, not what prices it, asks this directly.

    ``getattr`` on the relationship rather than attribute access, for the
    reason :func:`app.services.recurring_transfer_query.destination_account`
    gives for the FK column: a recurring definition is a ``TransferTemplate``
    or a ``TransactionTemplate``, the second carries no settings row at all,
    and a kind-agnostic reader answers ``False`` for it rather than raising.

    Args:
        template: A transfer template, a transaction template, or ``None``
            for a transfer with none.

    Returns:
        ``True`` when a loan payment's settings drive the definition's cash.
    """
    if template is None:
        return False
    return getattr(template, "settings", None) is not None


def is_before_its_loan(template, to_account_id: int | None) -> bool:
    """Return whether a row of loan payment *template* pays the account it paid before.

    $300.00 a month into Savings, moved to the loan from Mar 1 and set to follow it, is
    still $300.00 into Savings on Feb 1: the loan's settings price what the loan is paid,
    and the definition's own prices the rest.  The loan is the account the definition pays
    now, since one holding a loan's settings never leaves it
    (``_loan_destination.LOAN_PAYMENT_CANNOT_CHANGE_DESTINATION``).

    Args:
        template: The row's definition.
        to_account_id: The account the row pays into, or ``None`` for a bill's.

    Returns:
        ``False`` for every row of a definition that is no loan payment.
    """
    return (
        is_loan_payment_definition(template)
        and to_account_id != template.newest_to_account_id
    )


def is_card_payment_definition(template) -> bool:
    """Return whether *template* is a card's worked-out payment.

    The ONE reading of the settings-row test for the card's rule (plan step
    ``credit_card:CC-6``), :func:`is_loan_payment_definition`'s twin and for its
    reason.  Which rule prices a definition composes the two in one place
    (:func:`transfer_definition_rule`, ruling#4548), so every pricer
    decides the card's rule the same way by construction; a reader asking only
    whether a definition is a card's payment, not what prices it, asks this
    directly.  A transfer into a card with
    no settings row is an ordinary transfer, a fixed payment or an extra one
    (ruling#2666), which rule 3 prices.

    ``getattr`` for the reason its twin gives: a kind-agnostic reader may hold a
    transaction template, which carries no such row.

    Args:
        template: A transfer template, a transaction template, or ``None``
            for a transfer with none.

    Returns:
        ``True`` when the card works out the definition's rows.
    """
    if template is None:
        return False
    return getattr(template, "card_payment_settings", None) is not None


# WHICH RULE a declared relation refines into, keyed by the relation itself.  The
# same shape as ``_RULE_ANSWERS`` above and for the same reason: a member added
# to :class:`~app.enums.AmountSourceEnum` raises at this lookup instead of
# silently taking whichever branch an ``if`` chain happened to end on.
# ``tests/test_services/test_amount_source/test_which_rule_prices_a_row.py``
# grades the table against the enum, so the completeness is a predicate rather
# than a comment.
_RELATION_RULES = {
    AmountSourceEnum.TEMPLATE: _rule_within_definition,
}

# WHICH RULE a declared relation refines into for a TRANSFER.  It holds the one
# member the transaction table holds, refined the transfer's way: a transfer's
# definition is a card's worked-out payment, a loan payment or prices from its
# series (:func:`transfer_definition_rule`), where a transaction's is a tax
# return's, a paycheck or prices from its series.  It held one member
# where the transaction table held two until plan step ``balance:X-bi-6-5``
# deleted ``PARENT_TRANSFER``, which no transfer could declare, and the
# refusal that named it.  A member added to
# :class:`~app.enums.AmountSourceEnum` raises ``KeyError`` at this lookup
# until it arrives with a rule here or a refusal in
# :func:`transfer_amount_rule`, exactly as at ``_RELATION_RULES``; the suite
# grades this table against the enum, so the decision is made where the member
# is added.
_TRANSFER_RELATION_RULES = {
    AmountSourceEnum.TEMPLATE: _rule_within_transfer_definition,
}

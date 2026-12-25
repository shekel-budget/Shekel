"""What an owner SAYS about one merchant, and what a place they chose would say.

Split out of :mod:`._stating` at step#1247, whose module is the door that
records one.  This holds the value the door takes, and the answer each place a
line can go would STATE: the Reconcile receipt offers *always, for this
merchant* beside what the owner just did, so something has to say which of
ruling **R-GI**'s answers that is.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in,
frozen dataclasses out, no Flask import, no query, no clock read.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.enums import CardItemKindEnum

from ._creations import NewEnvelope, PurchaseDestination
from ._rules import RuleAnswer


@dataclass(frozen=True)
class RuleSubmission:
    """What the owner submitted about ONE merchant.

    Ids and names only, and no line and no figure: stating a rule is not an
    act on money, and the door re-derives everything it checks from the ids.

    **It names no OWNER and no ACCOUNT**, for the reason
    :class:`~._creations.PurchaseCreation` states: whose account this is, is the
    route's one proved statement, and a submission carrying its own pair would
    be a second one that could disagree with it.

    Attributes:
        merchant_id: Which merchant this answers for.  **The id and not the
            name** (plan step ``bank_import:X-gd-1``): the form used to post
            the bank's own string back, so the door's whole defence against a
            crafted merchant was a scope comparison in Python; it posts the
            merchant ROW now, which ``fk_merchant_rules_merchant_account``
            holds to this account.
        answer: The answer.  **Not optional, and ruling R-GS is why**: there
            is no withdrawal, so there is no submission that means *forget what
            I said*.  The screen's do-nothing option means *I am not stating
            anything about this merchant*, which the route drops before this
            door sees it -- an act on no row does not travel as a value.
        template_id: For :attr:`RuleAnswer.TEMPLATE`.
        envelope_name: For :attr:`RuleAnswer.NEW_ENVELOPE`.
        category_id: Likewise.
        income_category_id: For :attr:`RuleAnswer.INCOME_CATEGORY` -- what a
            DEPOSIT from this merchant IS (**R-HT(a)**), which is a different
            question from ``category_id``'s and therefore a different field.
        card_item: For :attr:`RuleAnswer.CARD_ITEM` -- which of the card's
            items this merchant's lines are (step#1247).

    **The five fields below are read only for the answer that uses them**
    (:func:`~._stating._columns_of`), so a submission pairing
    :attr:`RuleAnswer.NEVER` with a ``template_id`` writes a *never a purchase*
    row rather than a template one.  It used to copy every one onto the row unconditionally,
    which made this a public door whose stored row could contradict its own
    stated answer if a caller paired them wrong -- reachable only by a caller
    inside this app, and this is the shape the project fixes structurally
    rather than by asking callers to be careful.

    **Not** :class:`~._rules.StandingRule`, **which is what is STORED**: that
    one's fields are guaranteed to agree with its answer by the model's CHECKs,
    and its answer is DERIVED from them.  This is an unvalidated wire value
    whose answer is STATED, so the two are separate types and the guarantee
    stays with the reader that has it.
    """

    merchant_id: int
    answer: RuleAnswer
    template_id: "int | None" = None
    envelope_name: "str | None" = None
    category_id: "int | None" = None
    income_category_id: "int | None" = None
    card_item: "CardItemKindEnum | None" = None


def rule_naming(
    merchant_id: int, destination: PurchaseDestination,
) -> RuleSubmission:
    """Return the standing rule that names *destination*, for *merchant_id*.

    Plan step ``bank_import:X-gj-1b``.  **The INVERSE of**
    :attr:`~._placement.Placement.select_value`, and the one statement of it:
    the Reconcile card's ADD tab offers *always, for this merchant* beside the
    destination the owner just chose, so something has to say which of ruling
    **R-GI**'s answers that destination IS.

    **Every destination a line can be filed into names a DEFINITION since the
    one-definition cutover** (plan step ``balance:X-bi-7d-2``): a
    :class:`~._creations.PurchaseDestination` is built from a row that
    ``tracks_purchases``, which is the definition's flag and ``False`` for a
    row with none, so the answer is :attr:`RuleAnswer.TEMPLATE` -- generated
    by a recurring definition or placed by a rule-less one (a grid one-off's,
    a bank-born envelope's) -- which
    :func:`~._placement._template_placement` resolves to that definition's
    row in whatever period the line falls in, PLACING one where the paycheck
    holds none of a rule-less definition (ruling **R-BAL24**, leaf 7b-3 of
    ``balance:X-bi-7b``): the identity across periods ruling **R-GA** says a
    rule needs.

    It carried a second arm until that cutover: a LEGACY link-less row --
    no definition to name -- was named by :attr:`RuleAnswer.NEW_ENVELOPE`
    with its own name and category, which
    :func:`~._placement._new_envelope_placement` then converged on (measured
    2026-08-30 on the developer's own account: 223 of his 256 offerable
    destinations carried a template and 33 did not, every one of the 33
    minted by a new-envelope answer).  The cutover minted each of those a
    definition and the arm went with them; ``PurchaseDestination.template_id``
    is ``int`` since, so the shape cannot be spelled.  A NEW envelope is
    :func:`rule_creating`'s answer, from a :class:`~._creations.NewEnvelope`
    rather than a destination row.

    **It was keyed on ``recurs`` from leaf 7b-1 to leaf 7b-2**, because a
    TEMPLATE answer naming a definition that generates nothing resolved
    UNRESOLVED in every other paycheck until 7b-3 made such a definition a
    rule's destination in its own right; the key went with that.

    So there is no refusal arm here, and a card need not withhold the control
    for some destinations and offer it for others -- which is the shape this
    package refuses to render.

    Args:
        merchant_id: The merchant the rule answers for.
        destination: The budget line the owner chose
            (:class:`~._creations.PurchaseDestination`).

    Returns:
        The :class:`RuleSubmission`.  It is not recorded here:
        :func:`~._stating.state_rules` is the door, and it re-derives
        everything it checks.
    """
    return RuleSubmission(
        merchant_id=merchant_id,
        answer=RuleAnswer.TEMPLATE,
        template_id=destination.template_id,
    )


def rule_creating(merchant_id: int, envelope: NewEnvelope) -> RuleSubmission:
    """Return the standing rule that creates *envelope*, for *merchant_id*.

    Plan step ``bank_import:X-gj-1b``.  The other half of
    :func:`rule_naming`, for the arm where the owner picked *a new envelope*
    rather than one this period already holds -- the same answer, stated from
    what they typed rather than from a row.

    Args:
        merchant_id: The merchant the rule answers for.
        envelope: What the owner asked to create
            (:class:`~._creations.NewEnvelope`).

    Returns:
        The :class:`RuleSubmission`.
    """
    return RuleSubmission(
        merchant_id=merchant_id,
        answer=RuleAnswer.NEW_ENVELOPE,
        envelope_name=envelope.name,
        category_id=envelope.category_id,
    )


def rule_recording(
    merchant_id: int, card_item: CardItemKindEnum,
) -> RuleSubmission:
    """Return the standing rule that records *merchant_id*'s lines under a card's item.

    step#1247.  :func:`rule_naming`'s sibling for the arm where the owner said
    what the money IS, the card's interest or a fee, rather than which
    envelope takes it.

    Args:
        merchant_id: The merchant the rule answers for.
        card_item: Which of the card's items.

    Returns:
        The :class:`RuleSubmission`.
    """
    return RuleSubmission(
        merchant_id=merchant_id,
        answer=RuleAnswer.CARD_ITEM,
        card_item=card_item,
    )

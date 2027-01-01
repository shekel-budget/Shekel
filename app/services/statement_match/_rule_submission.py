"""What an owner SAYS about one merchant, and what a place they chose would say.

Split out of :mod:`._stating` at step#1247, whose module is the door that
records one.  This holds the value the door takes, and the answer each place a
line can go would STATE: the Reconcile page asks *Always put La Cocina there?*
under the line just answered (:mod:`._offered_rules`), so something has to say
which of ruling **R-GI**'s answers that is.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in,
frozen dataclasses out, no Flask import, no query, no clock read.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.enums import CardItemKindEnum

from ._creations import NewEnvelope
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


def rule_naming(merchant_id: int, template_id: int) -> RuleSubmission:
    """Return the standing rule that sends *merchant_id*'s money to one envelope.

    Every envelope a line can go in has a definition, its template (plan step
    ``balance:X-bi-7d-2``), and the rule names that rather than one paycheck's row of it: it
    is what a line of any later paycheck is filed into, and a definition that repeats by no
    rule of its own has a row placed where the paycheck holds none
    (:func:`~._placement._template_placement`, ruling **R-BAL24**).

    Args:
        merchant_id: The merchant the rule answers for.
        template_id: The envelope's template.

    Returns:
        The :class:`RuleSubmission`.  It is not recorded here:
        :func:`~._stating.state_rules` is the door, and it re-derives
        everything it checks.
    """
    return RuleSubmission(
        merchant_id=merchant_id,
        answer=RuleAnswer.TEMPLATE,
        template_id=template_id,
    )


def rule_creating(merchant_id: int, envelope: NewEnvelope) -> RuleSubmission:
    """Return the standing rule that creates *envelope*, for *merchant_id*.

    Plan step ``bank_import:X-gj-1b``.  The other half of
    :func:`rule_naming`, for the arm where the owner picked *a new envelope*
    rather than one this period already holds, stated from what they typed.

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

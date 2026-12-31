"""*Always put La Cocina there?*: the rule a line's answer could be, asked under the line.

step#7759 (the picture Josh picked, ruling#7757).  A purchase put in an envelope says where
that store's money went this time, and one press can make it the answer every time.

* **It is asked about what was SAVED** (ruling#184): from what the door says it applied
  (:attr:`~._outcome.BatchOutcome.applied`), which names the store it filed for.  A rule read
  from what was pressed would outlive a purchase the door refused, and the next import would
  file that store with no press at all.
* **Only for a store with no rule yet** (a recorded Decision).  A rule he has given is changed
  where his rules are listed.
* **Only where the rule door would take it.**  A line can go in an envelope whose template is
  archived, and no rule may name one.

It offers and never states: the press posts to the one rule door
(:func:`~app.routes.accounts._statement_rules.record_submitted_rules`).

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain data in, frozen
values out, no Flask import.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ._item_lines import item_token
from ._rule_submission import (
    RuleSubmission,
    rule_creating,
    rule_naming,
    rule_recording,
)
from ._rules import RuleView

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from collections.abc import Iterable, Mapping

    from ._creations import PurchaseCreation
    from ._outcome import AppliedItem
    from ._scope import ReviewScope


@dataclass(frozen=True)
class AlwaysOffer:
    """One rule a saved line could become.

    Attributes:
        merchant: The store's name, for the question.
        rule: What a Yes records.
    """

    merchant: str
    rule: RuleSubmission

    @property
    def item_value(self) -> "str | None":
        """Return what the form sends for one of the card's items.

        Returns:
            Its token (:func:`~._item_lines.item_token`), or ``None`` for a rule that names
            an envelope.
        """
        kind = self.rule.card_item
        return None if kind is None else item_token(kind)


def always_offers(
    creations: "Iterable[PurchaseCreation]", applied: "Iterable[AppliedItem]",
    scope: "ReviewScope",
) -> "dict[int, AlwaysOffer]":
    """Return the rule each saved purchase could become, by its bank line's id.

    Args:
        creations: The purchases one press asked for.
        applied: What the doors saved.
        scope: The pass they ran against, whose envelopes say which template each is of.

    Returns:
        One :class:`AlwaysOffer` for each purchase that was saved, is of a store with no rule,
        and went where a rule may point.  Empty where nothing was, and no query is then made.
    """
    filed = {
        line_id: item.merchant
        for item in applied if item.merchant is not None
        for line_id in item.line_ids
    }
    if not filed:
        return {}
    view = RuleView.build(scope.accounts)
    templates = {
        one.transaction_id: one.template_id
        for one in scope.destinations if one.template_id in view.template_names
    }
    offers = {}
    for creation in creations:
        merchant = filed.get(creation.line_id)
        if merchant is None or merchant.merchant_id in view.rules:
            continue
        rule = _rule_saying(creation, merchant.merchant_id, templates)
        if rule is not None:
            offers[creation.line_id] = AlwaysOffer(merchant=merchant.name, rule=rule)
    return offers


def _rule_saying(
    creation: "PurchaseCreation", merchant_id: int, templates: "Mapping[int, int]",
) -> "RuleSubmission | None":
    """Return the rule that would send a store's money where one purchase went.

    Args:
        creation: The purchase.
        merchant_id: Its store.
        templates: The template of each envelope a rule may name, by the envelope's id.

    Returns:
        The rule, or ``None`` for an envelope no rule may name.
    """
    if creation.new_envelope is not None:
        return rule_creating(merchant_id, creation.new_envelope)
    if creation.card_item is not None:
        return rule_recording(merchant_id, creation.card_item)
    template_id = (
        creation.template_id if creation.template_id is not None
        else templates.get(creation.transaction_id)
    )
    return None if template_id is None else rule_naming(merchant_id, template_id)

"""One merchant and what the owner has said about it, and the answers they may give.

Read by the merchants page (:mod:`._directory`, ruling **bank_import:R-IC**): each merchant's
row, and the option list its chooser offers.  It moves no money, and the door an answer is
given through is :func:`~._stating.state_rules`.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain
data in, frozen dataclasses out, no Flask import, no query -- every fact it
needs arrives on a :class:`~._rules.RuleView` or a
:class:`~._bars.CreationBars`.
"""

from __future__ import annotations

from dataclasses import dataclass

from ._bars import CreationBars
from ._item_lines import ITEM_LABELS
from ._rules import StandingRule, RuleView


@dataclass(frozen=True)
class Unofferable:
    """What a stored answer NAMES that the picker cannot show, by arm.

    **One value because it is one fact**: a rendered select submits the option
    carrying ``selected``, and its FIRST when none does -- so an answer whose
    subject is missing from the option list is submitted as something the owner
    never chose.  Each arm gets an option of its own carrying the stored value,
    and the two arms fail differently only in what the wrong submission then
    means.

    Both were found the same way and a year apart in nothing but this arc's own
    time: the template arm by adversarial financial review 2026-08-19, when a
    deactivated template made the select fall onto *I have not said* and the
    next Save silently withdrew a rule; the category arm by two adversarial
    reviews 2026-08-26, when an archived category made it fall onto the empty
    option and the door refused a merchant the owner never touched.  They are
    grouped rather than carried as two more fields because the second is what
    took :class:`MerchantSummary` past its attribute ceiling, and a ceiling is
    a question about whether the fields are one thing.

    Attributes:
        template: What to call the recurring definition a stored answer names
            when it is no longer offerable, else ``None``.  Deactivated or
            un-enveloped through ``routes/templates/crud.py``.
        category: What to call the category a stored *new envelope* answer
            files under when it is no longer active, else ``None``.
            Archiving is what ``archive_helpers.category_has_usage`` now
            produces where a permanent delete used to cascade the rule away,
            so this is live state rather than a hypothetical.
        income_category: The same, for the category a stored INCOME answer
            files a DEPOSIT under (**R-HT(a)**, plan step
            ``bank_import:X-gj-2a``).  **A THIRD arm rather than a second use
            of** :attr:`category`, for the reason the column and the field are
            their own: a merchant carries one answer, so only one arm is ever
            set -- but the option each renders carries a DIFFERENT wire value
            (``i:`` against the new-envelope arm's separate fields), and a
            template that read one arm for both would round-trip the stored
            answer as the other one.  That is the *submitted as something the
            owner never chose* failure this whole value exists to prevent,
            which is why the arm is added rather than shared.
        card_item: What a stored CARD'S-ITEM answer is called (step#1247),
            where the account has stopped being a credit card and so offers
            neither of the two.
    """

    template: "str | None" = None
    category: "str | None" = None
    income_category: "str | None" = None
    card_item: "str | None" = None


@dataclass(frozen=True)
class MerchantSummary:
    """One merchant the rule section asks the owner about.

    Attributes:
        merchant_id: The :class:`~app.models.merchant.Merchant` this row asks
            about, which is the rule's key and what the form posts back.
        merchant: What that merchant is called, which is what the row prints.
        rule: What the owner has said, or ``None`` for *not said yet*.
        unofferable: What this merchant's stored answer NAMES that the
            option list cannot show (:class:`Unofferable`).  Both arms are
            rendered as an option of their own, because a select with no
            selected option submits its FIRST and that submission is one the
            owner never made.
        pays_an_account: Whether a source files this merchant's lines as a
            payment to an account the owner holds rather than as spending
            (ruling **R-GJ**, plan step ``bank_import:X-ga``).  **It is why
            two of this row's options are refused**: such a merchant's money
            was spent somewhere else, so it cannot be filed in a budget line,
            and :func:`~._stating.state_rules` refuses a template or a
            new-envelope answer for it outright.  Saying so on the row is what
            keeps that refusal from being the first the owner hears of it --
            the *chooser whose submission can never succeed* shape this package
            has now closed four times.
        pays_this_account: Whether a source calls this merchant's lines
            payments made TO this account, a credit card (task#5052).
            It is refused the same answers, for a reason of its own: each line
            is the transfer that paid the card.
        redeems_cash_back: Whether this card's statement calls this
            merchant's lines cash back (step#1038, ruling#5568,
            :meth:`~._bars.CreationBars.redeems_cash_back`).  Refused the same
            answers for a third reason: each line is recorded under the card's
            Cash back item whatever was answered.
    """

    merchant_id: int
    merchant: str
    rule: StandingRule | None
    unofferable: Unofferable = Unofferable()
    pays_an_account: bool = False
    pays_this_account: bool = False
    redeems_cash_back: bool = False

    @property
    def takes_only_never(self) -> bool:
        """Return whether *never a purchase* is the one answer this one takes.

        Returns:
            Whether a source says this merchant's lines are payments, to an
            account the owner holds or to this card, or cash back this card
            gave, which is what :func:`~._stating.state_rules` refuses every
            other answer for.
        """
        return (
            self.pays_an_account or self.pays_this_account
            or self.redeems_cash_back
        )


def merchant_summary(
    merchant_id: int,
    merchant: str,
    view: RuleView,
    bars: CreationBars,
) -> MerchantSummary:
    """Return one merchant and what the owner has said about it.

    What surrounds it, this account's whole statement record, is its reader's
    (:class:`~._directory.MerchantEntry`).

    Args:
        merchant_id: The merchant row this asks about.
        merchant: What it is called.
        view: What the owner has said and what it can resolve against.
        bars: Which merchants may not become purchases, and why
            (:class:`~._bars.CreationBars`).

    Returns:
        Its :class:`MerchantSummary`, carrying a label for a stored template
        that has stopped being offerable so the control can show the answer it
        holds.

    **The label is derived from "is it offerable", not from "is it in
    :attr:`~._rules.RuleView.stale_templates`", and the difference is what
    makes the option TOTAL** (plan step ``bank_import:X-gd-2``).  The two sets
    agree on every row the database can hold -- a rule's template is this
    owner's by ``fk_merchant_rules_template_owner``, and the stale read is
    over exactly the non-offerable ids -- but they are two reads, so a template
    hard-deleted between them is offerable in neither and named by neither.
    A select with no option carrying its stored value displays and submits its
    FIRST, and this step changed what that first option is: it used to be
    *I have not said*, which withdrew the rule, and *I have not said* is no
    longer rendered for an answered merchant, so the first option is now a real
    envelope and the silent outcome would be a rule RE-AIMED at one the owner
    never picked.  :meth:`~._rules.RuleView.label_for` is total, so asking it
    whenever the answer is not offerable leaves no case with no option.
    """
    rule = view.rules.get(merchant_id)
    names_a_stale_template = (
        rule is not None
        and rule.template_id is not None
        and rule.template_id not in view.template_names
    )
    return MerchantSummary(
        merchant_id=merchant_id,
        merchant=merchant,
        rule=rule,
        unofferable=Unofferable(
            template=(
                view.label_for(rule.template_id) if names_a_stale_template
                else None
            ),
            category=(
                view.category_label_for(rule.new_envelope.category_id)
                if rule is not None
                and rule.new_envelope is not None
                and rule.new_envelope.category_id not in view.active_categories
                else None
            ),
            income_category=(
                view.category_label_for(rule.income_category_id)
                if rule is not None
                and rule.income_category_id is not None
                and rule.income_category_id not in view.active_categories
                else None
            ),
            card_item=(
                ITEM_LABELS[rule.card_item]
                if rule is not None
                and rule.card_item is not None
                and rule.card_item not in view.item_choices
                else None
            ),
        ),
        pays_an_account=bars.pays_an_account(merchant_id),
        pays_this_account=bars.pays_this_account(merchant_id),
        redeems_cash_back=bars.redeems_cash_back(merchant_id),
    )


def offered_answers(view: RuleView) -> "tuple[tuple[int, str], ...]":
    """Return the option list a merchant's chooser renders, which sorts it.

    Args:
        view: What the owner has said and what it can resolve against.

    Returns:
        ``(template_id, name)`` pairs.
    """
    return tuple(view.template_names.items())

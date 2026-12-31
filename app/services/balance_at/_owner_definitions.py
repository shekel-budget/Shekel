"""Balance-at-T seam -- the OWNER's recurring definitions, loaded once and walked at once.

Card step#4524, **ruling#4626**.  Past the owner's last saved paycheck an
account's balance follows the recurring definitions on it
(:mod:`._cash_estimate`).  Each account's tier loaded its own definitions and
walked each of them alone, so a page that read many accounts ran statements in
proportion to the owner's accounts and definitions both: measured 2026-12-15
on a production copy (task#4271), 57 of the 58 statements the savings Horizon
added, 18 loading definitions (finding#4525) and 39 asking which
occurrences a saved row already answers.

**The read pass holds one answer for the OWNER, and each account reads its
own part of it**: every recurring definition the owner has, loaded on the
first ask that reaches past the last saved paycheck
(:func:`owner_definitions`), and what each still owes on projected paychecks,
walked for all of them at once on the first ask for any one's
(:func:`owed_past_the_schedule`).

**It walks definitions on accounts the page does not show**, which the ruling
accepts for a count of statements that does not grow with how many
definitions or accounts the owner has.  It grows with how often a pass's
horizon rises: an ask past the day walked so far walks every definition again
and asks their claims again, one statement per kind of definition (transaction
and transfer), so each rise adds at most two and an ask at or before that day
adds none (measured 2026-12-18, task#4801).  The walk places and
dates occurrences and prices none, so a definition that states no price still
refuses only a read that reaches it; what the owner-wide walk adds is that a
definition whose stored schedule cannot be read refuses any read past the
last saved paycheck, and a schedule is checked before it is saved.

**The owner's load also loads what pricing its definitions reads, once**
(ruling#4826): it hands every definition it loaded to the amount model's
load door (``cash_ledger.load_definition_inputs``), so each account's tier
prices the ones on it with nothing missing.  Pricing itself stays per account
and on demand.  Asked one account at a time instead, the amount model's
pricing doors would load each account's definitions' inputs in turn, two
statements more for each account whose definitions no earlier account
loaded, and a page's count would grow with the accounts it reads.  It loads
the inputs of definitions on accounts the page does not show, for the same
reason the walk walks them.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes.
Seam-PRIVATE.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from typing import TYPE_CHECKING

from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services.cash_ledger import load_definition_inputs
from app.services.definition_accounts import accounts_of
from app.services.recurrence import definition_recurs
from app.services.recurring_transfer_query import (
    owners_active_recurring_transfer_templates,
)
from app.services.unpaid_item import UnpaidItem

from ._definition_walk import (
    WalkedPaychecks,
    unwritten_occurrences_each,
)

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, task#4520).
    from ._context import BalanceContext

#: A definition's key within one owner: its class and its id, since an id is
#: unique within one template kind only.
DefinitionKey = tuple[type, int]


def definition_key(
    template: "TransactionTemplate | TransferTemplate",
) -> DefinitionKey:
    """Return the key *template* is filed under in a read pass's memos.

    Args:
        template: A recurring transaction or transfer template.

    Returns:
        ``(its class, its id)``.
    """
    return (type(template), template.id)


@dataclass(frozen=True)
class OwnerDefinitions:
    """An owner's recurring definitions, and what each owes past the saved schedule.

    The value :attr:`~._context.BalanceContext.definitions` holds for the
    pass's owner.

    Attributes:
        transactions: Every active recurring transaction template the owner
            has, ascending by id.
        transfers: Every active recurring transfer template the owner has,
            ascending by id.
        through: The last day :attr:`unwritten` covers
            (:func:`~app.services.recurrence.is_reached`), or ``None`` before anything is walked.
        unwritten: Each definition's occurrences through :attr:`through` on
            projected paychecks that no row answers, ascending.  It holds an
            entry for every definition once :attr:`through` is set.
    """

    transactions: "tuple[TransactionTemplate, ...]"
    transfers: "tuple[TransferTemplate, ...]"
    through: date | None = None
    unwritten: "Mapping[DefinitionKey, list[UnpaidItem]]" = field(
        default_factory=dict,
    )

    def on_account(
        self, account_id: int,
    ) -> "tuple[list[TransactionTemplate], list[TransferTemplate]]":
        """Return the definitions that move money in *account_id*, now or up to a day.

        **Which of their occurrences do is each one's own answer**
        (:attr:`~app.services.unpaid_item.UnpaidItem.accounts`, step#5218).

        Args:
            account_id: The account.

        Returns:
            ``(transaction templates on the account, transfer templates from
            or to it)``, each ascending by id.
        """
        return (
            [one for one in self.transactions if _is_ever_on(one, account_id)],
            [one for one in self.transfers if _is_ever_on(one, account_id)],
        )


def _is_ever_on(
    template: "TransactionTemplate | TransferTemplate", account_id: int,
) -> bool:
    """Return whether any occurrence of *template* can move money in *account_id*."""
    return any(
        account_id in accounts.ids for accounts in accounts_of(template).answers
    )


def owner_definitions(ctx: BalanceContext) -> OwnerDefinitions:
    """Return every recurring definition the pass's owner has, loaded once per pass.

    The first call loads the definitions and then what pricing them reads,
    for all of them in one ask of the amount model
    (``cash_ledger.load_definition_inputs``, ruling#4826).

    Args:
        ctx: The read pass.

    Returns:
        The pass's :class:`OwnerDefinitions`, walked as far as any reader has
        asked so far.
    """
    held = ctx.definitions.get(ctx.user_id)
    if held is None:
        held = OwnerDefinitions(
            transactions=tuple(_recurring_transaction_templates(ctx.user_id)),
            transfers=tuple(
                owners_active_recurring_transfer_templates(ctx.user_id),
            ),
        )
        load_definition_inputs([*held.transactions, *held.transfers])
        ctx.definitions[ctx.user_id] = held
    return held


def owed_past_the_schedule(
    template: "TransactionTemplate | TransferTemplate",
    ctx: BalanceContext,
    *,
    through: date,
) -> list[UnpaidItem]:
    """Return what *template* owes on projected paychecks through *through*.

    Read off the pass's one walk of EVERY definition the owner has
    (:func:`~._definition_walk.unwritten_occurrences_each`).  The first ask
    walks them all; an ask past the day walked so far walks them all again to
    the new day, and any other reads the walk already held.  A longer walk
    holds all of a shorter one (an occurrence's placement, claim and due date
    do not depend on how far the walk runs), so the occurrences through
    *through* are the held walk's, each asked whether that day reaches it
    (:meth:`~app.services.unpaid_item.UnpaidItem.is_reached`).

    Args:
        template: One of :func:`owner_definitions`' definitions.
        ctx: The read pass: its calendar places the occurrences, its scenario
            scopes the rows that answer them.
        through: The last day to cover.

    Returns:
        Its occurrences on projected paychecks that no row answers, ascending,
        placed and dated and not priced.

    Raises:
        KeyError: When *template* is not a recurring definition of the pass's
            owner.
    """
    held = owner_definitions(ctx)
    if held.through is None or held.through < through:
        definitions = [*held.transactions, *held.transfers]
        walked = unwritten_occurrences_each(
            definitions, ctx,
            through=through, paychecks=WalkedPaychecks.PROJECTED,
        )
        held = replace(
            held,
            through=through,
            unwritten={
                definition_key(definition): occurrences
                for definition, occurrences in zip(
                    definitions, walked, strict=True,
                )
            },
        )
        ctx.definitions[ctx.user_id] = held
    return [
        unwritten for unwritten in held.unwritten[definition_key(template)]
        if unwritten.is_reached(through)
    ]


def _recurring_transaction_templates(user_id: int) -> list[TransactionTemplate]:
    """Return *user_id*'s active recurring transaction templates, oldest first.

    The definitions a generate pass writes transaction rows from: the owner's
    templates that :func:`~app.services.recurrence.definition_recurs` admits
    (active, and carrying a rule), the predicate the engine resolves a plan
    by.  Loaded and asked rather than restated in SQL (ruling **R-IZ**,
    task#4154); the rule is ``lazy="joined"`` on the template, so asking costs
    no statement.

    Nothing is loaded for pricing in this statement: pricing is the only
    reader of a template's price series and salary profiles, and
    :func:`owner_definitions` asks the amount model to load them for every
    definition it holds, transfers too, in one ask (ruling#4826).

    Args:
        user_id: The pass's owner, scoping the query.

    Returns:
        The templates, ascending by id.
    """
    templates = (
        db.session.query(TransactionTemplate)
        .filter(TransactionTemplate.user_id == user_id)
        .order_by(TransactionTemplate.id)
        .all()
    )
    return [template for template in templates if definition_recurs(template)]


__all__ = [
    "DefinitionKey",
    "OwnerDefinitions",
    "definition_key",
    "owed_past_the_schedule",
    "owner_definitions",
]

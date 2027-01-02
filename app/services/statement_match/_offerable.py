"""What a merchant's answer may NAME: the reads a rule is resolved against.

Split out of :mod:`._rules` at step#1247, whose module holds what an answer IS
and what the owner has given.  An answer names an envelope definition, a
category or one of the card's items, and each of those can stop being nameable
under it: an envelope turned off, a category archived.  So this holds the reads
that say what may be named now, and what to call a name that no longer may.

Two readers share them: :meth:`~._rules.RuleView.build`, which resolves a
pass's answers, and :func:`~._stating.state_rules`, which refuses an answer
naming anything else.  (The card's items are :mod:`._item_lines`'.)

Services-boundary discipline (``CLAUDE.md`` Architecture): ids in, plain data
and rows out, no Flask import.  Nothing here writes.  One read of the clock,
which paychecks are still to come (:func:`offerable_template_rows`).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.category import Category
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services.card_item import not_a_card_item
from app.services.definition_accounts import MoneyAccounts, accounts_of, moves_money_in
from app.utils.balance_predicates import balance_contributing_clause
from app.utils.by_day import ByDay
from app.utils.dates import display_today
from app.utils.leftover import LeftoverSetting

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from collections.abc import Sequence

    from app.services.pay_calendar import DerivedPeriod


@dataclass(frozen=True)
class Placeable:
    """What placing a row of ONE rule-less definition turns on.

    A TEMPLATE answer naming a definition that has no rule, a grid one-off's or
    a bank-born envelope's, PLACES a row of it where a paycheck holds none
    (:attr:`~._placement.PlacementKind.PLACE`, ruling **R-BAL24**, leaf 7b-3 of
    ``balance:X-bi-7b``).

    Attributes:
        category_id: The category its rows file under, or ``None`` where it
            states none.
        leftover: What it says happens to money left over, which says in which
            paychecks a row of it takes purchases (step#6530).
        accounts: Which account it is on, by the day (step#5218).
        held_in: The paychecks that already hold a row of it that counts, paid or not,
            offerable or not.
    """

    category_id: "int | None"
    leftover: LeftoverSetting
    accounts: ByDay[MoneyAccounts]
    held_in: "frozenset[int]" = frozenset()

    def account_in(self, period: DerivedPeriod) -> int:
        """Return the account a row of it placed in *period* goes on.

        Its account on the paycheck's first day, which is the day such a row is dated.
        """
        return self.accounts.on(period.start_date).account_id

    def takes_a_new_row_in(self, period: DerivedPeriod) -> bool:
        """Return whether a row of it that takes a purchase may be placed in *period*.

        It is an envelope there, and the paycheck holds no row of it that counts
        (:func:`holds_a_row_in` is the same fact asked at the door).  **One that can take
        no purchase may hold this one already** (a Decision on step#6532): closed at a typed
        $69.27, it is as likely as not what the bank's $69.27 line was, and a second row
        would count the money twice.  So the line waits for its owner.  One cancelled holds
        no money, so nothing is counted twice beside it.
        """
        return (
            self.leftover.is_envelope_on(period.start_date)
            and period.period_id not in self.held_in
        )


def placeable_among(
    rows: "Sequence[TransactionTemplate]",
) -> "dict[int, Placeable]":
    """Return the rule-less definitions among *rows*, each with what placing one needs.

    Read off the rows a rule control's names are, so the two cannot name
    different definitions.  One query over the rule-less ones' rows, for the
    PLACE arm's guard; none where there are none.

    Args:
        rows: The offerable definitions (:func:`offerable_template_rows`).

    Returns:
        ``{template_id: Placeable}``.
    """
    rule_less = {row.id: row for row in rows if not row.recurs}
    if not rule_less:
        return {}
    held: "dict[int, set[int]]" = {}
    for template_id, period_id in (
        db.session.query(Transaction.template_id, Transaction.pay_period_id)
        .filter(
            Transaction.template_id.in_(rule_less), balance_contributing_clause(),
        )
        .distinct()
    ):
        held.setdefault(template_id, set()).add(period_id)
    return {
        template_id: Placeable(
            category_id=row.category_id,
            leftover=row.leftover_setting,
            accounts=accounts_of(row),
            held_in=frozenset(held.get(template_id, ())),
        )
        for template_id, row in rule_less.items()
    }


def holds_a_row_in(definition_id: int, scenario_id: int, period_id: int) -> bool:
    """Whether a row of *definition_id* that counts sits in *period_id*, paid or not.

    :attr:`Placeable.held_in` asked once more as a row is placed, for a page drawn before
    the row was there.

    Args:
        definition_id: The rule-less definition.
        scenario_id: The scenario the rows are in.
        period_id: The paycheck.
    """
    return db.session.query(Transaction.id).filter(
        Transaction.template_id == definition_id,
        Transaction.scenario_id == scenario_id,
        Transaction.pay_period_id == period_id,
        balance_contributing_clause(),
    ).first() is not None


def offerable_template_rows(
    account_ids: "Sequence[int]",
) -> "list[TransactionTemplate]":
    """Return the envelope definitions a merchant's answer may name, as rows.

    The one read behind :func:`offerable_templates` and
    :func:`placeable_among`, so the names a rule control offers and the
    definitions a TEMPLATE answer may PLACE a row of come off one row set.
    The rule rides on each row's joined load, so ``recurs`` costs no query per
    definition.

    Args:
        account_ids: The accounts whose envelopes this statement's lines may go in.

    Returns:
        The rows, in no order: a control sorts the names it draws.  An envelope
        is one that takes purchases in the current paycheck or a later one
        (step#6530): an item made a bill from this paycheck on is offered to no
        new answer, though its older rows still take a line made then.  The same
        of its account (step#5218): one is offered while it is on one of
        *account_ids* today, or on any day after.
    """
    today = display_today()
    definitions = (
        db.session.query(TransactionTemplate)
        .filter(
            moves_money_in(TransactionTemplate, *account_ids),
            TransactionTemplate.is_active.is_(True),
            # The reference rule: IDs for logic, strings for display.
            TransactionTemplate.transaction_type_id != ref_cache.txn_type_id(
                TxnTypeEnum.INCOME,
            ),
            # A card's own items hold what the card redeemed or charged, not a
            # purchase a merchant's answer files (step#1038, step#1247).
            not_a_card_item(TransactionTemplate.id),
        )
        .all()
    )
    return [
        definition for definition in definitions
        if definition.leftover_setting.is_envelope_from(today) and any(
            accounts.account_id in account_ids
            for accounts in accounts_of(definition).during(today, None)
        )
    ]


def offerable_templates(account_ids: "Sequence[int]") -> "dict[int, str]":
    """Return the envelope definitions a merchant's answer may name.

    **A one-off's definition is among them since plan step ``balance:X-bi-7b``
    and BY RULING** (**R-BAL24** rejected a ``recurs`` filter here): an
    envelope the owner made at the grid carries a rule-less definition, and
    since the family's third leaf a TEMPLATE answer naming one PLACES its row
    in any paycheck that holds none
    (:func:`~._placement._template_placement`), which is what closed the
    UNRESOLVED-everywhere cost 10.10 of ``from_scratch_architecture.md``
    recorded for the interim.

    **Not every template, and the filter is the create door's own.**
    :func:`~._create.create_purchase_from_line` files a purchase through
    ``entry_service.create_entry``, which refuses a parent that does not track
    purchases -- so a rule naming a template that generates a plain budget
    line would be an answer whose every placement is refused.  The other two
    clauses mirror :func:`~._destinations.destinations_for`: a transfer's legs
    are the transfer service's, and money coming IN is not a purchase.

    Args:
        account_ids: The accounts whose envelopes this statement's lines may go
            in (:attr:`~._accounts.PassAccounts.envelope_account_ids`), the ones
            :func:`~._destinations.destinations_for` offers rows of.

    Returns:
        ``{template_id: name}``, which is what the rule control renders and
        what :func:`~._placement._template_placement` names in its refusals.
    """
    return {row.id: row.name for row in offerable_template_rows(account_ids)}


def named_templates(
    template_ids: "set[int]", owner_id: int,
) -> "dict[int, str]":
    """Return ``{id: name}`` for *template_ids* of *owner_id*, in one query.

    **The scope clause closes finding N-353** (`X-gd-1`'s adversarial
    security review, 2026-08-25).  This was the one query on user data in this
    package with no scope clause: it selected by id alone, and the NAME it
    returns is RENDERED, on the control that says where a merchant's spending
    goes.  Nothing reachable leaked -- the ids arrive from
    ``merchant_rules.template_id`` on rows already scoped to this owner, and
    ``fk_merchant_rules_template_owner`` holds each to its owner -- but that is
    safety by DERIVATION over an open set of future callers, and this project
    has measured its own only-way arguments wrong often enough to stop
    accepting them.  The caller already holds the owner, so the safety is
    local now and costs nothing.

    **Any account of the OWNER's** (task#5051; the statement's account until
    then), because these are the names of answers that can no longer be acted
    on, and one way to become that is for the envelope to be on an account the
    statement's lines may not reach: a card's answer naming a Checking envelope,
    once the card is archived.  Scoped to those accounts that answer would be
    shown with no name at all.

    Args:
        template_ids: The ids wanted.  Empty issues no query -- ``IN ()`` is a
            statement with no rows to find.
        owner_id: The user whose templates may be named.

    Returns:
        The names by id.  An id belonging to another owner is ABSENT rather
        than refused, which is what :meth:`~._rules.RuleView.label_for` is
        total over: a name it cannot find is a phrase, not a raise on a read
        path.
    """
    if not template_ids:
        return {}
    rows = (
        db.session.query(TransactionTemplate.id, TransactionTemplate.name)
        .filter(
            TransactionTemplate.id.in_(template_ids),
            TransactionTemplate.user_id == owner_id,
        )
        .all()
    )
    return dict(rows)


def named_categories(
    category_ids: "set[int]", owner_id: int,
) -> "dict[int, str]":
    """Return ``{id: display name}`` for *category_ids* of *owner_id*.

    :func:`named_templates`' twin, for the other arm a stored answer can name
    (plan step ``bank_import:X-gd-2``).  It exists for the same reason and is
    scoped for the same reason: the NAME it returns is rendered, so the safety
    is local rather than inherited from where the ids came from.

    Args:
        category_ids: The ids wanted.  Empty issues no query.
        owner_id: The user whose categories may be named.

    Returns:
        The display names by id.  Built with
        :attr:`~app.models.category.Category.display_name` rather than a
        column, because that is what every other category control on this
        screen shows and a bare ``item_name`` would read as a different
        category.
    """
    if not category_ids:
        return {}
    rows = (
        db.session.query(Category)
        .filter(Category.id.in_(category_ids), Category.user_id == owner_id)
        .all()
    )
    return {row.id: row.display_name for row in rows}


def active_category_names(owner_id: int) -> "dict[int, str]":
    """Return the categories a new envelope may still be created under.

    **The create door's own clause, asked where the SUGGESTION is made.**
    ``_create._owned_category`` refuses an archived category, because
    ``category_service.list_active_categories`` is what the picker renders --
    so a placement naming one would be a control whose submission can never
    succeed, which is the shape finding **N-325** was just closed for one
    field over.  A HARD-deleted category takes its rule with it
    (``fk_merchant_rules_category_owner`` cascades); archiving is a soft
    state that leaves the row pointing at something the door will refuse, so
    this is the live half.

    **It returns the NAMES as well as the ids since plan step
    ``bank_import:X-gj-2a``**, and the reason is that a second reader appeared
    rather than that names are nice to have: ruling **R-HT(a)**'s income answer
    is stated as a category, so the Reconcile page's button has to print what
    that category is CALLED -- and reading it back in a second query would be
    the redundant producer call this project treats as a DRY violation, with
    the sharper risk that the label a card prints could then come from a
    different instant than the answer it describes.  Membership is unchanged:
    every existing reader asks ``id in view.active_categories``, which a
    mapping answers exactly as a set did.

    Args:
        owner_id: The user whose categories may be reached.

    Returns:
        ``{category_id: display name}``, built with
        :attr:`~app.models.category.Category.display_name` for the reason
        :func:`named_categories` builds its own that way: a bare ``item_name``
        reads as a different category from the one every other control shows.
    """
    rows = (
        db.session.query(Category)
        .filter(Category.user_id == owner_id, Category.is_active.is_(True))
        .all()
    )
    return {row.id: row.display_name for row in rows}

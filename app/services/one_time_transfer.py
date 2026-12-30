"""
Shekel Budget App -- A ONE-TIME TRANSFER is a rule-less definition plus its transfer

**The ONE producer of a one-time transfer** (task#5266 of step#5047; ruling
**R-BAL20**, every plan item has exactly one definition, as plan step
``balance:X-ci-1`` applied it to transfers).  A transfer that does not
repeat is a ``budget.transfer_templates`` row with NO recurrence rule,
holding the name, the two accounts, the category and the price, plus the ONE
``budget.transfers`` row it places.  It is the transfer twin of
:mod:`app.services.one_off`, which mints the same shape for a budget line.

Three doors make one, and each calls :func:`place_one_time_transfer`: the
Transfers page's create form when it says "Does not repeat"
(``routes/transfers/_instances.create_one_time_transfer``), the card page's
payment toward a statement
(:func:`app.services.card_statement_payment.plan_statement_payment`,
task#4119), and the Transfer button on a bank line (step#5047), which makes
the transfer a payment the books lack.  They differ only in what they put
in :class:`OneTimeTransferToPlace`, in the due date they state and in where the
name comes from: the owner types it on the page, and the statement payment
and the button ask :func:`free_name` for one.  The button's undo takes the
two back through :func:`remove_one_time_transfer` (ruling#5259).

**What the producer states, and why each clause is so.**

* **The definition has no rule and is born live.**  No regeneration pass
  ever reaches a rule-less definition, which is what keeps a rename from
  destroying its transfer (defect **D16**); its edits reach the transfer
  through ``transfer_recurrence.propagate_to_unruled_template``.
* **Its name is free, and a taken one is REFUSED before anything is
  written** (:class:`~app.exceptions.ConflictError`).  The owner's transfer
  definitions are unique by name (``uq_transfer_templates_user_name``), an
  archived one included, and the constraint is the backstop, never the
  check.  The check cannot be raced from a request: every signed-in command
  transaction takes the owner's write lock first
  (:mod:`app.services.user_write_lock`), so a second Create by the same
  owner reads the first one's definition.  Two equal payments to one card
  in one paycheck are two definitions (step#5047, item 7), so the button
  names each with :func:`free_name`.
* **The price is ONE version, its first price, which has no date**
  (``template_amount_service.open_series``, as the budget-line twin's).  So a
  price the owner states later from any day on or before the transfer's due
  date reaches it: the edit form states an amount from its "Amount effective
  from" day, today unless the owner changes it, and the transfer reads the
  version in effect on its due date.  Worked, a $500.00 transfer made on
  12-21 and due 01-02, its amount edited to $600.00 on 12-28: the series
  reads $600.00 on 01-02.  Until step#5313 the version was dated on the day
  the transfer was made, which lost one edit still: a $500.00 transfer made on
  12-21 and due 01-02, its amount stated as $600.00 from 12-05, read $500.00
  on 01-02, because 12-21 stood after 12-05.
* **It states the day the caller gives, or none**, the rule
  :mod:`app.services.one_off` states for a bill: one nobody gave a day is
  due on its paycheck's first day, and into a card on the day it was added
  once that paycheck has started (**ruling#2965**, ``on_card_from``).  The
  statement payment gives the statement's due date and the button the
  bank's day; the Transfers page's form offers no date.
* **The transfer records the day given as the occurrence it answers**
  (``occurs_on``, ruling **R-BAL94**), so a cadence added to the
  definition later that names the day adopts it.
* **The transfer is born Projected and priced by its definition**
  (``derived(TEMPLATE)``, plan step X-au-f), through
  ``transfer_service.create_transfer``, the one door that creates a transfer
  (``CLAUDE.md``, Architecture).  A transfer becomes settled only through
  the settle verb after it exists (ruling **R-BAL379**), which is the
  button's next act and never this one's.

Boundary discipline (``CLAUDE.md`` Architecture): plain data in, ORM rows
out, no Flask import, no clock read.  It MUTATES and FLUSHES -- the
transfer's foreign key needs the definition's id -- and does NOT commit; the
caller owns the unit of work, so a refusal from ``transfer_service`` after
the definition is flushed (a transfer out of a card or a loan) is rolled
back with it by the caller.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import NamedTuple

from app import ref_cache
from app.enums import AmountSourceEnum, StatusEnum
from app.exceptions import ConflictError
from app.extensions import db
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import template_amount_service, transfer_service
from app.services.amount_ownership import derived_ownership
from app.services.goal_splits import SideGoals
from app.services.pay_calendar import DerivedPeriod


_FIRST_NUMBERED: int = 2
"""The number :func:`free_name` gives the first name that collides.

The definition holding the bare name is the first of its name, so the next
is the second: ``Card payment``, then ``Card payment (2)``.
"""


class SaidOnItsForm(NamedTuple):
    """What the Transfers page's form asks of a one-time transfer, and no other door does.

    The Transfer button on a bank line and the card page's payment toward a statement have
    none of these questions, so what they make holds the answers of a form nobody touched.

    Attributes:
        paid_by_hand: Whether the owner said that they send it themselves.
        business_day_before: Whether it goes the business day before, where its due day is one
            the bank is closed (:mod:`app.utils.money_day`).
        goals: Which goals of each account it is for, each side a split of that account
            (:func:`app.services.goal_splits.split_for`); none where nobody said.
    """

    paid_by_hand: bool = False
    business_day_before: bool = False
    goals: SideGoals = SideGoals()


@dataclass(frozen=True)
class OneTimeTransferToPlace:
    """What a one-time transfer's DEFINITION says, before it exists.

    One field per column of ``budget.transfer_templates`` the caller STATES
    about the transfer (``archived_on`` and ``sort_order`` take their
    defaults: a one-time transfer is born live and unordered), plus its
    price.  What is NOT here is where the transfer goes -- the paycheck, the
    scenario, the due date -- which :func:`place_one_time_transfer` takes as
    arguments, mirroring :class:`app.services.one_off.OneOffToPlace`: a
    one-time transfer is a definition PLUS the transfer it places, and the
    object keeps that split rather than hiding it.

    Attributes:
        user_id: The OWNER, a column on both rows.  The caller has proved
            both accounts, the category, the scenario and the paycheck are
            this user's; ``transfer_service`` asks again at its own tier.
        from_account_id: The account the money leaves.
        to_account_id: The account the money enters.  Different from
            *from_account_id* (``ck_transfer_templates_different_accounts``);
            every door refuses the pair before building this.
        name: What the transfer is called, unique among the owner's
            transfer definitions.  ``budget.transfer_templates.name`` is
            ``String(200)``: the page's schema bounds it, and
            :func:`free_name` cuts to fit.
        amount: What it moves, the definition's first price.
        category_id: What the money is, or ``None``: the column is nullable,
            and the page's schema requires one.
        said: What the page's form alone asks (:class:`SaidOnItsForm`).
    """

    user_id: int
    from_account_id: int
    to_account_id: int
    name: str
    amount: Decimal
    category_id: int | None
    said: SaidOnItsForm = SaidOnItsForm()


def _name_is_taken(user_id: int, name: str) -> bool:
    """Whether a transfer definition of *user_id*'s is already called *name*.

    The predicate of ``uq_transfer_templates_user_name``, stated in the ORM:
    the owner and the exact name, over every definition, archived ones
    included, since the constraint covers them.

    Args:
        user_id: The owner.
        name: The name a definition would take.

    Returns:
        ``True`` when the name is taken.
    """
    return db.session.query(TransferTemplate.id).filter(
        TransferTemplate.user_id == user_id,
        TransferTemplate.name == name,
    ).first() is not None


def free_name(user_id: int, wanted: str) -> str:
    """Return *wanted*, numbered if need be so no transfer definition of the owner's holds it.

    The name a definition the CODE names takes, where the owner said
    nothing: the button's transfer, since two equal payments to one card in
    one paycheck are two definitions (step#5047, item 7), and the card
    page's payment toward a statement, since the minimum and then the rest
    are two payments toward one statement (task#4119).  The owner's own
    typed name is never renamed; :func:`place_one_time_transfer` refuses a
    taken one.

    *wanted* itself when free; else ``wanted (2)``, ``wanted (3)`` and so
    on, the first free.  The stem is cut so the whole fits the column, the
    one statement of its length (``budget.transfer_templates.name``), so a
    long wanted name still yields a name the row can hold.  One read of the
    owner's names, however many numbers it tries.

    Args:
        user_id: The owner.
        wanted: The name the caller would give, of any length.

    Returns:
        A name no definition of the owner's holds, at most the column's
        length.
    """
    limit = TransferTemplate.__table__.c.name.type.length
    taken = {
        name for (name,) in db.session.query(TransferTemplate.name).filter(
            TransferTemplate.user_id == user_id,
        )
    }
    name = wanted[:limit]
    number = _FIRST_NUMBERED
    while name in taken:
        suffix = f" ({number})"
        name = wanted[:limit - len(suffix)] + suffix
        number += 1
    return name


def place_one_time_transfer(
    spec: OneTimeTransferToPlace,
    period: DerivedPeriod,
    *,
    scenario_id: int,
    due_date: date | None = None,
    on_card_from: date | None = None,
) -> Transfer:
    """Mint a one-time transfer's definition and place its transfer in *period*.

    Four acts, in this order: the name is checked, and a taken one refused
    before anything is written; the definition is written and flushed (the
    transfer's key needs its id); its first price is stated, undated
    (``template_amount_service.open_series``); and the transfer is created
    through ``transfer_service.create_transfer``, Projected, priced by the
    definition, holding *due_date* as its day and its occurrence.  The module
    docstring says why each is so.

    Does NOT commit -- the caller owns the unit of work, so a refusal from
    ``transfer_service`` takes the flushed definition back with the rest.

    Args:
        spec: What the definition says (:class:`OneTimeTransferToPlace`).
        period: The paycheck to place the transfer in, as the owner's
            calendar derived it: the
            :class:`~app.services.pay_calendar.DerivedPeriod` the caller
            already resolved, so its start is read off one derivation.
        scenario_id: The scenario the transfer is placed in, the owner's
            baseline.  The definition carries none.
        due_date: The day the owner, the bank or a statement gave it, or
            ``None`` where nobody did (step#6536).
        on_card_from: Today, for one the owner adds into a card with no day
            (:func:`app.services.card_today.today_on_a_card`, **ruling#2965**).

    Returns:
        The created, flushed :class:`~app.models.transfer.Transfer`; its
        ``template`` is the minted definition.

    Raises:
        ConflictError: A transfer definition of the owner's already holds
            ``spec.name``.  Nothing has been written.
        app.exceptions.ValidationError: ``transfer_service`` refused the
            transfer, e.g. one out of a credit card or a loan.  The
            definition is flushed; the caller rolls back.
        app.exceptions.NotFoundError: ``transfer_service`` found an account,
            the paycheck or the scenario not the owner's.  Likewise.
    """
    if _name_is_taken(spec.user_id, spec.name):
        raise ConflictError(
            f"A transfer named {spec.name!r} already exists; a one-time "
            f"transfer needs a name of its own."
        )
    definition = TransferTemplate(
        user_id=spec.user_id,
        newest_from_account_id=spec.from_account_id,
        newest_to_account_id=spec.to_account_id,
        category_id=spec.category_id,
        name=spec.name,
        paid_by_hand=spec.said.paid_by_hand,
        business_day_before=spec.said.business_day_before,
        **spec.said.goals._asdict(),
    )
    db.session.add(definition)
    db.session.flush()
    template_amount_service.open_series(definition, spec.amount)
    return transfer_service.create_transfer(
        transfer_service.TransferSpec(
            user_id=spec.user_id,
            from_account_id=spec.from_account_id,
            to_account_id=spec.to_account_id,
            pay_period_id=period.period_id,
            scenario_id=scenario_id,
            amount_ownership=derived_ownership(AmountSourceEnum.TEMPLATE),
            status_id=ref_cache.status_id(StatusEnum.PROJECTED),
            category_id=spec.category_id,
            name=spec.name,
            transfer_template_id=definition.id,
            due_date=due_date,
            occurs_on=due_date,
            on_card_from=on_card_from,
            series_number=template_amount_service.current_series(definition),
            **spec.said.goals._asdict(),
        ),
    )


def _is_last_transfer_of_its_definition(transfer: Transfer) -> bool:
    """Whether deleting *transfer* would leave a RULE-LESS definition with no transfer.

    The transfer twin of ``definition_delete.is_last_row_of_its_definition``
    (ruling **R-BAL23**: a definition with no rule and no row defines
    nothing): ``False`` for a transfer that is not PLACED
    (``Transfer.is_placed``: a recurring definition's transfers are its
    rule's, and an ad-hoc transfer names none) and for one whose definition
    holds any other transfer, one hidden while it is archived included.

    Args:
        transfer: The transfer about to be deleted.

    Returns:
        Whether its definition holds no transfer but this one.
    """
    if not transfer.is_placed:
        return False
    another = db.session.query(Transfer.id).filter(
        Transfer.transfer_template_id == transfer.transfer_template_id,
        Transfer.id != transfer.id,
    ).first()
    return another is None


def remove_one_time_transfer(transfer: Transfer, user_id: int) -> None:
    """Delete a one-time transfer, and its definition with it when it is the last.

    The inverse of :func:`place_one_time_transfer`, for the undo of the
    Transfer button's act (step#5047, ruling#5259), which takes back the
    one-time definition and the transfer it made.  Two acts, in this order:
    the transfer goes through ``transfer_service.delete_transfer`` (hard),
    which takes each side's payment record off the books first; then the
    definition goes when the transfer was its last
    (:func:`_is_last_transfer_of_its_definition`), its price versions and
    any rule or loan settings with it by their ``delete-orphan`` cascades.
    A definition holding another transfer stays, as the row twin keeps one
    holding another row.  No loan's standing payment moves: that is a
    recurring definition, and this one has no rule.

    The definition is read BEFORE the delete, as the row twin reads its own
    (``transaction_service.delete_transaction``): the question is about the
    transfer as it stands, and a lazy load on a deleted instance is no read
    to rely on.

    Does NOT commit -- the caller owns the unit of work.

    Args:
        transfer: The transfer to remove, which the caller proved the
            owner's.
        user_id: The owner, which ``delete_transfer`` reconciles against the
            transfer's.

    Raises:
        app.exceptions.NotFoundError: From ``delete_transfer``, when
            *transfer* is not *user_id*'s.
        app.exceptions.MatchedToABankLine: From ``delete_transfer``'s removal
            act, when a bank line is matched to a side's record: the caller ends
            the match first.
    """
    definition = (
        transfer.template if _is_last_transfer_of_its_definition(transfer)
        else None
    )
    transfer_service.delete_transfer(transfer.id, user_id)
    if definition is not None:
        db.session.delete(definition)
        db.session.flush()


__all__ = [
    "OneTimeTransferToPlace",
    "free_name",
    "place_one_time_transfer",
    "remove_one_time_transfer",
]

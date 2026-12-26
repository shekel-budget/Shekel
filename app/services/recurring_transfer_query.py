"""The recurring transfer funding an account, and what that DEFINITION says.

A single-responsibility leaf helper for the one query three surfaces share --
"does an active recurring transfer template pay INTO this account, and if so
which one?" -- and for the facts read off the template it returns.  It
imports ``db``, the ref cache, three models and one service, the recurrence
package for :func:`~app.services.recurrence.definition_recurs` -- which
reaches none of this module's consumers -- so the graph stays acyclic: every
consumer of THIS module imports it, and none of them is reachable from
there.  The loan and investment
dashboards use the query to decide whether to show the
set-up-a-recurring-payment prompt, and the loan recurrence-sync uses it to
find the rule whose OPENING bound it re-derives from the loan's contract
(:func:`~app.services.loan_recurrence_sync.sync_loan_payment_start`).
Centralising it keeps those surfaces from drifting on what counts as an
account's recurring funding transfer.  **Since plan step**
``pay_calendar:C9`` **the balance seam's cash fold reads recurring transfers
to estimate them past the last saved paycheck**, every one the owner has at
once since card step#4524 (:func:`owners_active_recurring_transfer_templates`);
both loaders read the one load of an owner's recurring transfers
(:func:`_recurring_transfers`).

**The loan-payment SETTINGS read moved here at plan step R7d-a**, from
``loan_payment_service``.  It is a read OF this module's own subject -- the
mode a payment is in and the standing extra it carries -- and it was three
call sites away from the query that finds the template it reads.  That module
was at pylint's 1000-line ceiling exactly, so the move is also what stops the
next fact about a definition being paid for by a ``too-many-lines`` disable; a
module's line count going over is a statement that it holds more than one
subject, and this was the second one.  **Its LOAN-LEVEL siblings went at plan
step R7d-g-3** -- ``standing_payment`` / ``StandingPayment`` (the oldest
definition and ITS extra, bundled) and ``loan_standing_extra`` (that extra
alone): each answered a loan-level question by picking ONE definition, the
tie-break ruling **R-R35** wants deleted rather than answered, and the two
readers that priced money off them (the balance seam's resolver and the loan
page's payoff composer, deleted at task#4006) take no
extra at all now (ruling **R-R88**, which re-ruled R-R83's seam clause at R7d-g-3): a generated row
carries its own definition's extra through amount rule 4, and what no row
covers is priced from every definition's own occurrences by the forward plan.
The settings row is read per DEFINITION, through :func:`loan_payment_config`.

What is deliberately NOT here is how a MATERIALISED row is priced
(``cash_ledger.LoanPricing``): that needs the loan resolved, its rate
periods and its escrow history, which is the AMOUNT MODEL's work -- rule 4 --
and not a read of a definition.  *That rule's producer lived in
``loan_payment_service`` until plan step X-au-g-2a moved it into
``cash_ledger``; this sentence said "the loan seam's work" and now names the
tier that actually owns it.*  **The definition's half of that rule lived here
too, as ``standing_installment_cash``, until plan step R16-b-2 deleted it**
(ruling **R-R67**): it was a copy of the amount model's own arms, measured a
cent apart from them on a loan's last installment (finding **REC-517**), and
an estimate is priced through those arms now
(:func:`app.services.cash_ledger.definition_cash_by_row`).
"""

from datetime import timedelta
from decimal import Decimal
from itertools import zip_longest
from typing import TYPE_CHECKING, NamedTuple

from sqlalchemy import ColumnElement, or_
from sqlalchemy.orm import joinedload

from app import ref_cache
from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.models.account import Account
from app.models.ended_accounts import TransferEndedAccounts
from app.models.recurrence_rule import RecurrenceRule
from app.models.transfer_template import TransferTemplate
from app.services.definition_accounts import MoneyAccounts, accounts_of
from app.services.recurrence import definition_recurs

if TYPE_CHECKING:
    # Type-only, both: a ``TransactionTemplate`` names only
    # ``destination_account``'s parameter here (it pays into no account),
    # and ``recurring_definition`` reaches this module at runtime through
    # ``loan_recurrence_sync``, so the edge back is a forward reference and
    # nothing more.
    from app.models.transaction_template import TransactionTemplate
    from app.services.recurring_definition import UnsavedDefinition

_ONE_DAY = timedelta(days=1)


def destination_account(
    template: "TransferTemplate | TransactionTemplate | UnsavedDefinition",
) -> Account | None:
    """Return the account *template* pays into now, or ``None`` when it pays into none.

    **The COLUMN, then a lookup -- never ``template.newest_to_account``**, and an
    adversarial review of plan step R7d-b measured why.  That relationship is
    ``lazy="joined"``, which loads it with the template and then does NOT
    refresh it when the FK column is written: measured on SQLAlchemy 2.0.49,
    a write of the column leaves the relationship
    pointing at the OLD account through the following ``flush()`` and only
    re-loads at ``commit()``.  ``routes/transfers/templates.py`` writes
    exactly that -- the destination is in ``_TEMPLATE_UPDATE_FIELDS`` and
    is assigned by ``setattr`` -- and then REGENERATES before committing, so
    a resolver reading the relationship would bound the new destination's
    rows by the OLD loan's payoff.  A pending template is the second state:
    its column is set and its relationship is still ``None``.
    ``db.session.get`` costs nothing when the row is already in the identity
    map, which is the case the joined load creates anyway.

    ONE spelling, shared by
    :func:`app.services.loan_recurrence_sync.loan_payment_window` and
    :func:`app.services.balance_at.is_standing_loan_payment` (plan step R7d-f;
    the first cut carried the read twice in one module and an adversarial
    review named it).  **It lived in ``loan_recurrence_sync`` as a private
    until plan step R16-b-2** moved the identity it serves into the balance
    seam (ruling **R-R70**): that module imports the seam, so the seam could
    not reach the read there, and a definition's destination is a fact about
    the DEFINITION -- this module's subject -- rather than about a loan's
    window.

    Args:
        template: A ``TransferTemplate``, or a ``TransactionTemplate``, which
            pays into no account.

    Returns:
        The destination :class:`~app.models.account.Account`, or ``None`` when
        the template pays into no account or names one not yet flushed.  The
        second is unreachable for a persisted definition -- the column
        is NOT NULL under an ``ON DELETE RESTRICT`` foreign key -- and a
        pending one generates nothing either way.
    """
    return account_paid_into(accounts_of(template).newest)


def endpoints(accounts: MoneyAccounts) -> tuple[Account, Account]:
    """Return the two accounts a transfer on *accounts* moves money between, source first."""
    return (
        db.session.get(Account, accounts.from_account_id),
        db.session.get(Account, accounts.to_account_id),
    )


def account_paid_into(accounts: MoneyAccounts) -> Account | None:
    """Return the account *accounts* pay into, or ``None`` for a bill's.

    Args:
        accounts: The ones a definition is on now, or up to a day
            (:func:`~app.services.definition_accounts.accounts_of`).
    """
    if accounts.to_account_id is None:
        return None
    return db.session.get(Account, accounts.to_account_id)


class TransfersInto(NamedTuple):
    """The active recurring transfers with an occurrence into one account.

    Attributes:
        now: Those that pay into it from here on, oldest first.
        left: Those that did up to a day and pay another account since (step#5218), oldest
            first.  Each is asked occurrence by occurrence which account it pays.
    """

    now: list[TransferTemplate]
    left: list[TransferTemplate]


def _recurring_transfers(
    user_id: int, *scope: "ColumnElement[bool]",
) -> list[TransferTemplate]:
    """Return *user_id*'s active recurring transfer templates in *scope*, oldest first.

    The ONE load of "an active recurring transfer", called by each public
    loader below
    (:func:`active_recurring_transfer_templates`, the transfers INTO one
    account; :func:`owners_active_recurring_transfer_templates`, every one the
    owner has), so the two cannot come to disagree about which definitions
    count.

    **It loads the owner's templates in that scope and keeps those
    :func:`~app.services.recurrence.definition_recurs` admits** (plan step
    ``pay_calendar:C9``, task#4154).  Until then this was a query
    spelling the predicate in SQL, ``is_active IS TRUE`` and an ``EXISTS``
    over the rule, which ruling **R-IZ** names as a second body of one rule;
    the readers load and ask.  The rule is ``lazy="joined"`` on the template,
    so asking costs no statement.  An archived template is loaded and then
    dropped, which is a row per archived template in the scope and no more.

    The 1:1 ``settings`` row is eager-loaded on every row: the loan page's
    mode and tracking controls read it (:func:`loan_payment_config`,
    :func:`tracking_definition`).  The price SERIES is not since task#4236:
    pricing is its only reader.  The balance seam's owner-wide load asks the
    amount model to load it for every definition the owner has, once a pass
    (``cash_ledger.load_definition_inputs``, ruling#4826), and the loan
    page's strips price these definitions through
    ``cash_ledger.definition_cash_by_row``, which loads what it prices for
    the whole set itself (ruling#4162).

    **ORDERED, because the first row of an unordered query is whichever
    row the planner hands back** -- and from plan step R7d-a to R16-b-2
    that answer decided how the loan's whole forward plan was PRICED.  It
    prices nothing now (the tier sums every row here, finding **D47**), but
    it still decides the loan-payment identity the form locks on and the
    opening-bound sync writes for, and two renders in one session must not
    disagree about it.  The oldest definition wins, which is stable under
    later edits.

    Args:
        user_id: The owning user (scopes the query -- ownership is established
            by the caller's chokepoint).
        scope: Clauses narrowing the owner's templates; none reads them all.

    Returns:
        The active recurring :class:`TransferTemplate` rows in *scope*,
        ascending by id.
    """
    templates = (
        db.session.query(TransferTemplate)
        .options(joinedload(TransferTemplate.settings))
        .filter(TransferTemplate.user_id == user_id, *scope)
        .order_by(TransferTemplate.id)
        .all()
    )
    return [template for template in templates if definition_recurs(template)]


def active_recurring_transfer_templates(
    account_id: int, user_id: int,
) -> list[TransferTemplate]:
    """Return EVERY active recurring transfer template paying INTO *account_id*.

    The active (``is_active``) :class:`TransferTemplate` rows owned by
    *user_id* whose destination is *account_id* and which carry a recurrence
    rule (a ``budget.recurrence_rules`` row names each), oldest first.  **The
    set, not one of it** (plan step **R16-b-2**, ruling **R-R35**): every
    recurring transfer into a loan is a payment against it, and the balance
    seam's ESTIMATED tier sums each one's occurrences on its own cadence --
    so the question this answers is "which definitions pay in here", where
    :func:`active_recurring_transfer_template` below answers the narrower
    "which ONE is the standing payment" for the opening-bound sync alone.
    That function is this one's first element, so the filter is stated once.
    **Since plan step R7d-g-3 the loan dashboard reads THIS set too**: its
    payment card offers extra-principal and track controls per definition
    (ruling **R-R83**), and its two settings doors admit a template only if
    it is in this set for the loan the URL names.

    Args:
        account_id: The destination account (a loan or investment account).
        user_id: The owning user (scopes the query -- ownership is established
            by the caller's chokepoint).

    Returns:
        The active recurring :class:`TransferTemplate` rows, ascending by id;
        ``[]`` when the account has no recurring funding transfer.
    """
    return transfers_into(account_id, user_id).now


def transfers_into(account_id: int, user_id: int) -> TransfersInto:
    """Return the active recurring transfers paying INTO *account_id*, now or up to a day.

    :func:`active_recurring_transfer_templates`' load, with those that have left the
    account since beside it: what a loan's forward plan walks, since $300.00 due Feb 1 of a
    payment moved from Mar 1 is still the loan's.  One statement for the two.

    Args:
        account_id: The destination account.
        user_id: The owning user (scopes the query -- ownership is established
            by the caller's chokepoint).
    """
    ever = _recurring_transfers(user_id, _pays_or_paid_into(account_id))
    return TransfersInto(
        now=[one for one in ever if one.newest_to_account_id == account_id],
        left=[one for one in ever if one.newest_to_account_id != account_id],
    )


def _pays_or_paid_into(account_id: int) -> ColumnElement[bool]:
    """Return the criterion for a transfer that pays into *account_id*, now or up to a day."""
    return or_(
        TransferTemplate.newest_to_account_id == account_id,
        TransferTemplate.ended_accounts.any(
            TransferEndedAccounts.to_account_id == account_id,
        ),
    )


def owners_active_recurring_transfer_templates(
    user_id: int,
) -> list[TransferTemplate]:
    """Return every active recurring transfer template *user_id* has.

    The definitions a generate pass writes the owner's transfer rows from:
    the balance seam estimates each one's occurrences past the last saved
    paycheck (plan step ``pay_calendar:C9``, ruling#3930), and loads them
    once for every account a read pass reads (card step#4524,
    finding#4525; until then each account loaded the ones on either side of it).

    Args:
        user_id: The owning user (scopes the query -- ownership is established
            by the caller's chokepoint).

    Returns:
        The active recurring :class:`TransferTemplate` rows, ascending by id;
        ``[]`` when there are none.
    """
    return _recurring_transfers(user_id)


def due_date_repeats_into(account_id: int) -> list[TransferTemplate]:
    """Return every transfer some of whose terms repeat on *account_id*'s statement due dates.

    One that repeated on them once and repeats another way now, or pays another account since,
    is among them (step#5218): a payment left from then is still for its statement.

    **An ARCHIVED definition counts**, because its rule outlives the archive
    and the read pass walks it for the rows its unarchive would restore: the
    account-type door refuses to leave one paying no card
    (``utils/account_validation``).  A door that regenerates asks each one
    whether it recurs, as the pass itself does.

    Args:
        account_id: The destination account, owner-checked by the caller.

    Returns:
        The definitions, oldest first; ``[]`` when none repeats on its dates.
    """
    return [
        template for template in db.session.query(TransferTemplate)
        .join(
            RecurrenceRule,
            RecurrenceRule.transfer_template_id == TransferTemplate.id,
        )
        .filter(_pays_or_paid_into(account_id))
        .order_by(TransferTemplate.id)
        if _takes_dates_from(template, account_id)
    ]


def _takes_dates_from(template: TransferTemplate, account_id: int) -> bool:
    """Whether some terms of *template* repeat on the statement due dates of *account_id*.

    Args:
        template: A recurring transfer that pays into the account, now or up to a day.
        account_id: The account.

    Returns:
        ``True`` where a set of its terms repeats on due dates and the transfer is on the
        account on a day they cover: from the first, until the next set's.
    """
    due_dates = ref_cache.recurrence_unit_id(RecurrenceUnitEnum.DUE_DATE)
    accounts = accounts_of(template)
    in_order = sorted(
        template.recurrence_rule.stretches, key=lambda terms: terms.from_place,
    )
    return any(
        account_id == held.to_account_id
        for terms, following in zip_longest(in_order, in_order[1:])
        if terms.unit_id == due_dates
        for held in accounts.during(terms.starts_on, last=(
            None if following is None else following.starts_on - _ONE_DAY
        ))
    )


def active_recurring_transfer_template(
    account_id: int, user_id: int,
) -> TransferTemplate | None:
    """Return the active recurring transfer template paying INTO *account_id*.

    The OLDEST of :func:`active_recurring_transfer_templates`, and the
    ordering is load-bearing rather than tidy -- see :func:`_recurring_transfers`.
    More than one recurring transfer into a single account is a state
    ``routes/loan/payment_transfer.py`` handles rather than refusing, so the
    set is not guaranteed to hold one row.  ``None`` when the account has no
    recurring funding transfer.

    **Since plan step R16-b-2 this row PRICES nothing** -- the ESTIMATED tier
    sums every definition (:func:`active_recurring_transfer_templates`) --
    and what it still decides is the loan-payment IDENTITY the form locks on
    and the opening-bound sync writes for (ruling **R-R81**: the standing
    payment's start is the loan's contract fact, a second transfer's is its
    owner's).  **Its readers since plan step R7d-g-3 are exactly two**:
    :func:`~app.services.loan_recurrence_sync.sync_loan_payment_start`, the
    one writer of that bound, and the investment dashboard's "is a
    contribution set up" test (an existence read, where any member of the
    set would do).  The balance seam reads the same identity off the FIRST
    element of the plural it already holds
    (:func:`app.services.balance_at.is_standing_loan_payment`) rather than
    through this function.  The three loan-side readers that needed ONE row
    -- the dashboard's extra-principal prefill and the two routes that MUTATE
    a settings row -- went at R7d-g-3 (plan ledger row **D49**, ruling
    **R-R83**): the card is per definition and the doors take a template id.
    Ruling **R-R35** wants the search deleted rather than answered; the
    opening-bound sync is what keeps it.

    Args:
        account_id: The destination account (a loan or investment account).
        user_id: The owning user (scopes the query -- ownership is established
            by the caller's chokepoint).

    Returns:
        The oldest active recurring :class:`TransferTemplate`, or ``None``.
    """
    templates = active_recurring_transfer_templates(account_id, user_id)
    return templates[0] if templates else None


def loan_payment_config(template: TransferTemplate) -> tuple[bool, Decimal]:
    """Return ``(derive_from_loan, extra_principal)`` for a transfer template.

    The single accessor for a recurring transfer's loan-payment settings
    (:class:`~app.models.loan_payment_settings.LoanPaymentSettings`, decision B),
    which live in a 1:1 table rather than on the generic template.  A template
    with NO settings row is not a loan payment: ``derive_from_loan`` defaults
    ``False`` and ``extra_principal`` ``Decimal("0.00")``, so the live-derive and
    overpayment machinery stays dormant for every investment contribution and
    generic transfer.  The ``settings`` relationship must already be loaded by
    the caller (the readers eager-load it) so this stays a pure in-memory
    read with no N+1.

    **It became PUBLIC at plan step X-au-b**, and the alternative was a second
    copy.  The amount resolver
    (:mod:`app.services.cash_ledger._amount_source`) has to know which MODE a
    loan payment is in before it can price it -- a derive-mode payment resolves
    from the loan, a manual one from its definition plus this ``extra`` -- and
    reading ``template.settings`` there would be a second spelling of the
    row-absent defaults this function exists to state once.  An adversarial
    review found the resolver answering a manual payment two different ways for
    want of exactly this.

    Args:
        template: The :class:`~app.models.transfer_template.TransferTemplate`
            whose loan-payment settings to read.

    Returns:
        ``(derive_from_loan, extra_principal)`` -- the settings row's values, or
        ``(False, Decimal("0.00"))`` when the template has no settings row.
    """
    settings = template.settings
    if settings is None:
        return False, Decimal("0.00")
    return settings.derive_from_loan, Decimal(str(settings.extra_principal))


def tracking_definition(
    definitions: list[TransferTemplate],
) -> TransferTemplate | None:
    """Return the definition among *definitions* that TRACKS the loan, or ``None``.

    The oldest whose settings row says ``derive_from_loan`` -- the payment
    whose every occurrence is priced at the loan's full contractual
    installment (amount rule 4's derive arm).  ONE such definition is the
    state a loan can sensibly be in: a second would pay the contract twice a
    month, the shape ruling **R-R83**'s worked example named as the defect
    (`$531.94 + $531.94`), so the loan dashboard's track door REFUSES to make
    a second one and its card offers no Track control while one exists
    (developer, 2026-09-14, at plan step R7d-g-3).  Both read this function,
    over the list they already hold, so the door and the card cannot
    disagree about which definition that is.  A loan holding two already --
    a state no door can create now, and none exists on production -- answers
    its oldest, and both then show as tracking with nothing offered.

    Args:
        definitions: The loan's active recurring transfers, oldest first
            (:func:`active_recurring_transfer_templates`), settings rows
            loaded.

    Returns:
        The tracking :class:`TransferTemplate`, or ``None`` when every
        definition is a fixed amount.
    """
    for template in definitions:
        tracks_loan, _extra = loan_payment_config(template)
        if tracks_loan:
            return template
    return None

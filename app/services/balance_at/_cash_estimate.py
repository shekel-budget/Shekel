"""Balance-at-T seam -- the cash fold's ESTIMATED tier, past the last saved paycheck.

Plan step ``pay_calendar:C9``, task plan#3941.  Past the owner's last saved
paycheck no row exists for a generate pass to have written, so the PLANNED
tier (:func:`~._cash_fold._cash_plan`) ends there and, until this tier, every
account's balance froze on that day while the loans it paid kept amortizing.
Three rulings say what replaces the freeze:

* **plan#3930**: past the last saved paycheck, money comes from the RECURRING
  ITEMS, each occurrence priced the way its row would be -- a paycheck through
  its salary profile, a bill at its stated amount, a loan payment stopping
  when the loan is paid off.  Worked out on each read; nothing is saved.
* **plan#3932**: only paychecks AFTER the last saved one are estimated
  (:attr:`~._definition_walk.WalkedPaychecks.PROJECTED`).  Inside the saved
  schedule the saved rows are the plan, so every balance step there stays
  explained by a row.  A loan payment's paying side follows the LOAN's own
  figures, so the loan and the account paying it agree.
* **plan#4036**: the estimate runs as far as each read asks.  No date is
  refused and none freezes, and no page states a range up front: a reader of
  the fold names the last day it samples
  (:meth:`~._cash_fold.AssembledCashFold.through`) and the tier is
  worked out through that day.

**What an occurrence is, and what it is worth, are each asked of generation's
own rules**, so a rolling top-up that saves a projected paycheck and
populates it moves no balance on any date.  WHICH occurrences: the seam's one
definition walk (:func:`~._definition_walk.unwritten_occurrences`), whose
claim and date steps are the ones generation takes and whose placement shares
generation's placement rule, searching the projected paychecks generation's
saved search cannot reach (that module's step 1 says what differs).  WHAT each
is worth: the amount model's own arms,
:func:`~app.services.cash_ledger.transaction_definition_cash` for a
transaction template and :func:`~app.services.cash_ledger.definition_cash`
for a transfer template.  WHEN it lands: the day its row would land, the
paycheck's :meth:`~app.services.pay_calendar.DerivedPeriod.attribution_day`
of its due date clamped up to ``as_of + 1`` (ruling R-G), by the one
function :func:`~._cash_fold._cash_plan` lands the row by
(:func:`~._landing.landing_day`).

**A loan payment and a card's worked-out payment are the two definitions this
tier does not price.**  A card's is priced off the card's own balance, each
payment joining what the next one reads (ruling plan#4547), so the card's
fold walks it on from its saved rows and adds it to the card's running total
itself (:mod:`._card_estimate`, task plan#4526): on the card this tier leaves
it out, and the account paying the card reads each occurrence's figure off
the card's fold (:attr:`EstimatedCashTier.card_payments`), so the two read one
figure from one walk.  The loan's
forward plan already walks every recurring transfer paying it
(:func:`~._plan_definitions.estimated_from_definitions`) and prices each
occurrence through the same :func:`~app.services.cash_ledger.definition_cash`;
the paying account reads those payments back off that plan
(:attr:`~._plan_records.PlannedPayment.unwritten`), so the loan and its payer
read one figure from one walk.  Of them it debits the occurrences generation
would write: on a projected paycheck, and admitted by the stop the loan's
closing date states (:func:`~app.services.recurrence.stop_on_closing_date`,
the rule ``loan_recurrence_sync.loan_payment_window`` hands generation).  So
it stops at the payoff, where the loan's own plan carries later occurrences
as excess.

**One walk per definition per read pass** (:attr:`~._context.BalanceContext
.estimates`, but for the two above, whose walks are their own balances'):
a transfer's two accounts each read the one priced walk, so
their legs cannot disagree, and a later reader asking past the farthest day
walked so far re-walks that definition once to the new day.  The modelled
fold's contribution tier reads the same walk for the transfers into an
investment account (:meth:`EstimatedCashTier.transfers_in_by_payday`, task
plan#3943), so its annual limit and its employer match count the figure the
account is credited.  The analytics month card reads each occurrence itself
(:class:`EstimatedFlow`, task plan#3945), from the same list the day nets fold.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, NamedTuple

from app.extensions import db
from app.models.account import Account
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services.cash_ledger import (
    AmountRule,
    DefinitionRow,
    TransactionDefinitionRow,
    definition_cash,
    template_pricing_load_options,
    transaction_definition_cash,
    transfer_definition_rule,
)
from app.services.recurrence import definition_recurs, stop_on_closing_date
from app.services.recurring_transfer_query import (
    active_recurring_transfer_templates_on,
    destination_account,
)

from ._definition_walk import (
    UnwrittenOccurrence,
    WalkedPaychecks,
    unwritten_occurrences,
)
from ._landing import landing_day
from ._loan_figures import loan_closing_date
from ._plan import memoized_plan
from ._resolution import resolved_loan

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, plan task plan#4520).
    from ._context import BalanceContext

_ZERO_MONEY = Decimal("0.00")


class PricedOccurrence(NamedTuple):
    """One occurrence a definition owes past the last saved paycheck, and its worth.

    Attributes:
        unwritten: The occurrence, the paycheck its row would live in, and
            the day its row would be due.
        cash: What its row would be worth, as a MAGNITUDE: the account it
            moves money out of subtracts it and the one it moves money into
            adds it.
    """

    unwritten: UnwrittenOccurrence
    cash: Decimal


# What the tier asks for a card's worked-out payment (task plan#4526): the
# definition and the last occurrence day, answered off the card's own fold,
# which a function handed in where the fold is assembled reaches (``_cash_fold``
# imports this module, so this one cannot import it).
CardPaymentsReader = Callable[[TransferTemplate, date], list[PricedOccurrence]]


class EstimatedFlow(NamedTuple):
    """One estimated occurrence as it moves one account's money.

    The record the tier's day nets fold (:meth:`EstimatedCashTier
    .day_nets_through`) and a reader showing the occurrences themselves reads
    (:func:`~app.services.balance_at.cash_estimated_flows`, the analytics month
    card, task plan#3945), so the card's day entries and the balance beside
    them are one list read twice.

    Attributes:
        account_id: The account whose money it moves.
        template: The recurring definition it is an occurrence of.
        priced: The occurrence, placed and dated, and its worth as a magnitude.
        is_income: Whether it moves money INTO the account: a transaction
            template's when the template is income, a transfer template's on
            its destination side.
    """

    account_id: int
    template: "TransactionTemplate | TransferTemplate"
    priced: PricedOccurrence
    is_income: bool

    @property
    def signed(self) -> Decimal:
        """The worth, signed for the account: money in positive."""
        return self.priced.cash if self.is_income else -self.priced.cash

    @property
    def attributed_on(self) -> date:
        """The day its row would be attributed to: its due date clamped into its paycheck.

        The rule a written row's day is placed by
        (:meth:`~app.services.pay_calendar.DerivedPeriod.attribution_day`).
        Ruling R-G lands its CASH no earlier than ``as_of + 1``, which
        :meth:`EstimatedCashTier.day_nets_through` applies; past the last
        saved paycheck that floor binds only on a pass dated past a projected
        payday.
        """
        unwritten = self.priced.unwritten
        return unwritten.period.attribution_day(unwritten.due_date)


@dataclass(frozen=True)
class PricedWalk:
    """One definition's priced occurrences on projected paychecks, through a day.

    The value :attr:`~._context.BalanceContext.estimates` holds per definition.

    Attributes:
        through: The last OCCURRENCE day the walk covered.
        occurrences: Every occurrence through it on a projected paycheck that
            no row answers, ascending, each priced.
    """

    through: date
    occurrences: "tuple[PricedOccurrence, ...]"


def priced_occurrences(
    template: "TransactionTemplate | TransferTemplate",
    ctx: BalanceContext,
    *,
    through: date,
) -> list[PricedOccurrence]:
    """Return *template*'s occurrences on projected paychecks through *through*, priced.

    Walked and priced at most once per read pass for the farthest day asked:
    a request inside a walk already held reads it, and a request past it
    walks the definition again to the new day and replaces it.  A walk is a
    prefix of any longer one (an occurrence's placement, claim and due date
    do not depend on how far the walk runs), so the occurrences through
    *through* are the held walk's, cut at that day.

    Args:
        template: A recurring transaction or transfer template, not a loan
            payment (see :func:`_loan_payments`) nor a card's worked-out
            payment (:mod:`._card_estimate`).
        ctx: The read pass: its calendar places the occurrences, its scenario
            scopes the rows that answer them, its amount basis prices them.
        through: The last occurrence day to cover.

    Returns:
        The priced occurrences, ascending by occurrence.

    Raises:
        AmountUnresolvable: When the definition states no price for an
            occurrence -- exactly where its written row would refuse.
    """
    key = (type(template), template.id)
    held = ctx.estimates.get(key)
    if held is None or held.through < through:
        held = PricedWalk(
            through=through,
            occurrences=tuple(
                PricedOccurrence(unwritten, _price(template, unwritten, ctx))
                for unwritten in unwritten_occurrences(
                    template, ctx,
                    through=through, paychecks=WalkedPaychecks.PROJECTED,
                )
            ),
        )
        ctx.estimates[key] = held
    return [
        priced for priced in held.occurrences
        if priced.unwritten.occurrence <= through
    ]


def _price(
    template: "TransactionTemplate | TransferTemplate",
    unwritten: UnwrittenOccurrence,
    ctx: BalanceContext,
) -> Decimal:
    """Return what the row *unwritten* would become is worth, as a magnitude.

    The arm a written row of the same kind is priced through: a transaction
    template's through rule 2 or rule 3
    (:func:`~app.services.cash_ledger.transaction_definition_cash`), a
    transfer template's through rule 3 or rule 4
    (:func:`~app.services.cash_ledger.definition_cash`), which refuses a
    card's worked-out payment by name: the card's balance prices it (ruling
    plan#4547), and :meth:`EstimatedCashTier._transfer_occurrences` reads it
    there instead, so no occurrence of one is priced here.

    Args:
        template: The definition.
        unwritten: The occurrence, placed and dated.
        ctx: The read pass whose amount basis prices it.

    Returns:
        The occurrence's cash.

    Raises:
        AmountUnresolvable: When the definition states no price for it, or
            is a card's worked-out payment.
    """
    subject = (
        f"Template {template.id}'s occurrence "
        f"{unwritten.occurrence.isoformat()}"
    )
    if isinstance(template, TransactionTemplate):
        return transaction_definition_cash(
            TransactionDefinitionRow(
                template=template,
                due_date=unwritten.due_date,
                period=unwritten.period,
            ),
            ctx.amounts(),
            subject=subject,
        )
    return definition_cash(
        DefinitionRow(
            template=template,
            due_date=unwritten.due_date,
            period_start=unwritten.period.start_date,
            to_account_id=template.to_account_id,
        ),
        ctx.amounts(),
        subject=subject,
    )


def _loan_payments(
    template: TransferTemplate,
    loan: Account,
    ctx: BalanceContext,
    *,
    through: date,
) -> list[PricedOccurrence]:
    """Return the loan payment *template*'s estimated occurrences, read off the loan's plan.

    The loan's forward plan holds every occurrence of every definition paying
    it, priced (:attr:`~._plan_records.PlannedPayment.unwritten`), so this
    reads the figure the loan folds rather than pricing the occurrence again
    (ruling plan#3932).  It keeps the ones generation would write and the
    cash tier estimates: on a PROJECTED paycheck, through *through*, and
    admitted by the stop the loan's closing date states, which is the stop
    generation applies (``loan_recurrence_sync.loan_payment_window``).

    The plan drops an occurrence due at or before the loan's latest balance
    assertion (ruling R-R72) and walks no further than its own window
    (``_plan.loan_plan``: through the LATER of the last of the sixty
    installments past the contract's last and five years past the read);
    this follows the loan in both, so the account paying it is never debited
    for a payment the loan does not receive.

    Args:
        template: A recurring transfer template paying into *loan*.
        loan: Its destination, a configured loan.
        ctx: The read pass.
        through: The last occurrence day to cover.

    Returns:
        The priced occurrences, ascending by occurrence.
    """
    resolved = ctx.resolved_recurrence_of(template.recurrence_rule)
    if resolved is None:
        # An owner with no pay periods: the loan plan walked nothing either.
        return []
    stop = stop_on_closing_date(loan_closing_date(loan, ctx), resolved.starts_on)
    return [
        PricedOccurrence(payment.unwritten, payment.cash)
        for payment in memoized_plan(loan, ctx).payments
        if payment.unwritten is not None
        and payment.unwritten.template_id == template.id
        and payment.unwritten.period.is_projected
        and payment.unwritten.occurrence <= through
        and stop.admits(payment.unwritten.occurrence)
    ]


def past_the_last_saved_paycheck(ctx: BalanceContext, last_day: date) -> bool:
    """Return whether *last_day* falls after the owner's last saved paycheck ends.

    The one test of whether the estimated tier can hold anything by
    *last_day*: an estimate sits on a projected paycheck, and is attributed
    to a day inside it, so a range ending at or before the saved horizon
    holds none.  Asked before anything is walked or assembled, so a read
    inside the saved schedule issues no query for the definitions.

    Args:
        ctx: The read pass whose calendar states the horizon.
        last_day: The last day a reader asks about.

    Returns:
        ``True`` when the calendar has a horizon and *last_day* is after it.
    """
    horizon = ctx.calendar().horizon()
    return horizon is not None and last_day > horizon


def _recurring_transaction_templates(
    account_id: int, user_id: int,
) -> list[TransactionTemplate]:
    """Return *account_id*'s active recurring transaction templates, oldest first.

    The definitions a generate pass writes rows on the account from: the
    owner's templates on the account that
    :func:`~app.services.recurrence.definition_recurs` admits (active, and
    carrying a rule), the predicate the engine resolves a plan by.  Loaded
    and asked rather than restated in SQL (ruling **R-IZ**, task plan#4154);
    the rule is ``lazy="joined"`` on the template, so asking costs no
    statement.

    The pricing loads are the amount model's own
    (:func:`~app.services.cash_ledger.template_pricing_load_options`): the
    price series every occurrence of a stated-price template reads, and the
    salary profiles that decide whether a template is a paycheck
    (``cash_ledger.is_paycheck_definition``).

    Args:
        account_id: The account the templates' rows live on.
        user_id: The pass's owner, scoping the query.

    Returns:
        The templates, ascending by id.
    """
    templates = (
        db.session.query(TransactionTemplate)
        .options(*template_pricing_load_options())
        .filter(
            TransactionTemplate.user_id == user_id,
            TransactionTemplate.account_id == account_id,
        )
        .order_by(TransactionTemplate.id)
        .all()
    )
    return [template for template in templates if definition_recurs(template)]


class EstimatedCashTier:
    """One account's ESTIMATED tier, worked out as far as a reader asks.

    Held by the account's :class:`~._cash_fold.AssembledCashFold`, which asks
    it for the days through the last one a reader samples.  The account's
    definitions are loaded on the first ask that reaches past the last saved
    paycheck and kept for the pass, so a read that stays inside the saved
    schedule issues no query for them.

    **A card's own worked-out payments are left out** (task plan#4526, ruling
    plan#4547): the card's fold prices them off its running total extended by
    this tier, and adds them itself (:mod:`._card_estimate`), so this tier
    offers them only by name (:meth:`card_payment_definitions`).  The account
    paying a card reads each occurrence's figure off the card's fold
    (:attr:`card_payments`), as it reads a loan payment's off the loan's
    plan.

    Attributes:
        account: The account the tier is for.
        ctx: The read pass the fold was assembled in.
        card_payments: Reads a card's worked-out payment's occurrences off the
            card's fold, handed in where the fold is assembled.
    """

    def __init__(
        self,
        account: Account,
        ctx: BalanceContext,
        card_payments: CardPaymentsReader,
    ) -> None:
        """Bind the tier to its account and read pass.

        Args:
            account: The account, already bound to *ctx*'s owner by the
                fold's own memo.
            ctx: The read pass.
            card_payments: Reads a card's worked-out payment's occurrences
                off the card's fold (:class:`~._card_estimate.CardEstimate`).
        """
        self.account = account
        self.ctx = ctx
        self.card_payments = card_payments
        self._definitions: "_Definitions | None" = None

    def flows_through(self, last_day: date) -> list[EstimatedFlow]:
        """Return every estimated occurrence attributed to a day on or before *last_day*.

        Empty, with nothing walked, when *last_day* is at or before the last
        saved paycheck's end: an estimate sits on a projected paycheck, and
        its attribution day is inside that paycheck.

        **The walk reaches the END of the paycheck holding *last_day*.**  An
        occurrence is placed on the paycheck containing it or the first one
        starting on or after it, so its paycheck ends on or after it.  An
        occurrence attributed by *last_day* is therefore on the paycheck
        holding *last_day* or an earlier one, and falls on or before that
        paycheck's end.

        Args:
            last_day: The last day the reader asks about.

        Returns:
            The flows: the account's transaction templates by id, then its
            transfer templates by id, each definition's ascending by
            occurrence.

        Raises:
            AmountUnresolvable: When a definition states no price for an
                occurrence -- exactly where its written row would refuse.
        """
        if not past_the_last_saved_paycheck(self.ctx, last_day):
            return []
        through = self.ctx.calendar().span_containing(last_day).end_date
        return [
            flow for flow in self._flows(through)
            if flow.attributed_on <= last_day
        ]

    def day_nets_through(self, last_day: date) -> "dict[date, Decimal]":
        """Return ``{day: net}`` for every estimated occurrence landing by *last_day*.

        A fold of :meth:`flows_through`, each flow landing on its attribution
        day clamped up to ``as_of + 1`` (ruling R-G,
        :func:`~._landing.landing_day`), the rule
        :func:`~._cash_fold._cash_plan` applies to a row.  A flow landing by
        *last_day* is attributed by it, since its landing is never earlier.
        Empty, with nothing walked, when *last_day* is at or before the pass's
        ``as_of`` as well.

        Args:
            last_day: The last day a reader of the fold samples.

        Returns:
            One entry per landing day carrying at least one estimated
            occurrence, signed for this account (money in positive), and
            ``{}`` when none lands by *last_day*.

        Raises:
            AmountUnresolvable: When a definition states no price for an
                occurrence -- exactly where its written row would refuse.
        """
        if last_day <= self.ctx.as_of:
            return {}
        nets: "dict[date, Decimal]" = {}
        for flow in self.flows_through(last_day):
            lands_on = landing_day(flow.attributed_on, self.ctx.as_of)
            if lands_on <= last_day:
                nets[lands_on] = nets.get(lands_on, _ZERO_MONEY) + flow.signed
        return nets

    def transfers_in_by_payday(self, last_day: date) -> "dict[date, Decimal]":
        """Return ``{payday: total}`` of the estimated transfers INTO the account.

        The estimated half of the contribution tier's base (ruling R-R
        consequence (a), task plan#3943): what an investment account's annual
        limit and its employer match count as already contributed on a
        projected paycheck.  Each occurrence files under the payday of the
        paycheck its row would live in, as a written transfer files under its
        own paycheck (``_asset_contributions._recorded_contributions``), and
        never under the day its cash lands: a payday at or before ``as_of``
        still files its estimate there, as a still-Projected row does inside
        the saved schedule, though ruling R-G lands its cash on ``as_of + 1``.

        The occurrences and their worth are the ones the cash tier credits
        the account (:meth:`day_nets_through`, each on the day it lands),
        read through the same :meth:`_transfer_occurrences` and so the same
        walk (:func:`priced_occurrences`).  The walk reaches the end of the
        paycheck holding *last_day*, which covers every occurrence placed on a
        paycheck whose payday falls by *last_day*: an occurrence is placed on
        the paycheck containing it or the first one starting on or after it.

        Args:
            last_day: The last day the reader samples.

        Returns:
            One entry per projected payday on or before *last_day* that an
            estimated transfer into the account files under, and ``{}`` when
            *last_day* is inside the saved schedule.

        Raises:
            AmountUnresolvable: When a definition states no price for an
                occurrence -- exactly where its written row would refuse.
        """
        if not past_the_last_saved_paycheck(self.ctx, last_day):
            return {}
        through = self.ctx.calendar().span_containing(last_day).end_date
        _transactions, transfers = self._loaded_definitions()
        totals: "dict[date, Decimal]" = {}
        for template in transfers:
            if template.to_account_id != self.account.id:
                continue
            for priced in self._transfer_occurrences(template, through):
                payday = priced.unwritten.period.start_date
                if payday <= last_day:
                    totals[payday] = totals.get(payday, _ZERO_MONEY) + priced.cash
        return totals

    def _flows(self, through: date) -> list[EstimatedFlow]:
        """Return every occurrence through *through* the account's definitions owe.

        Args:
            through: The last occurrence day to cover.

        Returns:
            One :class:`EstimatedFlow` per occurrence: a transaction
            template's into the account when it is income, a transfer
            template's into the account on the side it enters.
        """
        transactions, transfers = self._loaded_definitions()
        flows: list[EstimatedFlow] = []
        for template in transactions:
            flows.extend(
                EstimatedFlow(
                    self.account.id, template, priced, template.is_income,
                )
                for priced in priced_occurrences(
                    template, self.ctx, through=through,
                )
            )
        for template in transfers:
            is_income = template.to_account_id == self.account.id
            flows.extend(
                EstimatedFlow(self.account.id, template, priced, is_income)
                for priced in self._transfer_occurrences(template, through)
            )
        return flows

    def _transfer_occurrences(
        self, template: TransferTemplate, through: date,
    ) -> list[PricedOccurrence]:
        """Return a transfer template's priced occurrences, off the balance that prices them.

        A card's worked-out payment is priced off the card's own balance
        (ruling plan#4547), so its occurrences are read off the card's fold
        (:attr:`card_payments`).  A template paying a configured loan is one
        of that loan's definitions (ruling **R-R35**: every recurring transfer
        into a loan pays it), and its occurrences are read off the loan's
        plan; any other is walked and priced here.

        Args:
            template: The recurring transfer template.
            through: The last occurrence day to cover.

        Returns:
            The priced occurrences, ascending by occurrence.
        """
        if transfer_definition_rule(template) is AmountRule.CARD_PAYMENT:
            return self.card_payments(template, through)
        destination = destination_account(template)
        if destination is not None and resolved_loan(destination, self.ctx) is not None:
            return _loan_payments(template, destination, self.ctx, through=through)
        return priced_occurrences(template, self.ctx, through=through)

    def card_payment_definitions(self) -> list[TransferTemplate]:
        """Return the worked-out card payments into this account, which the tier leaves out.

        The definitions the card's fold walks itself
        (:class:`~._card_estimate.CardEstimate`): at most one, since a card
        has one worked-out payment, and none on any other account.

        Returns:
            The definitions, active, recurring and ascending by id.
        """
        return self._loaded().card_payments

    def _loaded_definitions(
        self,
    ) -> "tuple[list[TransactionTemplate], list[TransferTemplate]]":
        """Return the recurring definitions this tier estimates, loading them on the first ask.

        Returns:
            ``(transaction templates on the account, transfer templates from
            or to it)``, each active, recurring and ascending by id; a
            worked-out card payment into the account is not among them
            (:meth:`card_payment_definitions`).
        """
        loaded = self._loaded()
        return loaded.transactions, loaded.transfers

    def _loaded(self) -> "_Definitions":
        """Return the account's recurring definitions, loaded once for the pass."""
        if self._definitions is None:
            transfers = active_recurring_transfer_templates_on(
                self.account.id, self.ctx.user_id,
            )
            own = [
                template for template in transfers
                if template.to_account_id == self.account.id
                and transfer_definition_rule(template) is AmountRule.CARD_PAYMENT
            ]
            self._definitions = _Definitions(
                transactions=_recurring_transaction_templates(
                    self.account.id, self.ctx.user_id,
                ),
                transfers=[
                    template for template in transfers if template not in own
                ],
                card_payments=own,
            )
        return self._definitions


class _Definitions(NamedTuple):
    """One account's recurring definitions, as the estimated tier splits them.

    Attributes:
        transactions: The transaction templates on the account.
        transfers: The transfer templates from or to it that the tier
            estimates.
        card_payments: The worked-out card payments into it, which the card's
            fold walks itself (task plan#4526).
    """

    transactions: list[TransactionTemplate]
    transfers: list[TransferTemplate]
    card_payments: list[TransferTemplate]


__all__ = [
    "CardPaymentsReader",
    "EstimatedCashTier",
    "EstimatedFlow",
    "PricedOccurrence",
    "PricedWalk",
    "past_the_last_saved_paycheck",
    "priced_occurrences",
]

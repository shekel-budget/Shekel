"""Balance-at-T seam -- the cash fold's ESTIMATED tier, past the last saved paycheck.

Plan step ``pay_calendar:C9``, task#3941.  Past the owner's last saved
paycheck no row exists for a generate pass to have written, so the PLANNED
tier (:func:`~._cash_fold._cash_plan`) ends there and, until this tier, every
account's balance froze on that day while the loans it paid kept amortizing.
Three rulings say what replaces the freeze:

* **ruling#3930**: past the last saved paycheck, money comes from the RECURRING
  ITEMS, each occurrence priced the way its row would be -- a paycheck through
  its salary profile, a bill at its stated amount, a loan payment stopping
  when the loan is paid off.  Worked out on each read; nothing is saved.
* **ruling#3932**: only paychecks AFTER the last saved one are estimated
  (:attr:`~._definition_walk.WalkedPaychecks.PROJECTED`).  Inside the saved
  schedule the saved rows are the plan, so every balance step there stays
  explained by a row.  A loan payment's paying side follows the LOAN's own
  figures, so the loan and the account paying it agree.
* **ruling#4036**: the estimate runs as far as each read asks.  No date is
  refused and none freezes, and no page states a range up front: a reader of
  the fold names the last day it samples
  (:meth:`~._cash_fold.AssembledCashFold.through`) and the tier is
  worked out through that day.

**What an occurrence is, and what it is worth, are each asked of generation's
own rules**, so a rolling top-up that saves a projected paycheck and
populates it moves no balance on any date.  WHICH occurrences: the seam's one
definition walk (:mod:`._definition_walk`), whose
claim and date steps are the ones generation takes and whose placement shares
generation's placement rule, searching the projected paychecks generation's
saved search cannot reach (that module's step 1 says what differs).  WHAT each
is worth: the amount model's own arms,
:func:`~app.services.cash_ledger.transaction_definition_cash_by_row` for a
transaction template and
:func:`~app.services.cash_ledger.definition_cash_by_row` for a transfer
template, each a set door asked once for every definition a reader walks
(step#4093, ruling#4162).  What pricing them reads is loaded
before, once a pass for every definition the owner has
(:mod:`._owner_definitions`, ruling#4826), so a door finds nothing to
load.  WHEN it lands: the
day its row would land, the
paycheck's :meth:`~app.services.pay_calendar.DerivedPeriod.attribution_day`
of its due date clamped up to ``as_of + 1`` (ruling R-G), by the one
function :func:`~._cash_fold._cash_plan` lands the row by
(:func:`app.utils.plan_landing.landing_day`).

**A loan payment and a card's worked-out payment are the two definitions this
tier does not price.**  A card's is priced off the card's own balance, each
payment joining what the next one reads (ruling#4547), so the card's
fold walks it on from its saved rows and adds it to the card's running total
itself (:mod:`._card_estimate`, task#4526): on the card this tier leaves
it out, and the account paying the card reads each occurrence's figure off
the card's fold (:attr:`EstimatedCashTier.card_payments`), so the two read one
figure from one walk.  The loan's
forward plan already walks every recurring transfer paying it
(:func:`~._plan_definitions.estimated_from_definitions`) and prices each
occurrence through the same
:func:`~app.services.cash_ledger.definition_cash_by_row`;
the paying account reads those payments back off that plan
(:attr:`~._plan_records.PlannedPayment.unwritten`), so the loan and its payer
read one figure from one walk.  Of them it debits the occurrences generation
would write: on a projected paycheck, and admitted by the stop the loan's
closing date states (:func:`~app.services.recurrence.stop_on_closing_date`,
the rule ``loan_recurrence_sync.loan_payment_window`` hands generation).  So
it stops at the payoff, where the loan's own plan carries later occurrences
as excess.

**The read pass loads and walks the OWNER's definitions, once, and each
account's tier takes its part** (:mod:`._owner_definitions`, card step#4524,
**ruling#4626**), so loading the definitions and what pricing them
reads (ruling#4826), and asking which of their occurrences a saved row
answers, take the same statements however many definitions the owner has and
however many accounts the page reads.

**One priced walk per definition per read pass** (:attr:`~._context.BalanceContext
.estimates`, but for the two above, whose walks are their own balances'):
a transfer's two accounts each read the one priced walk, so
their legs cannot disagree, and a later reader asking past the farthest day
priced so far prices that definition again to the new day.  Pricing stays per
account and on demand: each account's tier prices the definitions it reads
in one ask of the amount model's set doors, so one that states no price
refuses only a read of an account it is on.  The modelled
fold's contribution tier reads the same walk for the transfers into an
investment account (:meth:`EstimatedCashTier.transfers_in_by_payday`,
task#3943), so its annual limit and its employer match count the figure the
account is credited.  The analytics month card reads each occurrence itself
(:class:`EstimatedFlow`, task#3945), from the same list the day nets fold.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, NamedTuple

from app.models.account import Account
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services.cash_ledger import (
    AmountRule,
    DefinitionRow,
    TransactionDefinitionRow,
    definition_cash_by_row,
    transaction_definition_cash_by_row,
    transfer_definition_rule,
)
from app.services.definition_accounts import accounts_of
from app.services.recurrence import OccurrencePlacement, stop_on_closing_date
from app.services.recurring_transfer_query import account_paid_into
from app.services.unpaid_item import UnpaidItem
from app.utils.plan_landing import landing_day

from ._definition_walk import as_its_item
from ._loan_figures import loan_closing_date
from ._owner_definitions import (
    DefinitionKey,
    definition_key,
    owed_past_the_schedule,
    owner_definitions,
)
from ._plan import memoized_plan
from ._resolution import resolved_loan

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, task#4520).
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

    unwritten: UnpaidItem
    cash: Decimal


# What the tier asks for a card's worked-out payment (task#4526): the
# definition and the last occurrence day, answered off the card's own fold,
# which a function handed in where the fold is assembled reaches (``_cash_fold``
# imports this module, so this one cannot import it).
CardPaymentsReader = Callable[[TransferTemplate, date], list[PricedOccurrence]]


class EstimatedFlow(NamedTuple):
    """One estimated occurrence as it moves one account's money.

    The record the tier's day nets fold (:meth:`EstimatedCashTier
    .day_nets_through`) and a reader showing the occurrences themselves reads
    (:func:`~app.services.balance_at.cash_estimated_flows`, the analytics month
    card, task#3945), so the card's day entries and the balance beside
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
        return unwritten.period.attribution_day(unwritten.days.due_date)

    def lands_on(self, as_of: date) -> date:
        """Return the day its cash lands on a pass held at *as_of*.

        Its :attr:`attributed_on` clamped up to ``as_of + 1`` (ruling R-G,
        :func:`app.utils.plan_landing.landing_day`), the rule
        :func:`~._cash_plan._cash_plan` applies to a row: the one day every
        reader of an estimated occurrence's cash places it on, the fold's day
        nets (:meth:`EstimatedCashTier.day_nets_through`), a card's payment rule
        (``_card_estimate._the_rest``) and a card's charges
        (``_card_charges``).

        Args:
            as_of: The read pass's day.

        Returns:
            The day.
        """
        return landing_day(self.attributed_on, as_of)


@dataclass(frozen=True)
class PricedWalk:
    """One definition's priced occurrences on projected paychecks, through a day.

    The value :attr:`~._context.BalanceContext.estimates` holds per definition.

    Attributes:
        through: The last OCCURRENCE day priced.
        occurrences: Every occurrence through it on a projected paycheck that
            no row answers, ascending, each priced.
    """

    through: date
    occurrences: "tuple[PricedOccurrence, ...]"


#: A recurring definition the tier walks and prices.
_Definition = TransactionTemplate | TransferTemplate

#: An occurrence as the row its definition's kind of door prices.
_DoorRow = TransactionDefinitionRow | DefinitionRow


def priced_occurrences(
    templates: Sequence[_Definition],
    ctx: BalanceContext,
    *,
    through: date,
) -> dict[DefinitionKey, list[PricedOccurrence]]:
    """Return each of *templates*' occurrences on projected paychecks through *through*, priced.

    Each definition is priced at most once per read pass for the farthest
    day asked: a request inside a walk already priced reads it, and a request
    past it prices the definition again to the new day and replaces it.  The
    occurrences are the definition's own in the pass's one walk of every
    definition the owner has
    (:func:`~._owner_definitions.owed_past_the_schedule`), and only those
    through *through* are priced, however far that walk runs.

    **The definitions one ask prices are priced together**
    (:func:`_priced_walks`, ruling#4162): one ask of each set door.
    What pricing them reads is the owner's load's (ruling#4826), so the
    doors find nothing to load; a set missing an input would load it in one
    statement per input, never once per definition.

    Args:
        templates: Recurring transaction or transfer templates of the pass's
            owner, none a loan payment (see :func:`_loan_payments`) nor a
            card's worked-out payment (:mod:`._card_estimate`).
        ctx: The read pass: its calendar places the occurrences, its
            scenario scopes the rows that answer them, its amount basis
            prices them.
        through: The last occurrence day to cover.

    Returns:
        ``{(class, id): occurrences}`` for every template, each list
        ascending by occurrence.

    Raises:
        AmountUnresolvable: When a definition states no price for an
            occurrence -- exactly where its written row would refuse.
    """
    stale = [
        template for template in templates
        if (held := ctx.estimates.get(definition_key(template))) is None
        or held.through < through
    ]
    walks = [
        (template, owed_past_the_schedule(template, ctx, through=through))
        for template in stale
    ]
    for template, occurrences in _priced_walks(walks, ctx):
        ctx.estimates[definition_key(template)] = PricedWalk(
            through=through, occurrences=occurrences,
        )
    return {
        definition_key(template): [
            priced
            for priced in ctx.estimates[definition_key(template)].occurrences
            if priced.unwritten.days.occurrence <= through
        ]
        for template in templates
    }


def cash_if_planned(
    template: _Definition, planned: Sequence[tuple[OccurrencePlacement, date]],
    ctx: BalanceContext,
) -> list[Decimal | None]:
    """Return what each of *planned* would cost as a row of *template*, were it planned now.

    For a month its owner deleted, which the item's edit page offers back with what it comes back
    at (step#5217).  Priced as every occurrence no row answers is (:func:`_priced_walks`), on the
    day its row would be due, which its caller works out: on a card that can be later than the
    schedule's day.

    Args:
        template: The definition, of the pass's owner.
        planned: Each occurrence, and the day its row would be due.
        ctx: The read pass.

    Returns:
        The magnitudes, in the order given.  ``None`` for each of a card's worked-out payment: it
        is priced inside the card's balance with every payment planned beside it
        (ruling#4547), so one not planned has no figure.

    Raises:
        AmountUnresolvable: See :func:`_priced_walks`.
    """
    if _is_card_payment(template):
        return [None for _ in planned]
    recurrence = ctx.resolved_recurrence_of(template.recurrence_rule)
    ((_template, priced),) = _priced_walks([(template, [
        _due_on(as_its_item(template, recurrence, placement), due)
        for placement, due in planned
    ])], ctx)
    return [one.cash for one in priced]


def _due_on(item: UnpaidItem, due: date) -> UnpaidItem:
    """Return *item* due on *due*, and priced on it."""
    return replace(item, days=item.days._replace(due_date=due, priced_on=due))


def _door_row(template: _Definition, unwritten: UnpaidItem) -> _DoorRow:
    """Return the row *unwritten* would become, as its kind's set door takes it.

    Args:
        template: The definition.
        unwritten: Its occurrence, placed and dated.

    Returns:
        A :class:`~app.services.cash_ledger.TransactionDefinitionRow` for a
        transaction template, a :class:`~app.services.cash_ledger
        .DefinitionRow` for a transfer template.
    """
    if isinstance(template, TransactionTemplate):
        return TransactionDefinitionRow(
            template=template,
            due_date=unwritten.days.due_date,
            period=unwritten.period,
            series_number=unwritten.series_number,
        )
    return DefinitionRow(
        template=template,
        due_date=unwritten.days.due_date,
        period_start=unwritten.period.start_date,
        to_account_id=unwritten.accounts.to_account_id,
        series_number=unwritten.series_number,
    )


def _priced_walks(
    walks: Iterable[tuple[_Definition, list[UnpaidItem]]],
    ctx: BalanceContext,
) -> list[tuple[_Definition, tuple[PricedOccurrence, ...]]]:
    """Price every occurrence of *walks*, each as the row it would become.

    The arm a written row of the same kind is priced through: a transaction
    template's through rule 2 or rule 3
    (:func:`~app.services.cash_ledger.transaction_definition_cash_by_row`), a
    transfer template's through rule 3 or rule 4
    (:func:`~app.services.cash_ledger.definition_cash_by_row`), which refuses a
    card's worked-out payment by name: the card's balance prices it
    (ruling#4547), and :meth:`EstimatedCashTier._occurrences` reads it there
    instead, so no occurrence of one is priced here.  Each door is asked once,
    for every occurrence of its kind, and loads what it prices first.  Two
    occurrences whose rows would carry the same values are priced once, since
    each rule is a function of those values alone.

    Args:
        walks: Each definition and its occurrences, placed and dated.
        ctx: The read pass whose amount basis prices them.

    Returns:
        Each definition and its occurrences priced, in the order of *walks*.

    Raises:
        AmountUnresolvable: When a definition states no price for an
            occurrence, or is a card's worked-out payment.
    """
    dated = [
        (
            template,
            [(unwritten, _door_row(template, unwritten)) for unwritten in unwrittens],
        )
        for template, unwrittens in walks
    ]
    subjects = {
        row: (
            f"Template {template.id}'s occurrence "
            f"{unwritten.days.occurrence.isoformat()}"
        )
        for template, pairs in dated
        for unwritten, row in pairs
    }
    cash: dict[_DoorRow, Decimal] = {
        **transaction_definition_cash_by_row(
            {
                row: subject for row, subject in subjects.items()
                if isinstance(row, TransactionDefinitionRow)
            },
            ctx.amounts,
        ),
        **definition_cash_by_row(
            {
                row: subject for row, subject in subjects.items()
                if isinstance(row, DefinitionRow)
            },
            ctx.amounts,
        ),
    }
    return [
        (
            template,
            tuple(PricedOccurrence(unwritten, cash[row]) for unwritten, row in pairs),
        )
        for template, pairs in dated
    ]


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
    (ruling#3932).  It keeps the ones generation would write and the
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
    stop = stop_on_closing_date(loan_closing_date(loan, ctx), resolved)
    return [
        PricedOccurrence(payment.unwritten, payment.cash)
        for payment in memoized_plan(loan, ctx).payments
        if payment.unwritten is not None
        and payment.unwritten.key.definition_id == template.id
        and payment.unwritten.period.is_projected
        and payment.unwritten.days.occurrence <= through
        and stop.admits(payment.unwritten.days.occurrence)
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


class EstimatedCashTier:
    """One account's ESTIMATED tier, worked out as far as a reader asks.

    Held by the account's :class:`~._cash_fold.AssembledCashFold`, which asks
    it for the days through the last one a reader samples.  The account's
    definitions are its part of the owner's
    (:func:`~._owner_definitions.owner_definitions`), which the pass loads on
    the first ask that reaches past the last saved paycheck, so a read that
    stays inside the saved schedule issues no query for them.

    **A card's own worked-out payments are left out** (task#4526,
    ruling#4547): the card's fold prices them off its running total extended by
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
        day clamped up to ``as_of + 1`` (:meth:`EstimatedFlow.lands_on`).  A
        flow landing by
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
            lands_on = flow.lands_on(self.ctx.as_of)
            if lands_on <= last_day:
                nets[lands_on] = nets.get(lands_on, _ZERO_MONEY) + flow.signed
        return nets

    def transfers_in_by_payday(self, last_day: date) -> "dict[date, Decimal]":
        """Return ``{payday: total}`` of the estimated transfers INTO the account.

        The estimated half of the contribution tier's base (ruling R-R
        consequence (a), task#3943): what an investment account's annual
        limit and its employer match count as already contributed on a
        projected paycheck.  Each occurrence files under the payday of the
        paycheck its row would live in, as a written transfer files under its
        own paycheck (``_asset_contributions._recorded_contributions``), and
        never under the day its cash lands: a payday at or before ``as_of``
        still files its estimate there, as a still-Projected row does inside
        the saved schedule, though ruling R-G lands its cash on ``as_of + 1``.

        The occurrences and their worth are the ones the cash tier credits
        the account (:meth:`day_nets_through`, each on the day it lands),
        read through the same :meth:`_occurrences` and so the same walk
        (:func:`priced_occurrences`).  The walk reaches the end of the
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
        _transactions, transfers = self._estimated_definitions()
        into = [
            template for template in transfers
            if any(
                accounts.to_account_id == self.account.id
                for accounts in accounts_of(template).answers
            )
        ]
        totals: "dict[date, Decimal]" = {}
        for occurrences in self._occurrences(into, through).values():
            for priced in occurrences:
                payday = priced.unwritten.period.start_date
                if payday <= last_day and self._is_paid_by(priced):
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
        transactions, transfers = self._estimated_definitions()
        priced = self._occurrences([*transactions, *transfers], through)
        flows: list[EstimatedFlow] = []
        for template in transactions:
            flows.extend(
                EstimatedFlow(
                    self.account.id, template, occurrence, template.is_income,
                )
                for occurrence in priced[definition_key(template)]
            )
        for template in transfers:
            flows.extend(
                EstimatedFlow(
                    self.account.id, template, occurrence, self._is_paid_by(occurrence),
                )
                for occurrence in priced[definition_key(template)]
            )
        return flows

    def _is_paid_by(self, priced: PricedOccurrence) -> bool:
        """Whether *priced*, a transfer's, moves its money INTO this account."""
        return priced.unwritten.accounts.to_account_id == self.account.id

    def _occurrences(
        self, templates: Sequence[_Definition], through: date,
    ) -> dict[DefinitionKey, list[PricedOccurrence]]:
        """Return each of *templates*' priced occurrences on this account.

        **Off the balance that prices them, and only those on the account**: a
        definition moved from a day on has the ones before it on the account it left
        (:attr:`~app.services.unpaid_item.UnpaidItem.accounts`, step#5218).

        A card's worked-out payment is priced off the card's own balance
        (ruling#4547), so its occurrences are read off the card's fold
        (:attr:`card_payments`).  A transfer template paying a configured loan
        is one of that loan's definitions (ruling **R-R35**: every recurring
        transfer into a loan pays it), and its occurrences are read off the
        loan's plan; every other definition is walked and priced here, all of
        them in one ask (:func:`priced_occurrences`).

        Args:
            templates: The recurring transaction and transfer templates.
            through: The last occurrence day to cover.

        Returns:
            ``{(class, id): occurrences}`` for every template, each list
            ascending by occurrence.
        """
        found: dict[DefinitionKey, list[PricedOccurrence]] = {}
        walked: dict[DefinitionKey, frozenset[int]] = {}
        for template in templates:
            key = definition_key(template)
            if _is_card_payment(template):
                found[key] = self.card_payments(template, through)
                continue
            loans, others = self._loans_paid_by(template)
            found[key] = [
                priced for loan in loans
                for priced in _loan_payments(template, loan, self.ctx, through=through)
            ]
            if others:
                walked[key] = frozenset(loan.id for loan in loans)
        for key, occurrences in priced_occurrences(
            [one for one in templates if definition_key(one) in walked],
            self.ctx, through=through,
        ).items():
            found[key].extend(
                priced for priced in occurrences
                if priced.unwritten.accounts.to_account_id not in walked[key]
            )
        return {
            key: sorted(
                (
                    priced for priced in occurrences
                    if self.account.id in priced.unwritten.accounts.ids
                ),
                key=lambda priced: priced.unwritten.days.occurrence,
            )
            for key, occurrences in found.items()
        }

    def _loans_paid_by(self, template: _Definition) -> tuple[list[Account], bool]:
        """Return the configured loans *template* pays, now or up to a day.

        Args:
            template: A recurring transaction or transfer template.

        Returns:
            Each destination of a transfer template that resolves as a loan in this
            read pass, once; and whether any of its occurrences pays anything else,
            which every one of a transaction template's does.
        """
        paid = {
            accounts.to_account_id: account_paid_into(accounts)
            for accounts in accounts_of(template).answers
        }
        loans = [
            account for account in paid.values()
            if account is not None and resolved_loan(account, self.ctx) is not None
        ]
        return loans, len(loans) < len(paid)

    def card_payment_definitions(self) -> list[TransferTemplate]:
        """Return the worked-out card payments into this account, which the tier leaves out.

        The definitions the card's fold walks itself
        (:class:`~._card_estimate.CardEstimate`): at most one, since a card
        has one worked-out payment, and none on any other account.

        Returns:
            The definitions, active, recurring and ascending by id.
        """
        _transactions, transfers = owner_definitions(self.ctx).on_account(
            self.account.id,
        )
        return [
            template for template in transfers if self._is_own_card_payment(template)
        ]

    def _estimated_definitions(
        self,
    ) -> "tuple[list[TransactionTemplate], list[TransferTemplate]]":
        """Return the recurring definitions this tier estimates: the account's part of the owner's.

        Returns:
            ``(transaction templates on the account, transfer templates from
            or to it)``, each active, recurring and ascending by id; a
            worked-out card payment into the account is not among them
            (:meth:`card_payment_definitions`).
        """
        transactions, transfers = owner_definitions(self.ctx).on_account(
            self.account.id,
        )
        return transactions, [
            template for template in transfers
            if not self._is_own_card_payment(template)
        ]

    def _is_own_card_payment(self, template: TransferTemplate) -> bool:
        """Return whether *template* is a worked-out card payment into this account.

        Args:
            template: A transfer template from or to the account.

        Returns:
            ``True`` for the card's own worked-out payment, which the card's
            fold walks (:meth:`card_payment_definitions`); ``False`` for
            every other transfer, a card payment out of this account among
            them.
        """
        return template.newest_to_account_id == self.account.id and _is_card_payment(
            template,
        )


def _is_card_payment(template: _Definition) -> bool:
    """Return whether *template* is a card's worked-out payment (ruling#4548).

    Args:
        template: A recurring transaction or transfer template.

    Returns:
        ``True`` for a transfer template the card rule prices, by the one
        reading of which rule prices a definition
        (:func:`~app.services.cash_ledger.transfer_definition_rule`).
    """
    return (
        isinstance(template, TransferTemplate)
        and transfer_definition_rule(
            template, template.newest_to_account_id,
        ) is AmountRule.CARD_PAYMENT
    )


__all__ = [
    "CardPaymentsReader",
    "EstimatedCashTier",
    "EstimatedFlow",
    "PricedOccurrence",
    "PricedWalk",
    "cash_if_planned",
    "past_the_last_saved_paycheck",
    "priced_occurrences",
]

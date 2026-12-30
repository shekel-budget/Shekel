"""
Shekel Budget App -- What one of a recurring definition costs today

The one producer of a definition's figure on the Recurring and savings pages
(:func:`todays_price`, ruling#2693): the rule that prices its rows, asked for
the read pass's day.  What that figure comes to in a month, and what a set of
definitions adds up to, is :mod:`app.services.obligations_aggregator`'s, which
held both until step#7648 took it past its thousand lines.

**It prices a SET** (task#4236, ruling#4162): the amount model's definition
doors are asked ONCE for every definition handed in, so they load what they
price for the whole set in a handful of statements, 1 definition or 1,000.  A
caller holding one definition hands a set of one.

Every function here is a read: ORM template instances and the pass in, plain
values out.  No Flask imports.  **A template handed in must be an ORM instance**
(ruling#4162), saved or not: the doors load what they price by reading
SQLAlchemy's own state off it, and the answer is keyed by it.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Iterable, Union

from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services.balance_at import BalanceContext, next_card_payment
from app.services.cash_ledger import (
    AmountRule,
    DefinitionDay,
    DefinitionRow,
    definition_cash_by_row,
    load_definition_inputs,
    stated_prices,
    transfer_definition_rule,
)
from app.services.definition_accounts import accounts_of
from app.services.job_pay import job_today

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from app.services.paycheck_calculator import PaycheckBreakdown

# Either ORM template class exposes ``recurrence_rule`` and the attributes
# its price is read through.  The two classes are the contract for any
# template that is priced (the module docstring says why); the static type
# hint names them for IDE / pylint consumption.
RecurringTemplate = Union[TransactionTemplate, TransferTemplate]

# What a card's worked-out payment asks with none to come: an archived one.
_NO_PAYMENT = Decimal("0.00")


@dataclass(frozen=True)
class TodaysPrice:
    """What one occurrence of a definition commits on the read pass's day.

    The value :func:`todays_price` answers (ruling#2693, plan step
    **X-bp**).  The Recurring page's Amount column and the Archived drawer
    read :attr:`amount`, and a monthly equivalent converts it, but for a
    salary definition's (:func:`~app.services.job_pay.years_pay`).  A value rather than a bare
    ``Decimal`` because the Recurring page asks two questions of one price --
    the row's Amount and its monthly figure -- and pricing twice would run
    rule 4's derivation or walk the price series twice for one answer.

    Attributes:
        amount: The price.  Always a ``Decimal``: a definition states one or
            the rule that prices its rows refuses (:func:`todays_price`).
        next_row_on: For a card's worked-out payment, the day of the payment
            *amount* is (:func:`~app.services.balance_at.next_card_payment`),
            which the Recurring page's Next column shows so the two name one
            payment (task#3894); ``None`` when it has none to come, and
            for every other definition, whose figure is a price as of the day
            and whose Next date is its repeat's.
    """

    amount: Decimal
    next_row_on: date | None = None

    @property
    def commits_nothing(self) -> bool:
        """Filter step 3: a zero price contributes nothing to a monthly total."""
        return self.amount == 0


def todays_price(
    templates: Iterable[RecurringTemplate], ctx: BalanceContext,
) -> dict[RecurringTemplate, TodaysPrice]:
    """Return what one occurrence of each of *templates* commits on the read pass's day.

    **The ONE producer of a definition's figure on the Recurring and savings
    pages** (ruling#2693, plan step **X-bp**): the Recurring page's Amount
    and monthly columns (a salary row's monthly is :func:`~app.services.job_pay.years_pay`'s), the
    Archived drawer's Amount, the emergency-fund floor and each goal's
    monthly contribution all read it.

    **It prices a SET** (task#4236, ruling#4162): the definitions no
    paycheck prices are handed to the amount model's definition doors in one
    ask per door (:func:`_definition_prices`), and each door loads what it
    prices for the whole set before it prices, so a page's definitions cost
    the same handful of statements whether it holds one or a thousand.  It
    took one definition until then and asked each door for that one, so a
    caller pricing its definitions in a loop paid the doors' loads once per
    definition.  A caller with one definition hands a set of one.

    It prices each definition on ``ctx.as_of`` by THE RULE THAT PRICES ITS
    ROWS, so a definition's figure and its rows cannot part:

    * a salary profile's definition: today's paycheck
      (:func:`_todays_paycheck`, rulings **R-SAL71** and **R-SAL79**);
    * a loan payment: amount rule 4 in either mode, through
      :func:`~app.services.cash_ledger.definition_cash_by_row` -- the contract for a
      payment that tracks its loan, the stated series otherwise, and the
      standing extra in both, because that is what leaves checking;
    * a card's worked-out payment: what its next payment asks of checking, the
      first day one of its rows still planned is dated on or after the pass's
      day, worked out or typed over, or one estimated where none is left
      (step#4601), and that day carried for the Recurring
      page's Next column (:func:`~app.services.balance_at.next_card_payment`,
      task#3700 and task#3894), because the rule prices a row off
      the card's balance and a row imagined on the day would read ``$0.00``
      from each due date until the next close.  It is a figure and never a
      monthly one
      (:func:`~app.services.obligations_aggregator.monthly_or_none`);
    * any other definition: rule 3, its price series as of the day.

    **Which of the last three prices a definition is the one reading** the
    row's classifier and the estimate's pricer ask too
    (:func:`~app.services.cash_ledger.transfer_definition_rule`,
    ruling#4548), dispatched through :data:`_TODAYS_PRICE_BY_RULE`, so the
    figure here and the definition's rows cannot be priced by two rules.  A
    transaction template carries neither settings row and reads rule 3: the
    paycheck is asked first.

    **Not the newest stated price**, which is what the stored
    ``default_amount`` held and what every one of these figures but a salary
    definition's read until X-bp.  A $15.49 subscription with $17.99 entered
    from Dec 1 counted $17.99 a month on both pages from the day the rise was
    entered, while the grid rightly kept $15.49 until December; read here it
    is $15.49 until Dec 1 and $17.99 from then.  A payment that tracks its
    loan follows the contract, where the column held the contract as it was
    when the payment was created or last tracked.

    **A loan payment is priced on the installment today pays**: the
    occurrence is dated on the pass's day, so rule 4 prices the latest
    installment due on or before it (ruling **R-R104**).  The loan page's
    payment strip prices the NEXT payment, a different question on a different
    date (``routes/loan/dashboard``).

    **A refusal is the whole set's**: one definition no rule prices raises,
    and nothing is answered for the rest, as a page that cannot price one of
    its rows renders none of them.  Where several would refuse, which one is
    raised follows the order the questions are asked in rather than the order
    *templates* came in: the pricer of each definition in turn, then each
    rule's arm for every definition left that it prices, in
    :data:`_TODAYS_PRICE_BY_RULE`'s order (the card's payments, the loan
    payments, then rule 3's door).

    Args:
        templates: The definitions, of either kind and in any mix, each an ORM
            instance (saved or not).  **Every one must belong to
            ``ctx.user_id``**: the caller owns the ownership check.
        ctx: The read pass: its day; its pricer and calendar for a salary
            definition; its amount basis for a loan payment.

    Returns:
        ``{template: TodaysPrice}`` covering every one of *templates*, in the
        order they came in.

    Raises:
        AmountUnresolvable: The rule that prices a definition's rows has no
            answer -- an empty series on a definition that owns its price, a
            derive-mode payment whose loan will not resolve, a salary
            definition no paycheck prices -- exactly where its rows would be
            refused.  There is no stored copy to fall back to, and no reader
            ever should have.
        BaselineMissingError: A loan payment priced for an owner with no
            baseline scenario (ruling **R-R30**), or a card's worked-out payment,
            which needs one for the reason a loan payment does; every other
            definition is priced without one.
        UnsupportedStateError: A salary profile in a state the tax law does
            not list, from the pricer (plan step salary:X-at-3).
    """
    templates = list(templates)
    prices: dict[RecurringTemplate, TodaysPrice] = {}
    by_their_rules: list[RecurringTemplate] = []
    for template in templates:
        paycheck = _todays_paycheck(template, ctx)
        if paycheck is None:
            by_their_rules.append(template)
        else:
            prices[template] = TodaysPrice(amount=paycheck.earnings.net_pay)
    prices.update(_definition_prices(by_their_rules, ctx))
    return {template: prices[template] for template in templates}


def _definition_prices(
    templates: list[RecurringTemplate], ctx: BalanceContext,
) -> dict[RecurringTemplate, TodaysPrice]:
    """The card's rule, rule 4 or rule 3 on the pass's day, for the definitions no paycheck prices.

    Each definition is sorted by the one reading of which rule prices it
    (:func:`~app.services.cash_ledger.transfer_definition_rule`,
    ruling#4548), and each rule's arm (:data:`_TODAYS_PRICE_BY_RULE`) prices
    every definition that rule takes at once.  The reading asks a transfer
    definition's two settings rows, so the transfer definitions' pricing
    inputs are loaded for the whole set first
    (:func:`~app.services.cash_ledger.load_definition_inputs`, one batched
    statement per input, the load the doors below would make), and neither
    the reading nor a door finds anything missing.  A transaction definition
    carries no settings row, so it reads rule 3 without a statement.

    Only the loan and card arms ask the pass's amount basis: building one
    refuses an owner with no baseline scenario, and ruling **R-R30** allows
    the refusal only for a definition whose rule needs it.  Rule 3 needs no
    basis (:func:`~app.services.cash_ledger.stated_prices`), so every other
    definition is still priced for such an owner.

    **Each door is asked ONCE, for every definition its rule prices**
    (task#4236), so each loads the inputs of the whole set in one batched
    statement per input.  A door handed no definition issues no statement.
    Each ask reads two columns of its definition beside the door's own load
    (``id`` for the refusal's subject, and a transfer's ``to_account_id``),
    which a definition the caller loaded has; one a commit expired would
    refresh by a statement of its own.  A card's payment is its card's fold,
    asked once per payment (:func:`_card_payments_today`).

    Args:
        templates: The definitions, of either kind.
        ctx: The read pass.

    Returns:
        ``{template: TodaysPrice}`` covering every one of *templates*.

    Raises:
        AmountUnresolvable: See :func:`todays_price`.
        BaselineMissingError: See :func:`todays_price`.
    """
    load_definition_inputs(
        template for template in templates
        if isinstance(template, TransferTemplate)
    )
    by_rule: dict[AmountRule, list[RecurringTemplate]] = {
        rule: [] for rule in _TODAYS_PRICE_BY_RULE
    }
    for template in templates:
        by_rule[transfer_definition_rule(
            template, accounts_of(template).on(ctx.as_of).to_account_id,
        )].append(template)
    prices: dict[RecurringTemplate, TodaysPrice] = {}
    for rule, arm in _TODAYS_PRICE_BY_RULE.items():
        prices.update(arm(by_rule[rule], ctx))
    return prices


def _card_payments_today(
    templates: list[RecurringTemplate], ctx: BalanceContext,
) -> dict[RecurringTemplate, TodaysPrice]:
    """The card's rule: what each card payment's next payment asks of checking.

    The first of its rows still planned on or after the pass's day, worked
    out or typed over, or its first estimated one where no row is left
    (step#4601), and that payment's day for the Recurring page's Next column
    (:func:`~app.services.balance_at.next_card_payment`, task#3700 and
    task#3894).  The card's balance prices it, folded over the
    pass's baseline scenario's rows, so this arm needs that scenario as rule
    4's does.  Each payment is its own card's fold, so they are asked one at
    a time.

    Args:
        templates: Cards' worked-out payments.
        ctx: The read pass.

    Returns:
        ``{template: TodaysPrice}``: each next payment's figure and day, or
        ``$0.00`` and no day with none to come (an archived payment).

    Raises:
        AmountUnresolvable: See :func:`todays_price`.
        BaselineMissingError: See :func:`todays_price`.
    """
    prices: dict[RecurringTemplate, TodaysPrice] = {}
    for template in templates:
        payment = next_card_payment(template, ctx)
        prices[template] = (
            TodaysPrice(amount=_NO_PAYMENT)
            if payment is None else
            TodaysPrice(amount=payment.amount, next_row_on=payment.dated_on)
        )
    return prices


def _loan_payments_today(
    templates: list[RecurringTemplate], ctx: BalanceContext,
) -> dict[RecurringTemplate, TodaysPrice]:
    """Rule 4: each loan payment's cash on the installment the pass's day pays.

    Priced by :func:`~app.services.cash_ledger.definition_cash_by_row` over
    the occurrence dated on the pass's day (``todays_price``'s docstring says
    why that date).  It reads the loan through the pass's amount basis, and
    building that refuses an owner with no baseline scenario, as ruling
    **R-R30** has every producer that needs one refuse.  This arm and the
    card's are the only ones that need the scenario.

    Args:
        templates: Loan-payment definitions.
        ctx: The read pass.

    Returns:
        ``{template: TodaysPrice}``, each at its price on ``ctx.as_of``.

    Raises:
        AmountUnresolvable: See :func:`todays_price`.
        BaselineMissingError: See :func:`todays_price`.
    """
    rows = {
        DefinitionRow.on_a_day(
            template, ctx.as_of, accounts_of(template).on(ctx.as_of).to_account_id,
        ): _price_subject(template, ctx)
        for template in templates
    }
    return {
        row.template: TodaysPrice(amount=cash)
        for row, cash in definition_cash_by_row(rows, ctx.amounts).items()
    }


def _stated_today(
    templates: list[RecurringTemplate], ctx: BalanceContext,
) -> dict[RecurringTemplate, TodaysPrice]:
    """Rule 3: each definition's price series as of the pass's day.

    It needs no basis (:func:`~app.services.cash_ledger.stated_prices`), so a
    definition rule 3 prices is priced for an owner with no baseline
    scenario too.

    Args:
        templates: Definitions of either kind that rule 3 prices.
        ctx: The read pass.

    Returns:
        ``{template: TodaysPrice}``, each at its price on ``ctx.as_of``.

    Raises:
        AmountUnresolvable: See :func:`todays_price`.
    """
    asks = {
        DefinitionDay(template, ctx.as_of): _price_subject(template, ctx)
        for template in templates
    }
    return {
        ask.template: TodaysPrice(amount=price)
        for ask, price in stated_prices(asks).items()
    }


def _price_subject(template: RecurringTemplate, ctx: BalanceContext) -> str:
    """Name the definition and the day being priced, for a refusal message."""
    return (
        f"{type(template).__name__} {template.id}'s price on "
        f"{ctx.as_of.isoformat()}"
    )


# ``todays_price``'s dispatch: one arm per rule a transfer DEFINITION can take,
# keyed by the one reading's answer
# (:func:`~app.services.cash_ledger.transfer_definition_rule`,
# ruling#4548), as ``cash_ledger.definition_cash_by_row`` dispatches on it.  A
# mapping so a rule added without an arm here raises at the lookup rather than
# taking rule 3's.  Each arm prices every definition its rule takes at once,
# in this order (:func:`_definition_prices`).
# ``tests/test_services/test_amount_source/test_which_rule_prices_a_row.py``
# grades the key set against the rules a transfer definition can take.
_TODAYS_PRICE_BY_RULE = {
    AmountRule.CARD_PAYMENT: _card_payments_today,
    AmountRule.LOAN_PAYMENT: _loan_payments_today,
    AmountRule.TEMPLATE: _stated_today,
}


def _todays_paycheck(
    template: RecurringTemplate, ctx: BalanceContext,
) -> "PaycheckBreakdown | None":
    """TODAY's paycheck when *template* is an active salary profile's, else ``None``.

    Ruling **R-SAL71** (plan step salary:X-av-2): a salary definition's
    ``default_amount`` was a STORED copy of a paycheck the engine priced when
    the salary was last saved (until plan step X-bp dropped it), which did
    not record which payday it was.  The definition's figure is read from the
    pricer instead: the pass's
    :class:`~app.services.salary_row_pricing.SalaryPricing`, which knows which
    profile drives the template in this scenario, prices today's paycheck.

    Args:
        template: The recurring definition.
        ctx: The read pass.

    Returns:
        The :class:`~app.services.paycheck_calculator.PaycheckBreakdown`, or
        ``None`` for a definition no job pays (:func:`~app.services.job_pay.job_today`).
    """
    job = job_today(template, ctx)
    if job is None:
        return None
    salary, today = job
    return salary.paycheck_on(template.id, today)


__all__ = ["RecurringTemplate", "TodaysPrice", "todays_price"]

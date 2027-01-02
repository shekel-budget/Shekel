"""
Shekel Budget App -- Cash ledger: what a DEFINITION's row is worth, written or not.

The tier below :mod:`._amount_source`, split out at plan step **R16-b-2**
(ruling **R-R67**, developer 2026-09-11) when that module passed
``max-module-lines`` -- and the split is by QUESTION, not by size.
``_amount_source`` answers *what is this ROW's amount* and dispatches on the
row's declaration; this module answers *what does this DEFINITION say a row
is worth*, over the VALUES such a row carries or would carry
(:class:`DefinitionRow`).  A saved row's rules delegate down here
(:mod:`._rule_answers`), and an occurrence no row answers yet is priced here
through :func:`definition_cash_by_row` -- so a row and its estimate are ONE
function, and no figure moves the moment generation saves the row.

**Why one function, stated once.**  ``recurring_transfer_query
.standing_installment_cash`` was a copy of these arms, kept in step by intent
("the arms are deliberately the same cases so the two cannot come to
disagree"), and measured a cent apart on a loan's last contractual
installment: the copy read the contract's residual last row where the row
reads the rate period's level payment, so a `$3,000` loan at 5% over three
months read its payoff `2026-04-15` before the rows existed and `2026-05-15`
after (finding **REC-517**).  Two spellings that agree today are still two
spellings (``CLAUDE.md`` rule 14).  The copy is deleted, and the cent went
with plan step ``recurrence:R16-f`` (ruling#3980): the derive arm bills
a loan's last installment what closes the loan on its record, so the row and
its estimate both bill the `$1,008.35` and the payoff reads `2026-04-15`
either way.

One arm per rule a definition can take, chosen by the one reading of the
definition a saved row's classifier asks too
(:func:`._amount_rule.definition_rule`, ruling#4548):

* **rule 2** (:func:`_paycheck_cash`) -- a paycheck, through the salary profile
  on the saved or projected paycheck it is paid in;
* **rule 3** (:func:`_series_cash`) -- any other definition's stated
  series on the day the row is priced on;
* **rule 4** (:func:`_loan_payment_cash`) -- a loan payment, one arm per
  MODE: derive from the loan (:func:`._loan_pricing.derive_cash`), or the
  definition's stated series plus the standing extra;
* **the tax return's rule** (:func:`_tax_return_cash`) -- a year's refund, or the
  tax owed, off the pass's one working-out of that tax year (step#7648);
* **the card's rule** (:func:`_card_payment_refusal`) -- REFUSED here, by
  name.  A card works its payment out inside its own balance, each payment
  priced off what the card owes after the ones before it
  (ruling#4547), so a leaf pricing one occurrence at a time cannot state it:
  the card's balance is asked instead.

Rule 1 -- a figure the owner typed onto the row -- has no analogue for a row
that does not exist, which is exactly why a written row's own figure always
wins over the estimate once it is there.

**Bills and income are priced beside transfers since step#5219** (a Decision
on it), which made one of the value, the table and the door that plan step
``pay_calendar:C9`` had built a second of for a transaction template
(ruling#3930: past the last saved paycheck, money comes from the recurring
items, priced as their rows would be).

Boundary discipline: no Flask, no session of its own, no clock; every money
value is :class:`~decimal.Decimal`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, NamedTuple, NoReturn

from app import ref_cache
from app.enums import TaxReturnKindEnum
from app.exceptions import AmountUnresolvable
from app.models.transfer import Transfer
from app.services import template_amount_service
from app.services.definition_accounts import accounts_of
from app.services.recurring_transfer_query import loan_payment_config
from app.services.salary_row_pricing import salary_net_on
from app.services.tax_refund import tax_year_settled_on
from app.utils.money import round_money

from ._amount_basis import AmountBasis
from ._amount_rule import AmountRule, definition_rule, is_before_its_loan
from ._input_graph import DEFINITION
from ._inputs import _load_inputs
from ._loan_pricing import derive_cash

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.models.transfer_template import TransferTemplate
    from app.services.pay_calendar import DerivedPeriod
    from app.services.unpaid_item import Definition, Record, UnpaidItem

#: What a tax return's item is worth in a year whose money goes the other way, or that cannot be
#: worked out.
_NOTHING = Decimal("0.00")


class PricingDays(NamedTuple):
    """The three days of an item that say what it is worth.

    **Never the day its money moves** (:attr:`~app.services.unpaid_item.ItemDays.money_day`,
    step#1253): a bank closed on the day a bill is due moves its money and leaves its amount
    alone, so no rule here can read that day, and pricing a saved row never works it out.

    Attributes:
        occurrence: The date the definition's repeat names it by, which says which tax year a
            refund is; ``None`` where it names none.
        due_date: The day it is due, which says which installment a loan payment pays (ruling
            **R-R104**); ``None`` only for a transfer with no definition and no day.
        priced_on: The day rule 3 reads the definition's price series on.
    """

    occurrence: date | None
    due_date: date | None
    priced_on: date | None


@dataclass(frozen=True)
class DefinitionRow:
    """What prices one row by its definition, whether the row is saved or not.

    **Gathered here for both** (step#5219, a Decision on it): from a saved row by
    :meth:`of_record`, from an item with no row by :meth:`of_item`, and from a transfer's
    definition asked about on a day by :meth:`on_a_day`.  Two values and a third gathering
    did it until then, so a value a rule came to read had three places to arrive at.

    **What only a saved row has is not here**: a figure typed on it, and what was carried into
    it (:mod:`._amount_source`).

    Attributes:
        template: The definition; ``None`` for a row whose definition was deleted in this
            session, which rule 3 refuses.
        days: The days that say what it is worth.
        to_account_id: The account it pays into; ``None`` for a bill or income.
        series_number: The price series it reads (:func:`~app.services.recurrence
            .price_series_at`, step#5216's task#6205): an older one than its definition's
            current one where a change of how often it repeats left the bill due.  ``None``
            for the definition's price on a day, asked of no one bill: a reader states
            ``None`` rather than working the current number out, because reading each
            definition's prices before the set door loads them together is a query a
            definition.
        is_income: Whether it is income: the row's own type, or the definition's where there
            is no row, which generation copies onto every one it writes.
        period: The paycheck it is paid in, saved or projected, which rule 2 prices.  ``None``
            where no rule 2 can price it, or for a saved row naming a paycheck its owner's
            calendar does not hold.
    """

    template: Definition | None
    days: PricingDays
    to_account_id: int | None
    series_number: int | None
    is_income: bool
    period: DerivedPeriod | None

    @classmethod
    def of_record(
        cls, record: Record, period: DerivedPeriod | None = None,
    ) -> DefinitionRow:
        """Return what prices *record*, a saved row that declares its definition.

        Args:
            record: The row, in any status.
            period: Its paycheck, where a profile prices it.  Any other rule reads none, and
                finding it works out the owner's calendar.
        """
        is_transfer = isinstance(record, Transfer)
        return cls(
            template=record.template,
            days=PricingDays(record.occurs_on, record.due_date, record.priced_on),
            to_account_id=record.to_account_id if is_transfer else None,
            series_number=record.series_number,
            is_income=not is_transfer and record.is_income,
            period=period,
        )

    @classmethod
    def of_item(cls, item: UnpaidItem) -> DefinitionRow:
        """Return what prices *item*, an unpaid item of a definition with no saved row."""
        return cls(
            template=item.definition,
            days=PricingDays(
                item.days.occurrence, item.days.due_date, item.days.priced_on,
            ),
            to_account_id=item.accounts.to_account_id,
            series_number=item.series_number,
            is_income=item.accounts.to_account_id is None and item.definition.is_income,
            period=item.paychecks.planned_for,
        )

    @classmethod
    def on_a_day(
        cls, template: TransferTemplate, day: date, to_account_id: int,
    ) -> DefinitionRow:
        """Return what prices transfer *template* due on *day*, asked of no one of its rows."""
        return cls(
            template=template, days=PricingDays(day, day, day), to_account_id=to_account_id,
            series_number=None, is_income=False, period=None,
        )


def _stated_amount(
    template, on_date: date, subject: str, *,
    series_number: int | None, to_account_id: int | None,
) -> Decimal:
    """Return what *template* states for ``on_date``, refusing when it states nothing.

    The series arm shared by rule 3 and by :func:`_resolve_transfer_amount`, so
    the two cannot come to disagree about what "the definition's price" means.
    Resolution itself is ``template_amount_service.amount_as_of``: the newest
    version at or before the date, and before every change the undated first
    price, which is what answers a row generated into a historical period.

    Two refusals, and both are states the app can reach:

    * **the definition does not own its amount**
      (``template_amount_service.owns_its_amount`` is False -- a salary-linked
      template, a tax return's, a derive-mode loan payment, a card's worked-out
      payment).  Its
      price is COMPUTED by something
      else, so any versions it holds are dormant rather than authoritative.
      **The test for this is not "is the series empty", and a control found the
      difference**: a template switched from manual to derive-mode KEEPS the
      versions stated while it was manual (X-au-a's stated behaviour -- they are
      the record of what was stated then), so an emptiness test would answer a
      derive-mode payment from a price nobody is stating any more.  They still
      price what it pays another account before it reaches the loan
      (:func:`._amount_rule.is_before_its_loan`).
    * **no first price** on a definition that DOES own its amount: its creator
      never stated one through ``template_amount_service.open_series``, the one
      door that does, so its series is empty or, on a day before every change it
      holds, silent (it held flat at the earliest change there until step#5313,
      which hid the missing first price).  ``amount_as_of`` answers ``None``
      rather than guess, and this refuses.

    **A third refusal -- no due date -- was DELETED at plan step X-bv-2**
    (ruling **R-BAL17**), not re-targeted.  It refused a linked row carrying
    no date, and there is no such row to refuse: a schedule dates every row it
    makes (``compute_due_date``'s answer, which always exists), a one-time row
    nobody gave a day is due on its paycheck's first day by the one function
    that answers ``row.due_date`` (``due_days.day_a_row_shows``, step#6536),
    each is priced on that day or the one it had before a card dated it later
    (``row.priced_on``, step#5218),
    and an occurrence no row answers yet is dated as its row would be.  So
    ``on_date`` is a ``date`` here by construction, and a refusal over a state
    that cannot arise is a fence.

    **It names its SUBJECT rather than a row, since plan step R16-b-2.**  A
    row is one subject -- "Transfer 123" -- and an occurrence no row answers
    yet is another -- "template 9's occurrence 2026-04-22" -- and the balance
    seam's ESTIMATED loan tier prices the second through this same arm
    (:func:`definition_cash_by_row`, ruling **R-R67**), so the message says what was
    being priced instead of assuming it had an id.

    Args:
        template: The transaction or transfer template that states the price.
        on_date: The day the row is priced on, or the date the occurrence's row
            would carry.
        subject: What is being priced, for the refusal message -- a row
            (``"Transfer 123"``) or an occurrence.
        series_number: The price series the bill reads, or ``None`` for the
            definition's current one.
        to_account_id: The account the row pays into, or ``None`` for a bill's.

    Returns:
        The stated amount on ``on_date``.

    Raises:
        AmountUnresolvable: When the definition's amount is derived rather than
            stated, or when no version answers *on_date*.
    """
    if template is None:
        raise AmountUnresolvable(
            f"{subject} names a template that could not be "
            "loaded, so the definition that states its price is gone. The "
            "database cannot hold this pairing -- it is a row whose template "
            "was hard-deleted in this same session while the row still "
            "carried the id, a state only the transfer twin can still reach: "
            "budget.transfers.transfer_template_id is ON DELETE SET NULL, "
            "where budget.transactions.template_id has been ON DELETE "
            "RESTRICT since plan step balance:X-bi-7d-2."
        )
    if not (
        template_amount_service.owns_its_amount(template)
        or is_before_its_loan(template, to_account_id)
    ):
        raise AmountUnresolvable(
            f"{subject} is priced by template "
            f"{template.id}, whose own amount is DERIVED rather than stated -- "
            "a salary-linked template, a tax return's, a loan payment in derive "
            "mode, or a card's worked-out payment. Its "
            "price series is dormant and may still hold versions stated while "
            "it owned its amount, so reading it here would answer a price "
            "nobody is stating any more. The rule that prices this row is the "
            "one that computes the definition's amount, and it had no answer."
        )
    stated = template_amount_service.amount_as_of(template, on_date, series_number)
    if stated is None:
        raise AmountUnresolvable(
            f"{subject} is priced by template "
            f"{template.id}, which states no amount for {on_date.isoformat()} "
            "-- its price series holds NO FIRST PRICE. It was created without "
            "going through template_amount_service.open_series, the one door "
            "that states one. There is deliberately no fallback: reading a "
            "later change here would price a March row at June's figure."
        )
    return stated


@dataclass(frozen=True)
class DefinitionDay:
    """A definition and the day it is priced on, for :func:`stated_prices`.

    Rule 3's two inputs when there is no row (ruling#4162): the
    definition that states the price and the day asked about.  A value so a
    set of asks can key the answers; two equal asks are one question, since
    with no row rule 3 is a function of these two alone: it reads the definition's
    current price series.

    Attributes:
        template: The transaction or transfer template that states the price.
        on_date: The day to price.
    """

    template: object
    on_date: date


def definition_cash_by_row(
    rows: Mapping[DefinitionRow, str],
    basis_source: Callable[[], AmountBasis],
) -> dict[DefinitionRow, Decimal]:
    """Return what each of *rows* would cost, by the rule its definition takes.

    **The set door for pricing a DEFINITION's occurrence**
    (step#4093, ruling#4162): the balance seam's estimated tiers, the loan
    page's next payments and the Recurring page's loan payments each
    hand over every occurrence they price at once.  Like the row doors
    (``amounts_by_key``), **it loads what it prices before it prices**: the
    definitions missing an input the rules read are re-selected by primary
    key (:func:`._inputs._load_inputs` over
    :data:`~._input_graph.DEFINITION`), so 1 occurrence and
    1,000 cost the same handful of statements, and a set already loaded costs
    none.  Each is then priced by :func:`_definition_cash`.

    **The basis is handed as its SOURCE, asked only when a paycheck, a loan
    payment or a tax return's money is priced**, the shape
    ``income_service.paycheck_pricing`` takes its calendar in: rules 2 and 4 and
    the tax return's read the basis, rule 3 reads none, and
    building a basis refuses an owner with no baseline scenario, which ruling
    **R-R30** allows only for a definition that pays into a loan.  So a set
    rule 3 prices is priced for such an owner, as it was before this door.

    **The scenario is the basis's.**  A saved row is refused against another
    scenario's basis from its own ``scenario_id`` column
    (``_amount_source._own_transaction_amount``); an occurrence has no such column, so
    the caller hands the basis of the read pass that walked the definition.

    Args:
        rows: Each occurrence as the :class:`DefinitionRow` its row would
            be, mapped to the subject a refusal names it by (there is no row
            id to name).
        basis_source: Answers the read pass's basis
            (``BalanceContext.amounts``); called once per paycheck, loan
            payment or tax return's money priced and never for a set holding
            none.

    Returns:
        ``{row: cash}`` covering every key of *rows*.

    Raises:
        AmountUnresolvable: See :func:`_definition_cash`.
        BaselineMissingError: From *basis_source*, for an owner with no baseline
            scenario.
        UnsupportedStateError: See :func:`_paycheck_cash`.
    """
    _load_inputs((row.template for row in rows), DEFINITION)
    return {
        row: _definition_cash(row, basis_source, subject=subject)
        for row, subject in rows.items()
    }


def is_worked_out(row: DefinitionRow, basis_source: Callable[[], AmountBasis]) -> bool:
    """Return whether *row*'s figure is known, not the ``$0.00`` of a tax year that is not.

    A tax return's item counts nothing for a year that cannot be worked out
    (:func:`_tax_return_cash`), and a screen showing that ``$0.00`` has to say so.  Every other
    rule answers a figure or refuses, so ``True`` for a row of any of them.

    Args:
        row: A definition's row, saved or not, whose own rule prices it: one typed over is its
            owner's figure, and is not asked about here.
        basis_source: Answers the read pass's basis, asked for a tax return's row alone.

    Raises:
        AmountUnresolvable: See :func:`_return_it_settles`.
        BaselineMissingError: From *basis_source*, for an owner with no baseline scenario.
    """
    if not template_amount_service.is_tax_return_template(row.template):
        return True
    return _its_half(row, basis_source, "A row being shown") is not None


def tax_refund_estimated(
    row: DefinitionRow, basis_source: Callable[[], AmountBasis],
) -> Decimal | None:
    """Return what the Taxes tab says the return *row* settles comes to, for its payment to keep.

    **The return's own figure, whatever *row* is worth** (a Decision on step#7648): below zero
    where tax is owed, the same asked of the refund or of the tax owed, and of a row typed over.

    Args:
        row: The row being paid.
        basis_source: Answers the read pass's basis, asked for a tax return's row alone.

    Returns:
        The figure; ``None`` for a row of anything else, and where the year cannot be worked
        out.

    Raises:
        AmountUnresolvable: See :func:`_return_it_settles`.
        BaselineMissingError: From *basis_source*, for an owner with no baseline scenario.
    """
    if not template_amount_service.is_tax_return_template(row.template):
        return None
    kind, year = _return_it_settles(row, "A payment being recorded")
    return basis_source().tax_years.refund_of(kind, year)


def stated_prices(
    asks: Mapping[DefinitionDay, str],
) -> dict[DefinitionDay, Decimal]:
    """Return what each definition in *asks* states for its day: rule 3 alone.

    **The set door for a definition's STATED price** (step#4093,
    ruling#4162), the series arm rule 3 and rule 4's manual arm share
    (:func:`_stated_amount`), for a reader asking what a definition states on
    a day rather than what its row costs: the conflict chooser's new price
    (what an edit stated, from the day it stated it), carry-forward's price
    for the row a rollover generates, and the Recurring and savings pages'
    price of a definition no paycheck, loan or card prices
    (``definition_price.todays_price``, by the one reading of which
    rule prices a definition, :func:`._amount_rule.transfer_definition_rule`,
    ruling#4548).  A different question from
    :func:`definition_cash_by_row` on exactly one kind: a MANUAL loan
    payment's row costs its series plus the standing extra, and this answers
    the series.  Rule 3 needs no :class:`AmountBasis`, so this takes none.

    It loads what it prices first, as :func:`definition_cash_by_row` does.

    Args:
        asks: Each definition and day, mapped to the subject a refusal names
            it by.

    Returns:
        ``{ask: price}`` covering every key of *asks*.

    Raises:
        AmountUnresolvable: See :func:`_stated_amount`: a definition's amount
            is derived rather than stated, or its series is empty.
    """
    _load_inputs((ask.template for ask in asks), DEFINITION)
    return {
        ask: _stated_amount(
            ask.template, ask.on_date, subject, series_number=None,
            to_account_id=accounts_of(ask.template).on(ask.on_date).to_account_id,
        )
        for ask, subject in asks.items()
    }


def _definition_cash(
    row: DefinitionRow,
    basis_source: Callable[[], AmountBasis],
    *,
    subject: str,
) -> Decimal:
    """Return what *row* is worth by the rule its definition takes.

    **The estimate is the row's own rule** (plan step **R16-b-2**, ruling **R-R67**): an
    occurrence no row answers and the saved row that comes to answer it are priced by one
    function each rule has (:data:`_DEFINITION_RULE_ANSWERS`), picked by one reading of the
    definition (:func:`._amount_rule.definition_rule`, ruling#4548).

    **It is the row's AMOUNT**, and for an occurrence that is also what it is worth: a row not
    saved holds no money, so all of its amount is still to come (``_amount_source._remaining``).

    **An EMPTY series REFUSES here as it does on the row.**  A definition owning its amount
    with no version was written around the door that states a first price
    (``template_amount_service.open_series``), or is a one-time bill's item, whose purchases
    it never prices; and the honest answer for money nobody has
    stated is the refusal, not a figure the definition never gave.

    **Private since step#4093** (ruling#4162): a caller prices a SET through
    :func:`definition_cash_by_row`, which loads what this reads first, so no caller outside the
    amount model prices one at a time in a loop.

    Args:
        row: What prices it.
        basis_source: Answers the read pass's basis.
        subject: What is being priced, for the refusal messages.

    Raises:
        AmountUnresolvable: From the rule's function, when it has no answer; and for a card's
            worked-out payment, always.
        BaselineMissingError: From *basis_source*, for an owner with no baseline scenario.
        UnsupportedStateError: See :func:`_paycheck_cash`.
    """
    return _DEFINITION_RULE_ANSWERS[
        definition_rule(row.template, row.to_account_id)
    ](row, basis_source, subject=subject)


def _paycheck_cash(
    row: DefinitionRow, basis_source: Callable[[], AmountBasis], *, subject: str,
) -> Decimal:
    """Rule 2: a paycheck is worth what its salary profile pays for the paycheck it is in.

    :func:`app.services.salary_row_pricing.salary_net_on` over the pass's
    :class:`~app.services.salary_row_pricing.SalaryPricing`, the only producer of a
    paycheck's figure since plan step **X-au-d**: a row of one stores none.

    **It reads no STATUS** (plan step X-au-c2b).  Whether a row still counts is finding
    **N-262**'s separate question, answered above this rule by
    ``row_valuation.fixed_contribution``.  **A HAND-PRICED paycheck never reaches it**: the
    edit doors state a typed figure through ``amount_ownership.state_own_amount``, which
    clears the declaration, so rule 1 answers.  One whose PERIOD alone was moved stays
    derived, which is why moving a paycheck re-prices it for the paycheck it was moved into.

    Args:
        row: What prices it: its definition, its paycheck and whether it is income.
        basis_source: Answers the read pass's basis; its ``salary`` derivation is read.
        subject: What is being priced, for the refusal message.

    Returns:
        The live net pay.

    Raises:
        AmountUnresolvable: No ACTIVE profile in this scenario names the definition, the
            owner's calendar does not hold its paycheck, or it is not income.
        UnsupportedStateError: The profile is in a state the tax law does not list (plan step
            salary:X-at-3), from the pricer.
    """
    net = salary_net_on(
        row.template.id, row.period, basis_source().salary, is_income=row.is_income,
    )
    if net is None:
        raise AmountUnresolvable(
            f"{subject} is priced by a salary profile and the live recompute answered "
            f"nothing for it. Either no ACTIVE profile names template {row.template.id} in "
            "this scenario (one in another scenario makes it salary-linked and cannot price "
            "this one's paycheck), or the owner's calendar does not hold its paycheck, or "
            "it is an expense, not an income definition's. Its price series is dormant while "
            "a profile names it, so there is no stated figure to fall back to."
        )
    return net


def _series_cash(
    row: DefinitionRow, _basis_source: Callable[[], AmountBasis], *, subject: str,
) -> Decimal:
    """Rule 3: a row is worth what its definition states on the day it is priced.

    That is its due date, but for one a card dated later
    (:attr:`PricingDays.priced_on`).  Read off the price series the
    row names, so a bill an old schedule left due keeps that schedule's price (**ruling#4960**).

    Rule 3 reads no live producer, so the basis source it is handed is never asked.

    Args:
        row: What prices it: its definition, the day, its series and the account it pays.
        subject: What is being priced, for the refusal messages.

    Returns:
        The stated amount on that day.

    Raises:
        AmountUnresolvable: See :func:`_stated_amount`.
    """
    return _stated_amount(
        row.template, row.days.priced_on, subject,
        series_number=row.series_number, to_account_id=row.to_account_id,
    )


def _loan_payment_cash(
    row: DefinitionRow, basis_source: Callable[[], AmountBasis], *, subject: str,
) -> Decimal:
    """Rule 4: a loan payment is worth what the loan says it costs, the cash leaving the bank.

    **Two arms, one per MODE** (ruling **R-BAL10**, plan step X-au-f-2), read off the settings
    row (``recurring_transfer_query.loan_payment_config``) and never inferred:

    * **derive mode** -- P&I plus the escrow in effect on the installment's own date plus any
      standing extra, which :func:`._loan_pricing.derive_cash` computes from the loan.  A
      ``None`` there means the loan would not resolve, and that REFUSES;
    * **manual mode** -- the owner states the base cash, so it is the definition's series
      (rule 3's, shared) plus the standing extra.

    **The standing extra is part of BOTH and lives on neither leg.**  Added at the legs, it
    would give an owner who typed ``$1,325.00`` legs worth ``$1,425.00`` (manual) or
    ``$1,610.95`` (derive), the shape ruling **R-JM** makes unrepresentable.  Worked, on P&I
    ``$1,400.00`` + escrow ``$110.95`` + extra ``$100.00``: the transfer and both legs are
    ``$1,610.95``.

    **ONE ``round_money`` per arm, over the WHOLE sum** (ruling **E-26**): the derive arm sums
    three terms and rounds once inside :func:`._loan_installment._installment_cash`, the
    manual arm sums two and rounds here.  A round of a round parts by a cent.

    **It reads no STATUS and no CLOCK**: whether a row counts is finding **N-262**'s separate
    question, and both of a loan's terms resolve on the installment (ruling **R-IJ**), as
    ``test_amount_source.test_which_rule_prices_a_row``'s ``TestTheAmountModelReadsNoClock``
    grades over every module in this package.

    **Only a seeded loan grades it, whatever a database holds**: the production harness,
    ``tests/manual/verify_amount_resolver.py``, resolves transaction rows alone.

    Args:
        row: What prices it: its definition, the day it is due, its series and the loan.
        basis_source: Answers the read pass's basis; its ``loans`` derivation resolves the
            loan.
        subject: What is being priced, for the refusal messages.

    Returns:
        The payment's live cash.

    Raises:
        AmountUnresolvable: When a DERIVE-mode payment's loan will not resolve,
            or when a MANUAL payment's definition states no price.
        BaselineMissingError: From *basis_source*, for an owner with no baseline scenario.
    """
    derive, extra = loan_payment_config(row.template)
    if derive:
        live = derive_cash(basis_source(), row.days.due_date, row.to_account_id, extra)
        if live is None:
            raise AmountUnresolvable(
                f"{subject} is a DERIVE-mode loan payment and the "
                "loan would not resolve, so its P&I has no answer. The "
                f"destination account {row.to_account_id} carries no "
                "LoanParams, or its schedule could not be built. The stored "
                "figure is not a fallback: on a derive-mode payment it is a "
                "snapshot of exactly the computation that just failed."
            )
        return live
    stated = _stated_amount(
        row.template, row.days.due_date, subject,
        series_number=row.series_number, to_account_id=row.to_account_id,
    )
    return round_money(stated + extra)


def _tax_return_cash(
    row: DefinitionRow, basis_source: Callable[[], AmountBasis], *, subject: str,
) -> Decimal:
    """The tax return's rule: a row is worth its half of what one tax year's return comes to.

    The refund's row what comes back and the tax owed's what is owed, of the year before the
    date the row's repeat names it by (:meth:`~app.services.tax_refund.TaxYears.half_of`, which
    says what each is worth and why one of the two is always ``$0.00``).

    **A year that cannot be worked out is worth ``$0.00``** (a Decision on step#7648), so a pay
    stub not entered, or a job turned off, takes no page down and counts no money nobody can
    explain.  :func:`is_worked_out` tells it from a year that comes to nothing.

    Args:
        row: What prices it: its definition, its days and whether it is income.
        basis_source: Answers the read pass's basis; its ``tax_years`` are read.
        subject: What is being priced, for the refusal message.

    Returns:
        What it is worth, never below zero.

    Raises:
        AmountUnresolvable: See :func:`_return_it_settles`.
        BaselineMissingError: From *basis_source*, for an owner with no baseline scenario.
    """
    half = _its_half(row, basis_source, subject)
    return _NOTHING if half is None else half


def _its_half(
    row: DefinitionRow, basis_source: Callable[[], AmountBasis], subject: str,
) -> Decimal | None:
    """Return what *row* is worth of its return, ``None`` where its year cannot be worked out."""
    kind, _ = _return_it_settles(row, subject)
    return basis_source().tax_years.half_of(
        kind, row.days.occurrence, item_id=row.template.id, is_income=row.is_income,
    )


def _return_it_settles(row: DefinitionRow, subject: str) -> tuple[TaxReturnKindEnum, int]:
    """Return which tax return *row* settles, and for which tax year.

    Raises:
        AmountUnresolvable: No date names the row, so nothing says which tax year it is.  No
            door writes one: a tax return's item always repeats once a year.
    """
    if row.days.occurrence is None:
        raise AmountUnresolvable(
            f"{subject} is a tax return's money (template {row.template.id}) and no date of "
            "the item's schedule names it, so nothing says which tax year it is. Its "
            "item has to repeat once a year."
        )
    return (
        ref_cache.tax_return_kind_member(row.template.tax_return_kind_id),
        tax_year_settled_on(row.days.occurrence),
    )


def _card_payment_refusal(
    row: DefinitionRow, _basis_source: Callable[[], AmountBasis], *, subject: str,
) -> NoReturn:
    """The card's rule, which this leaf cannot state, refused by name.

    A card's worked-out payment is ``max(0, min(A - X, what is left now))`` off the
    card's own balance (rulings **R-CC22** and ruling#2887), and each priced
    payment joins what the next one reads, so the payments are one walk in date
    order on the card's balance (ruling#4547), never a function of one
    occurrence's own values.  The card's balance prices them (``balance_at._card_payment``),
    and a reader of a card's payment asks it there.  Until ruling#4548
    this leaf had no card arm at all, and a card's payment fell through to
    rule 3, whose refusal said only that the definition's amount is derived;
    this one names where the figure lives.

    Args:
        row: The occurrence's pricing values; its template and the card it
            pays are named in the message.  The basis source it is handed is
            never asked: no basis prices this here.
        subject: What was being priced, for the message.

    Raises:
        AmountUnresolvable: Always.
    """
    raise AmountUnresolvable(
        f"{subject} is a card's worked-out payment (template "
        f"{row.template.id}, into card account {row.to_account_id}), and "
        "this pricer cannot state the card's rule. The card works that "
        "payment out inside its own balance, each payment priced off what "
        "the card owes after the ones before it (ruling#4547), so it "
        "is never a function of one occurrence. Read it from the card's "
        "balance (balance_at._card_payment), which prices the card's "
        "worked-out payments in date order."
    )


# The dispatch: one arm per rule a DEFINITION can take, keyed by the rule
# :func:`._amount_rule.definition_rule` answers (ruling#4548), for a saved row
# (:mod:`._rule_answers`) and an occurrence with none alike.  A mapping so a rule added without
# an arm here raises at the lookup instead of taking whichever branch an ``if`` chain ended on,
# which is how this leaf came to send a card's payment to rule 3.  Rule 1 is absent because a
# definition has no figure of its own.
# ``tests/test_services/test_amount_source/test_which_rule_prices_a_row.py``
# grades the key set against the rules a definition can take.
_DEFINITION_RULE_ANSWERS = {
    AmountRule.SALARY: _paycheck_cash,
    AmountRule.TEMPLATE: _series_cash,
    AmountRule.LOAN_PAYMENT: _loan_payment_cash,
    AmountRule.CARD_PAYMENT: _card_payment_refusal,
    AmountRule.TAX_RETURN: _tax_return_cash,
}


__all__ = [
    "DefinitionDay",
    "DefinitionRow",
    "definition_cash_by_row",
    "is_worked_out",
    "stated_prices",
    "tax_refund_estimated",
]

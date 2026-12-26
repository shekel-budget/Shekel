"""
Shekel Budget App -- Cash ledger: what a DEFINITION's row is worth, written or not.

The tier below :mod:`._amount_source`, split out at plan step **R16-b-2**
(ruling **R-R67**, developer 2026-09-11) when that module passed
``max-module-lines`` -- and the split is by QUESTION, not by size.
``_amount_source`` answers *what is this ROW's amount* and dispatches on the
row's declaration; this module answers *what does this DEFINITION say a row
is worth on a date*, over the five VALUES such a row carries or would carry
(:class:`DefinitionRow`).  The row arms up there delegate down here, and the
balance seam's ESTIMATED loan tier (``balance_at._plan``) prices every
occurrence no row answers yet through :func:`definition_cash_by_row` -- so a row and
its estimate are ONE function, and a loan's payoff cannot move the moment
generation writes the row.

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

One arm per rule a transfer definition can take, chosen by the one reading
of the definition the written row's classifier asks too
(:func:`._amount_rule.transfer_definition_rule`, ruling#4548):

* **rule 4** (:func:`_loan_payment_cash_from`) -- a loan payment, one arm per
  MODE: derive from the loan (:class:`._loan_pricing.LoanPricing`), or the
  definition's stated series plus the standing extra;
* **rule 3** (:func:`_series_cash`) -- any other definition's stated
  series as of the row's own due date;
* **the card's rule** (:func:`_card_payment_refusal`) -- REFUSED here, by
  name.  A card works its payment out inside its own balance, each payment
  priced off what the card owes after the ones before it
  (ruling#4547), so a leaf pricing one occurrence at a time cannot state it:
  the card's balance is asked instead.

Rule 1 -- a figure the owner typed onto the row -- has no analogue for a row
that does not exist, which is exactly why a written row's own figure always
wins over the estimate once it is there.

**A TRANSACTION template's occurrence is priced here too** (plan step
``pay_calendar:C9``, task#3940; ruling#3930: past the last saved
paycheck, money comes from the recurring items, priced as their rows would
be).  :func:`transaction_definition_cash_by_row` takes the arms
:func:`._amount_rule.amount_rule` decides between for a written transaction:
rule 2, a paycheck, through the salary profile on the saved or projected
period its row would live in (``salary_row_pricing.salary_net_on``, the written
row's door's twin), and rule 3, any other definition, through
:func:`_stated_amount`.

Boundary discipline: no Flask, no session of its own, no clock; every money
value is :class:`~decimal.Decimal`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, NoReturn

from app.exceptions import AmountUnresolvable
from app.services import template_amount_service
from app.services.definition_accounts import accounts_of
from app.services.recurring_transfer_query import loan_payment_config
from app.utils.money import round_money

from ._amount_basis import AmountBasis
from ._amount_rule import (
    AmountRule,
    is_before_its_loan,
    is_paycheck_definition,
    transfer_definition_rule,
)
from ._input_graph import DEFINITION
from ._inputs import _load_inputs

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.models.transaction_template import TransactionTemplate
    from app.services.pay_calendar import DerivedPeriod


@dataclass(frozen=True)
class DefinitionRow:
    """The five columns a generated transfer carries, or WOULD carry, that price it.

    What rule 3 and rule 4 are functions of, lifted off the row (plan step
    **R16-b-2**, ruling **R-R67**) so a row that exists and an occurrence no
    row answers yet are priced through one signature: the written transfer
    builds this from its own columns, the balance seam's estimate from the
    occurrence it is pricing and the paycheck the row would live in.  A value
    rather than five positional arguments because they are one thing -- a
    row's pricing inputs -- and the seam builds hundreds per loan.

    Attributes:
        template: The recurring transfer definition (``Transfer.template``).
        due_date: The day the row shows (``Transfer.due_date``), or the
            date the occurrence's row would carry
            (:func:`app.services.recurrence.compute_due_date`); for a loan
            payment, the installment it pays, if any, is the one this date
            falls in (ruling **R-R104**).  Never
            ``None``: a written row here names a definition, and such a row
            shows a day whether or not one was given.
        period_start: The payday of the paycheck funding it
            (``pay_period.start_date``).  Rule 4's derive arm still takes it
            beside the date because :func:`app.services.loan_loaders.installment_for`
            serves an AD-HOC loan payment too, which names no definition and
            may carry no date; on this row the date is always present and
            the fallback is never reached.
        to_account_id: The account the row pays into, or would on its day.
        series_number: The price series the row names (``Transfer.series_number``,
            step#5216's task#6205), or would (:func:`~app.services.recurrence
            .price_series_at`): an older one than its definition's current one where a
            change of how often it repeats left the bill due.  ``None`` for the
            definition's price on a day, asked of no one bill: a reader states ``None``
            rather than working the current number out, because reading each
            definition's prices before the set door loads them together is a query a
            definition.
    """

    template: object
    due_date: date
    period_start: date
    to_account_id: int
    series_number: int | None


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
      template, a derive-mode loan payment, a card's worked-out payment).  Its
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
            "a salary-linked template, a loan payment in derive mode, or a "
            "card's worked-out payment. Its "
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


def _loan_payment_cash_from(
    row: DefinitionRow, basis: AmountBasis, *, subject: str,
) -> Decimal:
    """Rule 4 over the five VALUES a loan-payment row carries, or would carry.

    The body :func:`_loan_payment_cash` had until plan step **R16-b-2**, taken
    out of the row so the balance seam's ESTIMATED loan tier can price an
    occurrence NO ROW answers yet through the identical arms
    (:func:`definition_cash_by_row`, ruling **R-R67**): the row and its estimate are
    ONE function, so a loan's payoff cannot move when generation writes the
    row.  ``standing_installment_cash`` was a second spelling of these arms
    and is deleted by the same step; finding **REC-517** is the cent the two
    spellings parted by.

    Args:
        row: The loan-payment row's five pricing columns, written or
            would-be (a settings row hangs off its template).
        basis: The read pass's basis; its ``loans`` derivation resolves the
            loan.
        subject: What is being priced, for the refusal messages.

    Returns:
        The payment's live cash.

    Raises:
        AmountUnresolvable: When a DERIVE-mode payment's loan will not resolve,
            or when a MANUAL payment's definition states no price.
    """
    derive, extra = loan_payment_config(row.template)
    if derive:
        live = basis.loans.derive_cash(
            row.due_date, row.period_start, row.to_account_id, extra,
        )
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
        row.template, row.due_date, subject,
        series_number=row.series_number, to_account_id=row.to_account_id,
    )
    return round_money(stated + extra)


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
    """Return what each occurrence in *rows* would cost: rule 4 or rule 3.

    **The set door for pricing a DEFINITION's occurrence**
    (step#4093, ruling#4162): the loan page's next payments, the balance
    seam's estimated loan tier and the Recurring page's loan payments each
    hand over every occurrence they price at once.  Like the row doors
    (``amounts_by_key``), **it loads what it prices before it prices**: the
    definitions missing an input the rules read are re-selected by primary
    key (:func:`._inputs._load_inputs` over
    :data:`~._input_graph.DEFINITION`), so 1 occurrence and
    1,000 cost the same handful of statements, and a set already loaded costs
    none.  Each occurrence is then priced by :func:`_occurrence_cash`.

    **The basis is handed as its SOURCE, asked only when a loan payment is
    priced**, the shape ``income_service.paycheck_pricing`` takes its calendar
    in: rule 4 reads the loan through the basis, rule 3 reads none, and
    building a basis refuses an owner with no baseline scenario, which ruling
    **R-R30** allows only for a definition that pays into a loan.  So a set
    holding no loan payment is priced for such an owner, as it was before
    this door.

    Args:
        rows: Each occurrence as the :class:`DefinitionRow` its row would
            be, mapped to the subject a refusal names it by (there is no row
            id to name).
        basis_source: Answers the read pass's basis
            (``BalanceContext.amounts``); called once per loan payment priced
            and never for a set holding none.

    Returns:
        ``{row: cash}`` covering every key of *rows*.

    Raises:
        AmountUnresolvable: See :func:`_occurrence_cash`.
        BaselineMissingError: From *basis_source*, for a loan payment priced
            for an owner with no baseline scenario.
    """
    _load_inputs((row.template for row in rows), DEFINITION)
    return {
        row: _occurrence_cash(row, basis_source, subject=subject)
        for row, subject in rows.items()
    }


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
    (``obligations_aggregator.todays_price``, by the one reading of which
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


def _occurrence_cash(
    row: DefinitionRow,
    basis_source: Callable[[], AmountBasis],
    *,
    subject: str,
) -> Decimal:
    """Return what a row *template* has NOT written yet would be worth.

    **The estimate is the row's own rule** (plan step **R16-b-2**, ruling
    **R-R67**, developer 2026-09-11).  The balance seam's forward loan plan
    prices every occurrence a definition names that no row in any state
    answers, and until this function it priced them through
    ``recurring_transfer_query.standing_installment_cash`` -- a copy of the
    arms below, kept in step by intent and measured a cent apart on the last
    contractual installment (finding **REC-517**: the copy read the contract's
    residual last row where the row reads the rate period's level payment, so
    the payoff flipped one installment the moment the rows existed).  A row
    and its estimate now share one function, so the two cannot part, and the
    cent that remained in that function's derive arm went with plan step
    ``recurrence:R16-f``: a loan's last installment bills what closes the
    loan on its record (ruling#3980).

    **Which rule prices a generated transfer is the one reading the written
    row's classifier asks too** (:func:`._amount_rule.transfer_definition_rule`,
    ruling#4548), dispatched through :data:`_DEFINITION_RULE_ANSWERS`: a
    definition with a loan-payment settings row is rule 4 where it pays the loan
    (:func:`_loan_payment_cash_from`, either mode), a card's worked-out
    payment is refused by name (:func:`_card_payment_refusal`: the card's
    balance prices it, ruling#4547), and any other definition is rule 3
    (:func:`_series_cash`).  Rule 1 -- a figure the owner typed onto the row
    -- cannot apply to a row that does not exist, which is why a written row's
    OWN figure always wins over this estimate once it is there.

    **An EMPTY series REFUSES here as it does on the row**, where the copy
    this replaces answered the contract instead.  A definition owning its
    amount with no version was written around the door that states a first price
    (``template_amount_service.open_series``), and the honest answer for money
    nobody has stated is the refusal the row would raise, not a figure the
    definition never gave.  Both live loan definitions state a price
    (measured on the 2026-09-11 production clone).

    **Private since step#4093** (ruling#4162): a caller prices a SET of
    occurrences through :func:`definition_cash_by_row`, which loads what this
    reads first, so no caller outside the amount model prices one at a time
    in a loop.  It was the public door until then, and the rule above is
    unchanged by the move.

    Args:
        row: The occurrence as the :class:`DefinitionRow` its transfer would
            be -- the definition, the date the row would carry, the payday
            of the paycheck it would live in, and the account it pays into.
        basis_source: Answers the read pass's basis; asked only for a loan
            payment (:func:`definition_cash_by_row` says why).
        subject: What is being priced, for the refusal messages -- the
            template and the occurrence, since there is no row to name.

    Returns:
        The occurrence's cash, exactly what the generated row would resolve
        to.

    Raises:
        AmountUnresolvable: See :func:`_loan_payment_cash_from` and
            :func:`_stated_amount`; and for a card's worked-out payment,
            always (:func:`_card_payment_refusal`).
        BaselineMissingError: From *basis_source*, for a loan payment priced
            for an owner with no baseline scenario.
    """
    return _DEFINITION_RULE_ANSWERS[
        transfer_definition_rule(row.template, row.to_account_id)
    ](row, basis_source, subject=subject)


def _series_cash(
    row: DefinitionRow, _basis_source: Callable[[], AmountBasis], *, subject: str,
) -> Decimal:
    """Rule 3 over a row's values: its definition's stated series on its due date.

    :func:`_stated_amount` in the signature :data:`_DEFINITION_RULE_ANSWERS`
    calls every arm with.  Rule 3 reads no live producer, so the basis source
    it is handed is never asked.

    Args:
        row: The occurrence's pricing values; its template, due date and price
            series are read.
        subject: What is being priced, for the refusal messages.

    Returns:
        The stated amount on the row's due date.

    Raises:
        AmountUnresolvable: See :func:`_stated_amount`.
    """
    return _stated_amount(
        row.template, row.due_date, subject,
        series_number=row.series_number, to_account_id=row.to_account_id,
    )


def _loan_payment_cash(
    row: DefinitionRow, basis_source: Callable[[], AmountBasis], *, subject: str,
) -> Decimal:
    """Rule 4 in the signature :data:`_DEFINITION_RULE_ANSWERS` calls every arm with.

    :func:`_loan_payment_cash_from`, handed the basis its source answers: the
    one arm that asks for it (:func:`definition_cash_by_row` says why).

    Args:
        row: The occurrence's pricing values.
        basis_source: Answers the read pass's basis.
        subject: What is being priced, for the refusal messages.

    Returns:
        What the loan payment's row would cost.

    Raises:
        AmountUnresolvable: See :func:`_loan_payment_cash_from`.
        BaselineMissingError: From *basis_source*, for an owner with no
            baseline scenario.
    """
    return _loan_payment_cash_from(row, basis_source(), subject=subject)


def _card_payment_refusal(
    row: DefinitionRow, _basis_source: Callable[[], AmountBasis], *, subject: str,
) -> NoReturn:
    """The card's rule, which this leaf cannot state, refused by name.

    A card's worked-out payment is ``max(0, min(A - X, what is left now))`` off the
    card's own balance (rulings **R-CC22** and ruling#2887), and each priced
    payment joins what the next one reads, so the payments are one walk in date
    order on the card's balance (ruling#4547), never a function of one
    occurrence's four values.  The card's balance prices them (``balance_at._card_payment``),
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


# The estimate's dispatch: one arm per rule a transfer DEFINITION can take,
# keyed by the rule :func:`._amount_rule.transfer_definition_rule` answers
# (ruling#4548).  A mapping for the reason ``_amount_source``'s
# ``_TRANSFER_RULE_ANSWERS`` is one: a rule added without an arm here raises at
# the lookup instead of taking whichever branch an ``if`` chain ended on, which
# is how this leaf came to send a card's payment to rule 3.  Rule 1 is absent
# because a definition has no figure of its own, and rule 2 because a salary
# profile names a TRANSACTION template.
# ``tests/test_services/test_amount_source/test_which_rule_prices_a_row.py``
# grades the key set against the rules a transfer definition can take.
_DEFINITION_RULE_ANSWERS = {
    AmountRule.TEMPLATE: _series_cash,
    AmountRule.LOAN_PAYMENT: _loan_payment_cash,
    AmountRule.CARD_PAYMENT: _card_payment_refusal,
}


@dataclass(frozen=True)
class TransactionDefinitionRow:
    """The values a TRANSACTION generation has not written yet would carry that price it.

    The transaction twin of :class:`DefinitionRow` (plan step
    ``pay_calendar:C9``, task#3940), for an occurrence of a transaction
    template that no row answers yet.  Rule 3 is a function of the
    definition and the due date, rule 2 of the definition and the paycheck,
    and these are the three.

    **The paycheck is the PERIOD itself, not an id.**  A written row names a
    saved ``budget.pay_periods`` row, which :meth:`~app.services
    .salary_row_pricing.SalaryPricing.net_for` looks up; past the last saved
    payday the paycheck an occurrence lives in is projected and has no id,
    and the pricer prices either (:meth:`~app.services.salary_row_pricing
    .SalaryPricing.net_on`).

    **The row's TYPE is not a value here**, because it is not the row's to
    choose: generation copies the definition's ``transaction_type_id`` onto
    every row it writes (``recurrence_engine._amounts._derive_row_fields``),
    so the type the row would carry is the definition's.

    Attributes:
        template: The recurring transaction definition.
        due_date: The date the row would carry
            (:func:`app.services.recurrence.compute_due_date`), the day rule 3
            reads the definition's price series on.
        period: The saved or projected paycheck the row would live in, the
            one rule 2 prices.
        series_number: The price series the row would read, as
            :attr:`DefinitionRow.series_number`.
    """

    template: TransactionTemplate
    due_date: date
    period: DerivedPeriod
    series_number: int


def transaction_definition_cash_by_row(
    rows: Mapping[TransactionDefinitionRow, str],
    basis_source: Callable[[], AmountBasis],
) -> dict[TransactionDefinitionRow, Decimal]:
    """Return what each transaction occurrence in *rows* would cost: rule 2 or rule 3.

    **The set door for pricing a TRANSACTION definition's occurrence**, the
    twin of :func:`definition_cash_by_row` (step#4093,
    ruling#4162, over the arms plan step ``pay_calendar:C9`` added): the
    balance seam's estimated cash tier hands over every occurrence a read
    pass prices at once.  **It loads what it prices before it prices**, as
    that door does: the definitions missing an input the rules read (the
    salary link deciding rule 2, the price series rule 3 reads) are
    re-selected by primary key (:func:`._inputs._load_inputs` over
    :data:`~._input_graph.DEFINITION`), so 1 occurrence and
    1,000 cost the same handful of statements, and a set already loaded costs
    none.  Each occurrence is then priced by
    :func:`_transaction_occurrence_cash`.

    **The basis is handed as its SOURCE, asked only when a paycheck is
    priced**, as :func:`definition_cash_by_row` asks it only for a loan
    payment: rule 2 reads the salary derivation through the basis, rule 3
    reads none.

    Args:
        rows: Each occurrence as the :class:`TransactionDefinitionRow` its
            row would be, mapped to the subject a refusal names it by (there
            is no row id to name).
        basis_source: Answers the amount basis of the read pass whose
            scenario the occurrences were walked in
            (``BalanceContext.amounts``); called once per paycheck priced and
            never for a set holding none.

    Returns:
        ``{row: amount}`` covering every key of *rows*.

    Raises:
        AmountUnresolvable: See :func:`_transaction_occurrence_cash`.
        UnsupportedStateError: From the salary pricer, see
            :func:`_transaction_occurrence_cash`.
    """
    _load_inputs((row.template for row in rows), DEFINITION)
    return {
        row: _transaction_occurrence_cash(row, basis_source, subject=subject)
        for row, subject in rows.items()
    }


def _transaction_occurrence_cash(
    row: TransactionDefinitionRow,
    basis_source: Callable[[], AmountBasis],
    *,
    subject: str,
) -> Decimal:
    """Return what an occurrence of a transaction template no row answers would be worth.

    **The estimate is the row's own rule** (plan step ``pay_calendar:C9``,
    task#3940; ruling#3930: priced the way its real row would be),
    the transaction twin of :func:`_occurrence_cash`.  Which rule prices it is
    decided the way :func:`._amount_rule.amount_rule` decides it for a
    written row that declares its definition, by the one salary refinement
    (:func:`._amount_rule.is_paycheck_definition`):

    * **rule 2**, a paycheck: what the salary profile pays on the paycheck
      the row would live in, saved or projected
      (``salary_row_pricing.salary_net_on``).  The written row's door,
      ``salary_row_pricing.salary_net_for``, asks the same income test and
      ends in the same
      :meth:`~app.services.salary_row_pricing.SalaryPricing.net_on`;
      it differs only in finding its saved period by id.
    * **rule 3**, any other definition: its stated series on the row's due
      date (:func:`_stated_amount`, the arm the written row's
      ``_template_answer`` takes).

    So an occurrence estimated past the last saved paycheck and the row a
    later generate pass writes for it cannot part.  Rule 1, the owner's own
    figure, has no analogue for a row that does not exist.

    **It is the row's AMOUNT**, and for a projected occurrence that is also
    what it is worth: a row not written holds no purchase, so an envelope's
    reservation (``_amounts._entry_aware_amount``) is its whole amount.

    **The scenario is the basis's.**  A written row is refused against
    another scenario's basis from its own ``scenario_id`` column
    (``_resolve_transaction_amount``); an occurrence has no such column, so
    nothing here can check it, and the caller hands the basis of the read
    pass that walked the definition.

    **Private since step#4093** (ruling#4162): a caller prices a SET of
    occurrences through :func:`transaction_definition_cash_by_row`, which
    loads what this reads first, as :func:`_occurrence_cash` is reached
    through :func:`definition_cash_by_row`.

    Args:
        row: The occurrence as the :class:`TransactionDefinitionRow` its row
            would be.
        basis_source: Answers the amount basis of the read pass whose
            scenario the occurrence was walked in; asked only for a paycheck,
            whose rule 2 reads its ``salary`` derivation.
        subject: What is being priced, for the refusal messages: the
            template and the occurrence, since there is no row to name.

    Returns:
        The occurrence's amount, exactly what the generated row would resolve
        to.

    Raises:
        AmountUnresolvable: A paycheck no active profile in this scenario
            prices, or one whose definition is not income; see
            :func:`_stated_amount` for rule 3's.
        UnsupportedStateError: The paycheck's profile is in a state the tax
            law does not list (plan step salary:X-at-3), from the pricer.
    """
    if not is_paycheck_definition(row.template):
        return _stated_amount(
            row.template, row.due_date, subject,
            series_number=row.series_number, to_account_id=None,
        )
    # Pylint: ``import-outside-toplevel`` -- the paycheck / tax stack stays off
    # this module's load path (finding N-267), as at
    # ``_rule_answers._salary_answer``.
    # pylint: disable=import-outside-toplevel
    from app.services.salary_row_pricing import salary_net_on
    net = salary_net_on(
        row.template.id, row.period, basis_source().salary,
        is_income=row.template.is_income,
    )
    if net is None:
        raise AmountUnresolvable(
            f"{subject} is a paycheck of template {row.template.id}, priced "
            "by a salary profile, and the profile had no answer for the "
            f"paycheck of {row.period.start_date.isoformat()}. Either no "
            "ACTIVE profile in this scenario names the template (one in "
            "another scenario makes it salary-linked but cannot price this "
            "scenario's paycheck), or the template is not an income "
            "definition. Its price series is dormant while it is "
            "salary-linked, so there is no stated figure to fall back to."
        )
    return net


__all__ = [
    "DefinitionDay",
    "DefinitionRow",
    "TransactionDefinitionRow",
    "definition_cash_by_row",
    "stated_prices",
    "transaction_definition_cash_by_row",
]

"""Shekel Budget App -- What a payroll line's KIND means, stated once.

Plan step **salary:R18-b** (ruling **R-SAL38**; ledger row **D59**): a
paycheck is base pay plus a list of lines, and a line's kind is its position
in the waterfall.  The engine reads the kind as an id
(:mod:`app.services.paycheck_calculator._lines`), and reads what each kind
DOES here; everything that WORDS a kind or asks which SIDE it is on reads it
here too, so the labels, the effects, the sides and the select's offer set
have one home rather than a spelling per template.

* :data:`EFFECTS` -- what a line of each kind does to the Social Security and
  Medicare wages, the income-tax wage and the deposit (**ruling#5263**, plan
  step salary **step#2638**).  A paycheck's two wages and its deposit each
  read their own COLUMN of it
  (:class:`~app.services.paycheck_calculator._breakdown.PayTotals`,
  task#5450), and every named set of kinds below is READ OFF it, so a set
  cannot disagree with another about a kind, and a kind the table leaves out
  stops this module loading.
* :data:`LABELS` -- the label each kind renders as ("Taxable earning",
  "Pre-tax, all payroll taxes", ...), the one spelling the salary page's
  chip, its kind select (through :func:`kind_options`) and the pay stub
  door read.  Until R18-b the surfaces derived a label from the ref row's
  name (``pre_tax_deduction`` -> "Pre-Tax-Deduction"), the second of R18-a's
  three accepted display changes; this is where R18-b re-words them.  The
  two pre-tax labels are **ruling#2639**'s own words (plan step
  salary:S11-e), which split the one pre-tax kind in two.
* :data:`GROUP_LABELS` -- the heading over a GROUP of one kind's lines, the
  cockpit's anatomy card's.  Its own map since S11-e: the card made a
  heading by appending "s" to the label, which the two pre-tax labels do
  not survive ("Pre-tax, all payroll taxess").
* :data:`PRE_TAX_KINDS` -- the two pre-tax kinds in waterfall order, the
  all-payroll-taxes kind first (**ruling#2639**, plan step
  salary:S11-e).  The one spelling of "both pre-tax kinds": a paycheck's and
  a pay stub's pre-tax totals sum them, and the salary page's chip marks them
  (through :func:`pre_tax_kind_ids`).
* :data:`TAXED_KINDS` -- the kinds a tax formula reads, which the stub picker
  compares; :data:`FICA_KINDS` -- the ones the Social Security and Medicare
  wages read, which the year-to-date total prices for each earlier payday.
* :data:`GROSS_KINDS` -- the earnings the gross, the money paid, holds;
  :data:`TAXED_GROSS_KINDS` -- those and the "Taxed, not paid to you" kind
  (**ruling#5261**, **ruling#5264**): the earnings the taxed gross, the Gross
  Pay a stub prints, holds.
* :func:`is_deduction` -- which side a kind is on.  A DEDUCTION may name the
  account it funds (``target_account_id``, the contribution feed's hook);
  an earning takes nothing out of the paycheck and funds nothing, so the
  schema refuses a target on an earning kind through this predicate.
* :func:`kind_options` -- the select's ``(id, label)`` pairs in waterfall
  order, the enum's own order.

Flask-free: reads the ref cache and returns plain values.
"""

from collections.abc import Callable
from dataclasses import dataclass

from app import ref_cache
from app.enums import PaycheckLineKindEnum


@dataclass(frozen=True)
class KindEffect:
    """What a line of one kind does to each figure of a paycheck: ``1`` adds, ``-1`` takes, ``0``.

    Attributes:
        fica_wages: To the Social Security and Medicare wages.
        income_tax_wage: To the wage federal and state income tax are
            withheld on.
        deposit: To the money the paycheck pays out.
    """
    fica_wages: int
    income_tax_wage: int
    deposit: int


#: What a line of each kind does (**ruling#5263**: "One table says what each
#: kind does to taxed wages and to the deposit").  The one statement of it: a
#: paycheck's totals (:func:`app.services.paycheck_calculator._breakdown.pay_totals`)
#: read each wage and the deposit off its column, and every set of kinds
#: below reads this table.
EFFECTS: dict[PaycheckLineKindEnum, KindEffect] = {
    PaycheckLineKindEnum.TAXABLE_EARNING: KindEffect(1, 1, 1),
    PaycheckLineKindEnum.IMPUTED_INCOME: KindEffect(1, 1, 0),
    PaycheckLineKindEnum.PRE_FICA_DEDUCTION: KindEffect(-1, -1, -1),
    PaycheckLineKindEnum.PRE_TAX_DEDUCTION: KindEffect(0, -1, -1),
    PaycheckLineKindEnum.POST_TAX_DEDUCTION: KindEffect(0, 0, -1),
    PaycheckLineKindEnum.AFTER_TAX_EARNING: KindEffect(0, 0, 1),
}


def _kinds(rule: Callable[[KindEffect], bool]) -> tuple[PaycheckLineKindEnum, ...]:
    """Return the kinds whose :data:`EFFECTS` entry satisfies *rule*, in waterfall order.

    Walks the ENUM and not the table, so the order is the waterfall's and a
    member the table leaves out raises ``KeyError`` as this module loads.
    """
    return tuple(member for member in PaycheckLineKindEnum if rule(EFFECTS[member]))

#: The label each kind renders as, keyed by member.  Spelled once; the
#: waterfall order is the enum's.
LABELS: dict[PaycheckLineKindEnum, str] = {
    PaycheckLineKindEnum.TAXABLE_EARNING: "Taxable earning",
    PaycheckLineKindEnum.IMPUTED_INCOME: "Taxed, not paid to you",
    PaycheckLineKindEnum.PRE_FICA_DEDUCTION: "Pre-tax, all payroll taxes",
    PaycheckLineKindEnum.PRE_TAX_DEDUCTION: "Pre-tax, income tax only",
    PaycheckLineKindEnum.POST_TAX_DEDUCTION: "Post-tax deduction",
    PaycheckLineKindEnum.AFTER_TAX_EARNING: "After-tax earning",
}

#: The heading over a group of one kind's lines, keyed by member.  The two
#: pre-tax labels and the taxed-not-paid one already name a group, so they
#: stand as they are.
GROUP_LABELS: dict[PaycheckLineKindEnum, str] = {
    PaycheckLineKindEnum.TAXABLE_EARNING: "Taxable earnings",
    PaycheckLineKindEnum.IMPUTED_INCOME: "Taxed, not paid to you",
    PaycheckLineKindEnum.PRE_FICA_DEDUCTION: "Pre-tax, all payroll taxes",
    PaycheckLineKindEnum.PRE_TAX_DEDUCTION: "Pre-tax, income tax only",
    PaycheckLineKindEnum.POST_TAX_DEDUCTION: "Post-tax deductions",
    PaycheckLineKindEnum.AFTER_TAX_EARNING: "After-tax earnings",
}

#: The earnings the gross holds beside base pay: taxed, and paid out.  The
#: gross is the money paid (**ruling#5262**), so an amount taxed and never
#: paid is not among them.
GROSS_KINDS = _kinds(lambda does: does.income_tax_wage > 0 and does.deposit > 0)

#: The earnings the TAXED gross holds beside base pay: every kind the
#: income-tax column adds, paid out or not (step#2638, **ruling#5261**).
#: :data:`GROSS_KINDS` is the part of it that is paid.  The taxed gross is
#: the Gross Pay a stub prints and the wages a W-2 starts from; it is not the
#: start of either wage, each of which reads its own column (task#5450), so
#: a kind the table puts in one wage and not the other is counted in that one.
TAXED_GROSS_KINDS = _kinds(lambda does: does.income_tax_wage > 0)

#: The two pre-tax kinds, in waterfall order: the "Pre-tax, all payroll
#: taxes" kind leaves the Social Security and Medicare wages and the taxable
#: wage, then the "Pre-tax, income tax only" kind leaves the taxable wage
#: alone.  Every reader of "both pre-tax kinds" in the code and the templates
#: reads this tuple.  The stylesheet is the one exception
#: (``salary.css``): it gives the cockpit's bars a class suffix per kind key,
#: so it names both pre-tax kinds in two selectors, as a display rule.
PRE_TAX_KINDS = _kinds(lambda does: does.income_tax_wage < 0)

#: The part of :data:`PRE_TAX_KINDS` that leaves the Social Security and
#: Medicare wages too.
PRE_FICA_KINDS = _kinds(lambda does: does.fica_wages < 0)

#: What leaves the deposit after the taxes, moving none of them.
POST_TAX_KINDS = _kinds(lambda does: does.deposit < 0 and does.income_tax_wage == 0)

#: What joins the deposit untaxed.
AFTER_TAX_KINDS = _kinds(lambda does: does.deposit > 0 and does.income_tax_wage == 0)

#: The kinds the Social Security and Medicare wages read.
FICA_KINDS = _kinds(lambda does: does.fica_wages != 0)

#: The kinds any tax formula reads, and so the kinds a pay stub and a paycheck
#: are compared on for "the same lines"
#: (:mod:`app.services.paycheck_calculator._stubs`).  A post-tax deduction and
#: an after-tax earning move no tax.
TAXED_KINDS = _kinds(lambda does: does.fica_wages != 0 or does.income_tax_wage != 0)

#: The deduction side: the kinds that LEAVE the paycheck and may fund an account.
DEDUCTION_KINDS: frozenset[PaycheckLineKindEnum] = frozenset(
    _kinds(lambda does: does.deposit < 0),
)

#: The one refusal an earning kind has: a target account.  Spelled once for
#: the two doors that state it -- the schema over a POSTED pair, the update
#: route over the EFFECTIVE pair (a posted kind beside a STORED target the
#: payload left alone).  It said "an earning line is paid to you" until
#: step#2638, which a taxed-not-paid line is not; what every earning kind
#: shares is that it takes nothing out of the paycheck.
EARNING_TARGET_REFUSAL = (
    "Only a deduction can fund an account. An earning line takes no money "
    "out of your paycheck, so it has no target account."
)


def is_deduction(kind_id: int) -> bool:
    """Whether *kind_id* is one of the three deduction kinds.

    Args:
        kind_id: A stored or submitted ``paycheck_line_kind_id``.

    Returns:
        ``True`` for either pre-tax kind or a post-tax deduction; ``False``
        for an earning kind (the taxed-not-paid kind among them), and for an
        id the cache does not hold (which the FK refuses).
    """
    return ref_cache.paycheck_line_kind_member(kind_id) in DEDUCTION_KINDS


def pre_tax_kind_ids() -> frozenset[int]:
    """Return the ids of :data:`PRE_TAX_KINDS`, for a reader holding a stored id.

    The salary page's kind chip reads it to mark both pre-tax kinds, so the
    template compares a line's id against this set rather than spelling the
    two kinds itself.

    Returns:
        The two ``ref.paycheck_line_kinds`` ids.
    """
    return frozenset(ref_cache.paycheck_line_kind_id(member) for member in PRE_TAX_KINDS)


def kind_options() -> list[tuple[int, str]]:
    """Return every kind as ``(id, label)``, in waterfall order, for a select.

    Returns:
        One pair a kind, taxable earning first and after-tax earning last.
    """
    return [
        (ref_cache.paycheck_line_kind_id(member), LABELS[member])
        for member in PaycheckLineKindEnum
    ]


__all__ = [
    "AFTER_TAX_KINDS", "DEDUCTION_KINDS", "EARNING_TARGET_REFUSAL", "EFFECTS", "FICA_KINDS",
    "GROSS_KINDS", "GROUP_LABELS", "LABELS", "POST_TAX_KINDS", "PRE_FICA_KINDS",
    "PRE_TAX_KINDS", "TAXED_GROSS_KINDS", "TAXED_KINDS", "KindEffect", "is_deduction",
    "kind_options", "pre_tax_kind_ids",
]

"""Balance-at-T seam -- the DEFINITION walk: a recurring definition's unwritten occurrences.

**What a generate pass would write for one recurring definition and has not**
(plan step ``pay_calendar:C9``, task#3939): the three steps between a
definition and the rows it still owes.  The last two are the ones generation
itself takes, and the first shares generation's placement rule, so the seam's
estimate and a later pass cannot disagree about which occurrences a row will
answer or what day it will carry.

1. **Place** each occurrence the rule names on the paycheck its row would live
   in, saved or projected
   (:func:`~app.services.recurrence.projected_occurrence_placements`), under
   the rule's AUTHORED closing alone and above its definition's books (rulings
   **R-R65**, **R-PC85**, **R-PC86**).  An occurrence the schedule cannot place
   is dropped (ruling **R-R64**'s boundary).  **This is not generation's
   walk, and differs from it in two things.**  Generation places through
   :func:`~app.services.recurrence.occurrence_walk`, and the two share one
   composition (``recurrence._placement._placements``): the same occurrence
   walk, the same placement rule and the same books floor.  What differs is
   the SEARCH and the CLOSING.  Generation's search is the saved schedule's,
   answering nothing past its last paycheck, where generation stops; this
   walk's is that rule's projecting twin (``recurrence._placement._searches``),
   which keeps placing at the owner's cadence.  And generation walks under the
   COMPOSED closing, a loan payment's payoff included, where this walk takes
   the authored closing alone (see :func:`unwritten_occurrences_each`).
2. **Drop** each occurrence a row of the definition already answers, in ANY
   state (:func:`~app.services._occurrence_claims.occurrences_to_write_each`,
   the generate decision both engines take, over the definition's own table,
   :func:`~app.services._template_rows.row_selector_for`; ruling **R-R66**).
3. **Date** what is left as its row would be dated
   (:func:`~app.services.recurrence.compute_due_date`, ruling **R-R69**).

**It walks many definitions at once** (:func:`unwritten_occurrences_each`,
card step#4524, ruling#4624 and ruling#4626), and one definition is a
batch of one.  The walk asks the database two things, where each definition's
books start and which of its occurrences a row already answers, and asking
either one definition at a time made a page's cost grow with the owner's
budget.  Placing and dating ask it nothing, so each stays its definition's
own.

**It takes any recurring definition**, a transaction template or a transfer
template, and **its caller states which paychecks it walks**
(:class:`WalkedPaychecks`): the loan's estimated tier prices an unanswered occurrence
inside the saved schedule as well as past it (ruling **R-R64**), and the cash
tier only past it (ruling#3932), because inside the saved schedule the
saved rows are the plan and an in-schedule gap is in the past.  Pricing is the
caller's: a loan payment through ``definition_cash_by_row``
(:mod:`._plan_definitions`), and nothing here reads a figure off any row.

Extracted from :mod:`._plan_definitions`, which held these steps for the loan
alone (plan step **R16-b-2**), so the loan and the cash tier walk a definition
through one body rather than two copies (``CLAUDE.md`` rule 14).

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes.  Seam-PRIVATE.
"""

from collections.abc import Sequence
from datetime import date
from enum import Enum
from typing import TYPE_CHECKING, NamedTuple

from app.services._occurrence_claims import ClaimAsk, occurrences_to_write_each
from app.services._template_rows import row_selector_for
from app.services.definition_accounts import MoneyAccounts, accounts_of
from app.services.pay_calendar import DerivedPeriod
from app.services.recurrence import (
    OccurrencePlacement,
    ResolvedRecurrence,
    compute_due_date,
    price_series_at,
    projected_occurrence_placements,
)


if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, task#4520).
    from ._context import BalanceContext


class WalkedPaychecks(Enum):
    """Which paychecks a definition walk places unwritten occurrences on.

    Named apart from :class:`app.services.cash_flow_set.Paychecks`, a window
    of saved period ids that the grid, the calendar, the dashboard and the
    Spending report select rows by (step#2130).  This enum took the same name
    when the walk was extracted (task#3939), and one name for two types
    is a name a reader has to resolve by its import (task#4154, finding
    C-L3 of the review task#3917).

    Members:
        SAVED_OR_PROJECTED: Every paycheck, saved or projected.  The loan's
            estimated tier: an occurrence the saved schedule places that no
            row answers is "not generated yet" and is priced, past or future
            (ruling **R-R64**), so the loan's payoff cannot move when
            generation later writes that row.
        PROJECTED: Only paychecks past the owner's last saved one
            (:attr:`~app.services.pay_calendar.DerivedPeriod.is_projected`).
            The cash tier (ruling#3932): inside the saved schedule the
            saved rows are the plan, so every balance step there stays
            explained by a row, and a gap there is in the PAST (generation
            writes from about today forward), where an estimate would land
            all at once tomorrow under ruling R-G.
    """

    SAVED_OR_PROJECTED = "saved_or_projected"
    PROJECTED = "projected"

    def admit(self, period: DerivedPeriod) -> bool:
        """Return whether an occurrence placed on *period* is walked.

        Args:
            period: The saved or projected paycheck the occurrence's row would
                live in.

        Returns:
            ``True`` when this walk keeps an occurrence placed there.
        """
        return self is WalkedPaychecks.SAVED_OR_PROJECTED or period.is_projected


class UnwrittenOccurrence(NamedTuple):
    """One occurrence of a definition that no row answers, placed and dated.

    Attributes:
        template_id: The id of the definition it is an occurrence of, so a
            reader handed occurrences of several definitions can tell whose
            each is: the cash fold's estimate reads a loan payment's
            occurrences back off the loan's plan, which holds every
            definition paying the loan (ruling#3932).  Unique within one
            template kind; a reader mixing transaction and transfer templates
            keys by the kind as well.
        occurrence: The date the rule's cadence names, the ``occurs_on`` its
            row would carry.
        period: The saved or projected paycheck its row would live in.
        due_date: The date its row would be due on
            (:func:`~app.services.recurrence.compute_due_date`), derived once
            here so its pricing reads it rather than deriving it again.
        place_in_line: Its place in the definition's line, which says the terms it is
            planned under.
        series_number: The price series its row would read
            (:func:`~app.services.recurrence.price_series_at`): an older one for a bill
            of an older way of repeating.
        accounts: The accounts its row would move money in
            (:func:`~app.services.definition_accounts.accounts_of`), by the day it is due: a
            definition moved from a day on is on two (step#5218), and a reader of one
            account's money counts the occurrences on it.
    """

    template_id: int
    occurrence: date
    period: DerivedPeriod
    due_date: date
    place_in_line: int
    series_number: int
    accounts: MoneyAccounts


def unwritten_occurrences_each(
    templates: Sequence[object],
    ctx: BalanceContext,
    *,
    through: date,
    paychecks: WalkedPaychecks,
) -> list[list[UnwrittenOccurrence]]:
    """Return each of *templates*' occurrences through *through* that no row answers, dated.

    The three steps the module docstring names, for every definition a caller
    walks at once.  **The statements it runs do not grow with how many
    definitions there are** (card step#4524): where the books of every account
    they move money in start is read once, before any is resolved
    (:meth:`~._context.BalanceContext.read_books_of`), and which occurrences
    their rows answer is asked once per table
    (:func:`~app.services._occurrence_claims.occurrences_to_write_each`).
    Each definition is answered as if it were walked alone.

    Each rule is resolved through the pass's memo
    (:meth:`~._context.BalanceContext.resolved_recurrence_of`), which attaches
    the definition's books floor and carries the AUTHORED closing alone
    (``derived`` is ``None`` by construction).  Never the composed door
    (``recurring_definition.resolved_definition``): for a loan payment its
    derived stop is the loan's payoff, which the loan's own fold computes from
    this walk, and a fold reading its own answer is the fixed point ruling
    **R-R65** refused.  Every stored closing bound is its owner's word since
    plan step R7d-g (ruling **R-R56**'s arm went with the column's last
    writer), so there is no cache to read around.

    The walk floors an occurrence whose row would land on or before the books
    of an account the definition moves money in (rulings **R-PC85**,
    **R-PC86**), as it does for generation.  For a loan payment that floor
    drops every occurrence whose row would land on or before a set-up loan's
    origination, because the loan's books open on its origination
    (ruling#3954), so neither a generate pass nor this walk reaches the write
    door's refusal of it (ruling R-C).  The caller drops every payment at or
    before the loan's latest assertion too (``_plan.loan_plan``, ruling
    **R-R72**), the origination being the earliest of those, and a later
    assertion (a true-up) is the bound only that drop holds.

    **Every state of a row answers its occurrence** -- immutable, overridden,
    cancelled, soft-deleted -- exactly as the generate path counts them: a row
    the owner removed must not be resurrected by an estimate any more than by
    a pass.  A row answering no occurrence (``occurs_on`` NULL) claims its
    whole paycheck, which a projected paycheck (no ``period_id``) can never
    be.

    Args:
        templates: The recurring definitions, each a
            :class:`~app.models.transaction_template.TransactionTemplate` or a
            :class:`~app.models.transfer_template.TransferTemplate` carrying a
            rule, and each at most once.
        ctx: The read pass: its calendar places the occurrences, its scenario
            scopes the rows.
        through: The last day the walk covers.
        paychecks: Which paychecks the caller walks (:class:`WalkedPaychecks`).

    Returns:
        One list per definition, in the order given: one
        :class:`UnwrittenOccurrence` per occurrence placed on an admitted
        paycheck that no row of the definition answers, ascending by
        occurrence.  Every list is empty for an owner with no pay periods.

    Raises:
        TypeError: When one of *templates* is neither kind of definition
            (:func:`~app.services._template_rows.row_selector_for`).
        ValueError: When *templates* names one definition twice
            (:func:`~app.services._occurrence_claims.rows_claiming_each`).
    """
    ctx.read_books_of(templates)
    resolved = [
        ctx.resolved_recurrence_of(template.recurrence_rule)
        for template in templates
    ]
    if any(recurrence is None for recurrence in resolved):
        # An owner with no pay periods has nothing to place on, for any
        # definition; the seam cannot reach here with one (the calendar seeds
        # the pass), and the resolver's ``None``, which the memo hands back
        # unchanged, is honoured rather than second-guessed.
        return [[] for _ in templates]
    to_write = occurrences_to_write_each([
        ClaimAsk(
            row_selector_for(template, ctx.scenario_id),
            tuple(
                placement
                for placement in projected_occurrence_placements(
                    recurrence, ctx.calendar(), through=through,
                )
                if placement.period is not None
                and paychecks.admit(placement.period)
            ),
        )
        for template, recurrence in zip(templates, resolved, strict=True)
    ])
    return [
        [
            as_its_row(template, recurrence, placement)
            for placement in placements
        ]
        for template, recurrence, placements in zip(
            templates, resolved, to_write, strict=True,
        )
    ]


def as_its_row(
    template: object, recurrence: ResolvedRecurrence, placement: OccurrencePlacement,
) -> UnwrittenOccurrence:
    """Return the occurrence at *placement* as the row it would become: dated, on its accounts.

    Args:
        template: The recurring definition it is one of.
        recurrence: What its schedule means, resolved.
        placement: The occurrence, on the paycheck its row would live in.

    Returns:
        The :class:`UnwrittenOccurrence`.
    """
    return UnwrittenOccurrence(
        template_id=template.id,
        occurrence=placement.occurrence,
        period=placement.period,
        due_date=compute_due_date(
            template.recurrence_rule, placement.occurrence, placement.period,
            place_in_line=placement.place_in_line,
        ),
        place_in_line=placement.place_in_line,
        series_number=price_series_at(template.recurrence_rule, placement.place_in_line),
        accounts=accounts_of(template).on(recurrence.day_off_a_card(placement)),
    )


__all__ = [
    "UnwrittenOccurrence",
    "WalkedPaychecks",
    "unwritten_occurrences_each",
]

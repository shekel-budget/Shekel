"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_loan_bound_at_generation.py``, moved verbatim by ``tools/split``.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal

from app.models.transfer import Transfer
from app.services import recurrence_engine, transfer_recurrence
from app.services.balance_at import BalanceContext
from app.services.generation_schedule import GenerationSchedule
from app.services.recurrence import reauthor_rule, recurrence_spec
from tests._test_helpers import (
    bind_rule_to_loan, create_loan_account, LoanSpec, make_loan_payment_template,
)
from tests.oracles.recurrence_baseline import MONTHLY


#: The read pass's now for every test here.  ``seed_periods`` runs ten biweekly
#: paychecks from 2026-01-02, so the saved schedule covers through 2026-05-21;
#: a today of 2026-02-01 leaves four monthly installments inside it and the
#: loan below closes on the THIRD, which is what makes the bound observable at
#: all.  A payoff past the horizon is invisible to generation whatever the
#: bound says -- the sibling harness's own reason for extending 80 periods.
TODAY = date(2026, 2, 1)


#: A loan that closes INSIDE the seeded schedule: originated 2026-01-15 on a
#: three-month term with a payment day of the 15th, so its installments are
#: 2026-02-15, 2026-03-15 and 2026-04-15 and its balance folds to zero on the
#: last of them.  The fourth occurrence the monthly rule names, 2026-05-15,
#: falls inside the schedule and past the loan's life -- it is the row this
#: step stops being written.
#:
#: **``$1,200.00`` at 3%, and the figures are chosen so the level payment
#: leaves NO RESIDUE**: ``$402.00`` three times clears it to the cent.  A
#: first draft used ``$3,000.00`` at 5%, whose contract prices its last
#: installment ``$1,008.35`` against a ``$1,008.34`` level payment.  On the
#: tree this module was first cut against the seam's two tiers DISAGREED on
#: that cent -- the ESTIMATED tier priced the unwritten last slot at the
#: contract's adjusted figure, the PLANNED tier priced the written row at the
#: level one -- so writing the three rows left ``$0.01`` owing and moved the
#: derived payoff a whole installment, ``2026-04-15`` -> ``2026-05-15``.
#: Since plan step R16-b-2 both tiers price through the amount model's one
#: arm (ruling **R-R67**), so the cent is STABLE rather than a break in the
#: fixed point: the payoff reads ``2026-05-15`` before the rows exist and
#: after them, and a second generate writes nothing (measured on this tree,
#: 2026-09-11).  It was still one installment late -- the derive arm billed
#: the level payment where the contract bills the residual, plan ledger row
#: **REC-517** -- until plan step R16-f billed the last installment what
#: closes the loan on its record (ruling#3980); that case is
#: ``test_the_fixed_point``'s.
ORIGINATION = date(2026, 1, 15)


PAYMENT_DAY = 15


PRINCIPAL = Decimal("1200.00")


RATE = Decimal("0.03000")


TERM_MONTHS = 3


PAYOFF = date(2026, 4, 15)


PAST_PAYOFF = date(2026, 5, 15)


INSTALLMENTS = (date(2026, 2, 15), date(2026, 3, 15), PAYOFF)


#: What a SECOND recurring transfer into the loan pays each installment.
#: **Small on purpose, and the arithmetic is the reason.**  Since plan step
#: R16-b-2 the forward plan SUMS every definition paying into the loan, so a
#: second full ``$402.00`` payment clears it on the SECOND installment
#: (``$804.00`` against ``$1,200.00``: 02-15 leaves ``$399.00``, 03-15 clears
#: it) and moves the payoff every case here pins -- the first cut of this
#: module, on the tree before R16-b-2, used two full payments because the
#: estimate then priced the standing payment alone.  At ``$50.00`` the loan
#: still closes on 04-15: ``$452.00`` a month at 0.25% -- 02-15 charges
#: ``$3.00`` and leaves ``$751.00``, 03-15 charges ``$1.88`` and leaves
#: ``$300.88``, 04-15 charges ``$0.75`` and the ``$301.63`` owed clears --
#: so an authored bound EARLIER than 04-15 is distinguishable from the
#: loan's own stop, and one LATER is narrowed to it.  The same figure the
#: sibling harness's fourth door plants.
SECOND_PAYMENT = Decimal("50.00")


#: What a second definition pays when the case WANTS the payoff to move:
#: plan ledger row D47's shape, a second FULL payment.  ``$804.00`` a month
#: against ``$1,200.00`` at 0.25% -- 02-15 charges ``$3.00`` and leaves
#: ``$399.00``, 03-15 charges ``$1.00`` and the ``$400.00`` owed clears --
#: so the loan closes on the SECOND installment, a month before the
#: standing payment alone would close it.  An estimate that priced the
#: standing payment alone (D47, the state before plan step R16-b-2) reads
#: 04-15 here, which is what :class:`TestOnePassIsAFixedPoint`'s
#: second-definition case asserts against before it generates a row.
D47_PAYMENT = Decimal("402.00")


D47_PAYOFF = date(2026, 3, 15)


#: A stored stop one installment EARLIER than the payoff -- plan ledger row
#: D35's measured shape, scaled onto this loan.  A stale CACHE until plan
#: step R7d-g; an owner's word since (ruling **R-R82**), and the name is
#: kept so the two directions read the same on both sides of that step.
STALE_EARLY = date(2026, 3, 15)


#: A stored stop LATER than the payoff -- what a chokepoint left behind when
#: a true-up moved the payoff earlier, and what an owner may author on a
#: definition the loan then outlives.
STALE_LATE = date(2026, 12, 31)


def _ctx(seed_user, as_of=TODAY):
    """The read pass every generate in this module runs inside."""
    return BalanceContext.build(seed_user["user"].id, as_of)


def _short_loan(seed_user, db_session):
    """The three-installment loan described at :data:`PAYOFF`."""
    return create_loan_account(
        seed_user, db_session,
        LoanSpec(
            name="Closes In April", principal=PRINCIPAL, rate=RATE, term=TERM_MONTHS,
            origination_date=ORIGINATION, payment_day=PAYMENT_DAY,
        ),
    )


def _payment(db_session, seed_user, loan):
    """A MONTHLY payment into *loan*, bound to it the way the loan door binds one.

    ``make_loan_payment_template`` authors the cadence with its first firing on
    the first 15th the schedule reaches -- 2026-01-15, the origination day
    itself, which the engine refuses to pay.  ``bind_rule_to_loan`` is what
    the loan door runs for the OPENING bound, and it moves that firing onto
    the contract's first installment (2026-02-15), so ``starts_on`` here is
    the production producer's answer and not a fixture day.  Its ``end_date``
    column is left NULL, as the door leaves it before the first chokepoint.
    """
    template = make_loan_payment_template(
        db_session, seed_user, loan, cadence=MONTHLY, fires_on_day=PAYMENT_DAY,
    )
    bind_rule_to_loan(template.recurrence_rule, loan.id)
    return template


def _second_payment(db_session, seed_user, loan, amount=SECOND_PAYMENT):
    """A SECOND monthly transfer into *loan*, stating *amount*.

    The generic transfer form's shape rather than the loan door's: a MANUAL
    payment whose figure the owner typed, on the loan's own day.  Bound to
    the loan the way the first is, so its opening bound is the contract's
    first installment; its closing bound is its owner's, which is the point
    of every case that builds one.  :data:`SECOND_PAYMENT` leaves the payoff
    where it is; :data:`D47_PAYMENT` moves it, for the one case that needs
    it to.
    """
    template = make_loan_payment_template(
        db_session, seed_user, loan, amount=str(amount),
        derive_from_loan=False, cadence=MONTHLY, fires_on_day=PAYMENT_DAY,
    )
    bind_rule_to_loan(template.recurrence_rule, loan.id)
    return template


def _restate_bound(rule, bound, ctx):
    """Re-author *rule* with a different closing bound, through the write door.

    The package's partial-change idiom: read the spec, replace the one fact,
    write it back.  Reaching for the column directly would author a state the
    write door cannot produce, and the point is what a real stored bound does.
    """
    reauthor_rule(
        rule, replace(recurrence_spec(rule), end_bound=bound), ctx.calendar(),
    )


def _plan(template, ctx):
    """The occurrences a generate pass over the whole schedule would write."""
    plan = recurrence_engine.resolve_generation_plan(
        template, GenerationSchedule.for_pass(ctx), ctx.scenario_id, None,
        block_message="test",
    )
    return [placement.occurrence for placement in plan.placements]


def _generate(template, ctx):
    """Run the transfer engine's generate over the whole schedule."""
    return transfer_recurrence.generate_for_template(
        template, GenerationSchedule.for_pass(ctx), ctx.scenario_id,
    )


def _maintain(template, ctx):
    """Run the transfer engine's maintain pass over the whole schedule."""
    return transfer_recurrence.regenerate_for_template(
        template, GenerationSchedule.for_pass(ctx), ctx.scenario_id,
    )


#: The tables a loan fold reads, which a plan for a definition that pays into
#: no loan -- or into one the pass has already folded -- must not touch.
_SEAM_TABLES = (
    "budget.loan_params", "budget.accounts", "budget.transactions",
    "budget.transfers", "budget.transfer_templates", "budget.loan_anchor_events",
)


def _seam_reads(statements):
    """The seam tables *statements* read, in first-read order, each once."""
    seen = []
    for statement, _ in statements:
        for table in _SEAM_TABLES:
            if f"FROM {table}" in statement and table not in seen:
                seen.append(table)
    return seen


def _occurrences_stored(template):
    """Every occurrence *template* holds a live transfer for, ascending."""
    rows = (
        Transfer.query
        .filter_by(transfer_template_id=template.id, is_deleted=False)
        .all()
    )
    return sorted(row.occurs_on for row in rows)

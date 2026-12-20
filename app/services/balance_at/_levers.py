"""Balance-at-T seam -- the projection's LEVERS: what a page may ask "what if" about.

Plan step plan#4143, task plan#4843 (rulings plan#4198 and plan#4842).  A real
retirement or investment account projects forward through the modelled fold
(:mod:`._asset_fold`) on the plan the owner has stored.  Three things about that
plan can be asked about without being saved, and they are the inputs this
module names: the return the account earns, the raise set its payroll is priced
under, and the amount the owner puts in each paycheck.

**A lever replaces an INPUT of the one fold; it is never a second projection.**
The planned transfers, the year's limit, the employer match and the daily
accrual are the fold's whichever levers are set, so a what-if line differs from
the committed one by the lever and by nothing else.

**A lever governs what comes after the read's now, and nothing before it.**
What the account has already earned and been paid is in the balance the owner
holds today, so a lever reaching back past today would move today's figure and
two lines would not start from one point.  :meth:`LeversInForce.governs` is the
one statement of that rule, and all three levers ask it.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.investment_projection import AccountPayrollFeed
from app.services.pay_calendar import DerivedPeriod, FiledRow
from app.services.transfer_legs import TransferLeg
from app.utils.money import round_money

from ._cash_fold import AssembledCashFold


@dataclass(frozen=True)
class ProjectionLevers:
    """What one account's forward read assumes in place of the stored plan.

    ``None`` in a field is "as stored", so ``ProjectionLevers()`` is the plan
    the owner has saved and reads the balance every other page reads.

    They move an INVESTMENT account holding an ``InvestmentParams`` row, the
    one kind the fold models payroll and an assumed return for.  Any other
    account reads its stored plan whatever is set here: a page hands one lever
    set to every account it lists, and a retirement account with no parameters
    has no assumed return to replace.

    **Two sets are one when their fields are** (plan task plan#4878): the read
    pass keeps an account's fold per lever set (:func:`._asset_fold
    .modelled_fold`).  A payroll feed is compared by its resolvers, so a page
    reading one raise set many times hands the one feed it priced.

    Attributes:
        annual_return: The annual return as a fraction, in place of the
            account's ``assumed_annual_return``.  Zero is a return.
        payroll: The account's payroll feed priced under another raise set, in
            place of the stored raises'.
            :func:`~app.services.projection_inputs.price_payroll_feeds` builds
            it, over the pricers of the read pass it is handed to.
        contribution: What the owner puts in on each paycheck, in place of the
            payroll deduction and the recurring transfers in (ruling
            plan#4842; :meth:`LeversInForce.replaces` says which transfers).
            Zero is an amount: it asks what stopping would do.
    """

    annual_return: Decimal | None = None
    payroll: AccountPayrollFeed | None = None
    contribution: Decimal | None = None


@dataclass(frozen=True)
class LeversInForce:
    """One account's levers, and the day they begin to govern after.

    Attributes:
        levers: What the page asked about.
        now: The read pass's ``as_of``.
    """

    levers: ProjectionLevers
    now: date

    @classmethod
    def over(
        cls, levers: ProjectionLevers, cash: AssembledCashFold,
    ) -> "LeversInForce":
        """Return *levers* in force over *cash*, from the now *cash* was folded at.

        The day comes off the fold so the levers cannot begin on a different
        day from the one its planned rows were clamped to (ruling R-G).

        Args:
            levers: What the page asked about.
            cash: The account's assembled cash fold.

        Returns:
            The :class:`LeversInForce`.
        """
        return cls(levers=levers, now=cash.estimate.ctx.as_of)

    def governs(self, day: date) -> bool:
        """Return whether a lever decides what happens on *day*.

        Args:
            day: A day accruing, or a paycheck's payday.

        Returns:
            ``True`` strictly after the read's now.  A paycheck whose payday
            has come is the plan's in every line, as today's accrual is.
        """
        return day > self.now

    def replaces_transfers_on(self, payday: date) -> bool:
        """Return whether *payday*'s recurring transfers in are typed over.

        Args:
            payday: A paycheck's payday.

        Returns:
            ``True`` when an amount is typed and *payday* is governed.
        """
        return self.levers.contribution is not None and self.governs(payday)

    def replaces(self, transfer: Transfer, payday: date) -> bool:
        """Return whether the typed contribution stands in for *transfer*.

        **The payroll deduction's twin is the RECURRING transfer** (ruling
        plan#4842): one whose template has a recurrence rule
        (:attr:`~app.models.transfer.Transfer.recurs`).  A one-time transfer in
        and every withdrawal stay, so they are in both lines.  The estimated
        tier holds a recurring template's transfers alone, so it is asked
        :meth:`replaces_transfers_on` and not this.

        Args:
            transfer: A transfer INTO the account.
            payday: The payday of the paycheck it is filed under.

        Returns:
            ``True`` for a recurring transfer on a typed-over paycheck.
        """
        return self.replaces_transfers_on(payday) and transfer.recurs

    def feed(self, stored: AccountPayrollFeed) -> AccountPayrollFeed:
        """Return what payroll, or the typed amount, puts in on each paycheck.

        A governed paycheck pays the typed amount when there is one, else the
        payroll lever's deduction, else the stored one; every other paycheck
        is the stored plan's.  **The typed amount leaves the gross alone**, so
        the employer contribution is still sized on the paycheck the owner is
        paid: that what-if varies what the OWNER puts in.

        The typed amount is taken in whole cents, which is all the fold
        credits (ruling R-X).  It stands in for the deductions, so the yearly
        cap they carry between them stays on the feed and the walk holds the
        typed amount to it (:func:`._asset_contributions._walk_paydays`).

        Args:
            stored: The account's payroll feed under its stored raises.

        Returns:
            The feed the contribution walk reads; *stored* itself when neither
            lever is set.
        """
        if self.levers.payroll is None and self.levers.contribution is None:
            return stored
        ahead = stored if self.levers.payroll is None else self.levers.payroll
        typed = (
            None if self.levers.contribution is None
            else round_money(self.levers.contribution)
        )

        def _owners(
            read: Callable[[AccountPayrollFeed, DerivedPeriod], Decimal],
        ) -> Callable[[DerivedPeriod], Decimal]:
            def _resolver(period: DerivedPeriod) -> Decimal:
                if not self.governs(period.start_date):
                    return read(stored, period)
                return read(ahead, period) if typed is None else typed
            return _resolver

        def _gross(period: DerivedPeriod) -> Decimal | None:
            governing = ahead if self.governs(period.start_date) else stored
            return governing.gross_at(period)

        # A resolver's PRESENCE is the fact "this account is funded", so each
        # is built only where one of the feeds it reads has it.
        is_linked = (
            typed is not None or ahead.is_payroll_linked
            or stored.is_payroll_linked
        )
        gross = (
            _gross if ahead.funds_employer or stored.funds_employer else None
        )
        if not is_linked:
            return AccountPayrollFeed(employee=None, gross=gross)
        return AccountPayrollFeed(
            employee=_owners(AccountPayrollFeed.employee_at),
            gross=gross,
            before_caps=_owners(AccountPayrollFeed.before_caps_at),
            amount_set=_owners(AccountPayrollFeed.amount_set_at),
            yearly_cap=ahead.yearly_cap,
        )

    def replaced_cash(
        self, cash: AssembledCashFold, horizon_end: date,
    ) -> "list[tuple[date, Decimal]]":
        """Return the steps that take the typed-over transfers back out of *cash*.

        The exact negative of each step the cash fold holds for one, on the
        day it lands: the PLANNED tier's figure for a saved row
        (``_CashPlan.deltas``) and the ESTIMATED tier's for an occurrence past
        the last saved paycheck
        (:meth:`~._cash_estimate.EstimatedCashTier.flows_through`).  An
        estimated flow on a governed paycheck is attributed on or after a
        payday that is itself after now, so ruling R-G's clamp never moves it
        and it lands on the day it is attributed to.

        **A recurring transfer already SETTLED is not here**: its cash has
        moved, so it stays in the balance and counts toward the typed amount
        instead (:func:`._asset_contributions._plan_for`).

        Args:
            cash: The account's assembled cash fold.
            horizon_end: The last day the read samples.

        Returns:
            ``[(day, delta), ...]``, in no order; ``[]`` with no typed
            contribution, or none of these transfers on a governed paycheck.

        Raises:
            AmountUnresolvable: When a definition states no price for an
                occurrence the estimate reaches -- exactly where its written
                row would refuse.
        """
        if self.levers.contribution is None:
            return []
        steps = [
            (day, -cash.plan.deltas[item])
            for day, items in cash.plan.by_day.items()
            for item in items
            if isinstance(item, TransferLeg) and item.is_income
            and self.replaces(
                item.transfer,
                cash.calendar.require_period(
                    FiledRow.for_row(item.transfer),
                ).start_date,
            )
        ]
        steps.extend(
            (flow.attributed_on, -flow.signed)
            for flow in cash.estimate.flows_through(horizon_end)
            if isinstance(flow.template, TransferTemplate) and flow.is_income
            and self.replaces_transfers_on(
                flow.priced.unwritten.period.start_date,
            )
        )
        return steps


__all__ = ["LeversInForce", "ProjectionLevers"]

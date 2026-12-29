"""
Shekel Budget App -- What a generated salary row is worth.

Amount rule 2's producer (ruling **R-FI**): a paycheck row, written or not
written yet, is worth the net pay the salary profile driving its definition
pays on the paycheck the row lives in.  :class:`SalaryPricing` finds which
active profile drives a definition and reads that profile's paycheck off the
read pass's pricer, and :func:`salary_net_on` prices a paycheck through it, its
row saved or not, so the estimate and the row cannot part.

**It left** :mod:`app.services.income_service` **at plan step
``pay_calendar:C9``** (task#4156, ruling#4188), when a merge of
``dev`` took that module past 1,000 lines.  The cut is by responsibility:
that module says what a salary PROFILE pays on each payday
(:class:`~app.services.income_service.ProfilePaychecks`, reached through the
pass's :class:`~app.services.income_service.PaycheckPricing`), and this one
reads a ROW's figure off it.  Nothing there imports this module, so the
dependency runs one way.

**The amount model imports it** (:mod:`app.services.cash_ledger`), and nothing
here names that package, so the dependency runs one way there too.

Boundary discipline (``CLAUDE.md``: "services are isolated from Flask"):
this module imports no Flask symbol.  Its inputs are plain data (a scenario
id, a template id, a period, a row) and the pass's pricer.
"""

from decimal import Decimal
from typing import TYPE_CHECKING

from app.extensions import db
from app.models.salary_profile import SalaryProfile
from app.services import paycheck_calculator
from app.services.income_service import PaycheckPricing

if TYPE_CHECKING:  # pragma: no cover - annotations only
    from app.services.pay_calendar import DerivedPeriod


class SalaryPricing:
    """What the owner's active salary profiles pay, resolved per profile ASKED.

    **The DERIVATION half of the salary amount rule, split from its per-row
    lookup at plan step X-au-c2b, and the one producer of a ROW's amount since
    plan step X-au-d** (finding **N-443** is the two other spellings of the
    projection itself).  What rows a caller happens to have loaded reaches
    none of it: this is pinned to a scenario and a PRICER -- whose owner is
    the owner -- which is what lets one read pass resolve it ONCE however
    many row sets ask (:class:`~app.services.cash_ledger.AmountBasis`).

    **It holds a PRICER since plan step salary:S3-d, where it held a whole
    projection**, and the change is what a row's figure costs.  It memoized
    ``{profile_id: {period_id: PaycheckBreakdown}}`` over the owner's WHOLE
    saved window, so a single row's live amount ran the engine over every
    payday the owner has; it resolves the ONE period the row names now.

    **It TAKES the read pass's pricer since plan step salary:C12**, where it
    derived a second one -- ledger row **P63**, closed there and argued once,
    at :class:`~app.services.income_service.PaycheckPricing`.  The owner is
    read off that pricer rather than handed in beside it, so the pair cannot
    disagree.

    It was a ``{transaction_id: Decimal}`` map built per row set until that step,
    and the two consequences are why this type exists.  A request that loaded two
    row sets ran the paycheck engine twice (findings **N-268**, **N-269**), and a
    row outside the set it was built over had no answer -- which forced the basis
    to carry the set as a membership guard so the miss could be REFUSED rather
    than read as "this row has no live figure".  Keyed on the definition and the
    period instead, there is no membership question left to get wrong: the pair
    IS the paycheck's identity.

    **Laziness is in TWO stages, and an adversarial review of this step's own
    build is why.**  The first draft resolved one map for every active profile
    on first read, gated only by ``is_income and template_id is not None`` -- a
    test that cannot tell a paycheck template from any other recurring income.
    Both halves of that were a regression against the row-set producer it
    replaced, which filtered its profile query by the CANDIDATE rows' templates
    and returned ``{}`` without projecting anything:

      * a recurring *Interest* or *Dividend* income row -- templated, projected,
        not a paycheck -- forced the whole paycheck engine, where the old path
        paid one indexed query and stopped; and
      * an owner with TWO active profiles paid ``project_salary`` twice on a
        pass whose rows named one of them.

    So the PROFILE LOOKUP is memoized here: asking about a template no profile
    names costs one indexed query and no engine run, and a profile is priced
    only when a row actually asks about it.  The pricing behind it lives for
    the pass, so the sharing this class exists for is unchanged.
    """

    def __init__(self, scenario_id: int, paychecks: PaycheckPricing) -> None:
        """Pin the scenario and the pricer; resolve nothing yet.

        Args:
            scenario_id: The scenario to resolve profiles against.
            paychecks: The pricer a row's paycheck is read from -- the read
                pass's, or the one a pass-less producer builds
                (:func:`~app.services.income_service
                .derived_paycheck_pricing`).  Its ``user_id`` is the
                owner whose active profiles price these rows, answered
                without deriving a calendar.
        """
        self._scenario_id = scenario_id
        self._paychecks = paychecks
        self._profiles: "dict[int, SalaryProfile] | None" = None

    def paycheck_on(
        self, template_id: int, period,
    ) -> paycheck_calculator.PaycheckBreakdown | None:
        """Return the paycheck the profile driving *template_id* pays on *period*.

        **The one walk from a recurring definition to its paycheck** (plan step
        salary:X-av-2, ruling **R-SAL71**): :meth:`net_on` reads a ROW's
        figure through it, and the Recurring surface's salary row reads
        TODAY's paycheck through it, for its Amount
        (``obligations_aggregator.todays_price``).  Its monthly figure is
        :meth:`level_on`'s since step#3129.

        Args:
            template_id: The recurring definition.
            period: The :class:`~app.services.pay_calendar.DerivedPeriod` to
                price -- saved, or projected past the horizon; the pricer
                prices either.

        Returns:
            The :class:`~app.services.paycheck_calculator.PaycheckBreakdown`,
            or ``None`` when no ACTIVE profile in this scenario names that
            template.

        Raises:
            UnsupportedStateError: The profile is in a state the tax law does
                not list (:meth:`~app.services.income_service.PaycheckPricing
                .for_profile`; plan step salary:X-at-3).
        """
        profile = self._profile_by_template().get(template_id)
        if profile is None:
            return None
        return self._paychecks.for_profile(profile).at(period)

    def level_on(
        self, template_id: int, period,
    ) -> paycheck_calculator.PayLevel | None:
        """Return what the profile driving *template_id* pays at *period*'s terms, by the year.

        Beside :meth:`paycheck_on`, off the same profile and pricer: that one
        is what a paycheck pays, and this is what the job pays, a year of
        paychecks added up
        (:meth:`~app.services.income_service.ProfilePaychecks.level`,
        step#3129).  Two methods because a reader wanting the first pays
        for one paycheck and the second prices a year of them.

        Args:
            template_id: The recurring definition.
            period: The :class:`~app.services.pay_calendar.DerivedPeriod`
                whose terms are read, saved or projected.

        Returns:
            The :class:`~app.services.paycheck_calculator.PayLevel`, or
            ``None`` when no ACTIVE profile in this scenario names that
            template.

        Raises:
            UnsupportedStateError: The profile is in a state the tax law does
                not list (:meth:`paycheck_on`; plan step salary:X-at-3).
        """
        profile = self._profile_by_template().get(template_id)
        if profile is None:
            return None
        return self._paychecks.for_profile(profile).level(period)

    def saved_paycheck(self, pay_period_id: int) -> "DerivedPeriod | None":
        """Return the paycheck a saved row names, off the owner's calendar.

        **Amount rule 2's second refusal, stated where it belongs**: a row names a
        ``budget.pay_periods`` row, so an id the owner's calendar does not hold has no
        paycheck to price rather than one worth nothing.  Asked of a row a profile prices
        and no other, so no other row works the calendar out.

        Args:
            pay_period_id: The paycheck the row is in.

        Returns:
            The :class:`~app.services.pay_calendar.DerivedPeriod`, or ``None`` when the
            owner's saved calendar holds no such paycheck.
        """
        return self._paychecks.calendar.period_by_id(pay_period_id)

    def net_on(self, template_id: int, period) -> Decimal | None:
        """Return the NET the profile driving *template_id* pays on *period*.

        **The one net of a paycheck, its row written or not** (plan step
        ``pay_calendar:C9``, task#3940), so a paycheck estimated past the last
        saved payday and the row a later generate pass writes for it read one
        figure (:func:`salary_net_on`).

        Args:
            template_id: The recurring definition.
            period: The :class:`~app.services.pay_calendar.DerivedPeriod` to
                price, saved or projected.

        Returns:
            The paycheck's ``earnings.net_pay``, or ``None`` when no ACTIVE
            profile in this scenario names that template.

        Raises:
            UnsupportedStateError: The profile is in a state the tax law does
                not list (:meth:`paycheck_on`; plan step salary:X-at-3).
        """
        paycheck = self.paycheck_on(template_id, period)
        if paycheck is None:
            return None
        return paycheck.earnings.net_pay

    def _profile_by_template(self) -> "dict[int, SalaryProfile]":
        """Return ``{template_id: profile}`` for this owner and scenario.

        One indexed query, memoized -- the CHEAP stage, so a row on a template
        no profile names is answered without projecting anything.

        **One profile per template in a scenario is the TABLE's rule since plan
        step salary:X-av-1** (``uq_salary_profiles_scenario_template``, ruling
        **R-SAL63** as scoped by **R-SAL69**, closing finding **N-294**), and
        this query reads ONE scenario, so no key here can have two profiles
        behind it.  Until then two active profiles naming one template were
        storable and this map kept whichever the query returned last; an
        ``ORDER BY id`` made that the same profile on every request without
        deciding which should price the row, and it is deleted with the state
        it ordered.  A profile whose template was hard-deleted (``SET NULL``)
        is left out: it prices no row, and several may share that NULL.

        Returns:
            ``{template_id: SalaryProfile}``; empty for an owner with no active
            profile on a template in this scenario.
        """
        if self._profiles is None:
            profiles = (
                db.session.query(SalaryProfile)
                .filter(
                    SalaryProfile.user_id == self._paychecks.user_id,
                    SalaryProfile.scenario_id == self._scenario_id,
                    SalaryProfile.is_active.is_(True),
                    SalaryProfile.template_id.isnot(None),
                )
                .all()
            )
            self._profiles = {p.template_id: p for p in profiles}
        return self._profiles


def salary_pricing(scenario_id: int, paychecks: PaycheckPricing) -> SalaryPricing:
    """Return the read pass's :class:`SalaryPricing` for a scenario and pricer.

    The named constructor the amount model calls, so no caller reaches for the
    class directly and the two pins are always supplied together.  Resolves
    nothing: every stage behind it is lazy, so a pass that prices no paycheck
    issues no query -- and a DERIVED pricer derives no calendar either, so
    that holds for a pass-less producer too.

    Args:
        scenario_id: The scenario to resolve profiles against.
        paychecks: The pricer the rows' paychecks are read from; its owner is
            the owner whose profiles price them.

    Returns:
        The unresolved :class:`SalaryPricing` handle.
    """
    return SalaryPricing(scenario_id, paychecks)


def salary_net_on(
    template_id: int, period: "DerivedPeriod | None", pricing: SalaryPricing, *,
    is_income: bool,
) -> Decimal | None:
    """Return what the salary profile pays for a paycheck, its row saved or not.

    **Amount rule 2's one lookup** (ruling **R-FI**), and since plan step **X-au-d** the only
    producer of a paycheck's figure: such a row stores none.  A saved row and an occurrence
    with no row were asked by two functions until step#5219, which parted only in how the
    paycheck is found (:meth:`SalaryPricing.saved_paycheck` for a row); each asks this now
    (``cash_ledger._definition_cash``).

    **It asks what a paycheck is worth and nothing about whether it counts** (finding
    **N-262**): not its status, not who last touched it.  So a Cancelled paycheck prices like
    any other, and whether it counts is answered above this rule.

    **Whether it is income IS a pricing fact**: a profile states a NET PAY, so an expense on a
    definition a profile names has no figure here to find.  ``amount_rule`` still places one
    under rule 2, since it classifies by the definition, and this answering ``None`` is what
    makes that rule refuse it.  (The template edit door refuses turning a paycheck
    definition into an expense, finding N-253.)

    Args:
        template_id: The recurring definition.
        period: The :class:`~app.services.pay_calendar.DerivedPeriod` it is paid in, saved or
            projected; ``None`` for a saved row naming one its owner's calendar does not hold.
        pricing: The read pass's :class:`SalaryPricing`.
        is_income: Whether the row is income, or its definition where there is no row.

    Returns:
        The net pay for that paycheck, or ``None`` when no active profile in this scenario
        names the definition, when there is no paycheck, or when it is not income.

    Raises:
        UnsupportedStateError: The profile is in a state the tax law does not
            list (:meth:`SalaryPricing.net_on`; plan step salary:X-at-3).
    """
    if period is None or not is_income:
        return None
    return pricing.net_on(template_id, period)

"""
Shekel Budget App -- What a generated salary row is worth.

Amount rule 2's producer (ruling **R-FI**): a paycheck row, written or not
written yet, is worth the net pay the salary profile driving its definition
pays on the paycheck the row lives in.  :class:`SalaryPricing` finds which
active profile drives a definition and reads that profile's paycheck off the
read pass's pricer; :func:`salary_net_for` prices a written row through it
and :func:`salary_net_on` an occurrence no row answers yet, and both end in
:meth:`SalaryPricing.net_on`, so the estimate and the row cannot part.

**It left** :mod:`app.services.income_service` **at plan step
``pay_calendar:C9``** (task#4156, ruling#4188), when a merge of
``dev`` took that module past 1,000 lines.  The cut is by responsibility:
that module says what a salary PROFILE pays on each payday
(:class:`~app.services.income_service.ProfilePaychecks`, reached through the
pass's :class:`~app.services.income_service.PaycheckPricing`), and this one
reads a ROW's figure off it.  Nothing there imports this module, so the
dependency runs one way.

**The amount model imports it at call time** (finding **N-267**):
importing it loads the paycheck and tax code through
:mod:`app.services.income_service`, and :mod:`app.services.cash_ledger`
keeps that off its own load path.

Boundary discipline (``CLAUDE.md``: "services are isolated from Flask"):
this module imports no Flask symbol.  Its inputs are plain data (a scenario
id, a template id, a period, a row) and the pass's pricer.
"""

from decimal import Decimal

from app.extensions import db
from app.models.salary_profile import SalaryProfile
from app.services import paycheck_calculator
from app.services.income_service import PaycheckPricing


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
        salary:X-av-2, ruling **R-SAL71**): :meth:`net_for` reads a ROW's
        figure through it, and the Recurring surface's salary row reads
        TODAY's paycheck through it
        (``obligations_aggregator.todays_price``) -- the net AND the
        rhythm it was priced at
        (:attr:`~app.services.paycheck_calculator.PeriodInfo.cadence`), which a
        monthly figure must convert with.  The whole breakdown rather than a
        net because that pair is what the second reader needs, and one door
        answering both keeps them one pricing of one paycheck.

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

    def net_for(
        self, template_id: int, pay_period_id: int,
    ) -> Decimal | None:
        """Return what the profile driving *template_id* pays for that period.

        Args:
            template_id: The recurring definition the row was generated from.
            pay_period_id: The period the row is funded in.

        Returns:
            The live net pay, or ``None`` when no ACTIVE profile in this
            scenario names that template, or when that period is not one the
            owner's saved calendar holds.  Both are the refusals amount rule 2
            raises rather than substituting a stored figure.

        Raises:
            UnsupportedStateError: The profile is in a state the tax law does
                not list (:meth:`paycheck_on`; plan step salary:X-at-3).
        """
        # The profile is asked FIRST, before the calendar, so a row on a
        # template no profile names derives nothing (the laziness this class
        # docstring argues); :meth:`paycheck_on` then prices it.
        if self._profile_by_template().get(template_id) is None:
            return None
        paychecks = self._paychecks
        # The period is resolved by ID off the owner's calendar, and that is
        # amount rule 2's second refusal stated where it belongs: a row names
        # a ``budget.pay_periods`` row, so a ``pay_period_id`` the calendar
        # does not hold has no paycheck to price rather than a paycheck worth
        # nothing.  It replaced a membership test against a projected MAP at
        # plan step salary:S3-d, which answered the same question by pricing
        # the owner's whole window first.
        period = paychecks.calendar.period_by_id(pay_period_id)
        if period is None:
            return None
        return self.net_on(template_id, period)

    def net_on(self, template_id: int, period) -> Decimal | None:
        """Return the NET the profile driving *template_id* pays on *period*.

        **The one net of a paycheck, its row written or not** (plan step
        ``pay_calendar:C9``, task#3940): :meth:`net_for` ends here once
        it has found a written row's saved period by id, and
        :func:`salary_net_on` prices an occurrence no row answers yet here,
        on the saved or projected period its row would live in.  So a
        paycheck estimated past the last saved payday and the row a later
        generate pass writes for it read one figure.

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


def salary_net_for(txn, pricing: SalaryPricing) -> Decimal | None:
    """Return what the salary profile pays for *txn*'s period, or ``None``.

    **The PRICING lookup -- amount rule 2's whole body** (ruling **R-FI**), and
    since plan step **X-au-d** the only producer of a ROW's amount.  It was
    split from a read-time repair (``live_projected_net``) at plan step
    X-au-c2b and stood beside it until that cutover declared salary rows
    DERIVED, at which point there was no stored figure left for a repair to
    supersede and the repair was deleted rather than left as a second walk to
    one answer (``CLAUDE.md`` rule 14, rulings **R-IZ** / **R-JA**).

    *It became the only spelling of the CALENDAR-WIDE projection at plan
    step* **salary:R14-a**, *which is finding* **N-443** *closed.*  The
    qualifier was load bearing and a second adversarial review put it back:
    ``tax_withholding_service`` and ``tax_report_service`` ran
    ``project_salary`` themselves over a single tax YEAR with
    ``tax_configs=``, a different question and not a fourth spelling.  They
    moved onto :class:`~app.services.income_service.ProfilePaychecks` at plan
    step **salary:S11-c-2c**, when a pay stub began pricing on its own
    payday's year (ruling **R-SAL77**) and a year slice could need two years'
    law, so no ``app/`` site calls ``project_salary`` but
    :meth:`~app.services.income_service.ProfilePaychecks.over` -- and the
    arch test's census has counted every call of it since that step, so a new
    single-year caller fails it as a second spelling does.
    ``routes/salary/views`` and ``routes/salary/cockpit`` each built the same
    ``project_salary`` call over the same calendar, because they render the
    whole breakdown rather than the net -- so the shared leaf had to BE the
    breakdown, which is what
    :class:`~app.services.income_service.ProfilePaychecks` holds and what
    :meth:`~app.services.income_service.ProfilePaychecks.over` answers.  All
    three read it, and
    ``tests/test_arch/
    test_the_calendar_wide_projection_has_one_spelling.py`` is what keeps a
    fourth from appearing.

    It asks only what a paycheck IS worth, so it reads nothing about whether
    the row still counts: not ``is_projected``, not ``is_override``, not
    ``is_deleted``.  That is finding **N-262**'s rule applied one tier down --
    those three say whether a row COUNTS and who last touched it, never who
    prices it -- and it is why a Cancelled paycheck resolves like any other
    instead of refusing for a reason that has nothing to do with pricing.  The
    repair that DID read those three is what X-au-d removed, so the split it
    was written to protect is now simply the shape of the module.

    ``is_income`` IS read, and it is a pricing fact rather than a status one: a
    salary profile states a NET PAY, so an expense row on a salary-linked
    template has no figure here to find.  ``amount_rule`` still places such a
    row under rule 2 (it classifies by the definition, which is salary-linked),
    so this returning ``None`` is what turns it into that rule's refusal.
    (The template edit door refuses turning a paycheck definition into an
    expense, finding N-253.)  :func:`salary_net_on` asks the same test of the
    values a row would carry.

    Args:
        txn: The row being priced.  ``is_income``, ``template_id`` and
            ``pay_period_id`` are read.
        pricing: The read pass's :class:`SalaryPricing`.

    Returns:
        The live net pay for the row's period, or ``None`` when no active
        profile in this scenario names its template, when the projection does
        not cover its period, or when it is not an income row.

    Raises:
        UnsupportedStateError: The profile is in a state the tax law does not
            list (:meth:`SalaryPricing.net_for`; plan step salary:X-at-3).
    """
    if not txn.is_income:
        return None
    return pricing.net_for(txn.template_id, txn.pay_period_id)


def salary_net_on(
    template_id: int, period, pricing: SalaryPricing, *, is_income: bool,
) -> Decimal | None:
    """Return what the salary profile pays for an occurrence no row answers yet.

    Amount rule 2 for a paycheck generation has NOT written (plan step
    ``pay_calendar:C9``, task#3940; ruling#3930, "priced the way
    its real row would be"): :func:`salary_net_for` again, over the values
    the row would carry instead of a row.  Both doors ask whether the row is
    income (a profile states a NET PAY) and end in
    :meth:`SalaryPricing.net_on`, so the estimate and the row a later pass
    writes cannot part.  The one step
    they do not share is how the period is found: a written row names a
    saved period by id, and an occurrence is handed the saved or projected
    period its row would live in, which no id can name past the horizon.

    Args:
        template_id: The recurring definition the row would be generated
            from.
        period: The :class:`~app.services.pay_calendar.DerivedPeriod` the
            row would live in, saved or projected.
        pricing: The read pass's :class:`SalaryPricing`.
        is_income: Whether the row would be an income row: its definition's
            type, which generation copies onto the row.

    Returns:
        The net pay for that period, or ``None`` when no active profile in
        this scenario names the template, or when the row would not be
        income.

    Raises:
        UnsupportedStateError: The profile is in a state the tax law does not
            list (:meth:`SalaryPricing.net_on`; plan step salary:X-at-3).
    """
    if not is_income:
        return None
    return pricing.net_on(template_id, period)

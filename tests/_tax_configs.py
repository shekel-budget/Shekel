"""The tax law that applies to one year, for tests that need it in hand.

The app resolves a profile's law in exactly one place, its paycheck pricer
(:meth:`app.services.income_service.ProfilePaychecks.law`, plan step
salary:X-at-5).  A test that prices a paycheck through the engine directly,
or reasons about the resolver itself, needs the same set without building a
pricer and the pay calendar a pricer is bound to.  :func:`tax_configs_for` is
that set, from the same two production steps the pricer takes: slice the law
to the profile (:func:`~app.services.tax_config_service.profile_tax_series`)
and pick the year (:func:`~app.services.tax_config_service.configs_by_year`).

It was the app's ``tax_config_service.load_tax_configs_for_year`` until the
Taxes tab's report, its last caller there, began reading its law off the
primary profile's pricer.  A production function with only test callers is
the shape ruling P54 names, so it lives here; its own module because
``tests/_test_helpers.py`` was past the 1,000-line ceiling (ruling R-IR).

**A test that builds a config set or a paycheck's tax lines BY HAND** -- with
fake rules, to price exact figures -- builds it through :func:`hand_built_law`
or names its tax lines' :func:`own_year_rules`.  Since plan step salary:X-at-6
the engine carries each set's ``basis`` onto the paycheck's tax lines as
their ``rules`` (ruling R-SAL75), and both are required, so a hand-built set
is a faithful stand-in for the resolver's only when it carries one.

**A test that prices through the engine directly hands it the law year by
year, through** :func:`payroll_on`: the engine takes one
:class:`~app.services.paycheck_calculator.Payroll` whose law is a function of
the year (ruling#5356), and this module is where a test's law is built.
"""

from collections.abc import Mapping

from app.services.paycheck_calculator import Payroll
from app.services.payroll_basis import PayrollBasis
from app.services.tax_config_service import (
    FederalTaxRules,
    StateTaxRules,
    TaxLawBasis,
    configs_by_year,
    profile_tax_series,
)
from app.tax_law import FicaRules


def tax_configs_for(profile, tax_year: int) -> dict[str, object]:
    """Return the tax law that applies to *tax_year* for *profile*.

    Args:
        profile (SalaryProfile): The
            :class:`~app.models.salary_profile.SalaryProfile`;
            ``filing_status_id`` and ``state_code`` are read, and its ``id``
            and ``name`` for a refusal.
        tax_year: The tax year whose rules are wanted.

    Returns:
        dict: Keys ``bracket_set``, ``state_config``, ``fica_config`` and
            ``basis``, as the pricer's ``law`` answers them.

    Raises:
        UnsupportedStateError: The law does not list the profile's state.
    """
    return configs_by_year(profile_tax_series(profile), (tax_year,))[tax_year]


def own_year_rules(tax_year: int) -> TaxLawBasis:
    """Return the basis of tax lines priced wholly on *tax_year*'s own rules.

    Nothing substituted: every part's year is *tax_year*, which is what the
    resolver answers for a year the law carries whole.

    Args:
        tax_year: The year the lines were priced for.

    Returns:
        The :class:`~app.services.tax_config_service.TaxLawBasis`.
    """
    return TaxLawBasis(
        tax_year=tax_year, federal_year=tax_year, state_year=tax_year,
        fica_year=tax_year,
    )


def hand_built_law(
    tax_year: int, *,
    bracket_set: FederalTaxRules | None,
    state_config: StateTaxRules | None,
    fica_config: FicaRules | None,
) -> dict[str, object]:
    """Return a config set built by hand, shaped as the resolver hands one back.

    Each part given rules is on *tax_year*'s own, and each given ``None`` has
    no year: the resolver's own pairing, a part's year being ``None`` exactly
    when its rules are (:class:`~app.services.tax_config_service.TaxLawBasis`).

    Args:
        tax_year: The year the set is for.
        bracket_set: The federal rules, or ``None``; a test's fake of them
            (``FakeFederalRules``) stands in by the attributes the engine reads.
        state_config: The state rules, or ``None``, a fake likewise.
        fica_config: The Social Security and Medicare rules, or ``None``, a
            fake likewise.

    Returns:
        dict: Keys ``bracket_set``, ``state_config``, ``fica_config`` and
            ``basis``.
    """
    return {
        "bracket_set": bracket_set,
        "state_config": state_config,
        "fica_config": fica_config,
        "basis": TaxLawBasis(
            tax_year=tax_year,
            federal_year=None if bracket_set is None else tax_year,
            state_year=None if state_config is None else tax_year,
            fica_year=None if fica_config is None else tax_year,
        ),
    }


def payroll_on(basis: PayrollBasis, law_by_year: Mapping[int, dict]) -> Payroll:
    """Return the engine's :class:`Payroll` for *basis*, on the law a test hands year by year.

    **The ONE test-side door onto the engine's law** (ruling#5356), in the
    shape ruling P54 set for a test that needs a production value built on
    hand-made inputs: one shared helper, never an optional argument or a
    ``for_test`` constructor on the production type.  The app's one law is
    :meth:`~app.services.income_service.ProfilePaychecks.law`, which
    resolves any year; a test hands the set each year it prices is priced
    on, a resolved one (:func:`tax_configs_for`) or one built by hand
    (:func:`hand_built_law`).

    **The engine's one-set mode is this, with one year** (``{2026:
    simple_tax_configs}``).  Until ruling#5356 the engine took one config set
    for every paycheck as a mode of its own, which only tests used, and
    refused a pay stub of a year other than the paycheck's (``Law.for_stub``,
    ruling **R-SAL77**: a stub is priced on its own payday's law).  Here a
    year the mapping lacks is refused, naming R-SAL77, so a stub of any year
    but the one handed is refused as it was.  A test may hand a set for a
    year whose rules it is not -- a 2027 paycheck priced on a 2026 set -- and
    the paycheck's tax lines then name the set's year (step#3476 deletes
    that).

    Args:
        basis: The pay contract the paychecks are priced under.
        law_by_year: ``{tax_year: config set}``: the set each year's
            paychecks, and each pay stub of that year, are priced on.

    Returns:
        The :class:`Payroll`, its count not yet walked.
    """
    law = dict(law_by_year)

    def year_law(tax_year: int) -> dict:
        """Return the set handed for *tax_year*, refusing a year none was handed for.

        Raises:
            ValueError: No set was handed for *tax_year*.
        """
        if tax_year not in law:
            raise ValueError(
                f"no tax law was handed for {tax_year}, which a paycheck or a "
                f"pay stub of that year reads: each is priced on its own "
                f"year's law (R-SAL77), so hand {tax_year}'s set too "
                f"(handed: {sorted(law)})"
            )
        return law[tax_year]

    return Payroll(basis, year_law)

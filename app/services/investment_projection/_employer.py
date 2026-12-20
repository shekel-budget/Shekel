"""
Shekel Budget App -- an account's employer contribution, as the formula takes it.

The mapping from an ``InvestmentParams`` row to the parameter block
:func:`~app.services.growth_engine.calculate_employer_contribution` reads.
"""

from app import ref_cache
from app.enums import EmployerContributionTypeEnum
from app.utils.money import ZERO


def employer_contribution_params(investment_params) -> "dict | None":
    """Build the employer-contribution params dict, or None.

    It is the only shape
    :func:`~app.services.growth_engine.calculate_employer_contribution`
    accepts, so building it anywhere else would be a second statement of
    the same mapping.

    **It carries no gross, since plan step salary:R14-b.**  One figure sizing
    every period's employer contribution for the life of a projection froze a
    5% match at one paycheck's `$3,631.74` while the engine's gross walked
    `$3,525.96` -> `$4,047.97` across the same 63 paydays.  A gross is a fact
    about a PAYDAY (**R-SAL2**), so it is
    :meth:`~app.services.investment_projection.AccountPayrollFeed.gross_at`'s
    to answer and every caller supplies the period's own.

    Args:
        investment_params: Object with ``employer_contribution_type_id``
                           and the ``employer_*_percentage`` fields.

    Returns:
        A dict describing the employer contribution, or None when the
        account has no employer contribution configured.  The dict
        carries the employer-type ref id under ``type_id`` (#38) so the
        formula branches on the id, not a string.
    """
    emp_type_id = getattr(investment_params, "employer_contribution_type_id", None)
    none_id = ref_cache.employer_contribution_type_id(
        EmployerContributionTypeEnum.NONE
    )
    if emp_type_id is None or emp_type_id == none_id:
        return None
    return {
        "type_id": emp_type_id,
        "flat_percentage": getattr(
            investment_params, "employer_flat_percentage", None) or ZERO,
        "match_percentage": getattr(
            investment_params, "employer_match_percentage", None) or ZERO,
        "match_cap_percentage": getattr(
            investment_params, "employer_match_cap_percentage", None) or ZERO,
    }

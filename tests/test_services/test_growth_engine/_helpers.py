"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_growth_engine.py``, moved verbatim by ``tools/split``.
"""

from app import ref_cache


def _emp_type_id(member):
    """Resolve an EmployerContributionTypeEnum member to its ref-table id.

    The employer-params dict carries the type as a ref id under
    ``type_id`` (#38); ref_cache is initialized for every test by the
    autouse conftest fixtures, so these unit tests build the dict the
    same way ``investment_projection.employer_contribution_params``
    does.
    """
    return ref_cache.employer_contribution_type_id(member)

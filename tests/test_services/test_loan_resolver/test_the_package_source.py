"""Source guards over the whole loan_resolver package: no Flask or database, round_money as the one
rounding, no generate_schedule.
"""

import io
import tokenize

from ._helpers import _loan_resolver_package_source


# -- C13-8 -- resolver module is pure (no Flask, no db.session) -------------


def test_resolver_is_pure_no_flask_no_db():
    """C13-8: Source of ``loan_resolver`` contains no Flask or db.session refs.

    Static guard against the services-boundary regression where a
    later refactor sneaks a ``from flask import request`` or a
    ``db.session.query(...)`` into the resolver.  The resolver MUST
    be a pure function: takes plain data, returns plain data.
    Adding I/O would silently break callers in test or task
    contexts where no app context is available.

    Strips string literals and comments before scanning so that
    documentation mentions of "db.session" or "Flask" (which are
    legitimate prose explaining why the resolver avoids them) do
    not trip the guard.  Only executable code is inspected.
    """
    source = _loan_resolver_package_source()
    code_tokens = []
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        # Exclude string literals (including docstrings) and comments;
        # those are prose, not code paths.
        if tok.type in (tokenize.STRING, tokenize.COMMENT):
            continue
        # Python 3.12+: f-string substring tokens carry literal text
        # the same way STRING does.  Skip them too.
        if tok.type == getattr(tokenize, "FSTRING_MIDDLE", -1):
            continue
        code_tokens.append(tok.string)
    code_only = " ".join(code_tokens)

    forbidden = (
        "from flask",
        "import flask",
        "current_user",
        "db.session",
        "request.",
        "session[",
    )
    for marker in forbidden:
        assert marker not in code_only, (
            f"the loan_resolver package contains forbidden marker "
            f"{marker!r} in executable code; the resolver "
            f"must remain pure."
        )


# -- C13-9 -- rounding via round_money only ---------------------------------


def test_resolver_rounds_via_round_money_only():
    """C13-9: Resolver source uses ``round_money`` for its own rounding.

    The resolver may call helper functions (e.g. the engine's
    ``calculate_monthly_payment``) that quantize internally; what
    this test guards against is the resolver itself reaching
    ``Decimal.quantize`` directly, which would silently inherit
    Python's default ``ROUND_HALF_EVEN`` and drift one cent at
    half-cent boundaries.  ``round_money`` is the only boundary
    rounding a module here may call.

    *It also asserted that the package calls ``round_money``, until plan
    step recurrence:R16-f deleted the last two calls: the composer's
    rounding of an assertion's balance into its contractual forward, and
    the resolver's life-of-loan interest total.  The package rounds nothing
    of its own since, so that assertion had no subject.*
    """
    source = _loan_resolver_package_source()
    assert ".quantize(" not in source, (
        "the loan_resolver package reached .quantize directly; route "
        "through app.utils.money.round_money instead (E-26 boundary rule)."
    )


# -- C6-8 -- resolver chokepoint: no direct generate_schedule reference -----


def test_no_generate_schedule_in_resolver():
    """C6-8: ``loan_resolver`` source contains no ``generate_schedule`` ref.

    Phase 6 of the amortization-engine split moves the resolver's
    schedule generation off the legacy ``generate_schedule`` entry
    point, onto the composer (``compute_payoff_scenarios``) the resolver
    held until plan task plan#4006.  The resolver
    is the single chokepoint other surfaces (year-end debt
    aggregation, savings dashboard debt card, debt-strategy, the
    refinance calculator) read through, so locking it pure-of-engine
    here keeps the downstream consumers automatically on the new
    primitives.

    Inspects the raw module source (including comments and
    docstrings).  A regression that reintroduces ``generate_schedule``
    in any form would surface here loud before reaching any
    downstream consumer.
    """
    source = _loan_resolver_package_source()
    assert "generate_schedule" not in source, (
        "the loan_resolver package references generate_schedule; the "
        "resolver generates no schedule: a loan's rows are the balance "
        "seam's (balance_at.loan_schedule_rows)."
    )

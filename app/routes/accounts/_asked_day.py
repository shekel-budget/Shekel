"""
Shekel Budget App -- The one reader of a statement page's ``day`` argument

Two pages of the bank's record are about ONE day: the books-vs-bank
drill-down (:mod:`app.routes.accounts.bank_agreement`) and the page of one
day's recorded lines (:mod:`app.routes.accounts.statement_lines`, step#1241).
Both read that day from a ``day`` query argument, and both answer a day that
is missing or malformed the same way, so the reader is stated once here
rather than once per page.  It lived in the drill-down's module while that was
its only reader.

A leaf module: it imports no blueprint and no route module, so every page of
the package can depend on it without a cycle.
"""

from datetime import date

from flask import abort, request
from marshmallow import ValidationError

from app.schemas.validation.statements import StatementDaySchema

#: One schema instance, constructed at import like every sibling's.
_day_schema = StatementDaySchema()


def requested_day() -> date:
    """Return the ``day`` query argument, or abort 404.

    Read off ``request.args``, so a POST names its day in its form's ACTION,
    as the imports table's delete names its page.

    Returns:
        The civil day the caller asked about.

    Raises:
        NotFound: When ``day`` is missing or does not parse.  Raised through
            the schema's own rules rather than a second date parser, so
            every reader of the argument reads a day by one set of rules.
            **A 404 rather than a rendered apology**: nothing composes these
            URLs by hand, so a value that does not parse is a tampered or
            stale request rather than a person mid-edit.

    **Loaded ONCE.** Marshmallow's ``validate`` IS a ``load`` that swallows the
    error, so validating and then loading deserialises the whole payload twice
    per request -- the redundant-derivation shape, found by adversarial review
    2026-08-24. Catching :class:`~marshmallow.ValidationError` is a SPECIFIC
    exception and not the broad ``except`` CLAUDE.md rule 1 forbids.
    """
    try:
        return _day_schema.load(dict(request.args))["day"]
    except ValidationError:
        # ``abort`` raises ``NotFound``; nothing falls through.
        return abort(404)

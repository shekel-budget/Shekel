"""The cache ITSELF: what is held, and the guard every reader passes.

Split out of the flat ``app/ref_cache.py`` at plan step **bank_import:X-f6e-1**, when a
twenty-sixth reference table took the module past pylint's 1,000-line ceiling.  Who fills it
is :mod:`app.ref_loader`, a module of its own since step#7299: it reads the models, and the
models read this package.  So nothing here imports a model, and nothing may.

This half says WHAT is held and refuses a reader who asks before it is; :mod:`._accessors`
is the answer to "what id is this enum member".  The arrow runs one way: the accessors import
this and it imports none of them.
"""


from dataclasses import dataclass
from enum import Enum
from functools import cached_property
from typing import TypedDict


class AcctTypeMeta(TypedDict):
    """Cached presentation metadata for a built-in account type."""

    icon_class: str | None
    max_term_months: int | None


@dataclass(frozen=True)
class RefRows:
    """What one load read of the reference tables, handed over whole (:func:`fill`).

    ``enum_ids`` maps each reference enum class to its ``{member: database
    PK}`` lookup; ``acct_type_meta`` maps an account-type PK to its
    presentation metadata; ``recurrence_unit_months`` maps each recurrence
    unit measured in months to its span, and ``recurrence_day_of_month_units``
    holds the units whose row says ``has_day_of_month`` (step#2302,
    ruling#2748); ``pooled_leftover_answer_ids`` holds the ids of the answers
    for money left over whose row says ``is_pooled`` (step#6530).  A table the
    schema did not have yet is an empty map, never an absent one.
    """

    enum_ids: dict[type[Enum], dict[Enum, int]]
    acct_type_meta: dict[int, AcctTypeMeta]
    recurrence_unit_months: dict[Enum, int]
    recurrence_day_of_month_units: frozenset[Enum]
    pooled_leftover_answer_ids: frozenset[int]

    @cached_property
    def enum_members(self) -> dict[type[Enum], dict[int, Enum]]:
        """The INVERSE of :attr:`enum_ids`: a stored ``*_id`` to its member, in one lookup.

        Worked out from the forward map, for every table alike, so the two cannot disagree.
        A table that was not there inverts to an empty map, which every accessor answers as
        "no modelled member", the answer it gives for a row this application does not model.
        """
        return {
            enum_type: {db_id: member for member, db_id in ids.items()}
            for enum_type, ids in self.enum_ids.items()
        }


@dataclass
class _Held:
    """The one place the rows in use are kept; ``None`` until the first load.

    Its one instance, :data:`held`, is named as :func:`require_init` is, for its reason.
    """

    rows: RefRows | None = None


held = _Held()


def fill(rows: RefRows) -> None:
    """Put *rows* in the place of whatever the cache held, in one step.

    :func:`app.ref_loader.load` is its one caller in the app.  The suite puts back with it,
    before each test, the rows its worker read once (``tests/_app_fixtures.py``).

    Args:
        rows: What the load read.
    """
    held.rows = rows


def require_init() -> None:
    """Raise if nothing has been loaded yet.

    Public to the PACKAGE and private to the world: this module is itself
    private, so ``shekel-private-module-import`` is what keeps the name from
    escaping, and an underscore on top of that would only force
    :mod:`._accessors` to reach into another module's private name.
    """
    if held.rows is None:
        raise RuntimeError("ref_cache not initialized -- call ref_loader.load() first.")


def cache() -> RefRows:
    """Return the rows in use, which every reader asks for at each read.

    **A function rather than the rows themselves**: a reader that kept them would go on
    reading what an earlier load found.  Asked after :func:`require_init`, which is what
    refuses a reader who comes before the first load.
    """
    return held.rows

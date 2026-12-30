"""Fills :mod:`app.ref_cache` with the reference tables' ids.

It stands apart from the cache because it reads the models and the models read the cache:
while the load was the cache's own ``init``, each needed the other, and an import inside the
function hid it (step#7299).  Now the models import the cache and this module imports both,
so no model, and nothing a model imports, may import this one.

:func:`load` is called once by ``create_app``, after the reference tables are seeded, and by
the deploy (``scripts/init_database.py``) between its seed and its checks.  :func:`read` is its
first half, what the tables say with the cache left alone.
"""

import functools
import logging
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum

import sqlalchemy.exc
from sqlalchemy.orm import Session

from app import ref_cache
from app.enums import (
    AccountOpeningSourceEnum,
    AcctCategoryEnum,
    AcctTypeEnum,
    AmountSourceEnum,
    SettledDayBasisEnum,
    MovementFigureSourceEnum,
    BusinessDayShiftEnum,
    CalcMethodEnum,
    CardItemKindEnum,
    CardPaymentModeEnum,
    CompoundingFrequencyEnum,
    FilingStatusEnum,
    InterestAccrualConventionEnum,
    LeftoverAnswerEnum,
    OneTimeAnswerEnum,
    PaycheckLineKindEnum,
    EmployerContributionTypeEnum,
    GoalModeEnum,
    IncomeUnitEnum,
    LoanAnchorSourceEnum,
    PeriodPlacementEnum,
    RaiseTypeEnum,
    RecurrenceUnitEnum,
    RoleEnum,
    StatementSourceEnum,
    StatusEnum,
    TxnTypeEnum,
    WithholdingKindEnum,
)
from app.models import ref as ref_models
from app.utils.db_errors import is_schema_behind_code

_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _RefSpec:
    """Declarative description of one reference table for :func:`load` to read.

    ``label`` (the warning text and ``unavailable`` key) and ``error_prefix``
    (the missing-row error prefix) are derived from the model so there is a
    single source of truth: ``label`` is the table name and ``error_prefix``
    the model class name (e.g. the ``RoleEnum`` table's model is ``UserRole``,
    so its errors read ``UserRole.<member>``).
    """

    enum: type[Enum]
    model: type
    # Filter the query to seeded built-ins (``user_id IS NULL``); set only for
    # account_types.  After commit C-28 / F-044 owners can register custom
    # types whose names collide with built-ins (a user's own "HYSA" alongside
    # the seeded "HYSA").  The cache promises a single stable ID per
    # ``AcctTypeEnum`` member, so it must see only the built-in rows; custom
    # types resolve via the ORM relationship in templates, never this cache.
    builtin_only: bool = False

    @property
    def label(self) -> str:
        """Return the reference table name (warning text / unavailable key)."""
        return self.model.__tablename__

    @property
    def error_prefix(self) -> str:
        """Return the model class name used to prefix missing-row errors."""
        return self.model.__name__

    def query(self, db_session: Session) -> dict[str, int]:
        """Return a ``{row.name: row.id}`` lookup for this table's rows.

        Args:
            db_session: An active SQLAlchemy session.
        """
        model_query = db_session.query(self.model)
        if self.builtin_only:
            model_query = model_query.filter(self.model.user_id.is_(None))
        return {row.name: row.id for row in model_query.all()}


def _load_rows(
    db_session: Session, label: str, query_callable: Callable[[], dict[str, int]],
) -> dict[str, int] | None:
    """Run a ref-table query, tolerating a schema that is behind the code.

    A table or column the schema does not have yet means a migration
    that creates the ref table, or adds a column to it, is pending --
    the bootstrap window during ``flask db upgrade``, which builds the app
    before it migrates.  Catch it, roll
    the session back (a failed query poisons the transaction so
    subsequent queries would otherwise fail with "current transaction is
    aborted"), log loud, and return ``None`` so the caller can record the
    table as unavailable.

    All other database errors propagate -- a misconfigured DSN, an
    absent privilege or a corrupted ref row is a real failure that must
    surface, not a bootstrap quirk to swallow.  The schema being behind
    is read off the SQLSTATE
    (:func:`~app.utils.db_errors.is_schema_behind_code`) because the
    ``ProgrammingError`` class this caught until plan step
    balance:X-dj also holds a malformed query and an absent privilege,
    and since the change to psycopg 3 a trigger's ``RAISE`` as well.

    Args:
        db_session: SQLAlchemy session for rollback on failure.
        label: Short table label for the warning message.
        query_callable: Zero-arg callable that runs the query and
            returns the name->id dict.

    Returns:
        The ids by name on success, ``None`` if the table, or a column the
        query reads, does not exist yet.
    """
    try:
        return query_callable()
    except sqlalchemy.exc.ProgrammingError as exc:
        db_session.rollback()
        if not is_schema_behind_code(exc):
            raise
        _logger.warning(
            "ref_cache: ref table %s not available "
            "(likely pre-migration bootstrap); enums for this table will "
            "not be cached until the next app start after migrations run.",
            label,
        )
        return None


#: Every table the cache holds, in the order they are read, which is also the order of the
#: labels :func:`load` returns and of the rows its refusal names.
_SPECS = (
    _RefSpec(StatusEnum, ref_models.Status),
    _RefSpec(TxnTypeEnum, ref_models.TransactionType),
    _RefSpec(AcctTypeEnum, ref_models.AccountType, builtin_only=True),
    _RefSpec(AcctCategoryEnum, ref_models.AccountTypeCategory),
    _RefSpec(PaycheckLineKindEnum, ref_models.PaycheckLineKind),
    _RefSpec(CalcMethodEnum, ref_models.CalcMethod),
    _RefSpec(RaiseTypeEnum, ref_models.RaiseType),
    _RefSpec(GoalModeEnum, ref_models.GoalMode),
    _RefSpec(IncomeUnitEnum, ref_models.IncomeUnit),
    _RefSpec(RoleEnum, ref_models.UserRole),
    _RefSpec(LoanAnchorSourceEnum, ref_models.LoanAnchorSource),
    _RefSpec(
        AccountOpeningSourceEnum, ref_models.AccountOpeningSource
    ),
    _RefSpec(
        EmployerContributionTypeEnum, ref_models.EmployerContributionType
    ),
    _RefSpec(CompoundingFrequencyEnum, ref_models.CompoundingFrequency),
    _RefSpec(
        InterestAccrualConventionEnum, ref_models.InterestAccrualConvention,
    ),
    _RefSpec(RecurrenceUnitEnum, ref_models.RecurrenceUnit),
    _RefSpec(PeriodPlacementEnum, ref_models.PeriodPlacement),
    _RefSpec(BusinessDayShiftEnum, ref_models.BusinessDayShift),
    _RefSpec(AmountSourceEnum, ref_models.AmountSource),
    _RefSpec(StatementSourceEnum, ref_models.StatementSource),
    _RefSpec(SettledDayBasisEnum, ref_models.SettledDayBasis),
    _RefSpec(MovementFigureSourceEnum, ref_models.MovementFigureSource),
    _RefSpec(WithholdingKindEnum, ref_models.WithholdingKind),
    _RefSpec(FilingStatusEnum, ref_models.FilingStatus),
    _RefSpec(CardPaymentModeEnum, ref_models.CardPaymentMode),
    _RefSpec(CardItemKindEnum, ref_models.CardItemKind),
    _RefSpec(LeftoverAnswerEnum, ref_models.LeftoverAnswer),
    _RefSpec(OneTimeAnswerEnum, ref_models.OneTimeAnswer),
)


def _account_type_meta(
    db_session: Session, unavailable: list[str],
) -> dict[int, ref_cache.AcctTypeMeta]:
    """Return each built-in account type's icon and term limit, by its id.

    Built-ins alone, as the id map holds them: an owner's own type gives its icon and its
    limit through the ORM relationship (``account.account_type.icon_class``).

    Args:
        db_session: An active SQLAlchemy session.
        unavailable: The labels of the tables the schema does not have yet.
    """
    if "account_types" in unavailable:
        return {}
    built_in = db_session.query(ref_models.AccountType).filter(
        ref_models.AccountType.user_id.is_(None),
    )
    return {
        row.id: {"icon_class": row.icon_class, "max_term_months": row.max_term_months}
        for row in built_in.all()
    }


def _recurrence_units(
    db_session: Session, unavailable: list[str], ids: dict[Enum, int],
) -> tuple[dict[Enum, int], frozenset[Enum]]:
    """Return the months each unit measured in months spans, and which have a day of the month.

    The row is the ONE home of both (ruling#2748): the occurrence engine walks
    ``months_per_unit`` and asks ``has_day_of_month``, which the database GENERATES from it,
    so the stride and the flag a rule's CHECKs read cannot disagree.  Keyed by MEMBER, so a
    row no member names is in neither.

    Args:
        db_session: An active SQLAlchemy session.
        unavailable: The labels of the tables the schema does not have yet.
        ids: Each unit's id, by its member.
    """
    if "recurrence_units" in unavailable:
        return {}, frozenset()
    members = {db_id: member for member, db_id in ids.items()}
    rows = [
        (members[row.id], row)
        for row in db_session.query(ref_models.RecurrenceUnit).all() if row.id in members
    ]
    return (
        {
            member: row.months_per_unit
            for member, row in rows if row.months_per_unit is not None
        },
        frozenset(member for member, row in rows if row.has_day_of_month),
    )


def _pooled_answer_ids(db_session: Session, unavailable: list[str]) -> frozenset[int]:
    """Return the ids of the answers for money left over that pool it (step#6530).

    Args:
        db_session: An active SQLAlchemy session.
        unavailable: The labels of the tables the schema does not have yet.
    """
    if "leftover_answers" in unavailable:
        return frozenset()
    return frozenset(
        row.id for row in db_session.query(ref_models.LeftoverAnswer).all() if row.is_pooled
    )


def read(db_session: Session) -> tuple[ref_cache.RefRows, list[str]]:
    """Read every reference table, and leave the cache as it is.

    **A table the schema does not have yet is not an error.**  ``flask db upgrade`` builds
    the app before it migrates, so such a table is warned about and its members are left out,
    and the accessors of the others work.  A table that EXISTS without a row for one of its
    members is a fault of the seed or the data, and is refused.

    Args:
        db_session: An active SQLAlchemy session (``db.session``).

    Returns:
        ``(rows, unavailable)``: what the tables say, and the labels of the tables that were
        not there, empty for a healthy app.

    Raises:
        RuntimeError: A table that exists lacks the row of one or more of its members.
    """
    unavailable: list[str] = []
    missing: list[str] = []
    enum_ids: dict[type[Enum], dict[Enum, int]] = {}
    for spec in _SPECS:
        ids = enum_ids[spec.enum] = {}
        rows = _load_rows(db_session, spec.label, functools.partial(spec.query, db_session))
        if rows is None:
            unavailable.append(spec.label)
            continue
        for member in spec.enum:
            db_id = rows.get(member.value)
            if db_id is None:
                missing.append(
                    f"{spec.error_prefix}.{member.name} (expected name={member.value!r})"
                )
            else:
                ids[member] = db_id

    if missing:
        raise RuntimeError(
            "ref_loader.read() failed -- the following enum members have no "
            "matching database row:\n  " + "\n  ".join(missing)
        )

    unit_months, day_of_month_units = _recurrence_units(
        db_session, unavailable, enum_ids[RecurrenceUnitEnum],
    )
    return ref_cache.RefRows(
        enum_ids=enum_ids,
        acct_type_meta=_account_type_meta(db_session, unavailable),
        recurrence_unit_months=unit_months,
        recurrence_day_of_month_units=day_of_month_units,
        pooled_leftover_answer_ids=_pooled_answer_ids(db_session, unavailable),
    ), unavailable


def load(db_session: Session) -> list[str]:
    """Read every reference table (:func:`read`) and hand :mod:`app.ref_cache` its ids.

    Safe to call again: what it read takes the place of what the cache held.  All or
    nothing: a load that raises leaves the cache as it was.

    Args:
        db_session: An active SQLAlchemy session (``db.session``).

    Returns:
        The labels of the tables that were not there; empty for a healthy app.  A caller
        skips what needs the whole cache, such as the Jinja globals, when there is one.

    Raises:
        RuntimeError: A table that exists lacks the row of one or more of its members.
    """
    rows, unavailable = read(db_session)
    ref_cache.fill(rows)
    return unavailable

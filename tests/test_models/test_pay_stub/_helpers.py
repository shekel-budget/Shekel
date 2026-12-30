"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_models/test_pay_stub.py``, moved verbatim by ``tools/split``.
"""

from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from unittest.mock import patch

import sqlalchemy
from alembic import op
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

from app import ref_cache
from app.enums import CalcMethodEnum, PaycheckLineKindEnum, WithholdingKindEnum
from app.extensions import db
from app.pay_stub_infrastructure import PAY_STUB_TRIGGERS
from app.models.pay_stub import PayStub, PayStubLineAmount, PayStubOneOff, PayStubWithholding
from app.models.paycheck_line import PaycheckLine
from tests._test_helpers import load_migration_module, make_salary_profile


_MIGRATION = load_migration_module("5641f7729b68_a_pay_stub_is_transcribed_line_by_line.py")


#: Its child, which gives a stub line its own kind (plan step S11-c-1).
_KIND_MIGRATION = load_migration_module(
    "9b64df71cc34_a_stub_records_the_kind_it_prints_each_line_under.py",
)


#: Its later child, which records the stub's year-to-date column (step#2637).
_YTD_MIGRATION = load_migration_module(
    "59ed0a8d3ea0_a_pay_stub_records_its_year_to_date_column.py",
)


#: Its child again, which records the pre-tax deductions' year to date (step#7663).
_DEDUCTIONS_YTD_MIGRATION = load_migration_module(
    "3c7f0e5b91ad_a_pay_stub_records_its_deductions_year_to_date.py",
)


def _stated_checks(table):
    """Every CHECK the migrations state on *table*, as ``{name: SQL}``.

    Three revisions state them: the one that made the four tables; the
    year-to-date column's (step#2637), which adds one to ``pay_stubs`` and one
    to ``pay_stub_withholdings``; and the pre-tax deductions' (step#7663),
    which adds one to each of the other two.  Each states its own in a
    module-level ``_CHECKS``, read here to compare a model against.
    """
    stated = {}
    for migration in (_MIGRATION, _YTD_MIGRATION, _DEDUCTIONS_YTD_MIGRATION):
        # Pylint: ``protected-access`` -- ``_CHECKS`` is each migration's own
        # statement of its CHECKs, which no public name carries.
        stated.update(migration._CHECKS.get(table, {}))  # pylint: disable=protected-access
    return stated


#: The four ``salary`` tables this leaf creates, each audited.
_STUB_TABLES = (
    "pay_stubs",
    "pay_stub_line_amounts",
    "pay_stub_withholdings",
    "pay_stub_one_offs",
)


#: Each model beside its table, for the model-versus-migration CHECK comparison.
_MODELS = {
    "pay_stubs": PayStub,
    "pay_stub_line_amounts": PayStubLineAmount,
    "pay_stub_withholdings": PayStubWithholding,
    "pay_stub_one_offs": PayStubOneOff,
}


_PAYDAY = date(2026, 8, 27)


_BASE_PAY = Decimal("3631.70")


#: The 08-27 stub's four taxes, as the reconstruction reads them.
_WITHHOLDINGS = {
    WithholdingKindEnum.FEDERAL_INCOME: Decimal("0.00"),
    WithholdingKindEnum.STATE_INCOME: Decimal("84.00"),
    WithholdingKindEnum.SOCIAL_SECURITY: Decimal("194.71"),
    WithholdingKindEnum.MEDICARE: Decimal("45.53"),
}


def _profile(owner, name="Primary"):
    """A flushed salary profile of *owner*'s (the ``seed_user``-shaped dict)."""
    profile = make_salary_profile(owner, db.session, name=name)
    db.session.flush()
    return profile


def _line(profile, name, amount="310.00", kind=PaycheckLineKindEnum.PRE_TAX_DEDUCTION):
    """A flushed flat paycheck line on *profile*, pre-tax unless *kind* says otherwise."""
    line = PaycheckLine(
        salary_profile=profile,
        paycheck_line_kind_id=ref_cache.paycheck_line_kind_id(kind),
        calc_method_id=ref_cache.calc_method_id(CalcMethodEnum.FLAT),
        name=name,
        amount=Decimal(amount),
    )
    db.session.add(line)
    db.session.flush()
    return line


def _amount(line, amount):
    """An unattached line amount naming *line*, printed under *line*'s own kind.

    A stub line records the kind it is printed under (ruling R-SAL58); these
    cases print each line under the line's own.
    """
    return PayStubLineAmount(
        paycheck_line_id=line.id,
        paycheck_line_kind_id=line.paycheck_line_kind_id,
        amount=amount,
    )


def _stub(profile, payday=_PAYDAY, base_pay=_BASE_PAY):
    """An UNFLUSHED stub for *profile*, added to the session, with no lines."""
    stub = PayStub(salary_profile_id=profile.id, payday=payday, base_pay=base_pay)
    db.session.add(stub)
    return stub


def _withholding(kind, amount):
    """An unattached withholding row for *kind*."""
    return PayStubWithholding(
        withholding_kind_id=ref_cache.withholding_kind_id(kind), amount=amount,
    )


def _one_off(name="Retroactive raise", amount=Decimal("120.00")):
    """An unattached taxable-earning one-off."""
    return PayStubOneOff(
        paycheck_line_kind_id=ref_cache.paycheck_line_kind_id(
            PaycheckLineKindEnum.TAXABLE_EARNING,
        ),
        name=name,
        amount=amount,
    )


def _whole_stub(profile, lines):
    """A committed 08-27 stub: one amount per line in *lines*, four taxes, a one-off.

    Args:
        profile: The stub's salary profile.
        lines: ``{PaycheckLine: Decimal}``, the stub's figure for each line.

    Returns:
        The committed :class:`PayStub`.
    """
    stub = _stub(profile)
    for line, amount in lines.items():
        stub.line_amounts.append(_amount(line, amount))
    for kind, amount in _WITHHOLDINGS.items():
        stub.withholdings.append(_withholding(kind, amount))
    stub.one_offs.append(_one_off())
    db.session.commit()
    return stub


def _refused(excinfo):
    """The text of a refused flush, for asserting which constraint named it."""
    return str(excinfo.value)


def _scalar(sql, **params):
    """Run a single-value SQL query on this test's connection."""
    return db.session.execute(sqlalchemy.text(sql), params).scalar()


@contextmanager
def _statements_sent():
    """Record every SQL statement this test's connection sends inside the block.

    A refused downgrade's writes cannot be read back afterwards: PostgreSQL's
    DDL is transactional, so the rollback that follows the refusal would
    undo a ``DROP`` that ran before it.  What the refusal must prove is that
    no such statement was SENT, which is what this records.

    Yields:
        The list the statements are appended to, in order.
    """
    connection = db.session.connection()
    sent = []

    def record(_connection, _cursor, statement, *_rest):
        """Keep one statement's text."""
        sent.append(statement)

    sqlalchemy.event.listen(connection, "before_cursor_execute", record)
    try:
        yield sent
    finally:
        sqlalchemy.event.remove(connection, "before_cursor_execute", record)


def _writes(sent):
    """The statements in *sent* other than a ``SELECT``."""
    return [statement for statement in sent if not statement.lstrip().upper().startswith("SELECT")]


def _run(step):
    """Drive one of the migration's steps over this test's own connection."""
    connection = db.session.connection()
    ctx = MigrationContext.configure(connection=connection)
    with Operations.context(ctx):
        with patch.object(op, "get_bind", return_value=connection):
            step()


def _trigger_definitions():
    """Every trigger this migration owns, as ``{(name, table): definition}``.

    The four audit triggers and every attachment of the pay-stub refusal
    family, read back through ``pg_get_triggerdef`` so a trigger that exists
    under the right name but fires on the wrong events is a difference too.
    """
    wanted = [(f"audit_{table}", f"salary.{table}") for table in _STUB_TABLES]
    wanted += list(PAY_STUB_TRIGGERS)
    return {
        (name, table): _scalar(
            "SELECT pg_get_triggerdef(oid) FROM pg_trigger "
            "WHERE tgname = :name AND tgrelid = to_regclass(:table)",
            name=name, table=table,
        )
        for name, table in wanted
    }


def _schema_objects():
    """Which of this migration's objects exist on this test's connection.

    Returns:
        ``{name: bool}`` for the five tables, every trigger the migration
        owns, the refusal family's function and the ``paycheck_lines``
        superkey.
    """
    found = {}
    for schema, table in [("ref", "withholding_kinds")] + [
        ("salary", table) for table in _STUB_TABLES
    ]:
        found[f"{schema}.{table}"] = bool(_scalar(
            "SELECT COUNT(*) FROM information_schema.tables "
            "WHERE table_schema = :schema AND table_name = :table",
            schema=schema, table=table,
        ))
    for (name, table), definition in _trigger_definitions().items():
        found[f"{name} on {table}"] = definition is not None
    found["salary.refuse_pay_stub_loss()"] = bool(_scalar(
        "SELECT COUNT(*) FROM pg_proc p JOIN pg_namespace n "
        "ON n.oid = p.pronamespace "
        "WHERE n.nspname = 'salary' AND p.proname = 'refuse_pay_stub_loss'"
    ))
    found["uq_paycheck_lines_id_profile"] = bool(_scalar(
        "SELECT COUNT(*) FROM pg_constraint WHERE conname = :name",
        name="uq_paycheck_lines_id_profile",
    ))
    return found


def _kind_column():
    """The stub line's kind column and its key, as the catalogue sees them.

    Returns:
        ``(is_nullable, key_present)``: ``is_nullable`` is the column's
        ``information_schema`` answer (``"NO"`` when required), or ``None``
        when the column does not exist.
    """
    nullable = _scalar(
        "SELECT is_nullable FROM information_schema.columns "
        "WHERE table_schema = 'salary' AND table_name = 'pay_stub_line_amounts' "
        "AND column_name = 'paycheck_line_kind_id'"
    )
    key = bool(_scalar(
        "SELECT COUNT(*) FROM pg_constraint WHERE conname = :name",
        name="fk_pay_stub_line_amounts_paycheck_line_kind_id",
    ))
    return nullable, key

"""Amounts and pay stubs: a rendered transfer amount, a row's amount basis, matched bank lines, a
write past the amount seam, and paycheck lines and pay stubs.
"""

from decimal import Decimal

from ._salary_and_entries import make_salary_profile
from ._prices_and_rules import make_line_cadence_rule
from ._read_passes import transfer_amount
from ._settle_days_and_sides import figure_source_columns, settle_day_columns
from ._templates import create_envelope_txn


def rendered_transfer_amount(xfer) -> str:
    """Return what the transfer FORM would have rendered in its amount box.

    **What a route test must post as ``amount_as_rendered``**, and the ONE
    spelling of it, because getting this wrong is how a route test stops
    exercising the door it names.  The three transfer fragments read
    ``budgets[xfer.id]`` off ``routes._render_helpers.transfer_budgets`` since
    plan step balance:X-au-f-1 -- the amount model's answer, not the
    ``budget.transfers.amount`` COLUMN -- so a payload built from that column
    stopped being what a browser sends the moment X-au-f emptied it for a
    generated transfer.

    Sixteen call sites posted ``str(xfer.amount)`` until X-au-f, which was the
    same string while every transfer owned its figure and became the literal
    ``"None"`` the day the cutover landed.  ``TransferUpdateSchema`` then
    refuses the field and the PATCH returns 422, so every one of those cases
    would have been asserting against a rejected request rather than against
    the authorship rule it was written for -- the shape
    ``feedback_a_route_test_must_post_what_the_template_emits`` names.

    The figure is :func:`~._read_passes.transfer_amount`'s, the one test
    spelling of what a transfer is priced at, rendered as the form renders it.

    Args:
        xfer: The transfer whose form is being simulated.

    Returns:
        The rendered figure as the form's string, ready to post.
    """
    return str(transfer_amount(xfer))


def rendered_due_date(row) -> str:
    """Return what the Due Date box of *row*'s card is drawn with: the day given, or nothing.

    What a hand-built save posts as ``due_date_as_rendered`` beside a ``due_date``
    (step#6885); both update schemas refuse the one without the other.  A case that
    renders the card posts it from there.

    Args:
        row: A transaction or a transfer.

    Returns:
        The day somebody gave it, as the form writes a date, or ``""``.
    """
    given = row.stated_due_date
    return "" if given is None else given.isoformat()


def amount_basis_for(row):
    """Return the :class:`AmountBasis` that prices ONE row, for a test.

    **Named for the thing it builds, because ``basis_for`` was already taken**
    by the ``ProjectedBasis`` helper in ``_read_passes.py`` -- appending a
    second definition of that name silently shadowed it and took 63 tests down
    with a ``TypeError``.  Two different "bases" live in this suite and neither may
    answer to the bare word.

    **The single-row form of what a read pass holds** (plan step X-au-j).  The
    settle composition (``transaction_service.settle_amounts_by_key``) takes
    its basis as a REQUIRED parameter, because its live callers are PASSES
    and an optional one would leave the
    expensive shape as what a caller gets by saying nothing -- which is how
    findings **N-295** and **N-309** grew back one tier up after plan step
    X-au-c2b closed the same cost within a call.

    A test valuing one row is the caller that legitimately holds no pass, so it
    builds one for that row and says so.  Shared here rather than spelled at
    each of the sites that need it, which is this project's DRY rule; it stays
    EXPLICIT at every call (``priced_alone(settle_amounts_by_key, txn,
    amount_basis_for(txn))``), so the derivation being built is still visible
    where it is paid for.

    Args:
        row: The :class:`~app.models.transaction.Transaction` being valued.
            Its ``account.user_id`` and ``scenario_id`` are what a basis is
            pinned to.

    Returns:
        The :class:`~app.services.cash_ledger.AmountBasis` for that row's owner
        and scenario.
    """
    # Pylint: ``import-outside-toplevel`` -- this module imports no app or ORM
    # symbols at top level (its collection-time-safety convention).
    # pylint: disable=import-outside-toplevel
    from app.services.cash_ledger import derived_amount_basis

    return derived_amount_basis(row.account.user_id, row.scenario_id)


def count_amount_bases(monkeypatch):
    """Return a list that records every ``AmountBasis`` CONSTRUCTION.

    **It counts the producer, not the factory, and that difference is the
    whole instrument** (plan step X-au-j).  A first version of this control
    patched ``amount_basis`` on the modules that import it and PASSED against a
    planted defect: every module does ``from app.services.cash_ledger import
    amount_basis``, which binds the function by value at import time, so
    patching a name in one module says nothing about the copy another module
    already holds -- and the arm rebuilding its caller's basis was invisible.

    ``amount_basis`` calls ``salary_row_pricing.salary_pricing`` unconditionally on
    every construction, through a module ATTRIBUTE resolved at call time, so a
    patch here is seen no matter which module reached the factory -- and
    ``derived_amount_basis``, the pass-less constructor since plan step
    salary:C12, reaches it through ``amount_basis``, so both doors count.  One
    entry per basis built, by anybody.  The owner is read off the pricer the
    basis is built over, which costs no derivation.

    Args:
        monkeypatch: The test's ``monkeypatch`` fixture.

    Returns:
        The list the counter appends ``(user_id, scenario_id)`` to.
    """
    # Pylint: ``import-outside-toplevel`` -- this module imports no app or ORM
    # symbols at top level (its collection-time-safety convention).
    # pylint: disable=import-outside-toplevel
    from app.services import salary_row_pricing

    built = []
    real = salary_row_pricing.salary_pricing

    def _counted(scenario_id, paychecks):
        built.append((paychecks.user_id, scenario_id))
        return real(scenario_id, paychecks)

    monkeypatch.setattr(salary_row_pricing, "salary_pricing", _counted)
    return built


#: One import, two bank lines it sighted (plan step ``bank_import:X-f6b-1``:
#: a line is held by its sightings, and the wording is the sighting's) and
#: one match naming BOTH, in the shape ``statement_match._accept.record_match``
#: leaves: the group's EARLIEST line posts before the row that explains it
#: settles.
#:
#: **Raw SQL, and ONE copy of it.**  It lived in three test modules
#: byte-identically until an adversarial test-quality review counted them --
#: and the query has to agree with
#: :data:`app.opening_infrastructure.MATCHED_LINE_DAYS_SQL`'s row set, so
#: three copies were three places for that to drift silently.  That is this
#: arc's own stated root cause, in its own test suite.
#:
#: It is raw because what the cases using it grade IS a database trigger and a
#: raw-SQL reader; a case grading a DOOR should build its match through
#: ``accept_match`` instead -- what the DOOR leaves is not what this
#: builds, and a case grading a door has never seen the row shape a
#: door produces if it uses this.
_A_MATCHED_GROUP = """
    WITH import_row AS (
        INSERT INTO budget.statement_imports
               (account_id, user_id, source_id, file_name, file_digest,
                declared_start, declared_end)
        SELECT :a, :u,
               (SELECT id FROM ref.statement_sources ORDER BY id LIMIT 1),
               'books-boundary-probe.csv', :digest, :early, :late
        RETURNING id
    ), line_rows AS (
        INSERT INTO budget.bank_statement_lines
               (account_id, posted_on, amount, sequence_in_group)
        SELECT :a, day.posted_on, -15.96, 0
          FROM (VALUES (:early), (:late)) AS day(posted_on)
        RETURNING id
    ), sighting_rows AS (
        INSERT INTO budget.statement_line_sightings
               (account_id, line_id, import_id, description)
        SELECT :a, line_rows.id, import_row.id, 'PROBE'
          FROM import_row, line_rows
    )
    INSERT INTO budget.statement_match_members
           (match_id, account_id, bank_statement_line_id)
    SELECT :match, :a, line_rows.id FROM line_rows
"""

#: The plan every purchase of :func:`a_match_of_one_purchase` is for.
_MATCHED_SPENDING = "Matched spending"


def a_match_of(record, *, filed_at_import=False):
    """A match holding *record* alone, and no bank line yet (flushed).

    Straight into the tables, for the tests of those tables: a match must name one of its own
    records as the one that takes the rest of its line (step#7250), so none is stored empty.

    Args:
        record: The purchase or payment, as the table holds it, on the match's own account.
        filed_at_import: Whether an import made the match with no press.

    Returns:
        The :class:`~app.models.statement_match.StatementMatch`.
    """
    # Pylint: ``import-outside-toplevel`` -- as :func:`match_two_lines`'.
    # pylint: disable=import-outside-toplevel
    from app.extensions import db
    from app.models.statement_match import StatementMatch, StatementMatchMember

    match = StatementMatch(
        account_id=record.account_id, user_id=record.owner_id,
        filed_at_import=filed_at_import, rest_entry_id=record.id,
    )
    db.session.add(match)
    db.session.flush()
    db.session.add(StatementMatchMember(
        match_id=match.id, account_id=record.account_id, transaction_entry_id=record.id,
    ))
    db.session.flush()
    return match


def a_match_of_one_purchase(seed_user, account=None, *, filed_at_import=False):
    """A match of a new $25.00 purchase (:func:`a_match_of`), for a test that needs no more of it.

    **The purchase has no bank day**, which no door leaves on a matched one, so that no rule
    about the day money moved has anything to say of it.

    Args:
        seed_user: The seeded user bundle.
        account: The account the match and its purchase are on; the seeded checking one by
            default.  The plan the purchase is for is on Checking whichever it is.
        filed_at_import: As :func:`a_match_of` takes it.

    Returns:
        The :class:`~app.models.statement_match.StatementMatch`.
    """
    # Pylint: ``import-outside-toplevel`` -- as :func:`match_two_lines`'.
    # pylint: disable=import-outside-toplevel
    from app.extensions import db
    from app.models.pay_period import PayPeriod
    from app.models.transaction import Transaction
    from app.models.transaction_entry import TransactionEntry

    owner_id = seed_user["user"].id
    # The owner's first paycheck as stored: ``seed_periods`` replaces the bundle's.
    period = db.session.query(PayPeriod).filter_by(
        user_id=owner_id,
    ).order_by(PayPeriod.start_date).first()
    plan = db.session.query(Transaction).filter_by(
        user_id=owner_id, name=_MATCHED_SPENDING,
    ).one_or_none() or create_envelope_txn(
        seed_user, db.session, period, _MATCHED_SPENDING, Decimal("100.00"),
    )
    purchase = TransactionEntry(
        transaction_id=plan.id, account_id=(account or seed_user["account"]).id,
        owner_id=owner_id, user_id=owner_id,
        amount=Decimal("25.00"), description="Kroger", purchased_on=period.start_date,
        **settle_day_columns(None), **figure_source_columns(),
    )
    db.session.add(purchase)
    db.session.flush()
    return a_match_of(purchase, filed_at_import=filed_at_import)


def match_two_lines(seed_user, account, early, late):
    """Match two bank lines on *account*, posted *early* and *late*.

    The state plan step **balance:X-f3c-2b-2b**'s matched-line bound is about:
    a group whose earliest line posts strictly before the row explaining it
    settles, which is every multi-day match.

    **What it matches them to is a purchase with no bank day**
    (:func:`a_match_of_one_purchase`), which no door leaves.  With a dated
    payment in it, the older bound, on the payment's own day, would refuse
    first, and each case here would pass with the line's bound deleted.

    Args:
        seed_user: The seeded user bundle, whose account *account* is.
        account: The :class:`~app.models.account.Account` to match on.
        early: The earlier line's posting day.
        late: The later one's.
    """
    # Pylint: ``import-outside-toplevel`` -- this module imports no app or ORM
    # symbols at top level (its collection-time-safety convention).
    # pylint: disable=import-outside-toplevel
    import sqlalchemy as _sa
    from app.extensions import db

    db.session.execute(_sa.text(_A_MATCHED_GROUP), {
        "a": account.id,
        "u": seed_user["user"].id,
        "match": a_match_of_one_purchase(seed_user, account).id,
        "digest": f"probe-{account.id}-{early}",
        "early": early,
        "late": late,
    })
    db.session.commit()


def write_past_the_amount_seam(row, value):
    """Write *row*'s figure column DIRECTLY, bypassing ``amount_ownership``.

    **The only supported way for a test to construct a state the mapping
    refuses** (plan step **X-au-k**), and it exists because the obvious
    spelling is a trap.  ``Transaction.__estimated_amount`` and
    ``Transfer.__amount`` are double-underscored, so Python mangles them and a
    hand-written ``row._estimated_amount = x`` binds a plain instance attribute
    that reaches no column -- a SILENT no-op, which is the right failure for a
    typo in application code and the wrong one for a control that means to
    write.

    Its callers (read 2026-12-16): in
    ``test_amount_source/test_what_pricing_reads.py``'s
    ``TestTheRulesDoNotReadTheColumnTheyReplace``, the two cases that prove a
    derived answer is invariant under a rival figure (a definition's row
    under its own column, a generated transfer's leg under its parent's) and
    the one that proves the database refuses a declared row carrying one;
    and the hand-run ``tests/manual/verify_amount_resolver.py``'s own-column
    perturbation, ``_apply_own_column`` in
    ``tests/manual/_amount_resolver_perturbations.py``.  Each is
    constructing the shape :class:`~app.models.amount_ownership.AmountOwnership`
    has no member for, so none of them can go through the seam.

    Args:
        row: A :class:`~app.models.transaction.Transaction` or
            :class:`~app.models.transfer.Transfer`.
        value: The figure to write, or ``None`` to empty the column.

    Raises:
        AttributeError: When *row*'s model maps no such private column, which
            is what stops this helper from silently binding a new attribute if
            a later step renames one.
    """
    attr = f"_{type(row).__name__}__{_figure_column_of(row)}"
    if attr not in type(row).__mapper__.attrs:
        raise AttributeError(
            f"{type(row).__name__} maps no {attr!r}; the amount seam's private "
            "column was renamed and this helper would have bound a plain "
            "attribute that writes nothing"
        )
    setattr(row, attr, value)


def _figure_column_of(row) -> str:
    """Return the column *row*'s table stores an owned figure in.

    Args:
        row: A ``Transaction`` or ``Transfer``.

    Returns:
        ``"estimated_amount"`` or ``"amount"``.

    Raises:
        AttributeError: When *row* is neither.
    """
    for column in ("estimated_amount", "amount"):
        if column in type(row).__table__.c:
            return column
    raise AttributeError(f"{type(row).__name__} carries no figure column")


def make_flat_paycheck_line(profile, name, amount, kind):
    """Build, add and flush one FLAT paycheck line of *kind* on *profile*.

    Args:
        profile: The owning :class:`~app.models.salary_profile.SalaryProfile`.
        name: The line's name.
        amount: Its per-paycheck amount, as a string.
        kind: A :class:`~app.enums.PaycheckLineKindEnum` member.

    Returns:
        The flushed :class:`~app.models.paycheck_line.PaycheckLine`.
    """
    # Pylint: ``import-outside-toplevel`` -- this module imports no app or ORM
    # symbols at top level (its collection-time-safety convention).
    # pylint: disable=import-outside-toplevel
    from app import ref_cache
    from app.enums import CalcMethodEnum
    from app.extensions import db
    from app.models.paycheck_line import PaycheckLine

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


def build_pay_stub_world(owner):
    """The pay stub entry door's worked example (plan step salary:S11-b), committed.

    A ``$75,000.00`` profile of *owner* (base pay ``$2,884.62`` at 26 a year)
    with five flat lines: Health Insurance ``$280.00`` and Vision ``$12.00``
    (pre-tax, every paycheck), Dental ``$35.00`` (pre-tax, 12 a year: a
    month's first paycheck), Roth IRA ``$100.00`` (post-tax) and Phone
    Allowance ``$60.00`` (taxable earning).  Both of the door's suites
    (``test_pay_stub_service.py``, the ``test_salary_stubs`` package) price their
    worked example over it; the owner needs pay periods for the Dental rule.

    Args:
        owner: The ``seed_user``-shaped fixture dict.

    Returns:
        ``(profile, {"health", "vision", "dental", "roth", "phone": line})``.
    """
    # Pylint: ``import-outside-toplevel`` -- this module imports no app or ORM
    # symbols at top level (its collection-time-safety convention).
    # pylint: disable=import-outside-toplevel
    from app.enums import PaycheckLineKindEnum
    from app.extensions import db

    profile = make_salary_profile(owner, db.session, name="Day Job")
    db.session.flush()
    pre_tax = PaycheckLineKindEnum.PRE_TAX_DEDUCTION
    lines = {
        "health": make_flat_paycheck_line(profile, "Health Insurance", "280.00", pre_tax),
        "vision": make_flat_paycheck_line(profile, "Vision", "12.00", pre_tax),
        "dental": make_flat_paycheck_line(profile, "Dental", "35.00", pre_tax),
        "roth": make_flat_paycheck_line(
            profile, "Roth IRA", "100.00", PaycheckLineKindEnum.POST_TAX_DEDUCTION,
        ),
        "phone": make_flat_paycheck_line(
            profile, "Phone Allowance", "60.00", PaycheckLineKindEnum.TAXABLE_EARNING,
        ),
    }
    make_line_cadence_rule(db.session, lines["dental"], 12)
    db.session.commit()
    return profile, lines


def add_test_pay_stub(profile, payday, base_pay, taxes, lines=()):
    """Seed and flush one transcribed pay stub of *profile* (plan step salary:S11-c-2c).

    The paycheck engine prices a paycheck's four taxes from a switched-on stub
    on or before it (``paycheck_calculator._stubs``); this writes the rows that
    pricing reads, around the entry door, so a case can seed a stub the door
    would refuse (one missing a tax) and states every figure itself.  A case
    wanting a one-off or the switch off sets it on the returned stub.

    Args:
        profile: The owning :class:`~app.models.salary_profile.SalaryProfile`.
        payday: The stub's date.
        base_pay: Its base pay, as a string.
        taxes: ``{WithholdingKindEnum member: amount string}``; a member left
            out records no figure for that tax.
        lines: ``(paycheck_line, amount string)`` pairs, each recorded under
            the line's own kind, or ``(paycheck_line, amount string, kind
            member)`` to record it under another (ruling **R-SAL58**).

    Returns:
        The flushed :class:`~app.models.pay_stub.PayStub`, switched on.  The
        profile's ``pay_stubs`` is expired, so the next read sees it.
    """
    # Pylint: ``import-outside-toplevel`` -- the circular-dependency avoidance
    # the loan helpers in ``_loans.py`` state: this module loads before the
    # app's models.
    # pylint: disable=import-outside-toplevel
    from app import ref_cache
    from app.extensions import db
    from app.models.pay_stub import PayStub, PayStubWithholding

    stub = PayStub(
        salary_profile_id=profile.id, payday=payday, base_pay=Decimal(base_pay),
        withholdings=[
            PayStubWithholding(
                withholding_kind_id=ref_cache.withholding_kind_id(member),
                amount=Decimal(amount),
            )
            for member, amount in taxes.items()
        ],
        line_amounts=[_stub_line_amount(entry) for entry in lines],
    )
    db.session.add(stub)
    db.session.flush()
    db.session.expire(profile, ["pay_stubs"])
    return stub


def record_test_pay_stub_year_to_date(stub, ytd_gross, taxes):
    """Record a seeded stub's year-to-date column, and flush (step#2637).

    :func:`add_test_pay_stub` writes a stub around the entry door and
    records no year to date, as a stub saved before migration
    ``59ed0a8d3ea0`` holds none; the door requires all five on every save
    (ruling#5249), and a case seeding one it would accept records them with
    this.  The column's CHECKs see them at the flush.

    Args:
        stub: A :class:`~app.models.pay_stub.PayStub` from
            :func:`add_test_pay_stub`.
        ytd_gross: Its year-to-date gross, as a string.
        taxes: ``{WithholdingKindEnum member: year-to-date string}``, each a
            tax the stub records.
    """
    # Pylint: ``import-outside-toplevel`` -- as :func:`add_test_pay_stub`.
    # pylint: disable=import-outside-toplevel
    from app import ref_cache
    from app.extensions import db

    rows = {row.withholding_kind_id: row for row in stub.withholdings}
    stub.ytd_gross = Decimal(ytd_gross)
    for member, amount in taxes.items():
        rows[ref_cache.withholding_kind_id(member)].ytd_amount = Decimal(amount)
    db.session.flush()


def empty_pay_stub_year_to_date(stub_id):
    """Empty one saved stub's five year-to-date figures past the door, and commit.

    A stub saved before migration ``59ed0a8d3ea0`` (step#2637) records none,
    and the entry door refuses to save one without them (ruling#5249), so
    this is how a case reaches that state: a stub recorded through the door,
    then its year-to-date gross and each tax's year to date set to ``NULL``.

    Args:
        stub_id: The saved :class:`~app.models.pay_stub.PayStub`'s id.
    """
    # Pylint: ``import-outside-toplevel`` -- as :func:`add_test_pay_stub`.
    # pylint: disable=import-outside-toplevel
    from sqlalchemy import text

    from app.extensions import db

    db.session.execute(text(
        "UPDATE salary.pay_stubs SET ytd_gross = NULL WHERE id = :id"
    ), {"id": stub_id})
    db.session.execute(text(
        "UPDATE salary.pay_stub_withholdings SET ytd_amount = NULL WHERE pay_stub_id = :id"
    ), {"id": stub_id})
    db.session.commit()


def _stub_line_amount(entry):
    """One :func:`add_test_pay_stub` line entry as its ``PayStubLineAmount`` row."""
    # Pylint: ``import-outside-toplevel`` -- as :func:`add_test_pay_stub`.
    # pylint: disable=import-outside-toplevel
    from app import ref_cache
    from app.models.pay_stub import PayStubLineAmount

    line, amount = entry[0], entry[1]
    return PayStubLineAmount(
        paycheck_line_id=line.id,
        paycheck_line_kind_id=(
            ref_cache.paycheck_line_kind_id(entry[2]) if len(entry) > 2
            else line.paycheck_line_kind_id
        ),
        amount=Decimal(amount),
    )

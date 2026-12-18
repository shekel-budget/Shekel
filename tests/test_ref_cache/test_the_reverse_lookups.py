"""The reverse lookups from a stored id back to its member (account category, raise type, filing
status) and the amount model's discriminator.
"""

import pytest

from app import ref_cache
from app.ref_cache import _state
from app.enums import AcctCategoryEnum, AmountSourceEnum, FilingStatusEnum, RaiseTypeEnum
from app.models.ref import AmountSource, FilingStatus, RaiseType


class TestAcctCategoryMemberRefCache:
    """The account-category REVERSE lookup (plan step X-z6, ruling R-CV).

    ``acct_category_member`` inverts ``acct_category_id`` so the canonical
    classifier (:func:`app.services.account_category.account_category`)
    resolves an account's category in one dict read.  It was a scan over the
    enum asking ``acct_category_id`` once per member, which made every
    net-worth surface's liability question 2.3x-4.5x more expensive than the
    single comparison plan step X-z1 replaced.
    """

    def test_round_trips_every_member(self, app, db):
        """Every member's id resolves back to that member, and only that one.

        The VALUE assertion the inversion could get wrong: a builder that
        collided two members onto one id, or inverted the wrong way, returns a
        different member here rather than a shape difference.
        """
        with app.app_context():
            for member in AcctCategoryEnum:
                category_id = ref_cache.acct_category_id(member)
                assert ref_cache.acct_category_member(category_id) is member, (
                    f"{member.name}: id {category_id} did not round-trip"
                )

    def test_the_inversion_is_total_and_one_to_one(self, app, db):
        """Every cached category id appears exactly once in the reverse map.

        A collision would silently shadow one category -- the reverse map is
        built from a dict comprehension, so two members sharing an id would
        keep only the last and the shadowed category would classify as the
        other one on every surface.
        """
        with app.app_context():
            ids = [
                ref_cache.acct_category_id(member)
                for member in AcctCategoryEnum
            ]
            assert len(set(ids)) == len(ids)
            resolved = {ref_cache.acct_category_member(i) for i in ids}
            assert resolved == set(AcctCategoryEnum)

    def test_an_unmodelled_category_id_answers_none(self, app, db):
        """An id no member names answers ``None`` -- it does NOT raise.

        **This is the deliberate difference from ``acct_category_id``**,
        which raises on a member it cannot resolve.  That accessor takes a
        member of a CLOSED set, this application's own enum, so one it cannot
        resolve is a programming error.  This one takes an id read from
        ``ref.account_type_categories``, where ``init`` requires the four
        enum rows and does not forbid a fifth -- so an unmodelled category is a
        state the schema permits, and the application's answer for it is "no
        category I model" (bucketed ``other``, never a liability), not a 500 on
        every page that classifies an account.
        """
        with app.app_context():
            known = {
                ref_cache.acct_category_id(m) for m in AcctCategoryEnum
            }
            assert ref_cache.acct_category_member(max(known) + 1000) is None

    def test_requires_initialization(self, app, db):
        """An uninitialized cache raises rather than answering ``None``.

        The ``None`` above means "no such category"; a ``None`` from an
        unloaded cache would mean "I could not look", and the two must not be
        the same answer -- every account would classify as uncategorised and
        the net-worth hero would report every liability as an asset.
        """
        with app.app_context():
            # The cache itself lives in the package's ``_state`` module since
            # plan step ``bank_import:X-f6e-1`` split ``ref_cache`` in two.
            # Reached directly rather than re-exported: it is private, and a
            # public alias for it would be a second name for the one thing the
            # split exists to keep behind a door.
            # pylint: disable=protected-access
            _state._cache.initialized = False
            try:
                with pytest.raises(RuntimeError):
                    ref_cache.acct_category_member(1)
            finally:
                ref_cache.init(db.session)


class TestRaiseTypeMemberRefCache:
    """The raise-type REVERSE lookup (plan step salary:S3-f-1, ruling R-SAL20).

    ``raise_type_member`` inverts ``raise_type_id`` so
    :attr:`app.models.salary_raise.SalaryRaise.raise_type_name` resolves a
    raise's display name from the FK the row carries rather than from the
    ``raise_type`` relationship -- which is ``None`` on a row that has never
    been flushed, because SQLAlchemy does not lazy-load a relationship on a
    pending instance.  The X-bl invariance control prices exactly such a
    row, and a second adversarial review of S3-f-1 found the relationship
    read breaking it.
    """

    def test_round_trips_every_member(self, app, db):
        """Every member's id resolves back to that member, and only that one."""
        with app.app_context():
            for member in RaiseTypeEnum:
                type_id = ref_cache.raise_type_id(member)
                assert ref_cache.raise_type_member(type_id) is member, (
                    f"{member.name}: id {type_id} did not round-trip"
                )

    def test_the_member_value_is_the_rows_name(self, app, db):
        """``member.value`` IS ``ref.raise_types.name``, which is what makes the
        cache a source of the display name at all."""
        with app.app_context():
            for row in db.session.query(RaiseType).all():
                member = ref_cache.raise_type_member(row.id)
                assert member is not None, (
                    f"ref.raise_types row {row.name!r} is not an enum member"
                )
                assert member.value == row.name

    def test_an_unmodelled_type_id_answers_none(self, app, db):
        """An id no member names answers ``None`` -- the caller reads the row's
        own name for a hand-inserted type, never a 500."""
        with app.app_context():
            known = {ref_cache.raise_type_id(m) for m in RaiseTypeEnum}
            assert ref_cache.raise_type_member(max(known) + 1000) is None


class TestFilingStatusMemberRefCache:
    """The filing-status lookup the tax law is reached through (plan step salary:X-at-1).

    ``filing_status_member`` turns a profile's stored ``filing_status_id``
    into the :class:`~app.enums.FilingStatusEnum` member the law
    (:mod:`app.tax_law`) is keyed on, so no reader builds a member out of the
    ref row's ``name``.  A wrong answer here prices a filer on another
    status's brackets.
    """

    def test_every_row_resolves_to_the_member_its_name_is(self, app, db):
        """Each ``ref.filing_statuses`` row resolves to the member whose value is its name."""
        with app.app_context():
            rows = db.session.query(FilingStatus).all()
            assert {row.name for row in rows} == {m.value for m in FilingStatusEnum}
            for row in rows:
                assert ref_cache.filing_status_member(row.id) is FilingStatusEnum(row.name), (
                    f"ref.filing_statuses row {row.name!r} (id {row.id}) resolved wrongly"
                )

    def test_an_unmodelled_status_id_answers_none(self, app, db):
        """An id no member names answers ``None`` -- the caller prices no federal rules."""
        with app.app_context():
            known = {row.id for row in db.session.query(FilingStatus).all()}
            assert ref_cache.filing_status_member(max(known) + 1000) is None

    def test_requires_initialization(self, app, db):
        """An uninitialized cache raises rather than answering ``None``.

        ``None`` means "no status the law models"; from an unloaded cache it
        would mean "I could not look", and every filer would price with no
        federal rules.
        """
        with app.app_context():
            # pylint: disable=protected-access
            _state._cache.initialized = False
            try:
                with pytest.raises(RuntimeError):
                    ref_cache.filing_status_member(1)
            finally:
                ref_cache.init(db.session)


class TestAmountSourceRefCache:
    """The amount model's discriminator resolves (plan step X-au-c1, ruling R-FI).

    ``ref.amount_sources`` names WHICH RELATION states a row's amount when the
    row does not state it itself.  Nothing in ``app/`` declares a source yet --
    the per-kind cutovers (plan steps X-au-d..X-au-i) are the first writers -- so
    what these tests protect is the dual-seed contract and the enum<->row parity
    that ``ref_cache.init()`` turns into a fatal startup error.

    The parity is asserted in BOTH directions: a value in the enum with no row is
    that fatal error, and a row with no member is a value no reader can resolve
    but a writer could still stamp -- which would produce a derived row nothing
    can price.
    """

    def test_ids_are_distinct_and_positive(self, app, db):
        """Every AmountSourceEnum member resolves to its own positive ID.

        A collision would merge two relations into one, so a row priced by its
        parent transfer would be looked up against its template instead -- a
        wrong figure rather than a refusal.
        """
        with app.app_context():
            ids = {
                member: ref_cache.amount_source_id(member)
                for member in AmountSourceEnum
            }
            for member, source_id in ids.items():
                assert isinstance(source_id, int) and source_id > 0, (
                    f"amount_source_id({member.name}) must be a positive int, "
                    f"got {source_id!r}"
                )
            assert len(set(ids.values())) == len(AmountSourceEnum), (
                f"AmountSourceEnum members must have distinct IDs; got {ids}"
            )

    def test_enum_matches_db(self, app, db):
        """``ref.amount_sources`` holds exactly the enum's values.

        There is deliberately no ``own`` row: owning an amount is the ABSENCE of
        a source (``amount_source_id IS NULL``), which is what lets the ownership
        CHECK be written over two NULL-nesses instead of freezing a ref id into
        the schema.  A stray ``own`` row here would be the first sign that
        distinction had been lost.
        """
        with app.app_context():
            db_names = {row.name for row in db.session.query(AmountSource).all()}
            enum_values = {member.value for member in AmountSourceEnum}
            assert db_names == enum_values, (
                f"AmountSource DB rows {sorted(db_names)} do not match "
                f"AmountSourceEnum values {sorted(enum_values)}"
            )

    def test_ref_cache_fails_on_missing_amount_source(self, app, db):
        """``ref_cache.init()`` raises when an amount-source row is missing.

        The parity gate fires for this vocabulary as it does for every other:
        deleting the ``template`` row leaves ``AmountSourceEnum.TEMPLATE``
        unresolvable, which must be a fatal startup error rather than a silent
        skip that would later surface as an unstampable declaration mid-cutover.
        """
        with app.app_context():
            template_row = (
                db.session.query(AmountSource).filter_by(name="template").one()
            )
            db.session.delete(template_row)
            db.session.flush()

            with pytest.raises(RuntimeError, match="TEMPLATE"):
                ref_cache.init(db.session)

            # Roll back so other tests aren't affected, then re-init clean.
            db.session.rollback()
            ref_cache.init(db.session)

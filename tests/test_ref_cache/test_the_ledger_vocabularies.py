"""The posting ledger's vocabularies resolve: ledger-account classes, posting kinds, posting
sources and the ledger-account kind discriminator.
"""

import pytest

from app import ref_cache
from app.enums import (
    LedgerAccountClassEnum,
    LedgerAccountKindEnum,
    PostingKindEnum,
    PostingSourceEnum,
)
from app.models.ref import LedgerAccountClass, LedgerAccountKind, PostingKind, PostingSource


class TestLedgerAccountClassRefCache:
    """Tests for ref_cache ledger-account-class resolution (posting ledger)."""

    def test_ledger_account_class_ref_cache(self, app, db):
        """ref_cache.ledger_account_class_id() returns a distinct positive int
        for every LedgerAccountClassEnum member.
        """
        with app.app_context():
            ids = {
                member: ref_cache.ledger_account_class_id(member)
                for member in LedgerAccountClassEnum
            }
            for member, class_id in ids.items():
                assert isinstance(class_id, int), (
                    f"ledger_account_class_id({member.name}) returned "
                    f"{type(class_id)}, expected int"
                )
                assert class_id > 0, (
                    f"{member.name} id should be positive, got {class_id}"
                )
            assert len(set(ids.values())) == len(LedgerAccountClassEnum), (
                f"LedgerAccountClassEnum members must have distinct IDs; "
                f"got {ids}"
            )

    def test_ledger_account_class_enum_matches_db(self, app, db):
        """Every LedgerAccountClassEnum member has exactly one DB row and
        every DB row has a member.  No extra rows, no missing rows.
        """
        with app.app_context():
            db_rows = db.session.query(LedgerAccountClass).all()
            db_names = {row.name for row in db_rows}
            enum_values = {member.value for member in LedgerAccountClassEnum}

            assert db_names == enum_values, (
                f"LedgerAccountClass DB rows {db_names} do not match "
                f"LedgerAccountClassEnum values {enum_values}"
            )
            assert len(db_rows) == len(LedgerAccountClassEnum), (
                f"LedgerAccountClass has {len(db_rows)} rows but "
                f"LedgerAccountClassEnum has {len(LedgerAccountClassEnum)} "
                f"members"
            )

    def test_is_debit_normal_correct_per_class(self, app, db):
        """ledger_class_is_debit_normal() returns the correct natural-balance
        side for every class, read through the cached meta map.

        Fundamental double-entry accounting: a debit increases an Asset or
        Expense balance (debit-normal -> True); a credit increases a
        Liability, Income (revenue), Equity, or Unrealized-gain balance
        (credit-normal -> False).  These values are the entire reason the
        ``LedgerAccountClass`` table exists, so they are pinned by hand -- and
        the map is asserted TOTAL over the enum, because a class seeded with
        the wrong side would present every one of its accounts inverted and
        nothing else in the suite would say so.
        """
        expected = {
            LedgerAccountClassEnum.ASSET: True,
            LedgerAccountClassEnum.LIABILITY: False,
            LedgerAccountClassEnum.INCOME: False,
            LedgerAccountClassEnum.EXPENSE: True,
            LedgerAccountClassEnum.EQUITY: False,
            # Other comprehensive income (ruling R-FO): a gain is a CREDIT.
            LedgerAccountClassEnum.UNREALIZED: False,
        }
        assert set(expected) == set(LedgerAccountClassEnum), (
            "every ledger account class must pin its natural-balance side "
            f"here; unpinned: {set(LedgerAccountClassEnum) - set(expected)}"
        )
        with app.app_context():
            for member, is_debit_normal in expected.items():
                class_id = ref_cache.ledger_account_class_id(member)
                result = ref_cache.ledger_class_is_debit_normal(class_id)
                assert result is is_debit_normal, (
                    f"{member.name}: ledger_class_is_debit_normal("
                    f"{class_id})={result}, expected {is_debit_normal}"
                )

    def test_ledger_class_is_debit_normal_raises_on_unknown_id(self, app, db):
        """ledger_class_is_debit_normal() raises on an unknown class_id.

        The accessor is logic-bearing (it decides whether a reader negates
        an account's posting sum), so a bogus class_id must fail loud
        rather than silently default to a wrong-but-valid False.
        """
        with app.app_context():
            known = {
                ref_cache.ledger_account_class_id(m)
                for m in LedgerAccountClassEnum
            }
            bogus_id = max(known) + 1000
            with pytest.raises(KeyError):
                ref_cache.ledger_class_is_debit_normal(bogus_id)

    def test_ref_cache_fails_on_missing_ledger_class(self, app, db):
        """ref_cache.init() raises RuntimeError when a ledger-class row is
        missing.

        Proves the enum<->seed parity gate fires for the new posting-ledger
        ref table exactly as it does for the long-standing Status table:
        deleting the 'Asset' row leaves LedgerAccountClassEnum.ASSET
        unresolvable, which must be a fatal startup error, not a silent
        skip.
        """
        with app.app_context():
            asset = (
                db.session.query(LedgerAccountClass)
                .filter_by(name="Asset")
                .one()
            )
            db.session.delete(asset)
            db.session.flush()

            with pytest.raises(RuntimeError, match="Asset"):
                ref_cache.init(db.session)

            # Roll back so other tests aren't affected, then re-init clean.
            db.session.rollback()
            ref_cache.init(db.session)


class TestPostingKindRefCache:
    """Tests for ref_cache posting-kind resolution."""

    def test_posting_kind_ref_cache(self, app, db):
        """ref_cache.posting_kind_id() returns a positive int for TRANSFER."""
        with app.app_context():
            transfer_id = ref_cache.posting_kind_id(PostingKindEnum.TRANSFER)
            assert isinstance(transfer_id, int), (
                f"posting_kind_id(TRANSFER) returned {type(transfer_id)}, "
                f"expected int"
            )
            assert transfer_id > 0, (
                f"TRANSFER id should be positive, got {transfer_id}"
            )

    def test_posting_kind_resolves_income_and_expense(self, app, db):
        """ref_cache resolves the Step-3 INCOME and EXPENSE kinds distinctly.

        The two cash-leg kinds added in Build-Order Step 3 must each
        resolve to a distinct positive ID, distinct from Step 2's TRANSFER.
        This guards that the enum ``.value`` strings match the seeded
        ``ref.posting_kinds.name`` rows and that no two members collapse
        onto one row (a copy-paste value collision).
        """
        with app.app_context():
            transfer_id = ref_cache.posting_kind_id(PostingKindEnum.TRANSFER)
            income_id = ref_cache.posting_kind_id(PostingKindEnum.INCOME)
            expense_id = ref_cache.posting_kind_id(PostingKindEnum.EXPENSE)
            assert income_id > 0 and expense_id > 0, (
                f"income/expense kind ids must be positive, got "
                f"income={income_id}, expense={expense_id}"
            )
            assert len({transfer_id, income_id, expense_id}) == 3, (
                f"posting kind ids collide: transfer={transfer_id}, "
                f"income={income_id}, expense={expense_id}"
            )

    def test_posting_kind_resolves_loan_correction_kinds(self, app, db):
        """ref_cache resolves the Step-4 loan-correction kinds distinctly.

        The four legs of a confirmed loan payment's real-split correction
        (``principal`` / ``interest`` / ``escrow`` / ``refund``) added in
        Build-Order Step 4 must each resolve to a distinct positive ID,
        distinct from one another and from the Step 2/3 kinds.  This guards
        that the enum ``.value`` strings match the seeded
        ``ref.posting_kinds.name`` rows and that no two members collapse onto
        one row (a copy-paste value collision).
        """
        with app.app_context():
            existing = {
                ref_cache.posting_kind_id(PostingKindEnum.TRANSFER),
                ref_cache.posting_kind_id(PostingKindEnum.INCOME),
                ref_cache.posting_kind_id(PostingKindEnum.EXPENSE),
            }
            loan_kinds = {
                member: ref_cache.posting_kind_id(member)
                for member in (
                    PostingKindEnum.PRINCIPAL,
                    PostingKindEnum.INTEREST,
                    PostingKindEnum.ESCROW,
                    PostingKindEnum.REFUND,
                )
            }
            for member, kind_id in loan_kinds.items():
                assert isinstance(kind_id, int) and kind_id > 0, (
                    f"{member.name} id must be a positive int, got {kind_id}"
                )
            # Four distinct loan kinds, none colliding with the earlier three.
            assert len(set(loan_kinds.values())) == 4, loan_kinds
            assert existing.isdisjoint(set(loan_kinds.values())), (
                f"loan kinds {loan_kinds} collide with earlier kinds {existing}"
            )

    def test_posting_kind_resolves_opening_and_trueup(self, app, db):
        """ref_cache resolves the loan read-switch OPENING and TRUEUP kinds.

        The two loan-genesis leg kinds added by the loan read switch (the
        deferred second half of Build-Order Step 4) must each resolve to a
        distinct positive ID, distinct from one another and from every Step
        2/3/4 kind.  This guards that the enum ``.value`` strings match the
        seeded ``ref.posting_kinds.name`` rows and that no two members
        collapse onto one row (a copy-paste value collision).
        """
        with app.app_context():
            existing = {
                ref_cache.posting_kind_id(member)
                for member in (
                    PostingKindEnum.TRANSFER,
                    PostingKindEnum.INCOME,
                    PostingKindEnum.EXPENSE,
                    PostingKindEnum.PRINCIPAL,
                    PostingKindEnum.INTEREST,
                    PostingKindEnum.ESCROW,
                    PostingKindEnum.REFUND,
                )
            }
            new_kinds = {
                member: ref_cache.posting_kind_id(member)
                for member in (
                    PostingKindEnum.OPENING,
                    PostingKindEnum.TRUEUP,
                )
            }
            for member, kind_id in new_kinds.items():
                assert isinstance(kind_id, int) and kind_id > 0, (
                    f"{member.name} id must be a positive int, got {kind_id}"
                )
            # Two distinct new kinds, neither colliding with the earlier seven.
            assert len(set(new_kinds.values())) == 2, new_kinds
            assert existing.isdisjoint(set(new_kinds.values())), (
                f"read-switch kinds {new_kinds} collide with earlier kinds "
                f"{existing}"
            )

    def test_posting_kind_enum_matches_db(self, app, db):
        """Every PostingKindEnum member has a DB row and vice versa.

        Step 2 seeds 'transfer'; Step 3 adds 'income'/'expense'; Step 4 adds
        the four loan-correction kinds; the loan read switch adds
        'opening'/'trueup'.  This guards against a future kind added to the
        enum without a seed row (or vice versa).
        """
        with app.app_context():
            db_rows = db.session.query(PostingKind).all()
            db_names = {row.name for row in db_rows}
            enum_values = {member.value for member in PostingKindEnum}

            assert db_names == enum_values, (
                f"PostingKind DB rows {db_names} do not match "
                f"PostingKindEnum values {enum_values}"
            )
            assert len(db_rows) == len(PostingKindEnum), (
                f"PostingKind has {len(db_rows)} rows but PostingKindEnum "
                f"has {len(PostingKindEnum)} members"
            )


class TestPostingSourceRefCache:
    """Tests for ref_cache posting-source resolution."""

    def test_posting_source_ref_cache(self, app, db):
        """ref_cache.posting_source_id() returns a positive int for TRANSFER_MOVEMENT."""
        with app.app_context():
            source_id = ref_cache.posting_source_id(
                PostingSourceEnum.TRANSFER_MOVEMENT
            )
            assert isinstance(source_id, int), (
                f"posting_source_id(TRANSFER_MOVEMENT) returned "
                f"{type(source_id)}, expected int"
            )
            assert source_id > 0, (
                f"TRANSFER_MOVEMENT id should be positive, got {source_id}"
            )

    def test_posting_source_resolves_loan_payment(self, app, db):
        """ref_cache resolves the Step-4 LOAN_PAYMENT source.

        The loan-payment correction source added in Build-Order Step 4 must
        resolve to a positive ID, guarding that
        ``PostingSourceEnum.LOAN_PAYMENT.value`` matches its seeded
        ``ref.posting_sources.name`` row.  The two sources it was held
        distinct from, Step 2's TRANSFER and Step 3's TRANSACTION, are gone
        (plan step ``balance:X-bi-6-5``'s second leaf, card plan#1845); its
        distinctness from the sources that remain is the read-switch case's
        below and ``test_posting_source_enum_matches_db``'s.
        """
        with app.app_context():
            loan_payment_id = ref_cache.posting_source_id(
                PostingSourceEnum.LOAN_PAYMENT
            )
            assert loan_payment_id > 0, (
                f"loan_payment source id must be positive, got {loan_payment_id}"
            )

    def test_posting_source_resolves_loan_opening_and_trueup(self, app, db):
        """ref_cache resolves the read-switch LOAN_OPENING/LOAN_TRUEUP sources.

        The two loan-genesis source events added by the loan read switch (the
        deferred second half of Build-Order Step 4) must each resolve to a
        distinct positive ID, distinct from one another and from Step 4's
        LOAN_PAYMENT (Step 2's TRANSFER and Step 3's TRANSACTION, held apart
        here too until plan step ``balance:X-bi-6-5``'s second leaf, card
        plan#1845, are gone).  This guards
        that the enum ``.value`` strings match the seeded
        ``ref.posting_sources.name`` rows and that no two members collapse onto
        one row (a copy-paste value collision).
        """
        with app.app_context():
            existing = {
                ref_cache.posting_source_id(member)
                for member in (
                    PostingSourceEnum.LOAN_PAYMENT,
                )
            }
            new_sources = {
                member: ref_cache.posting_source_id(member)
                for member in (
                    PostingSourceEnum.LOAN_OPENING,
                    PostingSourceEnum.LOAN_TRUEUP,
                )
            }
            for member, source_id in new_sources.items():
                assert isinstance(source_id, int) and source_id > 0, (
                    f"{member.name} id must be a positive int, got {source_id}"
                )
            # Two distinct new sources, neither colliding with the earlier one.
            assert len(set(new_sources.values())) == 2, new_sources
            assert existing.isdisjoint(set(new_sources.values())), (
                f"read-switch sources {new_sources} collide with earlier "
                f"sources {existing}"
            )

    def test_posting_source_enum_matches_db(self, app, db):
        """Every PostingSourceEnum member has a DB row and vice versa."""
        with app.app_context():
            db_rows = db.session.query(PostingSource).all()
            db_names = {row.name for row in db_rows}
            enum_values = {member.value for member in PostingSourceEnum}

            assert db_names == enum_values, (
                f"PostingSource DB rows {db_names} do not match "
                f"PostingSourceEnum values {enum_values}"
            )
            assert len(db_rows) == len(PostingSourceEnum), (
                f"PostingSource has {len(db_rows)} rows but PostingSourceEnum "
                f"has {len(PostingSourceEnum)} members"
            )


class TestLedgerAccountKindRefCache:
    """Tests for ref_cache ledger-account-kind resolution (Step 4 discriminator)."""

    def test_ledger_account_kind_ref_cache(self, app, db):
        """ref_cache.ledger_account_kind_id() returns a distinct positive int
        for every LedgerAccountKindEnum member.

        The explicit row-kind discriminator added in Build-Order Step 4 must
        resolve every member (the four existing chart kinds plus the three
        per-loan kinds) to a distinct positive ID, guarding that the enum
        ``.value`` strings match the seeded ``ref.ledger_account_kinds.name``
        rows and that no two members collapse onto one row.
        """
        with app.app_context():
            ids = {
                member: ref_cache.ledger_account_kind_id(member)
                for member in LedgerAccountKindEnum
            }
            for member, kind_id in ids.items():
                assert isinstance(kind_id, int), (
                    f"ledger_account_kind_id({member.name}) returned "
                    f"{type(kind_id)}, expected int"
                )
                assert kind_id > 0, (
                    f"{member.name} id should be positive, got {kind_id}"
                )
            assert len(set(ids.values())) == len(LedgerAccountKindEnum), (
                f"LedgerAccountKindEnum members must have distinct IDs; "
                f"got {ids}"
            )

    def test_ledger_account_kind_enum_matches_db(self, app, db):
        """Every LedgerAccountKindEnum member has exactly one DB row and
        every DB row has a member.  No extra rows, no missing rows.
        """
        with app.app_context():
            db_rows = db.session.query(LedgerAccountKind).all()
            db_names = {row.name for row in db_rows}
            enum_values = {member.value for member in LedgerAccountKindEnum}

            assert db_names == enum_values, (
                f"LedgerAccountKind DB rows {db_names} do not match "
                f"LedgerAccountKindEnum values {enum_values}"
            )
            assert len(db_rows) == len(LedgerAccountKindEnum), (
                f"LedgerAccountKind has {len(db_rows)} rows but "
                f"LedgerAccountKindEnum has {len(LedgerAccountKindEnum)} "
                f"members"
            )

    def test_ref_cache_fails_on_missing_ledger_account_kind(self, app, db):
        """ref_cache.init() raises RuntimeError when a kind row is missing.

        Proves the enum<->seed parity gate fires for the new discriminator
        ref table exactly as it does for the long-standing Status table:
        deleting the 'linked' row leaves LedgerAccountKindEnum.LINKED
        unresolvable, which must be a fatal startup error, not a silent skip.
        """
        with app.app_context():
            linked = (
                db.session.query(LedgerAccountKind)
                .filter_by(name="linked")
                .one()
            )
            db.session.delete(linked)
            db.session.flush()

            with pytest.raises(RuntimeError, match="linked"):
                ref_cache.init(db.session)

            # Roll back so other tests aren't affected, then re-init clean.
            db.session.rollback()
            ref_cache.init(db.session)

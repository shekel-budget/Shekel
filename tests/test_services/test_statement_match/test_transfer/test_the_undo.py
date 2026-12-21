"""Undo takes back a transfer the button made only with the last bank line matched to it.

task#5270 of step#5047, ruling#5259 and ruling#5423.  The worked case: a
-$500.00 line on Checking, five days into the paycheck, pressed TRANSFER to
Savings, makes a $500.00 transfer; Savings' own +$500.00 line, two days
later, matches its other side.  Undoing a line with the other still matched
frees the line and hands the record to the other act; undoing the last one
removes the transfer and its one-time definition.  A transfer the owner has
edited stays, and only the line comes free.
"""

from decimal import Decimal

from app.extensions import db
from app.models.recurrence_rule import RecurrenceRule
from app.models.statement_match import StatementMatchCreation
from app.models.template_amount_version import TemplateAmountVersion
from app.services import statement_match, transfer_service
from app.services.statement_import import delete_import
from app.services.statement_match._release import planned_removals
from app.services.statement_match._subjects import RowKind
from app.services.statement_match._removals import ReleasedMatch
from app.routes.accounts._statement_release import _release_report

from .._builders import a_bank_line, a_scope, a_submission, an_import
from ._helpers import (
    MOVED,
    a_day,
    a_savings,
    balance_of,
    definitions_of,
    make,
    matches_of,
    transfers_of,
)


def _pressed(seed_user):
    """Press TRANSFER on Checking's -$500.00 line of day 5, naming Savings.

    Returns:
        ``(savings, checking_import, made)``: the other account, the import
        the line came in, and the door's :class:`MadeTransfer`.
    """
    savings = a_savings(seed_user)
    statement = an_import(seed_user)
    line = a_bank_line(
        seed_user, statement, amount=str(-MOVED), posted_on=a_day(seed_user),
        description="ONLINE TRANSFER",
    )
    made = make(seed_user, line, savings)
    db.session.commit()
    return savings, statement, made


def _matched_on_savings(seed_user, savings, *, offset=7):
    """Match Savings' +$500.00 line, *offset* days in, to the transfer's Savings side.

    Returns:
        ``(accepted, savings_import)``.
    """
    (transfer,) = transfers_of(seed_user)
    statement = an_import(seed_user, savings)
    theirs = a_bank_line(
        seed_user, statement, amount=str(MOVED),
        posted_on=a_day(seed_user, offset), description="ONLINE TRANSFER",
    )
    scope = a_scope(seed_user, savings)
    accepted = statement_match.accept_match(
        a_submission(scope, lines=[theirs], transfers=[transfer]), scope,
    )
    db.session.commit()
    return accepted, statement


def _undo(seed_user, account, match_id):
    """Undo one act on *account*, committed, and return what it did."""
    released = statement_match.release_match(
        match_id, seed_user["user"].id, account.id,
    )
    db.session.commit()
    db.session.expire_all()
    return released


def _record():
    """Return the one record of a made transfer, or ``None``."""
    return db.session.query(StatementMatchCreation).one_or_none()


def _balances(seed_user, savings):
    """Return ``(Checking, Savings)`` at the close of day 8."""
    day = a_day(seed_user, 8)
    return (
        balance_of(seed_user, seed_user["account"], day),
        balance_of(seed_user, savings, day),
    )


def _rename(seed_user, transfer):
    """The owner renames the transfer, as the Transfers page would."""
    transfer_service.update_transfer(
        transfer.id, seed_user["user"].id, name="Rainy day savings",
    )
    db.session.commit()


class TestWithNoOtherLineItGoes:
    """The only line matched to it: the undo removes the transfer and its definition."""

    def test_the_transfer_its_definition_and_its_price_go(
        self, app, db, seed_user,
    ):
        """Back to no transfer, no definition, no price version, no act."""
        savings, _, made = _pressed(seed_user)

        released = _undo(seed_user, seed_user["account"], made.match_id)

        assert transfers_of(seed_user) == []
        assert definitions_of(seed_user) == []
        assert db.session.query(TemplateAmountVersion).filter(
            TemplateAmountVersion.transfer_template_id.isnot(None),
        ).count() == 0
        assert matches_of(seed_user) == []
        assert savings.id is not None

        # One transfer removed, which Checking stops recording as -$500.00.
        assert (released.removed_rows, released.removed_cash) == (
            1, Decimal("-500.00"),
        )
        assert released.kept_transfers == 0

    def test_the_money_comes_back_on_BOTH_accounts(self, app, db, seed_user):
        """Checking +$500.00 and Savings -$500.00 against the pressed books."""
        savings = a_savings(seed_user)
        db.session.commit()
        before = _balances(seed_user, savings)
        statement = an_import(seed_user)
        line = a_bank_line(
            seed_user, statement, amount=str(-MOVED),
            posted_on=a_day(seed_user), description="ONLINE TRANSFER",
        )
        made = make(seed_user, line, savings)
        db.session.commit()
        # Pressed: Checking -500.00, Savings +500.00.
        assert _balances(seed_user, savings) == (
            before[0] - MOVED, before[1] + MOVED,
        )

        _undo(seed_user, seed_user["account"], made.match_id)

        assert _balances(seed_user, savings) == before

    def test_the_screen_says_what_the_undo_removes_BEFORE_it(
        self, app, db, seed_user,
    ):
        """The act's band and the import page both name the transfer at -$500.00."""
        _, _, made = _pressed(seed_user)
        (transfer,) = transfers_of(seed_user)
        (match,) = matches_of(seed_user)

        planned = planned_removals(match)
        folded = statement_match.removals_by_match(
            seed_user["user"].id, seed_user["account"].id, {made.match_id},
        )[made.match_id]

        for removals in (planned, folded):
            assert removals.refusal is None
            assert [
                (row.kind, row.row_id, row.label, row.cash_amount)
                for row in removals.rows
            ] == [(RowKind.LEG, transfer.id, transfer.name, Decimal("-500.00"))]


class TestItGoesWithTheLastLine:
    """ruling#5259: Savings' line matched too, the transfer goes with the last of the two."""

    def test_undoing_the_PRESSED_line_keeps_it_and_hands_the_record_on(
        self, app, db, seed_user,
    ):
        """Checking's line comes free; the transfer stays; Savings' act holds the record."""
        savings, _, made = _pressed(seed_user)
        accepted, _ = _matched_on_savings(seed_user, savings)
        before = _balances(seed_user, savings)

        released = _undo(seed_user, seed_user["account"], made.match_id)

        (transfer,) = transfers_of(seed_user)
        assert len(definitions_of(seed_user)) == 1
        assert [act.id for act in matches_of(seed_user)] == [accepted.match_id]
        record = _record()
        assert (record.match_id, record.account_id, record.transfer_id) == (
            accepted.match_id, savings.id, transfer.id,
        )
        assert (released.removed_rows, released.kept_transfers) == (0, 1)
        # Nothing left the books: both sides still record the $500.00.
        assert _balances(seed_user, savings) == before

    def test_then_undoing_the_OTHER_line_removes_it(self, app, db, seed_user):
        """Savings' act now holds the record, so its undo is the last: +$500.00 leaves Savings."""
        savings, _, made = _pressed(seed_user)
        accepted, _ = _matched_on_savings(seed_user, savings)
        _undo(seed_user, seed_user["account"], made.match_id)

        released = _undo(seed_user, savings, accepted.match_id)

        assert transfers_of(seed_user) == []
        assert definitions_of(seed_user) == []
        assert (released.removed_rows, released.removed_cash) == (
            1, Decimal("500.00"),
        )

    def test_the_other_order_removes_it_with_the_PRESSED_line(
        self, app, db, seed_user,
    ):
        """Savings undone first takes nothing back; Checking's undo then removes it."""
        savings, _, made = _pressed(seed_user)
        accepted, _ = _matched_on_savings(seed_user, savings)

        first = _undo(seed_user, savings, accepted.match_id)

        assert len(transfers_of(seed_user)) == 1
        assert (first.removed_rows, first.kept_transfers) == (0, 0)

        last = _undo(seed_user, seed_user["account"], made.match_id)

        assert transfers_of(seed_user) == []
        assert definitions_of(seed_user) == []
        assert (last.removed_rows, last.removed_cash) == (1, Decimal("-500.00"))


class TestMatchingTheOtherLineIsNotAnEdit:
    """The match's own write restamps the record, and only a record still current."""

    def test_the_match_moves_the_revision_and_the_record_follows(
        self, app, db, seed_user,
    ):
        """Savings' day 7 is not the borrowed day 5, so the transfer is written."""
        savings, _, _ = _pressed(seed_user)
        (transfer,) = transfers_of(seed_user)
        pressed_at = transfer.version_id
        assert _record().created_version_id == pressed_at

        _matched_on_savings(seed_user, savings)

        db.session.expire_all()
        assert transfer.version_id != pressed_at
        assert _record().created_version_id == transfer.version_id

    def test_an_edit_made_BEFORE_the_match_is_not_restamped(
        self, app, db, seed_user,
    ):
        """Renamed, then matched: the record keeps the revision the press left."""
        savings, _, _ = _pressed(seed_user)
        (transfer,) = transfers_of(seed_user)
        pressed_at = transfer.version_id
        _rename(seed_user, transfer)

        _matched_on_savings(seed_user, savings)

        db.session.expire_all()
        assert _record().created_version_id == pressed_at
        assert transfer.version_id != pressed_at

    def test_so_the_last_undo_after_an_EARLIER_edit_keeps_it(
        self, app, db, seed_user,
    ):
        """Renamed, matched, both undone: the rename made it the owner's, so it stays."""
        savings, _, made = _pressed(seed_user)
        (transfer,) = transfers_of(seed_user)
        _rename(seed_user, transfer)
        accepted, _ = _matched_on_savings(seed_user, savings)
        _undo(seed_user, seed_user["account"], made.match_id)

        released = _undo(seed_user, savings, accepted.match_id)

        assert [kept.name for kept in transfers_of(seed_user)] == [
            "Rainy day savings",
        ]
        assert (released.removed_rows, released.kept_transfers) == (0, 1)


class TestAnEditedTransferIsTheOwners:
    """ruling#5423: the undo frees the line and keeps a transfer the owner has made theirs."""

    def test_a_RENAMED_transfer_stays_and_only_the_line_comes_free(
        self, app, db, seed_user,
    ):
        """No refusal: the act and its record go, the transfer and its definition stay."""
        savings, _, made = _pressed(seed_user)
        (transfer,) = transfers_of(seed_user)
        _rename(seed_user, transfer)
        before = _balances(seed_user, savings)
        (match,) = matches_of(seed_user)
        planned = planned_removals(match)
        assert (planned.rows, planned.refusal) == ((), None)

        released = _undo(seed_user, seed_user["account"], made.match_id)

        assert [kept.name for kept in transfers_of(seed_user)] == [
            "Rainy day savings",
        ]
        assert len(definitions_of(seed_user)) == 1
        assert matches_of(seed_user) == []
        assert _record() is None
        assert (released.removed_rows, released.kept_transfers) == (0, 1)
        assert _balances(seed_user, savings) == before

    def test_a_definition_given_a_CADENCE_keeps_its_transfer(
        self, app, db, seed_user,
    ):
        """A recurring definition's occurrence is not the one-time transfer the act made."""
        _, _, _ = _pressed(seed_user)
        (transfer,) = transfers_of(seed_user)
        (match,) = matches_of(seed_user)
        with db.session.no_autoflush:
            transfer.template.recurrence_rule = RecurrenceRule(
                starts_on=a_day(seed_user),
            )
            assert transfer.version_id == _record().created_version_id

            planned = planned_removals(match)

        assert (planned.rows, planned.kept_transfers) == ((), 1)
        db.session.rollback()


class TestDeletingTheImportsInEitherOrder:
    """``statement_import`` deletes an import through the same undo: the transfer goes with the last."""

    def test_the_checking_import_then_the_savings_one(self, app, db, seed_user):
        """Checking's deleted first keeps it; Savings' then removes it, +$500.00 off Savings."""
        savings, checking_import, _ = _pressed(seed_user)
        _, savings_import = _matched_on_savings(seed_user, savings)

        first = delete_import(
            checking_import.id, seed_user["user"].id, seed_user["account"].id,
        )
        db.session.commit()

        assert len(transfers_of(seed_user)) == 1
        assert first.rows_removed == 0

        last = delete_import(
            savings_import.id, seed_user["user"].id, savings.id,
        )
        db.session.commit()

        assert transfers_of(seed_user) == []
        assert definitions_of(seed_user) == []
        assert (last.rows_removed, last.cash_removed) == (1, Decimal("500.00"))

    def test_the_savings_import_then_the_checking_one(self, app, db, seed_user):
        """Savings' deleted first takes nothing; Checking's then removes it, -$500.00."""
        savings, checking_import, _ = _pressed(seed_user)
        _, savings_import = _matched_on_savings(seed_user, savings)

        first = delete_import(
            savings_import.id, seed_user["user"].id, savings.id,
        )
        db.session.commit()

        assert len(transfers_of(seed_user)) == 1
        assert first.rows_removed == 0

        last = delete_import(
            checking_import.id, seed_user["user"].id, seed_user["account"].id,
        )
        db.session.commit()

        assert transfers_of(seed_user) == []
        assert definitions_of(seed_user) == []
        assert (last.rows_removed, last.cash_removed) == (
            1, Decimal("-500.00"),
        )


class TestTheReceipt:
    """The undo's flash says a transfer it made was kept."""

    def test_a_kept_transfer_is_SAID(self):
        """One kept transfer adds its sentence; none adds nothing."""
        kept = ReleasedMatch(
            released_count=2, removed_rows=0, removed_cash=Decimal("0.00"),
            kept_containers=0, kept_transfers=1,
        )
        none = ReleasedMatch(
            released_count=2, removed_rows=0, removed_cash=Decimal("0.00"),
            kept_containers=0, kept_transfers=0,
        )

        assert _release_report(kept)[0].endswith(
            "  1 transfer(s) it made were kept: another account's line is "
            "still matched to it, or you have edited it since."
        )
        assert "transfer(s) it made" not in _release_report(none)[0]

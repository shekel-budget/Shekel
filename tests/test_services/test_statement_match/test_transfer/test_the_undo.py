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
from app.models.statement_import import BankStatementLine
from app.models.template_amount_version import TemplateAmountVersion
from app.services import statement_match, transfer_service
from app.services.statement_import import delete_import
from app.services.statement_match._acts import shares_named
from app.services.statement_match._release import planned_removals
from app.services.statement_match._subjects import RowKind
from app.services.statement_match._removals import ReleasedMatch
from app.services.template_amount_service import amount_versions
from app.routes.accounts._statement_release import _release_report

from tests._events import Plan, all_made, matches
from tests._form_controls import enabled_form_controls

from .._builders import a_bank_line, a_scope, a_submission, an_import
from ._helpers import (
    MOVED,
    a_day,
    a_savings,
    balance_of,
    definitions_of,
    make,
    the_stored_match,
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
    """Return the one record of a made transfer, as stored now."""
    (record,) = all_made()
    return record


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


def _saved_on_the_page(auth_client, transfer, **typed):
    """The owner saves the transfer's DEFINITION on the Transfers page, as a browser posts it.

    Every control the edit form renders, as rendered, with *typed* over
    it, through the page's own POST (task#5699).  The button gave the
    definition no category, and the select says so and posts none until the
    owner picks one (step#6229).

    Args:
        auth_client: The signed-in owner's client.
        transfer: The transfer the button made.
        **typed: Each control the owner changes, by name, as text.
    """
    action = f"/transfers/{transfer.transfer_template_id}"
    page = auth_client.get(f"{action}/edit").get_data(as_text=True)
    posted = enabled_form_controls(page, action)
    posted.update({name: [value] for name, value in typed.items()})

    response = auth_client.post(action, data=posted)

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/transfers")
    db.session.expire_all()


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
        assert not matches()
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
        match = the_stored_match()

        planned = planned_removals(match, shares_named((match,))[match.id])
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
        _matched_on_savings(seed_user, savings)
        [savings_line] = db.session.query(BankStatementLine).filter_by(account_id=savings.id)
        before = _balances(seed_user, savings)

        released = _undo(seed_user, seed_user["account"], made.match_id)

        (transfer,) = transfers_of(seed_user)
        assert len(definitions_of(seed_user)) == 1
        (match,) = matches()
        assert (match.account_id, match.line_ids) == (savings.id, {savings_line.id})
        record = _record()
        assert (record.line_ids, record.account_id, record.what) == (
            {savings_line.id}, savings.id, Plan(transfer.id, is_transfer=True),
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
        assert _record().version == pressed_at

        _matched_on_savings(seed_user, savings)

        db.session.expire_all()
        assert transfer.version_id != pressed_at
        assert _record().version == transfer.version_id

    def test_the_match_never_writes_the_DEFINITION(self, app, db, seed_user):
        """task#5699: its revision stands, so the record's needs no restamp.

        The premise ``money_writer.attach`` rests on (``Joined.still_unedited``);
        ``test_the_paying_day`` pins it for the match that moves the
        transfer.
        """
        savings, _, _ = _pressed(seed_user)
        (definition,) = definitions_of(seed_user)
        pressed_at = definition.version_id
        assert _record().definition_version == pressed_at

        _matched_on_savings(seed_user, savings)

        db.session.expire_all()
        assert definition.version_id == pressed_at
        assert _record().definition_version == pressed_at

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
        assert _record().version == pressed_at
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


class TestOneMatchOverTwoMadeTransfers:
    """One Savings match naming both transfers' sides restamps only the record still current.

    Two -$500.00 lines on Checking, each pressed TRANSFER to Savings, make
    two transfers; the second is renamed, so its record is stale.  Savings'
    two +$500.00 lines of day 7 are then matched to both sides in ONE act,
    which writes both transfers (day 7 is not the borrowed day 5), so the
    restamp walks two records and must skip the stale one
    (``MadeTransfers.current`` names the others).
    """

    def _both_pressed_the_second_renamed(self, seed_user):
        """Press both lines, rename the second transfer, and match both on Savings at once.

        Returns:
            ``(savings, acts, transfers, pressed_at, accepted)``: the acts
            and transfers in press order, each transfer's revision as its
            press left it, and the Savings match.
        """
        savings = a_savings(seed_user)
        statement = an_import(seed_user)
        acts = []
        for ordinal in (0, 1):
            line = a_bank_line(
                seed_user, statement, amount=str(-MOVED),
                posted_on=a_day(seed_user), description="ONLINE TRANSFER",
                sequence_in_group=ordinal,
            )
            acts.append(make(seed_user, line, savings))
            db.session.commit()
        transfers = transfers_of(seed_user)
        pressed_at = [transfer.version_id for transfer in transfers]
        _rename(seed_user, transfers[1])

        theirs_import = an_import(seed_user, savings)
        theirs = [
            a_bank_line(
                seed_user, theirs_import, amount=str(MOVED),
                posted_on=a_day(seed_user, 7), description="ONLINE TRANSFER",
                sequence_in_group=ordinal,
            )
            for ordinal in (0, 1)
        ]
        scope = a_scope(seed_user, savings)
        accepted = statement_match.accept_match(
            a_submission(scope, lines=theirs, transfers=transfers), scope,
        )
        db.session.commit()
        db.session.expire_all()
        return savings, acts, transfers, pressed_at, accepted

    @staticmethod
    def _record_of(transfer):
        """Return the record of the button's act naming *transfer*."""
        (record,) = [
            made for made in all_made()
            if made.what == Plan(transfer.id, is_transfer=True)
        ]
        return record

    def test_the_current_record_follows_and_the_stale_one_keeps_its_press(
        self, app, db, seed_user,
    ):
        """The first record reads the match's revision; the renamed one's stays at its press."""
        _, _, transfers, pressed_at, _ = (
            self._both_pressed_the_second_renamed(seed_user)
        )
        current, renamed = transfers

        # The match wrote both, and the rename had already moved the second.
        assert current.version_id != pressed_at[0]
        assert renamed.version_id != pressed_at[1]
        assert self._record_of(current).version == (
            current.version_id
        )
        assert self._record_of(renamed).version == pressed_at[1]

    def test_so_the_last_undo_removes_the_unedited_one_and_keeps_the_renamed(
        self, app, db, seed_user,
    ):
        """Both Checking acts undone hand their records on; Savings' undo removes one."""
        savings, acts, transfers, _, accepted = (
            self._both_pressed_the_second_renamed(seed_user)
        )
        for act in acts:
            _undo(seed_user, seed_user["account"], act.match_id)

        released = _undo(seed_user, savings, accepted.match_id)

        assert [kept.id for kept in transfers_of(seed_user)] == [
            transfers[1].id,
        ]
        assert [kept.name for kept in transfers_of(seed_user)] == [
            "Rainy day savings",
        ]
        # The unedited transfer goes, which Savings stops recording as
        # +$500.00; the renamed one stays.
        assert (released.removed_rows, released.removed_cash) == (
            1, Decimal("500.00"),
        )
        assert released.kept_transfers == 1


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
        match = the_stored_match()
        planned = planned_removals(match, shares_named((match,))[match.id])
        assert (planned.rows, planned.refusal) == ((), None)

        released = _undo(seed_user, seed_user["account"], made.match_id)

        assert [kept.name for kept in transfers_of(seed_user)] == [
            "Rainy day savings",
        ]
        assert len(definitions_of(seed_user)) == 1
        assert not matches()
        assert not all_made()
        assert (released.removed_rows, released.kept_transfers) == (0, 1)
        assert _balances(seed_user, savings) == before

    def test_a_definition_given_a_CADENCE_keeps_its_transfer(
        self, app, db, seed_user,
    ):
        """A recurring definition's occurrence is not the one-time transfer the act made."""
        _, _, _ = _pressed(seed_user)
        (transfer,) = transfers_of(seed_user)
        match = the_stored_match()
        with db.session.no_autoflush:
            transfer.template.recurrence_rule = RecurrenceRule(
                starts_on=a_day(seed_user),
            )
            assert transfer.version_id == _record().version

            planned = planned_removals(match, shares_named((match,))[match.id])

        assert (planned.rows, planned.kept_transfers) == ((), 1)
        db.session.rollback()


class TestAnEditOnTheTransfersPageIsTheOwners:
    """task#5699, ruling#5423: the page edits the DEFINITION, which makes the transfer theirs.

    A save there reaches only a Projected transfer
    (``routes/transfers/_instances.non_repeating_live_transfers``), so it
    writes nothing of the transfer the button settled, whose revision
    stands.  The record keeps the definition's revision beside it, and the
    undo reads both.  Each case drives the page's own POST, every control as
    the form renders it, the owner's change typed over it.
    """

    def _undone_and_kept(self, seed_user, savings, made, transfer):
        """Undo the press, and assert the line alone came free.

        Returns:
            The kept definition.
        """
        before = _balances(seed_user, savings)

        released = _undo(seed_user, seed_user["account"], made.match_id)

        assert [kept.id for kept in transfers_of(seed_user)] == [transfer.id]
        (definition,) = definitions_of(seed_user)
        assert not matches()
        assert not all_made()
        assert (released.removed_rows, released.kept_transfers) == (0, 1)
        # Nothing left the books: Checking still -$500.00, Savings +$500.00.
        assert _balances(seed_user, savings) == before
        return definition

    def test_a_RENAME_there_keeps_the_transfer(
        self, app, db, seed_user, auth_client,
    ):
        """The settled transfer's revision stands; the definition's moved, which the undo reads."""
        savings, _, made = _pressed(seed_user)
        (transfer,) = transfers_of(seed_user)
        pressed_at = transfer.version_id

        _saved_on_the_page(auth_client, transfer, name="Rainy day savings")

        assert transfer.version_id == pressed_at
        self._undone_and_kept(seed_user, savings, made, transfer)
        assert [kept.name for kept in definitions_of(seed_user)] == [
            "Rainy day savings",
        ]

    def test_a_CATEGORY_there_keeps_the_transfer(
        self, app, db, seed_user, auth_client,
    ):
        """The button gave it none; the owner files it under Groceries."""
        savings, _, made = _pressed(seed_user)
        (transfer,) = transfers_of(seed_user)
        groceries = seed_user["categories"]["Groceries"].id

        _saved_on_the_page(auth_client, transfer, category_id=str(groceries))

        definition = self._undone_and_kept(seed_user, savings, made, transfer)
        assert definition.category_id == groceries

    def test_a_PRICE_there_keeps_the_transfer(
        self, app, db, seed_user, auth_client,
    ):
        """$450.00 stated on the definition; the books keep the bank's $500.00 on both sides.

        The category stays the none the button left.  That a price alone
        moves the definition's revision is
        ``test_a_price_edit_bumps_the_definitions_counter``'s.
        """
        savings, _, made = _pressed(seed_user)
        (transfer,) = transfers_of(seed_user)
        pressed = _balances(seed_user, savings)

        _saved_on_the_page(auth_client, transfer, amount="450.00")

        # Each settled side keeps its recorded $500.00: Checking 1,000.00 -
        # 500.00 = 500.00, Savings 1,000.00 + 500.00 = 1,500.00.
        assert pressed == _balances(seed_user, savings) == (
            Decimal("500.00"), Decimal("1500.00"),
        )
        definition = self._undone_and_kept(seed_user, savings, made, transfer)
        assert amount_versions(definition)[-1].amount == Decimal("450.00")

    def test_one_made_BEFORE_the_other_sides_match_survives_it(
        self, app, db, seed_user, auth_client,
    ):
        """Renamed there, then Savings matched, both undone: the last undo keeps it."""
        savings, _, made = _pressed(seed_user)
        (transfer,) = transfers_of(seed_user)
        pressed_at = _record().definition_version
        _saved_on_the_page(auth_client, transfer, name="Rainy day savings")

        accepted, _ = _matched_on_savings(seed_user, savings)

        assert _record().definition_version == pressed_at
        _undo(seed_user, seed_user["account"], made.match_id)
        released = _undo(seed_user, savings, accepted.match_id)
        assert [kept.id for kept in transfers_of(seed_user)] == [transfer.id]
        assert [kept.name for kept in definitions_of(seed_user)] == [
            "Rainy day savings",
        ]
        assert (released.removed_rows, released.kept_transfers) == (0, 1)


class TestDeletingTheImportsInEitherOrder:
    """``statement_import`` deletes an import by the same undo: the transfer goes with the last."""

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

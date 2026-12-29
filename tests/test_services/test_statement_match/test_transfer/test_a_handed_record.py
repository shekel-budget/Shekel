"""A record an act was handed says so: task#5650 of step#5047, finding#5644.

The worked case is ``test_the_undo``'s: a -$500.00 line on Checking, five
days into the paycheck, pressed TRANSFER to Savings, makes a $500.00
transfer; Savings' own +$500.00 line, two days later, matches its other side.
Undoing Checking's act hands the record to Savings' act (ruling#5259), which
only MATCHED the transfer.  So the record says it was handed
(``Made.handed_on``), the act stays a MATCH, and what its
undo removes or keeps is a transfer a Transfer press made, never a row this
match created.
"""

from decimal import Decimal

from app.extensions import db
from app.routes.accounts._statement_release import _release_report
from app.services import statement_match, transfer_service
from app.services.statement_match import RowKind, accepted_register, ReleasedMatch, Verb
from app.services.statement_match._acts import shares_named
from app.services.statement_match._release import planned_removals
from app.services.statement_match._removals import InheritedTransfers
from app.services.statement_match._sentence import for_accepted
from tests._empty import EMPTY_LIST, EMPTY_TUPLE
from tests._events import all_made
from tests._made_transfers import MOVED, a_savings, make_transfer, transfers_of
from tests._match_submission import a_submission
from tests._plans import day_of
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, an_import

from ._helpers import the_stored_match


def _pressed(seed_user):
    """Press TRANSFER on Checking's -$500.00 line of day 5, naming Savings.

    Returns:
        ``(savings, line, made)``: the other account, the pressed line and
        the door's :class:`MadeTransfer`.
    """
    savings = a_savings(seed_user)
    line = a_bank_line(
        seed_user, an_import(seed_user), amount=str(-MOVED),
        posted_on=day_of(seed_user, 5), description="ONLINE TRANSFER",
    )
    made = make_transfer(seed_user, line, savings)
    db.session.commit()
    return savings, line, made


def _matched(seed_user, account, line):
    """Match *line*, on *account*'s statement, to the one transfer's side there."""
    (transfer,) = transfers_of(seed_user)
    scope = a_scope(seed_user, account)
    accepted = statement_match.accept_match(
        a_submission(scope, lines=[line], transfers=[transfer]), scope,
    )
    db.session.commit()
    return accepted


def _savings_line(seed_user, savings):
    """Stage Savings' +$500.00 line, seven days in."""
    return a_bank_line(
        seed_user, an_import(seed_user, savings), amount=str(MOVED),
        posted_on=day_of(seed_user, 7), description="ONLINE TRANSFER",
    )


def _undo(seed_user, account, match_id):
    """Undo one act on *account*, committed, and return what it did."""
    released = statement_match.release_match(
        match_id, seed_user["user"].id, account.id,
    )
    db.session.commit()
    db.session.expire_all()
    return released


def _handed_to_savings(seed_user):
    """Press on Checking, match Savings' line, undo Checking's act.

    Returns:
        ``(savings, checking_line, savings_act)``: Savings' act now holds the
        record.
    """
    savings, line, made = _pressed(seed_user)
    accepted = _matched(seed_user, savings, _savings_line(seed_user, savings))
    _undo(seed_user, seed_user["account"], made.match_id)
    return savings, line, accepted


def _record():
    """Return the one record of a made transfer, as stored now."""
    (record,) = all_made()
    return record


def _verb_on(seed_user, account):
    """Return the one accepted act's verb on *account*, and its card's first word."""
    (group,) = accepted_register(
        seed_user["user"].id, account.id, limit=None,
    ).shown
    return group.verb, for_accepted(group)[0].text


class TestTheHandOverSaysSo:
    """``release_match`` marks the record it hands on, and only that one."""

    def test_the_pressed_record_is_its_acts_own_until_it_is_handed(self, seed_user):
        """False after the press and after Savings' match; true once on Savings' act."""
        savings, line, made = _pressed(seed_user)
        assert (_record().line_ids, _record().handed_on) == ({line.id}, False)
        savings_line = _savings_line(seed_user, savings)
        _matched(seed_user, savings, savings_line)
        assert (_record().line_ids, _record().handed_on) == ({line.id}, False)

        _undo(seed_user, seed_user["account"], made.match_id)

        record = _record()
        assert (record.line_ids, record.account_id, record.handed_on) == (
            {savings_line.id}, savings.id, True,
        )

    def test_a_record_handed_twice_still_says_so(self, seed_user):
        """Checking's line matched again, Savings' undone: the record passes back, still handed.

        The act that made the transfer is gone after the first pass, so no
        act holding the record afterwards made it.
        """
        savings, line, accepted = _handed_to_savings(seed_user)
        _matched(seed_user, seed_user["account"], line)

        _undo(seed_user, savings, accepted.match_id)

        record = _record()
        assert (record.line_ids, record.handed_on) == ({line.id}, True)
        assert _verb_on(seed_user, seed_user["account"]) == (
            Verb.MATCH, "Matched",
        )


class TestTheActHandedItOnlyMatchedIt:
    """``_accepted_view._made_by``: a handed record is not one the act made."""

    def test_the_pressing_act_opens_on_transferred(self, seed_user):
        """The control: the act whose press made the transfer is a TRANSFER."""
        _pressed(seed_user)

        assert _verb_on(seed_user, seed_user["account"]) == (
            Verb.TRANSFER, "Transferred",
        )

    def test_the_act_handed_it_still_opens_on_matched(self, seed_user):
        """Savings' act holds the record now, and it is still a MATCH."""
        savings, _, _ = _handed_to_savings(seed_user)

        assert _verb_on(seed_user, savings) == (Verb.MATCH, "Matched")


class TestItsUndoSaysWhoMadeTheTransfer:
    """The undo's one derivation, and what the door reports, split by who made each."""

    def test_the_plan_puts_the_transfer_in_the_inherited_share(self, seed_user):
        """Nothing this match created; one transfer a press made, +$500.00 on Savings."""
        savings, _, accepted = _handed_to_savings(seed_user)
        (transfer,) = transfers_of(seed_user)
        act = the_stored_match()
        assert act.id == accepted.match_id

        planned = planned_removals(act, shares_named((act,))[act.id])

        assert planned.made.rows == EMPTY_TUPLE
        assert [
            (row.kind, row.row_id, row.cash_amount, row.inherited)
            for row in planned.inherited.rows
        ] == [(RowKind.LEG, transfer.id, MOVED, True)]
        # Savings stops recording the +$500.00 that arrived.
        assert (planned.inherited.cash_amount, planned.cash_amount) == (
            Decimal("500.00"), Decimal("500.00"),
        )
        assert planned.made.moves_money is False
        assert planned.inherited.moves_money is True
        assert savings.id == act.account_id

    def test_the_pressing_acts_plan_is_all_its_own(self, seed_user):
        """The control: the press's own undo puts its transfer in the MADE share."""
        _pressed(seed_user)
        act = the_stored_match()

        planned = planned_removals(act, shares_named((act,))[act.id])

        assert planned.inherited.rows == EMPTY_TUPLE
        # Checking stops recording the -$500.00 that left.
        assert [
            (row.cash_amount, row.inherited) for row in planned.made.rows
        ] == [(-MOVED, False)]

    def test_the_door_reports_it_removed_an_inherited_transfer(self, seed_user):
        """Removed 1, all of it inherited: +$500.00 off Savings, nothing made."""
        savings, _, accepted = _handed_to_savings(seed_user)

        released = _undo(seed_user, savings, accepted.match_id)

        assert transfers_of(seed_user) == EMPTY_LIST
        assert (released.removed_rows, released.removed_cash) == (
            1, Decimal("500.00"),
        )
        assert released.inherited == InheritedTransfers(
            removed=1, removed_cash=Decimal("500.00"), kept=0,
        )
        assert (released.made_rows, released.made_cash) == (
            0, Decimal("0.00"),
        )

    def test_the_door_reports_it_kept_an_inherited_transfer(self, seed_user):
        """Renamed before the hand-over: the owner's, so it stays, and it was handed."""
        savings, _, made = _pressed(seed_user)
        (transfer,) = transfers_of(seed_user)
        transfer_service.update_transfer(
            transfer.id, seed_user["user"].id, name="Rainy day savings",
        )
        db.session.commit()
        accepted = _matched(
            seed_user, savings, _savings_line(seed_user, savings),
        )
        _undo(seed_user, seed_user["account"], made.match_id)

        released = _undo(seed_user, savings, accepted.match_id)

        assert [kept.name for kept in transfers_of(seed_user)] == [
            "Rainy day savings",
        ]
        assert (released.kept_transfers, released.kept_made) == (1, 0)
        assert released.inherited == InheritedTransfers(
            removed=0, removed_cash=Decimal("0.00"), kept=1,
        )

    def test_the_pressing_acts_kept_transfer_is_its_own(self, seed_user):
        """The control: Checking's undo with Savings' line matched keeps one it made."""
        savings, _, made = _pressed(seed_user)
        _matched(seed_user, savings, _savings_line(seed_user, savings))

        released = _undo(seed_user, seed_user["account"], made.match_id)

        assert (released.kept_transfers, released.kept_made) == (1, 1)
        assert released.inherited.kept == 0


class TestTheReceipt:
    """``_release_report``: the flash says who made what the undo removed and kept."""

    def test_an_inherited_removal_is_a_press_s_transfer(self):
        """No row the match created; one transfer a press made, +500.00."""
        released = ReleasedMatch(
            released_count=2, removed_rows=1, removed_cash=Decimal("500.00"),
            kept_containers=0, kept_transfers=0,
            inherited=InheritedTransfers(
                removed=1, removed_cash=Decimal("500.00"), kept=0,
            ),
        )

        message, category = _release_report(released)

        assert category == "info"
        assert message == (
            "Match undone.  Those statement lines are unexplained again.  Any row of "
            "your own is back at the amount and days you had entered, and one a match "
            "marked Paid stays Paid, on the bank's day.  It also removed the 1 "
            "transfer(s) made by a Transfer press, worth +500.00: that match "
            "was the last statement line still matched to each."
        )

    def test_an_inherited_keep_is_a_press_s_transfer(self):
        """One kept, inherited: no "it made" sentence, the press's instead."""
        released = ReleasedMatch(
            released_count=2, removed_rows=0, removed_cash=Decimal("0.00"),
            kept_containers=0, kept_transfers=1,
            inherited=InheritedTransfers(
                removed=0, removed_cash=Decimal("0.00"), kept=1,
            ),
        )

        message = _release_report(released)[0]

        assert "it made" not in message
        assert message.endswith(
            "  1 transfer(s) made by a Transfer press were kept: another "
            "account's line is still matched to it, or you have edited it "
            "since."
        )

    def test_a_made_removal_keeps_today_s_words(self):
        """The control: an act removing a transfer it made says it created it."""
        released = ReleasedMatch(
            released_count=2, removed_rows=1, removed_cash=Decimal("-500.00"),
            kept_containers=0, kept_transfers=0,
        )

        message = _release_report(released)[0]

        assert message.endswith(
            "  It also removed the 1 row(s) that match had created, worth "
            "-500.00."
        )
        assert "Transfer press" not in message

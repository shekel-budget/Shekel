"""The paycheck of a transfer the button made is the paying account's day's (ruling#5260).

task#5269 of step#5047.  Josh's worked case, on the seeded calendar of
two-week paychecks from 2026-01-02: payday Friday 2026-01-30, Checking shows
the $500.00 card payment on Thursday 01-29 and the card shows it on the
payday, 01-30.  Pressed on the card's line, the transfer starts in the 01-30
paycheck, due 01-30; matching Checking's line moves it to the 01-16 paycheck,
due 01-29, where a press on Checking's line would have put it.
"""

from datetime import date

import pytest

from app import ref_cache
from app.enums import AmountSourceEnum, SettledDayBasisEnum, StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.statement_match import StatementMatchCreation
from app.services import pay_calendar, statement_match, transfer_service
from app.services.amount_ownership import derived_ownership
from app.services.one_time_transfer import (
    OneTimeTransferToPlace,
    place_one_time_transfer,
)
from app.services.settle_day import SettleDay, recorded_settle_day
from app.utils.dates import display_today

from .._builders import a_scope, a_submission
from ._helpers import (
    MOVED,
    a_card,
    a_line,
    a_savings,
    make,
    matches_of,
    side_record,
    transfers_of,
)

#: The payday the worked case straddles: the seeded calendar's third.
PAYDAY = date(2026, 1, 30)
#: The day before it, the last of the paycheck before.
EVE = date(2026, 1, 29)


def _pressed_on_the_cards_line(seed_user, posted_on=PAYDAY):
    """Press TRANSFER on the card's +$500.00 line, naming Checking.

    Returns:
        ``(card, transfer)``: the card account and the transfer made, which
        runs Checking to the card.
    """
    card = a_card(seed_user)
    line = a_line(
        seed_user, account=card, amount=str(MOVED), posted_on=posted_on,
    )
    make(seed_user, line, seed_user["account"], account=card)
    db.session.commit()
    (transfer,) = transfers_of(seed_user)
    return card, transfer


def _match_on(seed_user, account, transfer, posted_on, amount):
    """Match *account*'s line of *amount* on *posted_on* to *transfer*'s side there.

    Returns:
        The :class:`~app.services.statement_match.AcceptedMatch`.
    """
    line = a_line(
        seed_user, account=account, amount=amount, posted_on=posted_on,
        ordinal=1,
    )
    return _match_line(seed_user, account, transfer, line)


def _match_line(seed_user, account, transfer, line):
    """Match *line*, already staged on *account*, to *transfer*'s side there.

    Returns:
        The :class:`~app.services.statement_match.AcceptedMatch`.
    """
    scope = a_scope(seed_user, account)
    accepted = statement_match.accept_match(
        a_submission(scope, lines=[line], transfers=[transfer]), scope,
    )
    db.session.commit()
    db.session.expire_all()
    return accepted


def _match_checking_line(seed_user, transfer, posted_on=EVE):
    """Match Checking's -$500.00 line on *posted_on* to *transfer*'s Checking side."""
    return _match_on(
        seed_user, seed_user["account"], transfer, posted_on, str(-MOVED),
    )


def _undo(seed_user, accepted):
    """Undo a match on Checking: the line is unexplained again, and the days stay."""
    statement_match.release_match(
        accepted.match_id, seed_user["user"].id, seed_user["account"].id,
    )
    db.session.commit()
    db.session.expire_all()


def _placed(transfer):
    """Return the transfer's paycheck id, due day and occurrence."""
    return (transfer.pay_period_id, transfer.due_date, transfer.occurs_on)


class TestMatchingThePayingLineMovesIt:
    """Pressed on the other account's line, it moves when the paying account's line is matched."""

    def test_it_moves_to_the_paycheck_of_the_day_the_money_LEFT(
        self, app, db, seed_user, seed_periods,
    ):
        """The worked case: from the 01-30 paycheck, due 01-30, to the 01-16 one, due 01-29."""
        _, transfer = _pressed_on_the_cards_line(seed_user)
        assert _placed(transfer) == (seed_periods[2].id, PAYDAY, PAYDAY)

        _match_checking_line(seed_user, transfer)

        # 01-29 is the last day of the paycheck starting 01-16.
        assert seed_periods[1].start_date == date(2026, 1, 16)
        assert _placed(transfer) == (seed_periods[1].id, EVE, EVE)

    def test_the_move_writes_the_transfer_ALONE_never_its_definition(
        self, app, db, seed_user, seed_periods,
    ):
        """task#5699: the definition's revision stands across the move, and the record's with it.

        The premise ``MadeTransfers.restamp`` rests on, restamping the
        transfer's revision alone while the undo reads both
        (``_made_transfers._unedited``): the move is the one match that
        writes the transfer's paycheck and due day.
        """
        _, transfer = _pressed_on_the_cards_line(seed_user)
        moved_from = transfer.version_id
        definition_at = transfer.template.version_id
        (record,) = db.session.query(StatementMatchCreation).all()
        assert record.created_definition_version_id == definition_at

        _match_checking_line(seed_user, transfer)

        assert _placed(transfer) == (seed_periods[1].id, EVE, EVE)
        assert transfer.version_id != moved_from
        assert transfer.template.version_id == definition_at
        assert (
            record.created_version_id, record.created_definition_version_id,
        ) == (transfer.version_id, definition_at)

    @pytest.mark.usefixtures("seed_periods")
    def test_each_side_keeps_its_own_banks_day(self, app, db, seed_user):
        """Checking's side is observed on 01-29 and the card's stays observed on 01-30."""
        card, transfer = _pressed_on_the_cards_line(seed_user)

        _match_checking_line(seed_user, transfer)

        assert recorded_settle_day(
            side_record(transfer, seed_user["account"]),
        ) == SettleDay(day=EVE, basis=SettledDayBasisEnum.OBSERVED)
        assert recorded_settle_day(side_record(transfer, card)) == SettleDay(
            day=PAYDAY, basis=SettledDayBasisEnum.OBSERVED,
        )
        assert transfer.status_id == ref_cache.status_id(StatusEnum.DONE)

    def test_in_ONE_paycheck_only_its_due_day_moves(
        self, app, db, seed_user, seed_periods,
    ):
        """Card's line 02-03, Checking's 02-02, both in the 01-30 paycheck: due 02-02."""
        _, transfer = _pressed_on_the_cards_line(
            seed_user, posted_on=date(2026, 2, 3),
        )

        _match_checking_line(seed_user, transfer, posted_on=date(2026, 2, 2))

        assert _placed(transfer) == (
            seed_periods[2].id, date(2026, 2, 2), date(2026, 2, 2),
        )

    def test_a_RENAMED_transfer_still_moves(
        self, app, db, seed_user, seed_periods,
    ):
        """The ruling is about a move: a rename moves its revision and not its paycheck."""
        _, transfer = _pressed_on_the_cards_line(seed_user)
        transfer_service.update_transfer(
            transfer.id, seed_user["user"].id, name="Card payment",
        )
        db.session.commit()

        _match_checking_line(seed_user, transfer)

        assert _placed(transfer) == (seed_periods[1].id, EVE, EVE)

    def test_UNDONE_and_matched_to_another_line_it_moves_again(
        self, app, db, seed_user, seed_periods,
    ):
        """Matched to 01-29, undone, then matched to 01-15: the 01-02 paycheck, due 01-15.

        The first match left Checking's side observed on 01-29 with the
        transfer there, so it is still where the code placed it.
        """
        _, transfer = _pressed_on_the_cards_line(seed_user)
        _undo(seed_user, _match_checking_line(seed_user, transfer))
        assert _placed(transfer) == (seed_periods[1].id, EVE, EVE)

        _match_checking_line(seed_user, transfer, posted_on=date(2026, 1, 15))

        assert _placed(transfer) == (
            seed_periods[0].id, date(2026, 1, 15), date(2026, 1, 15),
        )

    def test_a_day_TYPED_for_the_checking_side_does_not_stop_it(
        self, app, db, seed_user, seed_periods,
    ):
        """A side's day typed by hand is not a move of the transfer: it still moves."""
        _, transfer = _pressed_on_the_cards_line(seed_user)
        transfer_service.update_transfer(
            transfer.id, seed_user["user"].id,
            side_days=(transfer_service.SideDay(
                seed_user["account"].id,
                SettleDay(day=date(2026, 1, 28), basis=SettledDayBasisEnum.ENTERED),
            ),),
        )
        db.session.commit()
        assert _placed(transfer) == (seed_periods[2].id, PAYDAY, PAYDAY)

        _match_checking_line(seed_user, transfer)

        assert _placed(transfer) == (seed_periods[1].id, EVE, EVE)

    def test_one_set_back_to_PROJECTED_is_settled_and_moved(
        self, app, db, seed_user, seed_periods,
    ):
        """Setting it back keeps the act that made it, so matching Checking's line moves it.

        Its Checking side is offered as a planned leg then, so the match
        settles it, stating the move in the same call.
        """
        card, transfer = _pressed_on_the_cards_line(seed_user)
        transfer_service.update_transfer(
            transfer.id, seed_user["user"].id,
            status_id=ref_cache.status_id(StatusEnum.PROJECTED),
        )
        db.session.commit()
        assert len(matches_of(seed_user)) == 1

        _match_checking_line(seed_user, transfer)

        assert transfer.status_id == ref_cache.status_id(StatusEnum.DONE)
        assert _placed(transfer) == (seed_periods[1].id, EVE, EVE)
        assert recorded_settle_day(
            side_record(transfer, seed_user["account"]),
        ) == SettleDay(day=EVE, basis=SettledDayBasisEnum.OBSERVED)
        # The card's kept record lost its day at the revert, so it borrows
        # Checking's now.
        assert recorded_settle_day(side_record(transfer, card)) == SettleDay(
            day=EVE, basis=SettledDayBasisEnum.BORROWED,
        )


class TestWhatAMatchLeavesWhereItIs:
    """Only a transfer the button made, still where its press left it, moves."""

    def test_pressed_on_the_PAYING_line_it_is_already_there(
        self, app, db, seed_user, seed_periods,
    ):
        """Pressed on Checking's 01-29 line, the card's 01-30 line moves nothing."""
        card = a_card(seed_user)
        make(seed_user, a_line(seed_user, posted_on=EVE), card)
        db.session.commit()
        (transfer,) = transfers_of(seed_user)
        assert _placed(transfer) == (seed_periods[1].id, EVE, EVE)

        _match_on(seed_user, card, transfer, PAYDAY, str(MOVED))

        assert _placed(transfer) == (seed_periods[1].id, EVE, EVE)

    def test_one_the_owner_MOVED_stays(self, app, db, seed_user, seed_periods):
        """Moved to the 02-13 paycheck by hand, it stays there, due on the day of the move."""
        _, transfer = _pressed_on_the_cards_line(seed_user)
        transfer_service.update_transfer(
            transfer.id, seed_user["user"].id, pay_period_id=seed_periods[3].id,
        )
        db.session.commit()
        # A payment into a card moved to a paycheck that has started is due
        # today (ruling#2991, dev's since step#1033; ruling#5706 set this
        # case to it), and these tests' today is 03-20, after 02-13.
        moved_to = display_today()
        assert _placed(transfer) == (seed_periods[3].id, moved_to, moved_to)

        _match_checking_line(seed_user, transfer)

        assert _placed(transfer) == (seed_periods[3].id, moved_to, moved_to)

    def test_one_the_owner_moved_KEEPING_its_day_stays(
        self, app, db, seed_user, seed_periods,
    ):
        """Pressed on Savings' 02-03 line, moved to the 02-13 paycheck still due 02-03: it stays.

        02-03 is not its old paycheck's start, so the move kept the day
        (ruling R-BAL93), and only the paycheck says the owner moved it.  Off
        a card, since a move into a card dates the payment today (ruling#2991),
        so on a card no move keeps its day (ruling#5706 put this case on
        Savings).
        """
        savings = a_savings(seed_user)
        line = a_line(
            seed_user, account=savings, amount=str(MOVED),
            posted_on=date(2026, 2, 3),
        )
        make(seed_user, line, seed_user["account"], account=savings)
        db.session.commit()
        (transfer,) = transfers_of(seed_user)
        transfer_service.update_transfer(
            transfer.id, seed_user["user"].id, pay_period_id=seed_periods[3].id,
        )
        db.session.commit()
        assert _placed(transfer) == (
            seed_periods[3].id, date(2026, 2, 3), date(2026, 2, 3),
        )

        _match_checking_line(seed_user, transfer, posted_on=date(2026, 2, 2))

        assert _placed(transfer) == (
            seed_periods[3].id, date(2026, 2, 3), date(2026, 2, 3),
        )

    def test_the_same_savings_press_NOT_moved_does_move(
        self, app, db, seed_user, seed_periods,
    ):
        """FIRING CONTROL: unmoved, the same Savings press moves to Checking's 02-02.

        Without it the case above would pass on a rule that never moves a
        transfer into Savings.  02-02 and 02-03 are both in the paycheck
        starting 01-30, so only the day moves.
        """
        savings = a_savings(seed_user)
        line = a_line(
            seed_user, account=savings, amount=str(MOVED),
            posted_on=date(2026, 2, 3),
        )
        make(seed_user, line, seed_user["account"], account=savings)
        db.session.commit()
        (transfer,) = transfers_of(seed_user)
        assert _placed(transfer) == (
            seed_periods[2].id, date(2026, 2, 3), date(2026, 2, 3),
        )

        _match_checking_line(seed_user, transfer, posted_on=date(2026, 2, 2))

        assert _placed(transfer) == (
            seed_periods[2].id, date(2026, 2, 2), date(2026, 2, 2),
        )

    def test_one_the_owner_REDATED_stays(self, app, db, seed_user, seed_periods):
        """Re-dated to 02-02 in its own paycheck by hand, it stays due 02-02."""
        _, transfer = _pressed_on_the_cards_line(seed_user)
        transfer_service.update_transfer(
            transfer.id, seed_user["user"].id, due_date=date(2026, 2, 2),
        )
        db.session.commit()

        _match_checking_line(seed_user, transfer)

        assert _placed(transfer) == (
            seed_periods[2].id, date(2026, 2, 2), date(2026, 2, 2),
        )

    def test_one_moved_BACK_by_hand_after_an_undo_stays(
        self, app, db, seed_user, seed_periods,
    ):
        """Moved to 01-29 by the match, undone, put back on 01-30 by hand: it stays.

        Checking's side stays observed on 01-29 after the undo, so 01-30 is
        the owner's placement, though it is the press's day.
        """
        _, transfer = _pressed_on_the_cards_line(seed_user)
        checking = seed_user["account"]
        line = a_line(seed_user, posted_on=EVE, ordinal=1)
        _undo(seed_user, _match_line(seed_user, checking, transfer, line))
        transfer_service.update_transfer(
            transfer.id, seed_user["user"].id,
            pay_period_id=seed_periods[2].id, due_date=PAYDAY,
        )
        db.session.commit()

        _match_line(seed_user, checking, transfer, line)

        assert _placed(transfer) == (seed_periods[2].id, PAYDAY, PAYDAY)

    def test_one_NO_press_made_stays(self, app, db, seed_user, seed_periods):
        """A transfer the Transfers page placed, its card side seen 01-30, stays put.

        The production shape: 3 of 26 matched transfer sides have a line
        dated in another paycheck than their transfer's, and a match leaves
        each where it is.
        """
        card = a_card(seed_user)
        transfer = place_one_time_transfer(
            OneTimeTransferToPlace(
                user_id=seed_user["user"].id,
                from_account_id=seed_user["account"].id,
                to_account_id=card.id, name="Card payment", amount=MOVED,
                category_id=None,
            ),
            pay_calendar.calendar_for(seed_user["user"].id).period_containing(
                PAYDAY,
            ),
            scenario_id=seed_user["scenario"].id, today=display_today(),
            due_date=PAYDAY,
        )
        transfer_service.settle_transfer(
            transfer.id, seed_user["user"].id,
            side_days=(transfer_service.SideDay(
                card.id,
                SettleDay(day=PAYDAY, basis=SettledDayBasisEnum.OBSERVED),
            ),),
        )
        db.session.commit()
        assert transfer.amount_ownership == derived_ownership(
            AmountSourceEnum.TEMPLATE,
        )

        _match_checking_line(seed_user, transfer)

        assert _placed(transfer) == (seed_periods[2].id, PAYDAY, PAYDAY)
        assert side_record(transfer, seed_user["account"]).settled_on == EVE


class TestNoPaycheckHoldsThePayingDay:
    """A paying line no saved paycheck holds is refused before anything is written."""

    def test_it_is_refused_and_nothing_moves(
        self, app, db, seed_user, seed_periods,
    ):
        """Card's line on the first payday 01-02; Checking's on 2025-12-31, before any paycheck.

        A press on that Checking line would be refused for the same reason.
        Read in the same transaction, with nothing rolled back, so what it
        grades is that the refusal came before the first write.
        """
        first = seed_periods[0].start_date
        assert first == date(2026, 1, 2)
        _, transfer = _pressed_on_the_cards_line(seed_user, posted_on=first)

        with pytest.raises(ValidationError, match="No pay period covers 2025-12-31"):
            _match_checking_line(
                seed_user, transfer, posted_on=date(2025, 12, 31),
            )

        assert _placed(transfer) == (seed_periods[0].id, first, first)
        assert recorded_settle_day(
            side_record(transfer, seed_user["account"]),
        ) == SettleDay(day=first, basis=SettledDayBasisEnum.BORROWED)
        assert len(matches_of(seed_user)) == 1

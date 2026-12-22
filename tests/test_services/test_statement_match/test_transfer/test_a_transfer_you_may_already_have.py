"""TRANSFER asks about a transfer you may already have (ruling#5258, ruling#5461).

task#5271 of step#5047.  Josh's worked case: the bank shows a $500.00 card
payment leaving Checking, and the books already hold a $450.00 transfer from
Checking to the card near that day that no bank line has shown.  Pressing
Transfer asks first.  Yes, it is that payment: the owner matches the line to
it and the transfer becomes $500.00, so $500.00 leaves Checking.  No: a second
transfer is made, and $950.00 leaves.  Where the card's own statement already
matched the transfer at $450.00, the match is refused.

It asks ADD's question (ruling#5461): a row named for the line's merchant is
asked about too, a line the app suggests a row for is refused, and a transfer
the app suggests for another line is not asked about.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import MovementFigureSourceEnum, SettledDayBasisEnum, StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.services import statement_match, transfer_service
from app.services.settle_day import SettleDay, recorded_settle_day
from app.services.statement_match import (
    Consent,
    ReviewedBatch,
    TransferCreation,
    apply_reviewed,
    as_reviewed,
)
from app.utils.dates import display_today
from tests._test_helpers import create_transfer, transfer_amount

from .._builders import a_scope, a_submission, a_transaction
from ._helpers import (
    MOVED,
    a_card,
    a_day,
    a_line,
    a_savings,
    balance_of,
    make,
    matches_of,
    side_record,
    transfers_of,
)

#: What the owner planned for the payment the bank shows at $500.00.
PLANNED = Decimal("450.00")


def _planned(seed_user, source, destination, amount=PLANNED, offset=5):
    """Return a Projected transfer *source* to *destination*, due *offset* days in."""
    transfer = create_transfer(
        seed_user, source, destination, seed_user["bootstrap_period"],
        amount=amount, due_date=a_day(seed_user, offset),
    )
    db.session.commit()
    return transfer


def _settle(seed_user, transfer, offset=5):
    """Settle *transfer* on the day *offset* days into the paycheck, as its owner typed it."""
    transfer_service.settle_transfer(
        transfer.id, seed_user["user"].id,
        side_days=(
            transfer_service.SideDay(
                transfer.from_account_id,
                SettleDay(
                    day=a_day(seed_user, offset),
                    basis=SettledDayBasisEnum.ENTERED,
                ),
            ),
        ),
    )
    db.session.commit()


def _held_side(seed_user, transfer, account=None):
    """Return *transfer*'s side on *account* as the page shows it among the held rows."""
    review = statement_match.review_set(a_scope(seed_user, account))
    (row,) = [
        held.row for held in review.held_rows.rows
        if held.row.transfer_id == transfer.id
    ]
    return row


def _match(seed_user, line, transfer, *, account=None, residual=None):
    """Match *line* to *transfer*'s side on *account*, accepting *residual*."""
    scope = a_scope(seed_user, account)
    accepted = statement_match.accept_match(
        a_submission(
            scope, lines=[line], transfers=[transfer], residual=residual,
        ),
        scope,
    )
    db.session.commit()
    db.session.expire_all()
    return accepted


def _observed_id():
    """Return the id of the figure source a bank statement writes."""
    return ref_cache.movement_figure_source_id(
        MovementFigureSourceEnum.OBSERVED,
    )


class TestYesIsAMatchAtTheBanksAmount:
    """The line IS the transfer: matching it writes the bank's figure to the transfer."""

    def test_a_planned_transfer_settles_at_the_banks_500(
        self, app, db, seed_user,
    ):
        """Josh's case: $500.00 leaves Checking, not $450.00 and not $950.00.

        The card opens owing $500.00 and the payment is $500.00, so it owes
        nothing after it: -500.00 + 500.00 = 0.00.
        """
        card = a_card(seed_user)
        transfer = _planned(seed_user, seed_user["account"], card)
        line = a_line(seed_user)

        accepted = _match(seed_user, line, transfer, residual="-50.00")

        assert accepted.repriced_count == 1
        assert transfer.status_id == ref_cache.status_id(StatusEnum.DONE)
        assert transfer.settled_figure == MOVED
        assert transfer.settled_figure_source_id == _observed_id()
        assert recorded_settle_day(
            side_record(transfer, seed_user["account"]),
        ) == SettleDay(
            day=line.posted_on, basis=SettledDayBasisEnum.OBSERVED,
        )
        assert balance_of(seed_user, card, line.posted_on) == Decimal("0.00")
        assert len(transfers_of(seed_user)) == 1

    def test_a_settled_transfer_is_corrected_to_the_banks_500(
        self, app, db, seed_user,
    ):
        """Recorded at $450.00 on the owner's day, the bank's $500.00 and day replace both."""
        card = a_card(seed_user)
        transfer = _planned(seed_user, seed_user["account"], card)
        _settle(seed_user, transfer, offset=4)
        line = a_line(seed_user)

        accepted = _match(seed_user, line, transfer, residual="-50.00")

        assert accepted.repriced_count == 1
        assert transfer.settled_figure == MOVED
        assert transfer.settled_figure_source_id == _observed_id()
        assert recorded_settle_day(
            side_record(transfer, seed_user["account"]),
        ) == SettleDay(
            day=line.posted_on, basis=SettledDayBasisEnum.OBSERVED,
        )
        # -500.00 owed + 500.00 paid = 0.00, where $450.00 left it -50.00.
        assert balance_of(seed_user, card, line.posted_on) == Decimal("0.00")

    def test_the_cards_statement_already_showing_450_refuses_it(
        self, app, db, seed_user,
    ):
        """The two banks disagree about one transfer, and nothing here says which is wrong."""
        card = a_card(seed_user)
        transfer = _planned(seed_user, seed_user["account"], card)
        cards_line = a_line(
            seed_user, account=card, amount=str(PLANNED), ordinal=1,
        )
        _match(seed_user, cards_line, transfer, account=card)
        line = a_line(seed_user)
        scope = a_scope(seed_user)
        submission = a_submission(
            scope, lines=[line], transfers=[transfer], residual="-50.00",
        )

        with pytest.raises(ValidationError) as caught:
            statement_match.accept_match(submission, scope)
        db.session.rollback()
        db.session.expire_all()

        assert str(caught.value) == (
            "Your bank shows -500.00 and these do not match it.  "
            '"Transfer to Everyday Card (transfer leg)" is one half of a '
            "transfer whose other half the other account's statement already "
            "shows, which holds this half at -450.00.  A transfer's two halves "
            "must stay equal, so the two statements disagree about it: check "
            "both, and undo the other account's match first if that one is "
            "wrong.  Nothing was changed."
        )
        assert transfer.settled_figure == PLANNED
        assert len(matches_of(seed_user)) == 1

    def test_set_back_to_PROJECTED_after_the_cards_match_it_is_refused_too(
        self, app, db, seed_user,
    ):
        """Asked again at Apply of the PLANNED side, not only of a settled one.

        Set back to Projected, the transfer keeps the card's act, so its
        Checking side is offered as a planned leg whose other half the
        card's statement shows at $450.00.  Apply re-reads that leg
        (``_leg_valuation.repriced_leg``) and asks again whether the other
        half is matched; were it not asked, the -$500.00 line with its
        -$50.00 difference would settle the transfer at $500.00 against
        the card's +$450.00.
        """
        card = a_card(seed_user)
        transfer = _planned(seed_user, seed_user["account"], card)
        cards_line = a_line(
            seed_user, account=card, amount=str(PLANNED), ordinal=1,
        )
        _match(seed_user, cards_line, transfer, account=card)
        transfer_service.update_transfer(
            transfer.id, seed_user["user"].id,
            status_id=ref_cache.status_id(StatusEnum.PROJECTED),
        )
        db.session.commit()
        line = a_line(seed_user)
        assert _held_side(seed_user, transfer).other_side_matched is True
        scope = a_scope(seed_user)
        submission = a_submission(
            scope, lines=[line], transfers=[transfer], residual="-50.00",
        )

        with pytest.raises(ValidationError) as caught:
            statement_match.accept_match(submission, scope)
        db.session.rollback()
        db.session.expire_all()

        assert str(caught.value) == (
            "Your bank shows -500.00 and these do not match it.  "
            '"Transfer to Everyday Card (transfer leg)" is one half of a '
            "transfer whose other half the other account's statement already "
            "shows, which holds this half at -450.00.  A transfer's two halves "
            "must stay equal, so the two statements disagree about it: check "
            "both, and undo the other account's match first if that one is "
            "wrong.  Nothing was changed."
        )
        assert transfer.status_id == ref_cache.status_id(StatusEnum.PROJECTED)
        assert transfer_amount(transfer) == PLANNED
        assert len(matches_of(seed_user)) == 1

    def test_the_offer_says_whether_the_other_statement_has_shown_it(
        self, app, db, seed_user,
    ):
        """Checking's side names the card, and is correctable until the card's line is matched.

        Checking's statement holds a line, so the planned transfer is one it
        could have shown (``_reads._could_have_been_shown``).
        """
        card = a_card(seed_user)
        transfer = _planned(seed_user, seed_user["account"], card)
        a_line(seed_user)
        db.session.commit()
        before = _held_side(seed_user, transfer)
        cards_line = a_line(
            seed_user, account=card, amount=str(PLANNED), ordinal=1,
        )
        _match(seed_user, cards_line, transfer, account=card)
        after = _held_side(seed_user, transfer)

        assert (before.other_account_id, after.other_account_id) == (
            card.id, card.id,
        )
        assert (before.other_side_matched, before.figure_is_correctable) == (
            False, True,
        )
        assert (after.other_side_matched, after.figure_is_correctable) == (
            True, False,
        )


class TestTransferAsksFirst:
    """No: the press carries the transfers it was shown, each at its revision."""

    def test_an_unanswered_transfer_refuses_the_press(
        self, app, db, seed_user,
    ):
        """Nothing is made, nothing is matched, and the sentence names the transfer."""
        card = a_card(seed_user)
        transfer = _planned(seed_user, seed_user["account"], card)
        line = a_line(seed_user)

        with pytest.raises(ValidationError) as caught:
            make(seed_user, line, card)
        db.session.rollback()

        assert str(caught.value) == (
            f"ONLINE TRANSFER, $500.00 on {line.posted_on}, was not made a "
            "transfer: your records already hold $450.00 leaving that no bank "
            "line explains, and this line could be that money.  Nothing was "
            "changed.  Match it to the row it is, or say it is separate from "
            "all of them, then press Transfer again."
        )
        assert transfers_of(seed_user) == [transfer]
        assert matches_of(seed_user) == []

    def test_separate_from_it_makes_the_second_transfer(
        self, app, db, seed_user,
    ):
        """$450.00 planned and $500.00 made: $950.00 leaves Checking, as the owner said."""
        card = a_card(seed_user)
        transfer = _planned(seed_user, seed_user["account"], card)
        line = a_line(seed_user)
        shown = as_reviewed(_held_side(seed_user, transfer))

        made = make(seed_user, line, card, separate_from=frozenset({shown}))
        db.session.commit()

        planned, second = transfers_of(seed_user)
        assert (planned.id, second.id) == (transfer.id, made.transfer_id)
        assert planned.status_id == ref_cache.status_id(StatusEnum.PROJECTED)
        assert transfer_amount(planned) == PLANNED
        assert transfer_amount(second) == MOVED

    def test_an_answer_about_an_earlier_revision_is_asked_again(
        self, app, db, seed_user,
    ):
        """Renamed since the page was drawn, the transfer is not the one the owner answered for."""
        card = a_card(seed_user)
        transfer = _planned(seed_user, seed_user["account"], card)
        line = a_line(seed_user)
        shown = as_reviewed(_held_side(seed_user, transfer))
        transfer_service.update_transfer(
            transfer.id, seed_user["user"].id, name="Card payment",
        )
        db.session.commit()

        with pytest.raises(ValidationError) as caught:
            make(seed_user, line, card, separate_from=frozenset({shown}))
        db.session.rollback()

        assert "your records now hold $450.00 leaving" in str(caught.value)
        assert transfers_of(seed_user) == [transfer]

    def test_a_settled_transfer_is_asked_about_too(
        self, app, db, seed_user,
    ):
        """Recorded and unmatched, it could be this line as well as a planned one could."""
        card = a_card(seed_user)
        transfer = _planned(seed_user, seed_user["account"], card)
        _settle(seed_user, transfer, offset=6)
        line = a_line(seed_user)

        with pytest.raises(ValidationError, match=r"already hold \$450\.00 leaving"):
            make(seed_user, line, card)
        db.session.rollback()

        assert transfers_of(seed_user) == [transfer]

    def test_two_held_transfers_are_both_answered_for(
        self, app, db, seed_user,
    ):
        """Answering for one of two leaves both asked about: $450.00 + $40.00."""
        card = a_card(seed_user)
        first = _planned(seed_user, seed_user["account"], card)
        second = _planned(
            seed_user, seed_user["account"], card, amount=Decimal("40.00"),
            offset=7,
        )
        line = a_line(seed_user)
        # Committed, so the refused press's rollback keeps the statement.
        db.session.commit()
        one = as_reviewed(_held_side(seed_user, first))

        with pytest.raises(ValidationError) as caught:
            make(seed_user, line, card, separate_from=frozenset({one}))
        db.session.rollback()

        assert "your records now hold $490.00 leaving" in str(caught.value)
        both = frozenset({one, as_reviewed(_held_side(seed_user, second))})
        make(seed_user, line, card, separate_from=both)
        db.session.commit()
        assert len(transfers_of(seed_user)) == 3


class TestItIsAddsQuestion:
    """ruling#5461: the rows ADD asks about, and ADD's refusal of a suggested line."""

    def test_an_expense_named_for_the_merchant_is_asked_about(
        self, app, db, seed_user,
    ):
        """$480.00 written as "Capital One payment" on Checking could be this $500.00."""
        card = a_card(seed_user)
        a_transaction(seed_user, name="Capital One payment", amount="480.00")
        line = a_line(seed_user, merchant="Capital One")

        with pytest.raises(ValidationError) as caught:
            make(seed_user, line, card)
        db.session.rollback()

        assert (
            "your records already hold $480.00 leaving that no bank line "
            "explains, and this line could be that money"
        ) in str(caught.value)
        assert transfers_of(seed_user) == []

    def test_a_line_the_app_suggests_a_transfer_for_is_refused(
        self, app, db, seed_user,
    ):
        """At the bank's own $500.00 the transfer is this line's suggestion: MATCH it."""
        card = a_card(seed_user)
        transfer = _planned(seed_user, seed_user["account"], card, amount=MOVED)
        line = a_line(seed_user)

        with pytest.raises(ValidationError) as caught:
            make(seed_user, line, card)
        db.session.rollback()

        assert str(caught.value) == (
            f"ONLINE TRANSFER, $500.00 on {line.posted_on}, was not made a "
            "transfer: the app now suggests this line is Transfer to Everyday "
            "Card (transfer leg) ($500.00), which your records already hold, "
            "so making a transfer of it could count the same money twice.  "
            "Nothing was changed.  Match it to that instead."
        )
        assert transfers_of(seed_user) == [transfer]

    def test_a_transfer_suggested_for_another_line_is_not_asked_about(
        self, app, db, seed_user,
    ):
        """Two $500.00 payments, one planned: the other line's TRANSFER makes the second."""
        card = a_card(seed_user)
        _planned(seed_user, seed_user["account"], card, amount=MOVED)
        lines = [a_line(seed_user, ordinal=n) for n in (0, 1)]
        db.session.commit()
        (proposal,) = statement_match.review_set(a_scope(seed_user)).proposals
        (suggested,) = proposal.lines
        (other,) = [
            line for line in lines if line.id != suggested.line_id
        ]

        made = make(seed_user, other, card)

        assert made.amount == -MOVED
        assert len(transfers_of(seed_user)) == 2


class TestWhichTransfersAreNotAskedAbout:
    """Only the two accounts, the line's way, near its day, with this side unshown."""

    def test_a_transfer_with_another_account(self, app, db, seed_user):
        """Checking to the card is not a transfer Checking to savings could be."""
        card = a_card(seed_user)
        savings = a_savings(seed_user)
        _planned(seed_user, seed_user["account"], card)
        line = a_line(seed_user)

        made = make(seed_user, line, savings)

        assert made.amount == -MOVED

    def test_a_transfer_the_other_way(self, app, db, seed_user):
        """Money arriving from savings is not the money leaving for it."""
        savings = a_savings(seed_user)
        _planned(seed_user, savings, seed_user["account"], amount=MOVED)
        line = a_line(seed_user)

        made = make(seed_user, line, savings)

        assert made.amount == -MOVED

    def test_a_transfer_far_from_the_lines_day(
        self, app, db, seed_user, seed_periods,
    ):
        """Settled 15 days before the line, one past the 14-day window."""
        savings = a_savings(seed_user)
        settled_on = seed_periods[0].start_date + timedelta(days=1)
        transfer = create_transfer(
            seed_user, seed_user["account"], savings, seed_periods[0],
            amount=PLANNED, due_date=settled_on,
        )
        transfer_service.settle_transfer(
            transfer.id, seed_user["user"].id,
            side_days=(
                transfer_service.SideDay(
                    seed_user["account"].id,
                    SettleDay(
                        day=settled_on, basis=SettledDayBasisEnum.ENTERED,
                    ),
                ),
            ),
        )
        db.session.commit()
        line = a_line(seed_user, posted_on=settled_on + timedelta(days=15))

        made = make(seed_user, line, savings)

        assert made.amount == -MOVED

    def test_a_transfer_another_line_here_already_shows(
        self, app, db, seed_user,
    ):
        """Its Checking side is matched, so no second line of Checking's can be it."""
        savings = a_savings(seed_user)
        transfer = _planned(seed_user, seed_user["account"], savings, amount=MOVED)
        _match(seed_user, a_line(seed_user, ordinal=1), transfer)
        line = a_line(seed_user)

        made = make(seed_user, line, savings)

        assert made.amount == -MOVED


class TestThePassAsksAfterItsMatches:
    """One press: MATCH the first payment to the transfer, TRANSFER the second."""

    def test_a_transfer_this_press_matched_is_not_asked_about(
        self, app, db, seed_user,
    ):
        """Two $500.00 payments: the first is the $450.00 planned, the second is new.

        No line is suggested the $450.00 transfer, so read before the press's
        match it would be asked about for the second line too.
        """
        card = a_card(seed_user)
        transfer = _planned(seed_user, seed_user["account"], card)
        first = a_line(seed_user, ordinal=1)
        second = a_line(seed_user)
        scope = a_scope(seed_user)

        outcome = apply_reviewed(
            ReviewedBatch(
                matches=(
                    a_submission(
                        scope, lines=[first], transfers=[transfer],
                        residual="-50.00",
                    ),
                ),
                creations=(), incomes=(),
                transfers=(
                    TransferCreation(
                        line_id=second.id, other_account_id=card.id,
                        made_on=display_today(),
                    ),
                ),
                skips=(), consent=Consent.TICKED,
            ),
            scope,
        )

        assert (outcome.applied_count, outcome.refused_count) == (2, 0)
        assert outcome.transferred_count == 1
        assert len(transfers_of(seed_user)) == 2

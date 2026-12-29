"""A transfer the button made goes with the last line that shows it, whichever line that is.

The worked case is ``test_the_undo``'s: a -$500.00 line on Checking, five days into the
paycheck, pressed TRANSFER to Savings, makes a $500.00 transfer; Savings' own +$500.00 line, two
days later, matches its other side.  Undoing Checking's match hands the record of its making to
Savings' (ruling#5259), and nothing tells the two apart from then on (step#7253).  What is held
here is what passes with it: that only a match said the money moved.
"""

from decimal import Decimal

from app.extensions import db
from app.routes.accounts._statement_release import _release_report
from app.services import statement_match
from app.services.statement_match import Afterwards, UndoneItem, UndoPlan, Verb
from app.services.statement_match._sentence import for_accepted
from tests._by_hand import saved_by_hand
from tests._empty import EMPTY_LIST
from tests._events import BankDay, HowKnown, all_made, event_of, match_on
from tests._made_transfers import MOVED, a_savings, make_transfer, transfers_of
from tests._match_submission import a_submission
from tests._plans import day_of
from tests._review_pass import a_scope, accepted_acts
from tests._statement_rows import a_bank_line, an_import
from tests._undo_outcomes import outcomes

from ._helpers import balance_of, bank_day_on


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


def _verb_on(seed_user, account):
    """Return the one accepted act's verb on *account*, and its card's first word."""
    (group,) = accepted_acts(seed_user, account)
    return group.verb, for_accepted(group)[0].text


class TestTheLineThatStillShowsItHasIt:
    """The record and the bank's word pass to the match that stands."""

    def test_it_is_paid_by_savings_line_alone(self, seed_user):
        """Savings' side is of its own line's day, and Checking's says nothing of its own."""
        savings, line, _ = _handed_to_savings(seed_user)
        (transfer,) = transfers_of(seed_user)

        assert match_on(line.id) is None
        assert bank_day_on(transfer, savings) == BankDay(day_of(seed_user, 7), HowKnown.BANK)
        assert bank_day_on(transfer, seed_user["account"]).known is HowKnown.WORKED_OUT
        assert balance_of(seed_user, seed_user["account"], day_of(seed_user, 8)) == (
            Decimal("500.00")
        )

    def test_its_card_opens_on_transferred(self, seed_user):
        """Savings' act matched it, and it is now the one whose undo takes it away."""
        savings, line, made = _pressed(seed_user)
        _matched(seed_user, savings, _savings_line(seed_user, savings))
        assert _verb_on(seed_user, seed_user["account"]) == (Verb.TRANSFER, "Transferred")
        assert _verb_on(seed_user, savings) == (Verb.MATCH, "Matched")

        _undo(seed_user, seed_user["account"], made.match_id)

        assert match_on(line.id) is None
        assert _verb_on(seed_user, savings) == (Verb.TRANSFER, "Transferred")

    def test_handed_there_and_back_it_still_goes_with_the_last(self, seed_user):
        """Checking's line matched again and Savings' undone: Checking's undo removes it."""
        savings, line, accepted = _handed_to_savings(seed_user)
        again = _matched(seed_user, seed_user["account"], line)

        kept = _undo(seed_user, savings, accepted.match_id)

        (record,) = all_made()
        assert outcomes(kept) == {Afterwards.STAYS: [("Transfer from Checking", MOVED)]}
        assert record.line_ids == {line.id}

        gone = _undo(seed_user, seed_user["account"], again.match_id)

        assert outcomes(gone) == {
            Afterwards.REMOVED: [(f"Transfer to {savings.name}", -MOVED)],
        }
        assert transfers_of(seed_user) == EMPTY_LIST

    def test_renamed_before_it_passed_it_stays_his(self, seed_user):
        """The rename passes with the record: both undone, it says $500.00 on his word."""
        savings, _, made = _pressed(seed_user)
        (transfer,) = transfers_of(seed_user)
        saved_by_hand(transfer, name="Rainy day savings")
        accepted = _matched(seed_user, savings, _savings_line(seed_user, savings))
        _undo(seed_user, seed_user["account"], made.match_id)

        released = _undo(seed_user, savings, accepted.match_id)

        (kept,) = transfers_of(seed_user)
        assert outcomes(released) == {
            Afterwards.STAYS: [("Transfer from Checking", MOVED)],
        }
        assert (kept.name, event_of(kept).amount) == ("Rainy day savings", MOVED)
        assert bank_day_on(kept, savings) == BankDay(day_of(seed_user, 7), HowKnown.OWNER)
        assert not all_made()


def test_the_receipt_counts_what_went_and_what_stays():
    """One removed at -$500.00 and one that stays, and neither said where there is none."""
    def item(afterwards):
        return UndoneItem(afterwards, "Transfer to Savings", -MOVED, plan=None)

    both = _release_report(UndoPlan(items=(
        item(Afterwards.REMOVED), item(Afterwards.STAYS),
    )))
    neither = _release_report(UndoPlan(items=(item(Afterwards.UNPAID),)))

    assert both[1] == "info"
    assert "It also removed 1 item(s) made from a bank line, worth -500.00." in both[0]
    assert "1 item(s) stay and still count" in both[0]
    assert "removed" not in neither[0] and "stay" not in neither[0]

"""An envelope a match made goes with the last bank line that shows something in it (step#7253).

**The example**: $10.00, $20.00 and $30.00 at Store B, posted one, two and five days into the
paycheck, filed into one new envelope in one press.  It is closed on the last of the three days.
"""

from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.services import entry_service, statement_match, transaction_service
from app.services.money_writer import HandEdit
from app.services.statement_match import Afterwards
from tests._events import (
    Plan, WhoSaid, all_made, bought, event, events_of, match_on, purchases_of, reopened,
    unmatched,
)
from tests._plans import day_of
from tests._review_pass import accepted_acts
from tests._test_helpers import an_entered_day
from tests._undo_outcomes import an_envelope_filled_from, outcomes

_THREE = (("10.00", 1), ("20.00", 2), ("30.00", 5))


@pytest.fixture(name="filled")
def _filled(seed_user):
    """``(the envelope's id, its three lines' ids)``."""
    envelope, _, lines = an_envelope_filled_from(seed_user, *_THREE)
    ids = envelope.id, [line.id for line in lines]
    db.session.expire_all()
    return ids


def _undo(line_id):
    """Undo the match on one line, as a request of its own does, and return what it did."""
    done = unmatched(match_on(line_id))
    db.session.commit()
    db.session.expire_all()
    return done


def _envelope(envelope_id):
    """The envelope as it is stored now, ``None`` once it is gone."""
    return db.session.get(Transaction, envelope_id)


def _maker_of(envelope_id):
    """The lines of the match that holds the record of the envelope's making."""
    (made,) = [one for one in all_made() if one.what == Plan(envelope_id, is_transfer=False)]
    return made.line_ids


def _renamed(envelope_id):
    """He calls the envelope something else, in its popup."""
    envelope = _envelope(envelope_id)
    with HandEdit.before(envelope):
        envelope.name = "Store B, the garden"
    db.session.commit()


def _closed_by_hand(envelope_id, day):
    """He gives the envelope another closing day, as its popup saves one."""
    envelope = _envelope(envelope_id)
    transaction_service.apply_requested_status(
        envelope, envelope.status_id, settle_day=an_entered_day(day),
    )
    db.session.commit()


class TestItGoesWithTheLastLine:
    """The record of its making passes on until no line shows anything in it."""

    def test_the_line_that_made_it_first(self, filled):
        """The first line's undo passes the record to the second's match, and so to the last."""
        envelope_id, (first, second, third) = filled
        assert _maker_of(envelope_id) == {first}

        assert outcomes(_undo(first)) == {
            Afterwards.REMOVED: [("Store B: STORE B 10.00", Decimal("-10.00"))],
            Afterwards.STAYS: [("Store B", Decimal("0.00"))],
        }
        assert _maker_of(envelope_id) == {second}

        _undo(second)
        assert _maker_of(envelope_id) == {third}
        assert [one.amount for one in purchases_of(_envelope(envelope_id))] == [Decimal("30.00")]

        assert outcomes(_undo(third)) == {Afterwards.REMOVED: [
            ("Store B: STORE B 30.00", Decimal("-30.00")), ("Store B", Decimal("0.00")),
        ]}
        assert _envelope(envelope_id) is None
        assert not all_made()

    def test_a_line_that_did_not_make_it_says_nothing_of_it(self, filled):
        """The second line's match made its purchase alone."""
        envelope_id, (first, second, _) = filled

        assert outcomes(_undo(second)) == {
            Afterwards.REMOVED: [("Store B: STORE B 20.00", Decimal("-20.00"))],
        }
        assert _maker_of(envelope_id) == {first}

    def test_all_three_at_once_take_it(self, seed_user, filled):
        """One press ending all three, as an import's Delete does, leaves nothing."""
        envelope_id, lines = filled
        acts = [act.match_id for act in accepted_acts(seed_user)]
        assert len(acts) == len(lines)

        done = statement_match.release_matches(
            acts, seed_user["user"].id, seed_user["account"].id,
        )
        db.session.commit()

        assert [(one.name, one.amount) for one in done.removed][-1] == (
            "Store B", Decimal("0.00"),
        )
        assert (len(done.removed), done.removed_cash, done.stays) == (4, Decimal("-60.00"), ())
        assert _envelope(envelope_id) is None

    def test_one_he_renamed_stays_with_what_its_match_made(self, filled):
        """What one match made is one thing: the $10.00 stays with it, and the other two go."""
        envelope_id, lines = filled
        _renamed(envelope_id)

        last = [_undo(line) for line in lines][-1]

        assert outcomes(last)[Afterwards.REMOVED] == [
            ("Store B, the garden: STORE B 30.00", Decimal("-30.00")),
        ]
        assert [
            (one.amount, one.shares[0].said_by) for one in events_of(_envelope(envelope_id))
        ] == [(Decimal("10.00"), WhoSaid.OWNER)]

    def test_one_he_renamed_stays_with_nothing_left_in_it(self, seed_user, filled):
        """The $10.00 kept with it is his, and he deletes it: the envelope is his still."""
        envelope_id, (first, second, third) = filled
        _renamed(envelope_id)
        _undo(first)
        (kept,) = [
            one for one in purchases_of(_envelope(envelope_id)) if one.amount == Decimal("10.00")
        ]
        entry_service.delete_entry(kept.ref, seed_user["user"].id)
        db.session.commit()

        _undo(second)
        last = _undo(third)

        assert outcomes(last)[Afterwards.STAYS] == [("Store B, the garden", Decimal("0.00"))]
        assert not events_of(_envelope(envelope_id))

    def test_one_holding_a_purchase_of_his_own_stays(self, seed_user, filled):
        """$4.00 cash he put in it by hand: the three go, the envelope and the $4.00 stay."""
        envelope_id, lines = filled
        envelope = _envelope(envelope_id)
        reopened(envelope)
        his = bought(envelope, Decimal("4.00"), day_of(seed_user, 3), description="Cash")
        db.session.commit()

        last = [_undo(line) for line in lines][-1]

        assert outcomes(last)[Afterwards.STAYS] == [("Store B", Decimal("0.00"))]
        assert [one.ref for one in events_of(_envelope(envelope_id))] == [his.ref]
        assert event(his.ref).amount == Decimal("4.00")


class TestTheDayItClosed:
    """One that outlives the line whose day it was closed on takes the latest day left."""

    @pytest.mark.parametrize("undone, closed", [
        # The last line's day was the closing day: the $10.00 and the $20.00 are left.
        ((2,), 2),
        # Then the $20.00 goes too, whose day it now is.
        ((2, 1), 1),
        # Another line's undo leaves the day the last line gave.
        ((0,), 5),
        ((0, 1), 5),
    ])
    def test_undone_one_by_one(self, seed_user, filled, undone, closed):
        """The lines undone, in order, and how many days in it then says it was closed."""
        envelope_id, lines = filled
        assert _envelope(envelope_id).closed_on == day_of(seed_user, 5)

        for ordinal in undone:
            _undo(lines[ordinal])

        assert _envelope(envelope_id).closed_on == day_of(seed_user, closed)

    def test_one_he_closed_on_another_day_keeps_it(self, seed_user, filled):
        """Closed by him nine days in, no line's day: undoing the last line moves nothing."""
        envelope_id, lines = filled
        _closed_by_hand(envelope_id, day_of(seed_user, 9))

        _undo(lines[2])

        assert _envelope(envelope_id).closed_on == day_of(seed_user, 9)

    def test_one_reopened_stays_open(self, filled):
        """It has no closing day to move."""
        envelope_id, lines = filled
        reopened(_envelope(envelope_id))
        db.session.commit()

        _undo(lines[2])

        assert _envelope(envelope_id).closed_on is None

    def test_one_he_renamed_keeps_it(self, seed_user, filled):
        """It is his, its day with it: undoing the line that gave the day moves nothing."""
        envelope_id, lines = filled
        _renamed(envelope_id)

        _undo(lines[2])

        assert _envelope(envelope_id).closed_on == day_of(seed_user, 5)

    def test_another_purchase_of_that_day_holds_it(self, seed_user):
        """$30.00 and $8.00 both posted on day 5, when he closed it, and $4.00 on day 7.

        Undoing the $30.00 leaves day 5 true, though the $4.00 is of a later day.
        """
        envelope, _, lines = an_envelope_filled_from(
            seed_user, ("30.00", 5), ("8.00", 5), ("4.00", 7),
        )
        _closed_by_hand(envelope.id, day_of(seed_user, 5))

        _undo(lines[0].id)

        assert _envelope(envelope.id).closed_on == day_of(seed_user, 5)

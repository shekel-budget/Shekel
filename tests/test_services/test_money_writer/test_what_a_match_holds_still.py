"""The writer refuses an amount or a day the bank's line gives, and writes nothing (step#7250).

**ruling#563**, at the one place every door's write goes through: what the doors answer is
``test_routes/test_a_matched_item_keeps_the_banks_word.py``'s.  Held here is what a door cannot
show: that an amount or day stated as it stands is no change and raises no version, and that one
record refused refuses every record stated with it.

**The example**: $42.10 at Kroger on Checking, matched to its line, beside $18.00 at Aldi that
no line shows.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.exceptions import ValidationError
from app.extensions import db
from app.services import money_writer
from app.services.cash_ledger import account_opening_fact
from tests._card_charges import groceries_envelope
from tests._events import (
    BankDay, HowKnown, bought as purchased, event, matched, matches, unmatched,
)
from tests._plans import day_of
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import an_entered_day, an_observed_day, typed


@pytest.fixture(name="bought")
def _bought(seed_user):
    """``(Kroger, matched to its -$42.10 line; Aldi, matched to none)``."""
    envelope = groceries_envelope(seed_user, seed_user["bootstrap_period"], "300.00")
    day = day_of(seed_user, 1)
    kroger = purchased(envelope, Decimal("42.10"), day, description="Kroger")
    aldi = purchased(envelope, Decimal("18.00"), day, description="Aldi")
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="-42.10", posted_on=day_of(seed_user, 1),
    )
    db.session.commit()
    matched(line, kroger)
    db.session.commit()
    return event(kroger.ref), event(aldi.ref)


def _nothing_was_written(*held):
    """Assert each of *held* is stored as it was, once whatever was staged is committed."""
    db.session.commit()
    db.session.expire_all()
    assert tuple(event(one.ref) for one in held) == held
    assert len(matches()) == 1


class TestTheAmount:
    """``edit`` with a figure."""

    def test_another_is_refused(self, bought):
        """$42.11 for Kroger."""
        kroger, aldi = bought

        with pytest.raises(ValidationError, match="its amount comes from the bank"):
            money_writer.edit(kroger.ref, figure=typed(Decimal("42.11")))

        _nothing_was_written(kroger, aldi)

    def test_what_is_stated_beside_it_is_not_written(self, bought):
        """A new name beside the refused amount."""
        kroger, aldi = bought

        with pytest.raises(ValidationError):
            money_writer.edit(
                kroger.ref, figure=typed(Decimal("42.11")), name="Kroger fuel",
            )

        _nothing_was_written(kroger, aldi)

    def test_the_same_is_no_change(self, bought):
        """$42.10 again, as every Save of its form posts."""
        kroger, aldi = bought

        money_writer.edit(kroger.ref, figure=typed(Decimal("42.10")))

        _nothing_was_written(kroger, aldi)

    def test_one_no_line_shows_is_the_owners(self, bought):
        """$18.50 for Aldi."""
        _kroger, aldi = bought

        assert money_writer.edit(aldi.ref, figure=typed(Decimal("18.50")))

        assert event(aldi.ref).amount == Decimal("18.50")


class TestTheDay:
    """``state_bank_day``."""

    @pytest.mark.parametrize("later", [1, None], ids=["another", "none"])
    def test_another_or_none_is_refused_with_all_stated_beside_it(
        self, seed_user, bought, later,
    ):
        """Aldi's day, stated in the same call, is not written either."""
        kroger, aldi = bought
        posted = day_of(seed_user, 1)
        stated = None if later is None else an_entered_day(posted + timedelta(days=later))

        with pytest.raises(ValidationError, match="the day the money moved comes from the bank"):
            money_writer.state_bank_day({
                aldi.ref: an_entered_day(posted), kroger.ref: stated,
            })

        _nothing_was_written(kroger, aldi)

    def test_the_same_is_no_change(self, seed_user, bought):
        """The day as it is held, which every Save of its form states again."""
        kroger, aldi = bought

        assert not money_writer.state_bank_day({
            kroger.ref: an_observed_day(day_of(seed_user, 1)),
        })

        _nothing_was_written(kroger, aldi)


class TestTheDayBeneath:
    """``edit`` with the posting day a new bought day gives a purchase under its line."""

    def test_it_is_his_day_again_once_the_match_is_undone(self, seed_user, bought):
        """Bought and posted a day earlier than he had put down: the page says the line's day."""
        kroger, _aldi = bought
        earlier = day_of(seed_user, 0)

        assert money_writer.edit(
            kroger.ref, own_day=earlier, day_beneath=an_entered_day(earlier),
        )

        db.session.commit()
        assert event(kroger.ref).side.bank_day == BankDay(day_of(seed_user, 1), HowKnown.BANK)
        unmatched(matches()[0])
        assert event(kroger.ref).side.bank_day == BankDay(earlier, HowKnown.OWNER)

    def test_one_by_the_opening_is_refused_with_all_stated_beside_it(self, seed_user, bought):
        """Nothing can have posted by the day the account's books opened."""
        kroger, aldi = bought
        opened = account_opening_fact(seed_user["account"].id).opened_on

        with pytest.raises(ValidationError):
            money_writer.edit(
                kroger.ref, own_day=day_of(seed_user, 0), name="Kroger fuel",
                day_beneath=an_entered_day(opened),
            )

        _nothing_was_written(kroger, aldi)

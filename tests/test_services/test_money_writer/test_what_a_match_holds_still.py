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
from tests._events import event, matched, matches
from tests._test_helpers import an_entered_day, an_observed_day, typed
from tests.test_routes.test_cc5_4a3_captions import _day
from tests.test_routes.test_cc5_4a5b_purchase_and_credit_doors import (
    _groceries,
    _purchase,
)
# Pylint: ``shekel-private-module-import`` -- the one way a test stages a bank
# line as the app does (``tests._matched_payment``'s).
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import a_bank_line, an_import


@pytest.fixture(name="bought")
def _bought(seed_user):
    """``(Kroger, matched to its -$42.10 line; Aldi, matched to none)``."""
    envelope = _groceries(seed_user)
    kroger = _purchase(seed_user, envelope, "42.10", "Kroger")
    aldi = _purchase(seed_user, envelope, "18.00", "Aldi")
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="-42.10", posted_on=_day(seed_user),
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
        posted = _day(seed_user)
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
            kroger.ref: an_observed_day(_day(seed_user)),
        })

        _nothing_was_written(kroger, aldi)

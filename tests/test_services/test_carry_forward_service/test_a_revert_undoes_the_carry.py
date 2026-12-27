"""Setting a carried envelope back to Projected undoes its carry.

Plan step balance:X-ax, task#3991 (ruling#3977 and ruling#3979).  The carry was the
settle's own act, so the revert that releases the settle day releases the link with it: the
next paycheck's envelope drops to its own amount and the source holds its whole budget again.
Once that next envelope is paid the money was spent there, and the revert is refused.

Every case carries through ``carry_forward_unpaid`` and reverts through
``apply_requested_status``, the one entry point of the one door that sets a settled row back
(the grid's PATCH, whose own cases are ``test_routes/test_the_carried_into_cells.py``).
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.services import (
    carry_forward_service,
    entry_service,
    transaction_service,
)
from app.services.balance_at import BalanceContext
from app.services.row_valuation import settled_figure
from app.utils.balance_predicates import is_projected
from tests._events import purchases_of
from tests._test_helpers import (
    an_entered_day,
    generate_row_of,
    repriced_by_the_owner,
)

from ._helpers import (
    _add_entry,
    _assert_rolled_into,
    _create_envelope_template,
    _plan_of,
)


def _carry(seed_user, source_period, target_period):
    """Carry *source_period*'s unpaid rows into *target_period* and commit."""
    carry_forward_service.carry_forward_unpaid(
        source_period.id, target_period.id, seed_user["scenario"].id,
        balance_ctx=BalanceContext.build(seed_user["user"].id),
    )
    db.session.commit()


def _set_back(row):
    """Ask for Projected on *row*, as the edit card's Status dropdown does."""
    transaction_service.apply_requested_status(
        row, ref_cache.status_id(StatusEnum.PROJECTED),
    )


def _carried(seed_user, seed_periods, *purchases, budget="157.60"):
    """Return ``(source, target)``: an envelope of *budget* carried onto a `$100.00` one.

    The card's own case by default: `$157.60` with nothing spent rolls onto the
    next paycheck's `$100.00`, which is then worth `$257.60`.
    """
    template = _create_envelope_template(seed_user)
    source = generate_row_of(template, seed_periods[0])
    target = generate_row_of(template, seed_periods[1])
    repriced_by_the_owner(source, budget)
    for amount in purchases:
        _add_entry(source, amount)
    db.session.commit()
    _carry(seed_user, seed_periods[0], seed_periods[1])
    return source, target


class TestTheBudgetComesBackWhole:
    """Both envelopes return to their own budgets, and what follows decides afresh."""

    def test_the_target_drops_and_the_source_holds_its_budget(
        self, app, db, seed_user, seed_periods,
    ):
        """`$257.60` falls to `$100.00` and the source plans `$157.60` again.

        Priced before and after in one request with nothing committed between,
        so the target's loaded ``carried_from`` must follow the cleared link.
        """
        with app.app_context():
            source, target = _carried(seed_user, seed_periods)
            _assert_rolled_into(target, "257.60", source)

            _set_back(source)

            _assert_rolled_into(target, "100.00")
            assert _plan_of(source) == Decimal("157.60")

            db.session.commit()
            assert is_projected(source)
            assert source.settled_on is None
            assert source.rolled_into_id is None
            _assert_rolled_into(target, "100.00")

    def test_carrying_it_again_rolls_the_budget_once(
        self, app, db, seed_user, seed_periods,
    ):
        """``100.00 + 157.60 = $257.60``, never ``257.60 + 157.60 = $415.20``."""
        with app.app_context():
            source, target = _carried(seed_user, seed_periods)
            _set_back(source)
            db.session.commit()

            _carry(seed_user, seed_periods[0], seed_periods[1])

            assert settled_figure(source) == Decimal("0.00")
            _assert_rolled_into(target, "257.60", source)

    def test_marking_it_paid_books_the_budget_once(
        self, app, db, seed_user, seed_periods,
    ):
        """The source books `$157.60` and the target stays at `$100.00`: `$257.60` in all.

        A link left standing would leave `$157.60` booked here and nothing taken
        off the target, or the budget paid in both.
        """
        with app.app_context():
            source, target = _carried(seed_user, seed_periods)
            _set_back(source)
            db.session.commit()

            transaction_service.settle_transaction(source)
            db.session.commit()

            assert settled_figure(source) == Decimal("157.60")
            assert source.rolled_into is None
            _assert_rolled_into(target, "100.00")

    def test_a_partly_spent_envelope_keeps_its_purchases(
        self, app, db, seed_user, seed_periods,
    ):
        """`$65.00` of `$100.00` spent: `$135.00` falls to `$100.00`, the purchase stays.

        Marked paid afterwards, the envelope books the `$65.00` it spent and its
        unspent `$35.00` goes nowhere, which is what Paid on an envelope means.
        """
        with app.app_context():
            source, target = _carried(
                seed_user, seed_periods, "65.00", budget="100.00",
            )
            _assert_rolled_into(target, "135.00", source)

            _set_back(source)
            db.session.commit()

            _assert_rolled_into(target, "100.00")
            assert _plan_of(source) == Decimal("100.00")
            assert [one.amount for one in purchases_of(source)] == [
                Decimal("65.00"),
            ]

            transaction_service.settle_transaction(source)
            db.session.commit()
            assert settled_figure(source) == Decimal("65.00")
            _assert_rolled_into(target, "100.00")


class TestItIsRefusedOnceTheMoneyWasSpent:
    """The next envelope is paid, so undoing the carry would count the money twice."""

    def test_a_paid_target_refuses_it_and_the_remedy_it_names_works(
        self, app, db, seed_user, seed_periods,
    ):
        """Refused with nothing changed; the target set back first, it goes through."""
        with app.app_context():
            source, target = _carried(seed_user, seed_periods)
            transaction_service.settle_transaction(target)
            db.session.commit()
            assert settled_figure(target) == Decimal("257.60")
            payday = seed_periods[1].start_date.strftime("%b %-d, %Y")

            with pytest.raises(ValidationError) as refused:
                _set_back(source)

            assert str(refused.value) == (
                'What "Spending Money" had left was carried into '
                f'"Spending Money" in the {payday} paycheck, and that one is '
                "already paid. Undo or reopen that one first, then this one."
            )
            # Refused ahead of any write: a commit here stores nothing.
            db.session.commit()
            assert source.status_id == ref_cache.status_id(StatusEnum.DONE)
            assert source.settled_on is not None
            _assert_rolled_into(target, "257.60", source)

            _set_back(target)
            _set_back(source)
            db.session.commit()
            _assert_rolled_into(target, "100.00")
            assert _plan_of(source) == Decimal("157.60")

    def test_a_chain_unwinds_from_its_latest_paycheck(
        self, app, db, seed_user, seed_periods,
    ):
        """Carried twice: the first is refused until the second is set back.

        * first: `$157.60`, nothing spent, so the second is worth `$257.60`;
        * second: nothing spent, so the third is worth ``100 + 257.60 = $357.60``.

        The second set back: the third is `$100.00` and the second still holds
        the first's money, `$257.60`.  The first set back: the second is
        `$100.00`.
        """
        with app.app_context():
            first, second = _carried(seed_user, seed_periods)
            third = generate_row_of(first.template, seed_periods[2])
            db.session.commit()
            _carry(seed_user, seed_periods[1], seed_periods[2])
            _assert_rolled_into(third, "357.60", second)

            with pytest.raises(ValidationError, match="already paid"):
                _set_back(first)

            _set_back(second)
            db.session.commit()
            _assert_rolled_into(third, "100.00")
            _assert_rolled_into(second, "257.60", first)

            _set_back(first)
            db.session.commit()
            _assert_rolled_into(second, "100.00")


class TestAnEnvelopeThatCarriedNothingComesBack:
    """ruling#3976 links an envelope spent whole, and a link alone is not money.

    task#4895: the next envelope is paid in every case here, and what
    decides is what the first one had left.
    """

    @pytest.mark.parametrize("spent", ["100.00", "130.00"])
    def test_spent_whole_or_over(
        self, app, db, seed_user, seed_periods, spent,
    ):
        """Nothing left of `$100.00`, so nothing to count twice: it is set back.

        ``max(100 - 100, 0)`` and ``max(100 - 130, 0)`` are both `$0.00`, so the
        next envelope was worth its own `$100.00` before and is after, and its
        `$100.00` payment stands.
        """
        with app.app_context():
            source, target = _carried(
                seed_user, seed_periods, spent, budget="100.00",
            )
            transaction_service.settle_transaction(target)
            db.session.commit()
            _assert_rolled_into(target, "100.00", source)

            _set_back(source)
            db.session.commit()

            assert is_projected(source)
            assert source.settled_on is None
            assert source.rolled_into is None
            assert _plan_of(source) == Decimal("100.00")
            _assert_rolled_into(target, "100.00")
            assert settled_figure(target) == Decimal("100.00")

    def test_a_purchase_removed_since_made_it_money(
        self, app, db, seed_user, seed_periods,
    ):
        """Spent whole when carried, `$40.00` removed after: `$40.00` is carried now.

        The paid envelope is worth ``100 + (100 - 60) = $140.00``, so setting the
        first back would hold that `$40.00` in both, and is refused.
        """
        with app.app_context():
            source, target = _carried(
                seed_user, seed_periods, "60.00", "40.00", budget="100.00",
            )
            transaction_service.settle_transaction(target)
            db.session.commit()
            _assert_rolled_into(target, "100.00", source)
            errant = next(
                one for one in purchases_of(source)
                if one.amount == Decimal("40.00")
            )
            entry_service.delete_entry(errant.ref, seed_user["user"].id)
            db.session.commit()
            db.session.expire_all()

            with pytest.raises(ValidationError, match="already paid"):
                _set_back(source)

            db.session.commit()
            assert source.settled_on is not None
            _assert_rolled_into(target, "140.00", source)


class TestATargetThatLeftThePlanRefusesNothing:
    """ruling#3979: its carried money left with it, so none was spent there."""

    @pytest.mark.parametrize("paid_first", [False, True])
    def test_a_deleted_target(
        self, app, db, seed_user, seed_periods, paid_first,
    ):
        """Deleted while planned or after it was paid, the source still comes back."""
        with app.app_context():
            source, target = _carried(seed_user, seed_periods)
            target_id = target.id
            if paid_first:
                transaction_service.settle_transaction(target)
                db.session.commit()
            transaction_service.delete_transaction(target, seed_user["user"].id)
            db.session.commit()
            assert not db.session.query(Transaction).filter_by(id=target_id).all()

            _set_back(source)
            db.session.commit()

            assert source.rolled_into is None
            assert _plan_of(source) == Decimal("157.60")

    def test_a_cancelled_target(self, app, db, seed_user, seed_periods):
        """The owner's Clothes case: the cancelled envelope stays cancelled."""
        with app.app_context():
            source, target = _carried(seed_user, seed_periods)
            cancelled = ref_cache.status_id(StatusEnum.CANCELLED)
            transaction_service.apply_requested_status(target, cancelled)
            db.session.commit()

            _set_back(source)
            db.session.commit()

            assert source.rolled_into is None
            assert target.status_id == cancelled
            assert _plan_of(source) == Decimal("157.60")


class TestOnlyARevertUndoesIt:
    """A settled envelope corrected in place keeps its carry."""

    def test_a_corrected_settle_day(self, app, db, seed_user, seed_periods):
        """The day moves and the `$157.60` stays rolled, even onto a paid target.

        The refusal is the revert's alone: correcting the day undoes nothing,
        so a paid next envelope has no say in it.
        """
        with app.app_context():
            source, target = _carried(seed_user, seed_periods)
            transaction_service.settle_transaction(target)
            db.session.commit()

            transaction_service.apply_requested_status(
                source, source.status_id,
                settle_day=an_entered_day(date(2026, 1, 7)),
            )
            db.session.commit()

            assert source.settled_on == date(2026, 1, 7)
            _assert_rolled_into(target, "257.60", source)

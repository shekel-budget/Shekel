"""``app/services/leftover_setting_service.py``: saving an item's answer for money left over.

step#6530.  What a save makes of the setting (a change dated from a paycheck, or the
answer put right in place), what it refuses, and what it leaves in the database.
The paychecks are ``seed_periods``': Jan 2, Jan 16, Jan 30, Feb 13 and on, 2026.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import LeftoverAnswerEnum, TxnTypeEnum
from app.exceptions import ValidationError
from app.extensions import db as _db
from app.models.leftover_answer_change import LeftoverAnswerChange
from app.models.transaction_template import TransactionTemplate
from app.services.leftover_setting_service import (
    AnswerSave,
    build_answer_history,
    move_refusal,
    save_answer,
    what_only_an_envelope_holds,
)
from app.services.transaction_service import delete_transaction
from app.utils.leftover import EnvelopePaychecks, EnvelopeTurn
from tests import _events
from tests._test_helpers import generate_row_of, make_expense_template

_BACK = LeftoverAnswerEnum.BACK_TO_CHECKING
_OVER = LeftoverAnswerEnum.CARRIES_OVER
_UNPAID = LeftoverAnswerEnum.UNPAID_UNTIL_PAID


def _save(template, answer, period, *, type_enum=TxnTypeEnum.EXPENSE):
    """Save *answer* on *template* from *period* on, and commit it."""
    save_answer(template, AnswerSave(
        answer_id=ref_cache.leftover_answer_id(answer),
        type_id=ref_cache.txn_type_id(type_enum),
        payday=period.start_date,
    ))
    _db.session.commit()


def _groceries(seed_user, periods, *, is_envelope=True):
    """Return a committed item with one row in each of *periods*."""
    template = make_expense_template(
        _db.session, seed_user, amount="600.00", name="Groceries",
        category_key="Groceries", is_envelope=is_envelope,
    )
    rows = [generate_row_of(template, period) for period in periods]
    _db.session.commit()
    return template, rows


def _spent_in(row, period, amount="45.00"):
    """Record a purchase under *row*, made on *period*'s first day."""
    _events.bought(row, Decimal(amount), period.start_date)
    _db.session.commit()


def _stored(template):
    """Return the item's answers as a new read of the database gives them."""
    template_id = template.id
    _db.session.expire_all()
    fresh = _db.session.get(TransactionTemplate, template_id)
    return (
        ref_cache.leftover_answer_member(fresh.leftover_answer_id),
        [
            (row.effective_date, ref_cache.leftover_answer_member(row.leftover_answer_id))
            for row in fresh.leftover_changes
        ],
    )


class TestWhatASaveStores:
    """A change where an earlier paycheck has a row, a correction where none does."""

    def test_an_earlier_row_keeps_its_answer_and_the_change_is_dated(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """Rows from Jan 2; back to checking from Jan 30: one change, on Jan 30."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods[:3])

            _save(template, _BACK, seed_periods[2])

            assert _stored(template) == (_OVER, [(date(2026, 1, 30), _BACK)])

    def test_with_no_earlier_row_the_answer_is_put_right_in_place(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """Its first row is Jan 30's, so from Jan 30 there is nothing to keep."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods[2:4])

            _save(template, _BACK, seed_periods[2])

            assert _stored(template) == (_BACK, [])

    def test_a_deleted_earlier_month_counts(self, app, db, seed_user, seed_periods):  # pylint: disable=unused-argument
        """Jan 2's groceries deleted: brought back, they carry over, as they did when deleted."""
        with app.app_context():
            template, rows = _groceries(seed_user, seed_periods[:3])
            for row in rows[:2]:
                delete_transaction(row, seed_user["user"].id)
            _db.session.commit()

            _save(template, _BACK, seed_periods[2])

            assert _stored(template) == (_OVER, [(date(2026, 1, 30), _BACK)])

    def test_a_later_deleted_month_does_not(self, app, db, seed_user, seed_periods):  # pylint: disable=unused-argument
        """Its first row is Jan 30's and Feb 13's is deleted: nothing earlier to keep."""
        with app.app_context():
            template, rows = _groceries(seed_user, seed_periods[2:4])
            delete_transaction(rows[1], seed_user["user"].id)
            _db.session.commit()

            _save(template, _BACK, seed_periods[2])

            assert _stored(template) == (_BACK, [])

    def test_a_month_deleted_off_its_schedule_counts_by_its_date(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """Jan 2's deleted, then the repeat stopped: it is known by its date, Jan 2."""
        with app.app_context():
            template, rows = _groceries(seed_user, [seed_periods[0], seed_periods[2]])
            delete_transaction(rows[0], seed_user["user"].id)
            (month,) = template.deleted_occurrences
            month.place_in_line, month.occurs_on = None, date(2026, 1, 2)
            _db.session.commit()

            _save(template, _BACK, seed_periods[2])

            assert _stored(template) == (_OVER, [(date(2026, 1, 30), _BACK)])

    def test_a_hidden_earlier_row_counts(self, app, db, seed_user, seed_periods):  # pylint: disable=unused-argument
        """Archived with Jan 2's row unpaid: back from the archive, it reads Jan 2's answer."""
        with app.app_context():
            template, rows = _groceries(seed_user, [seed_periods[0], seed_periods[2]])
            rows[0].is_deleted = True
            _db.session.commit()

            _save(template, _BACK, seed_periods[2])

            assert _stored(template) == (_OVER, [(date(2026, 1, 30), _BACK)])

    def test_a_second_save_from_the_same_paycheck_changes_the_one_change(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """Back, then unpaid, both from Jan 30: one change, not two on one day."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods[:3])
            _save(template, _BACK, seed_periods[2])

            _save(template, _UNPAID, seed_periods[2])

            assert _stored(template) == (_OVER, [(date(2026, 1, 30), _UNPAID)])

    def test_the_first_answer_said_again_takes_the_change_away(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """Back from Jan 30, then over from Jan 30 again: as if never changed."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods[:3])
            _save(template, _BACK, seed_periods[2])

            _save(template, _OVER, seed_periods[2])

            assert _stored(template) == (_OVER, [])
            assert _db.session.query(LeftoverAnswerChange).count() == 0

    def test_one_of_two_changes_goes_and_the_other_stays(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """Back from Jan 16 and unpaid from Jan 30; over from Jan 16 leaves Jan 30's."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods[:4])
            _save(template, _BACK, seed_periods[1])
            _save(template, _UNPAID, seed_periods[2])

            _save(template, _OVER, seed_periods[1])

            assert _stored(template) == (_OVER, [(date(2026, 1, 30), _UNPAID)])

    def test_an_earlier_change_added_last_is_read_in_date_order(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """A bill, an envelope from Feb 13, then one from Jan 30: read before it is reloaded.

        The save's own regeneration reads the setting off the item it just
        changed.  Its rows are envelopes from Jan 30, one turn; the two answers
        stay, being different ones.
        """
        with app.app_context():
            template, _rows = _groceries(
                seed_user, seed_periods[:4], is_envelope=False,
            )
            _save(template, _BACK, seed_periods[3])

            save_answer(template, AnswerSave(
                answer_id=ref_cache.leftover_answer_id(_OVER),
                type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
                payday=seed_periods[2].start_date,
            ))

            assert template.leftover_setting.envelope_paychecks() == EnvelopePaychecks(
                turns=(EnvelopeTurn(date(2026, 1, 30), True),),
            )
            _db.session.commit()
            assert _stored(template) == (_UNPAID, [
                (date(2026, 1, 30), _OVER), (date(2026, 2, 13), _BACK),
            ])


class TestTheItemsCounter:
    """A form drawn before the save is stale after it, and a save counts once."""

    def test_a_save_that_writes_only_a_change_advances_it_once(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """No column of the item moves, and its counter still does."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods[:3])
            before = template.version_id

            _save(template, _BACK, seed_periods[2])

            assert template.version_id == before + 1

    def test_a_save_that_also_renames_it_advances_it_once(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """The change, then a column of the item, as both doors write them: one step."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods[:3])
            before = template.version_id

            save_answer(template, AnswerSave(
                answer_id=ref_cache.leftover_answer_id(_BACK),
                type_id=template.transaction_type_id,
                payday=seed_periods[2].start_date,
            ))
            template.name = "Food"
            _db.session.commit()

            assert template.version_id == before + 1

    def test_the_same_answer_again_leaves_it_alone(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """Nothing changed, so another tab's form is still good."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods[:3])
            before = template.version_id

            _save(template, _OVER, seed_periods[2])

            assert template.version_id == before


class TestAnItemThatBecomesIncome:
    """Income has one answer on every day."""

    def test_its_changes_go_and_the_pair_is_stored_together(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """A pooled first answer and a pooled change, both gone in one commit."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods[:3])
            _save(template, _BACK, seed_periods[2])

            _save(template, _UNPAID, seed_periods[2], type_enum=TxnTypeEnum.INCOME)

            assert _stored(template) == (_UNPAID, [])
            assert template.is_income

    def test_it_is_refused_while_a_row_holds_purchases(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """Income takes no purchase in any paycheck, so no later start would do."""
        with app.app_context():
            template, rows = _groceries(seed_user, seed_periods[:3])
            _spent_in(rows[0], seed_periods[0])

            with pytest.raises(ValidationError) as refused:
                _save(template, _UNPAID, seed_periods[2], type_enum=TxnTypeEnum.INCOME)

            assert "\"Groceries\" holds purchases in the Jan 2" in str(refused.value)
            assert "can't become income" in str(refused.value)

    def test_income_made_an_expense_carries_over_from_that_paycheck(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """The way back: the change is stored under the type it has now."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods[:3], is_envelope=False)
            _save(template, _UNPAID, seed_periods[2], type_enum=TxnTypeEnum.INCOME)

            _save(template, _OVER, seed_periods[2])

            assert _stored(template) == (_UNPAID, [(date(2026, 1, 30), _OVER)])


class TestAnEnvelopeHoldingPurchases:
    """finding#6570: "Unpaid until paid" would hide them, so it starts after them."""

    def test_it_is_refused_from_their_paycheck_and_named_the_next(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """$45.00 spent in Jan 30's paycheck: from Feb 13 on, not before."""
        with app.app_context():
            template, rows = _groceries(seed_user, seed_periods[:4])
            _spent_in(rows[2], seed_periods[2])

            with pytest.raises(ValidationError) as refused:
                _save(template, _UNPAID, seed_periods[1])

            sentence = str(refused.value)
            assert sentence.startswith('"Groceries" holds purchases in the Jan 30')
            assert '"Unpaid until paid" from the Feb 13' in sentence
            assert _stored(template) == (_OVER, [])

    def test_it_is_taken_from_the_paycheck_the_refusal_names(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """And the row that holds them goes on taking purchases."""
        with app.app_context():
            template, rows = _groceries(seed_user, seed_periods[:4])
            _spent_in(rows[2], seed_periods[2])

            _save(template, _UNPAID, seed_periods[3])

            assert _stored(template) == (_OVER, [(date(2026, 2, 13), _UNPAID)])
            assert [row.tracks_purchases for row in rows] == [True, True, True, False]

    def test_a_later_paycheck_that_holds_some_is_the_one_named(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """Purchases in Jan 2's and Jan 30's: Jan 30's is the last, so Feb 13 again."""
        with app.app_context():
            template, rows = _groceries(seed_user, seed_periods[:4])
            _spent_in(rows[0], seed_periods[0])
            _spent_in(rows[2], seed_periods[2])

            with pytest.raises(ValidationError, match="Feb 13"):
                _save(template, _UNPAID, seed_periods[0])

    def test_a_paid_bills_own_payment_is_no_purchase(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """A paid envelope with nothing bought under it hides nothing."""
        with app.app_context():
            template, rows = _groceries(seed_user, seed_periods[:3], is_envelope=False)
            _events.paid(rows[0], on=seed_periods[0].start_date)
            _db.session.commit()
            _save(template, _OVER, seed_periods[0])
            assert _stored(template) == (_OVER, []), "precondition: an envelope now"

            _save(template, _UNPAID, seed_periods[0])

            assert _stored(template) == (_UNPAID, [])

    def test_back_and_over_are_never_refused_for_them(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """Both go on taking purchases."""
        with app.app_context():
            template, rows = _groceries(seed_user, seed_periods[:3])
            _spent_in(rows[0], seed_periods[0])

            _save(template, _BACK, seed_periods[0])

            assert _stored(template) == (_BACK, [])


class TestMovingARow:
    """The same rule at the other door: a row moved into a paycheck of a bill."""

    def test_a_row_holding_purchases_may_not_move_where_its_item_is_a_bill(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """Unpaid from Jan 30; Jan 16's row holds some, so Jan 30's is refused."""
        with app.app_context():
            template, rows = _groceries(seed_user, seed_periods[:3])
            _spent_in(rows[1], seed_periods[1])
            _save(template, _UNPAID, seed_periods[2])
            held = what_only_an_envelope_holds(rows[1])

            refusal = move_refusal(rows[1], held, seed_periods[2].start_date)

            assert refusal.startswith(
                '"Groceries" holds purchases, and it is "Unpaid until paid" in the Jan 30',
            )
            assert move_refusal(rows[1], held, seed_periods[0].start_date) is None


class TestTheHistory:
    """What the form lists, newest first."""

    def test_each_line_says_since_when_and_which_is_in_force(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """Over from the start, back from Jan 16, unpaid from Jan 30, read on Jan 16."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods[:3])
            _save(template, _BACK, seed_periods[1])
            _save(template, _UNPAID, seed_periods[2])

            history = build_answer_history(template, seed_periods[1].start_date)

            assert [
                (row.effective_date, row.answer, row.status_label) for row in history
            ] == [
                (date(2026, 1, 30), "Unpaid until paid", "Scheduled"),
                (date(2026, 1, 16), "Back to checking", "Current"),
                (None, "Carries over", "Earliest"),
            ]

    def test_income_shows_none(self, app, db, seed_user, seed_periods):  # pylint: disable=unused-argument
        """It has one answer, and its form shows no choice."""
        with app.app_context():
            template, _rows = _groceries(seed_user, seed_periods[:3], is_envelope=False)
            _save(template, _UNPAID, seed_periods[0], type_enum=TxnTypeEnum.INCOME)

            assert not build_answer_history(template, seed_periods[1].start_date)

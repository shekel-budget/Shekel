"""What one paycheck does with an envelope's money left over (step#6530, task#6655).

``docs/design/envelopes.md`` section 2: the item says what normally happens, and one
paycheck may say otherwise.  Graded here: which rows offer a choice, what a paycheck
follows once one is made, and that picking the usual answer takes it back.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import LeftoverAnswerEnum, StatusEnum, TxnTypeEnum
from app.exceptions import (
    PayPeriodDiscardRequired,
    PayPeriodRemovalRefused,
    ValidationError,
)
from app.extensions import db
from app.models.paycheck_leftover_choice import PaycheckLeftoverChoice
from app.models.transaction import Transaction
from app.services import pay_period_admin
from app.services.leftover_setting_service import AnswerSave, save_answer
from app.services.paycheck_leftover_service import (
    PaycheckAnswer,
    choose_for_the_paycheck,
    paycheck_answer,
)
from app.utils.dates import display_today
from tests import _events
from tests._empty import EMPTY_LIST
from tests._test_helpers import (
    bare_expense_template,
    clear_the_schedule,
    generate_row_of,
    make_cadence_rule,
    make_expense_template,
    populate_in_a_fresh_pass,
    record_paydays_across_a_hole,
    rhythm_of,
    state_template_price,
)
from tests.oracles.recurrence_baseline import MONTHLY, WEEKLY

_BACK = LeftoverAnswerEnum.BACK_TO_CHECKING
_OVER = LeftoverAnswerEnum.CARRIES_OVER
_UNPAID = LeftoverAnswerEnum.UNPAID_UNTIL_PAID


def _id(answer):
    """Return the ``ref.leftover_answers`` id of *answer*."""
    return ref_cache.leftover_answer_id(answer)


def _gas(seed_user, periods, *, is_envelope=True):
    """Return a committed "Gas" that carries over, one row in each of *periods*."""
    template = make_expense_template(
        db.session, seed_user, name="Gas", amount="80.00",
        category_key="Groceries", is_envelope=is_envelope,
    )
    rows = [generate_row_of(template, period) for period in periods]
    db.session.commit()
    return template, rows


def _set(template, answer, period):
    """Change what *template* normally does from *period*'s paycheck on, committed."""
    save_answer(template, AnswerSave(
        answer_id=_id(answer), type_id=template.transaction_type_id,
        payday=period.start_date,
    ))
    db.session.commit()


def _choose(row, answer):
    """Choose *answer* for *row*'s paycheck, committed, and read the row anew."""
    choose_for_the_paycheck(row, _id(answer))
    db.session.commit()
    return db.session.get(Transaction, row.id)


def _outcomes(rows):
    """Return what each row's paycheck does with money left over, read anew."""
    db.session.expire_all()
    return [ref_cache.leftover_answer_member(row.leftover_outcome_id) for row in rows]


class TestAChoiceForOnePaycheck:
    """It holds for its own paycheck, and the setting for every other."""

    def test_it_moves_its_own_paycheck_and_no_other(
        self, app, seed_user, seed_periods,
    ):
        """Three paychecks carry over; the middle one goes back this once."""
        with app.app_context():
            template, rows = _gas(seed_user, seed_periods[:3])

            _choose(rows[1], _BACK)

            assert _outcomes(rows) == [_OVER, _BACK, _OVER]
            assert [row.leftover_answer_id for row in rows] == [_id(_OVER)] * 3
            assert template.leftover_changes == EMPTY_LIST

    def test_picking_the_usual_answer_takes_it_back(
        self, app, seed_user, seed_periods,
    ):
        """No row is kept that agrees, so the paycheck follows the setting again.

        Gas is then set to go back from the first paycheck on, and the middle one
        goes back with the others.  A stored "carries over" would have held it.
        """
        with app.app_context():
            template, rows = _gas(seed_user, seed_periods[:3])
            _choose(rows[1], _BACK)
            _choose(rows[1], _OVER)
            assert db.session.query(PaycheckLeftoverChoice).count() == 0

            _set(template, _BACK, seed_periods[0])

            assert _outcomes(rows) == [_BACK, _BACK, _BACK]

    def test_the_setting_changed_round_it_leaves_it_as_chosen(
        self, app, seed_user, seed_periods,
    ):
        """"A paycheck you set differently by hand keeps your choice" (ruling#6635).

        The setting comes to say the same as the choice, then goes back to what it
        was: the choice outlives both.
        """
        with app.app_context():
            template, rows = _gas(seed_user, seed_periods[:3])
            _choose(rows[1], _BACK)

            _set(template, _BACK, seed_periods[1])
            assert _outcomes(rows) == [_OVER, _BACK, _BACK]
            _set(template, _OVER, seed_periods[1])

            assert _outcomes(rows) == [_OVER, _BACK, _OVER]

    def test_two_rows_of_the_item_in_one_paycheck_follow_one_choice(
        self, app, seed_user, seed_periods,
    ):
        """A weekly envelope has two rows in a two-week paycheck, and one choice."""
        with app.app_context():
            template = bare_expense_template(
                db.session, seed_user, name="Lunches", is_envelope=True,
            )
            state_template_price(template, Decimal("25.00"))
            make_cadence_rule(
                template, WEEKLY, starts_on=seed_periods[0].start_date,
            )
            populate_in_a_fresh_pass(seed_user["user"].id, {seed_periods[0].id})
            db.session.commit()
            rows = db.session.query(Transaction).filter_by(
                template_id=template.id,
            ).order_by(Transaction.due_date).all()
            assert len(rows) == 2

            _choose(rows[0], _BACK)

            assert _outcomes(rows) == [_BACK, _BACK]

    def test_the_rows_counter_advances_once(self, app, seed_user, seed_periods):
        """A second card drawn before the save is then out of date."""
        with app.app_context():
            _template, rows = _gas(seed_user, seed_periods[:1])
            before = rows[0].version_id

            assert _choose(rows[0], _BACK).version_id == before + 1

    def test_a_paycheck_become_a_bills_does_not_read_it(
        self, app, seed_user, seed_periods,
    ):
        """Kept, and back in force when the item is an envelope there again."""
        with app.app_context():
            template, rows = _gas(seed_user, seed_periods[:2])
            _choose(rows[1], _BACK)

            _set(template, _UNPAID, seed_periods[1])
            assert _outcomes(rows) == [_OVER, _UNPAID]
            assert paycheck_answer(rows[1]) is None
            _set(template, _OVER, seed_periods[1])

            assert _outcomes(rows) == [_OVER, _BACK]

    def test_an_item_that_stops_repeating_does_not_read_it(
        self, app, seed_user, seed_periods,
    ):
        """Its card edits the item's own answer then, and shows no choice.

        A choice still followed would close the envelope at Carry Forward while its
        card read "Carries over".
        """
        with app.app_context():
            template, rows = _gas(seed_user, seed_periods[:1])
            _choose(rows[0], _BACK)

            clear_the_schedule(template)
            db.session.commit()

            assert _outcomes(rows) == [_OVER]
            assert paycheck_answer(rows[0]) is None

    def test_an_item_made_income_loses_its_choices(
        self, app, seed_user, seed_periods,
    ):
        """Income has no money left over, and the database would refuse the type."""
        with app.app_context():
            template, rows = _gas(seed_user, seed_periods[:2])
            _choose(rows[1], _BACK)

            save_answer(template, AnswerSave(
                answer_id=_id(_UNPAID),
                type_id=ref_cache.txn_type_id(TxnTypeEnum.INCOME),
                payday=seed_periods[0].start_date,
            ))
            db.session.commit()

            assert db.session.query(PaycheckLeftoverChoice).count() == 0
            assert template.is_income is True


class TestWhichRowsOfferOne:
    """An envelope still planned, of an item that repeats."""

    def test_an_envelope_says_what_it_does_and_what_it_normally_does(
        self, app, seed_user, seed_periods,
    ):
        """The two are one until a choice is made."""
        with app.app_context():
            _template, rows = _gas(seed_user, seed_periods[:1])
            assert paycheck_answer(rows[0]) == PaycheckAnswer(
                in_force=_id(_OVER), usual=_id(_OVER),
            )

            assert paycheck_answer(_choose(rows[0], _BACK)) == PaycheckAnswer(
                in_force=_id(_BACK), usual=_id(_OVER),
            )

    def test_a_paid_or_cancelled_envelope_offers_none(
        self, app, seed_user, seed_periods,
    ):
        """Nothing of either is left to carry or send back."""
        with app.app_context():
            _template, rows = _gas(seed_user, seed_periods[:2])
            assert None not in [paycheck_answer(row) for row in rows]

            _events.paid(rows[0])
            rows[1].status_id = ref_cache.status_id(StatusEnum.CANCELLED)
            db.session.commit()

            assert [paycheck_answer(row) for row in rows] == [None, None]

    def test_a_bill_offers_none_and_refuses_one(self, app, seed_user, seed_periods):
        """The refusal names the paycheck and stores nothing."""
        with app.app_context():
            _template, rows = _gas(seed_user, seed_periods[:1], is_envelope=False)
            assert paycheck_answer(rows[0]) is None

            with pytest.raises(ValidationError, match="Gas") as refused:
                choose_for_the_paycheck(rows[0], _id(_BACK))

            assert "no money left over to choose for" in str(refused.value)
            assert db.session.query(PaycheckLeftoverChoice).count() == 0


class TestRemovingThePaychecksThemselves:
    """A paycheck set differently is one the owner changed, to each door that drops it.

    A rebuild drops none (step#5216's Decision): its bill is kept, and the choice with it.
    """

    def test_a_truncated_tail_asks_first_then_the_choice_goes(self, app, seed_user):
        """Of two repeating rows one is counted, and its choice dies with its paycheck."""
        with app.app_context():
            periods = record_paydays_across_a_hole(
                user_id=seed_user["user"].id,
                first_payday=display_today() + timedelta(days=14),
                num_periods=4, rhythm=rhythm_of(14),
            )
            db.session.commit()
            user_id = seed_user["user"].id
            _template, rows = _gas(seed_user, periods[2:])
            _choose(rows[0], _BACK)

            with pytest.raises(PayPeriodDiscardRequired) as asked:
                pay_period_admin.truncate_pay_periods(
                    user_id, keep_through_period_id=periods[1].id,
                )
            assert asked.value.count == 1
            assert db.session.query(PaycheckLeftoverChoice).count() == 1

            assert pay_period_admin.truncate_pay_periods(
                user_id, keep_through_period_id=periods[1].id, confirm_discard=True,
            ) == 2
            db.session.commit()
            assert db.session.query(PaycheckLeftoverChoice).count() == 0

    def test_a_rebuild_to_weekly_pay_asks_nothing_and_keeps_both_settings(
        self, app, seed_user, seed_periods,
    ):
        """The choice goes with its bill; the change stays on its date, now between two.

        Paid every 14 days, Gas goes back to checking from Apr 24 on, and once on Apr 10
        too.  Rebuilt to every 7 days from Mar 28, the paydays are Mar 28, Apr 4, 11, 18
        and 25 and May 2: the first four are before Apr 24 and carry over, the last two
        after it and go back.  Mar 28 takes Mar 27's place, so Apr 10's bill, the one
        after, is Apr 4's now, and still goes back.
        """
        with app.app_context():
            user_id = seed_user["user"].id
            template, rows = _gas(seed_user, seed_periods[7:])
            assert [row.payday for row in rows] == [
                date(2026, 4, 10), date(2026, 4, 24), date(2026, 5, 8),
            ]
            _set(template, _BACK, seed_periods[8])
            _choose(rows[0], _BACK)
            assert _outcomes(rows) == [_BACK, _BACK, _BACK]
            chosen = rows[0].id
            rebuilt = {
                "new_start_date": date(2026, 3, 28), "num_periods": 6,
                "rhythm": rhythm_of(7),
            }

            made = pay_period_admin.regenerate_pay_periods(user_id, **rebuilt)
            db.session.commit()
            populate_in_a_fresh_pass(user_id, {period.id for period in made})
            db.session.commit()

            rows = sorted(
                db.session.query(Transaction).filter_by(template_id=template.id),
                key=lambda row: row.payday,
            )
            assert [row.payday for row in rows] == [
                date(2026, 3, 28), date(2026, 4, 4), date(2026, 4, 11),
                date(2026, 4, 18), date(2026, 4, 25), date(2026, 5, 2),
            ]
            assert _outcomes(rows) == [_OVER, _BACK, _OVER, _OVER, _BACK, _BACK]
            assert rows[1].id == chosen
            assert db.session.query(PaycheckLeftoverChoice).count() == 1

    def test_the_earliest_paychecks_are_refused_while_one_is_set_differently(
        self, app, seed_user, seed_periods,
    ):
        """Named once, by its paycheck, as an item the owner changed; then let go.

        The first paycheck's row is untouched, so only the second's is named.
        """
        with app.app_context():
            user_id = seed_user["user"].id
            _template, rows = _gas(seed_user, seed_periods[:2])
            _choose(rows[1], _BACK)

            with pytest.raises(PayPeriodRemovalRefused) as refused:
                pay_period_admin.remove_earlier_pay_periods(user_id, seed_periods[2].id)
            db.session.rollback()

            assert str(refused.value) == (
                f"The {seed_periods[1].start_date.isoformat()} paycheck holds 1 item "
                "you entered or changed (Gas). Delete or move it first."
            )

            _choose(rows[1], _OVER)
            pay_period_admin.remove_earlier_pay_periods(user_id, seed_periods[2].id)

    def test_a_choice_nothing_follows_holds_no_paycheck(self, app, seed_user):
        """Its paycheck is a bill's now, so no card shows it to be taken back."""
        with app.app_context():
            periods = record_paydays_across_a_hole(
                user_id=seed_user["user"].id,
                first_payday=display_today() + timedelta(days=14),
                num_periods=4, rhythm=rhythm_of(14),
            )
            db.session.commit()
            template, rows = _gas(seed_user, periods[2:])
            _choose(rows[0], _BACK)
            _set(template, _UNPAID, periods[2])

            assert pay_period_admin.truncate_pay_periods(
                seed_user["user"].id, keep_through_period_id=periods[1].id,
            ) == 2


def _rebuild_from(seed_user, payday):
    """Rebuild every paycheck from *payday* on, still 14 days apart, asking nothing."""
    pay_period_admin.regenerate_pay_periods(
        seed_user["user"].id, new_start_date=payday, num_periods=6,
        rhythm=rhythm_of(14),
    )
    db.session.commit()


def _by_paycheck(template):
    """``{payday: what it does with money left over}`` of *template*'s rows, read anew."""
    db.session.expire_all()
    rows = db.session.query(Transaction).filter_by(template_id=template.id).all()
    return dict(zip((row.payday for row in rows), _outcomes(rows)))


def _repeating(seed_user, cadence, starts_on, periods):
    """Return "Gas" that carries over, at *cadence* from *starts_on*, made in *periods*."""
    template = bare_expense_template(db.session, seed_user, name="Gas", is_envelope=True)
    state_template_price(template, Decimal("50.00"))
    make_cadence_rule(template, cadence, starts_on=starts_on)
    db.session.commit()
    populate_in_a_fresh_pass(seed_user["user"].id, {period.id for period in periods})
    db.session.commit()
    return template


class TestARebuildKeepsWhatWasChosen:
    """A choice goes with its bill to the paycheck a rebuild puts it in (step#5216's Decision).

    Paydays are every second Friday of 2026: Mar 13, 27, Apr 10, 24.  Today is Mar 20, so
    a rebuild from Mar 30 replaces Mar 27's paycheck and every later one.
    """

    @pytest.mark.parametrize("is_hidden", [False, True])
    def test_a_payday_three_days_later(self, seed_user, seed_periods, is_hidden):
        """Mar 27's goes back and is Mar 30's now; Apr 10's, as usual, is Apr 13's.

        One its item's archive hid keeps its choice too, for the day it comes back.
        """
        template, rows = _gas(seed_user, seed_periods[6:8])
        _choose(rows[0], _BACK)
        rows[0].is_deleted = is_hidden
        db.session.commit()

        _rebuild_from(seed_user, date(2026, 3, 30))

        assert _by_paycheck(template) == {
            date(2026, 3, 30): _BACK, date(2026, 4, 13): _OVER,
        }

    def test_a_bill_in_another_paycheck_takes_it_there(self, seed_user, seed_periods):
        """Due Mar 28, in Mar 27's paycheck: Mar 13's runs to Mar 29 now, and holds it."""
        template = _repeating(
            seed_user, MONTHLY, date(2026, 3, 28), seed_periods[6:7],
        )
        (row,) = db.session.query(Transaction).filter_by(template_id=template.id)
        _choose(row, _BACK)

        _rebuild_from(seed_user, date(2026, 3, 30))

        assert _by_paycheck(template) == {date(2026, 3, 13): _BACK}

    def test_a_paycheck_with_a_choice_of_its_own_keeps_it(self, seed_user, seed_periods):
        """Weekly bills: Mar 27's comes into Mar 13's paycheck, which goes back already.

        Gas goes back from Mar 27 on, and Mar 27's paycheck alone carries over.  Its other
        bill, Apr 3's, is in Mar 30's paycheck, which carries over with it.
        """
        template = _repeating(
            seed_user, WEEKLY, date(2026, 3, 13), seed_periods[5:7],
        )
        rows = {
            row.occurs_on: row
            for row in db.session.query(Transaction).filter_by(template_id=template.id)
        }
        assert sorted(rows) == [
            date(2026, 3, 13), date(2026, 3, 20), date(2026, 3, 27), date(2026, 4, 3),
        ]
        _choose(rows[date(2026, 3, 13)], _BACK)
        _set(template, _BACK, seed_periods[6])
        _choose(rows[date(2026, 3, 27)], _OVER)

        _rebuild_from(seed_user, date(2026, 3, 30))

        assert {day: row.payday for day, row in rows.items()} == {
            date(2026, 3, 13): date(2026, 3, 13), date(2026, 3, 20): date(2026, 3, 13),
            date(2026, 3, 27): date(2026, 3, 13), date(2026, 4, 3): date(2026, 3, 30),
        }
        assert _by_paycheck(template) == {
            date(2026, 3, 13): _BACK, date(2026, 3, 30): _OVER,
        }

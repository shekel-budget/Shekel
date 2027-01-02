"""
Shekel Budget App -- the ONE producer of a one-off (plan step balance:X-bi-7b)

Ruling **R-BAL20**: every plan item has exactly one definition, so a one-off
is a RULE-LESS definition plus its placed row.  ``app.services.one_off`` is
the one door that mints that shape, and these cases grade each clause of what
it states against the ruling that states it:

* the DEFINITION carries the name, category, type, account, owner and both
  flags, and has no rule (``recurs`` is ``False`` on it and on its row);
* the AMOUNT is the row's own and nothing else says it (step#6532), so the
  definition states no price until a schedule writes rows at one;
* a row nobody gave a DUE DATE states none, and is due on the first day of the
  paycheck it is in (step#6536's first Decision); one given a day keeps it, a
  payday included, and neither answers a day of a schedule (task#8006);
* the row is born Projected and unflagged (``is_override`` False,
  **R-BAL28**), naming no price list;
* a definition may carry NO category (**R-BAL24**, migration
  ``9c1e4b7a2d3f``), which the bank door needs;
* :func:`place_row_of` places a SECOND row of the same definition, in another
  paycheck or the same one.

Every case builds through the producer and reads back through the app's own
readers (``resolved_amount`` is the one resolver), never through a hand-built
row -- a control routed round the door would grade a shape the app never
writes.
"""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum, TxnTypeEnum
from app.extensions import db
from app.models.amount_ownership import AmountOwnership
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services import transaction_service
from app.services.one_off import (
    OneOffToPlace,
    PlacedDates,
    RowToMove,
    amounts_planned_last,
    dates_after_move,
    meets_an_open_pot_in,
    place_one_off,
    place_row_of,
    state_dates,
)
from app.services.pay_calendar import calendar_for
from app.services.card_row_dates import RowDates
from app.services.recurrence_engine import unruled_row_fields
from app.services.template_amount_service import amount_versions, states_no_price
from tests._test_helpers import (
    is_an_envelope,
    leftover_answer_for,
    resolved_amount,
    row_to_place,
)
from tests._empty import EMPTY_DICT, EMPTY_LIST


def _spec(seed_user, *, is_envelope=False, **overrides):
    """Return a Kayla's Kindle spec on the seed account, with *overrides*."""
    fields = {
        "user_id": seed_user["user"].id,
        "account_id": seed_user["account"].id,
        "transaction_type_id": ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        "name": "Kayla's Kindle",
        "category_id": seed_user["categories"]["Groceries"].id,
        "leftover_answer_id": leftover_answer_for(is_envelope=is_envelope),
    }
    fields.update(overrides)
    return OneOffToPlace(**fields)


def _period(seed_user, seed_periods_today, index):
    """Return the derived paycheck at *index* off the owner's calendar."""
    period = calendar_for(seed_user["user"].id).period_by_id(
        seed_periods_today[index].id,
    )
    assert period is not None
    return period


def _moved(*, shown, given=None, typed=None):
    """A row off a card due *shown*, *given* that day or none, *typed* beside the move."""
    return RowToMove(typed=typed, given=given, shown=shown)


class TestWhatTheProducerMints:
    """``place_one_off``: the definition, the series, the row."""

    def test_the_definition_carries_what_the_owner_said_and_has_no_rule(
        self, app, seed_user, seed_periods_today,
    ):
        """Name, category, type, account, owner and both flags; ``recurs`` False."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            row = place_one_off(
                _spec(seed_user, is_envelope=True, companion_visible=True),
                period, row_to_place("162.25"), scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()

            definition = db.session.get(TransactionTemplate, row.template_id)
            assert definition.name == "Kayla's Kindle"
            assert definition.category_id == seed_user["categories"]["Groceries"].id
            assert definition.transaction_type_id == ref_cache.txn_type_id(
                TxnTypeEnum.EXPENSE,
            )
            assert definition.newest_account_id == seed_user["account"].id
            assert definition.user_id == seed_user["user"].id
            assert is_an_envelope(definition) is True
            assert definition.companion_visible is True
            assert definition.is_active is True
            assert definition.recurrence_rule is None
            assert definition.recurs is False
            assert row.recurs is False
            # The row reads the definition's flags, never its own cells.
            assert row.tracks_purchases is True
            assert row.visible_to_companion is True

    def test_the_item_states_no_price(
        self, app, seed_user, seed_periods_today,
    ):
        """Nothing repeats, so there is no price for a later bill to be planned at."""
        with app.app_context():
            row = place_one_off(
                _spec(seed_user), _period(seed_user, seed_periods_today, 4),
                row_to_place("162.25"), scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()

            assert amount_versions(row.template) == EMPTY_LIST
            assert states_no_price(row.template)

    def test_the_row_owns_its_amount_and_names_no_price_list(
        self, app, seed_user, seed_periods_today,
    ):
        """What was typed is stored on the row, and read back from it alone."""
        with app.app_context():
            row = place_one_off(
                _spec(seed_user), _period(seed_user, seed_periods_today, 4),
                row_to_place("162.25"), scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()

            db.session.refresh(row)
            assert row.estimated_amount == Decimal("162.25")
            assert row.amount_source_id is None
            assert row.series_number is None
            assert resolved_amount(row) == Decimal("162.25")

    def test_a_row_given_no_day_states_none_and_is_due_on_its_paychecks_start(
        self, app, seed_user, seed_periods_today,
    ):
        """The day it is due is worked out, so no column says somebody gave it."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            row = place_one_off(
                _spec(seed_user), period,
                row_to_place("162.25"), scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()

            db.session.refresh(row)
            assert row.stated_due_date is None
            assert row.occurs_on is None
            assert row.on_card_from is None
            assert row.due_date == period.start_date
            assert row.due_date == seed_periods_today[4].start_date
            assert row.pay_period_id == seed_periods_today[4].id

    def test_a_row_given_its_payday_states_it(
        self, app, seed_user, seed_periods_today,
    ):
        """Due the same day as one given none, and told from it by what it states."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            row = place_one_off(
                _spec(seed_user), period,
                row_to_place("162.25", due_date=period.start_date),
                scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()

            db.session.refresh(row)
            assert row.stated_due_date == period.start_date
            assert row.occurs_on is None
            assert row.due_date == period.start_date

    def test_a_row_added_to_a_card_is_due_the_day_it_was_added(
        self, app, seed_user, seed_periods_today,
    ):
        """Three days into the paycheck: due then, with no day stated (ruling#2965)."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            added = period.start_date + timedelta(days=3)
            row = place_one_off(
                _spec(seed_user), period,
                row_to_place("162.25", on_card_from=added), scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()

            db.session.refresh(row)
            assert row.stated_due_date is None
            assert row.occurs_on is None
            assert row.due_date == added

    def test_a_stated_due_date_is_honoured(
        self, app, seed_user, seed_periods_today,
    ):
        """The owner's day wins over the paycheck's start."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            stated = period.start_date + timedelta(days=6)
            row = place_one_off(
                _spec(seed_user), period, row_to_place("162.25", due_date=stated),
                scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()

            assert row.due_date == stated
            assert row.stated_due_date == stated

    def test_the_row_is_born_projected_unflagged_and_the_owners(
        self, app, seed_user, seed_periods_today,
    ):
        """Projected, ``is_override`` False (R-BAL28), the spec's scenario and owner."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            row = place_one_off(
                _spec(seed_user), period,
                row_to_place("162.25"), scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()

            assert row.status_id == ref_cache.status_id(StatusEnum.PROJECTED)
            assert row.is_override is False
            assert row.is_deleted is False
            assert row.scenario_id == seed_user["scenario"].id
            assert row.user_id == seed_user["user"].id
            assert row.account_id == seed_user["account"].id
            assert row.name == "Kayla's Kindle"
            assert row.category_id == seed_user["categories"]["Groceries"].id

    def test_a_definition_may_carry_no_category(
        self, app, seed_user, seed_periods_today,
    ):
        """R-BAL24: the bank door's row for money nothing can categorise."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            row = place_one_off(
                _spec(seed_user, category_id=None, name="POS DEBIT 4417"),
                period, row_to_place("162.25"), scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()

            assert row.template.category_id is None
            assert row.category_id is None
            assert resolved_amount(row) == Decimal("162.25")

    def test_a_zero_amount_is_legal(
        self, app, seed_user, seed_periods_today,
    ):
        """A bank-born envelope budgets nothing, because nothing budgeted it."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            row = place_one_off(
                _spec(seed_user), period, row_to_place("0.00"),
                scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()

            assert row.estimated_amount == Decimal("0.00")
            assert resolved_amount(row) == Decimal("0.00")

    def test_nothing_is_committed_by_the_producer(
        self, app, seed_user, seed_periods_today,
    ):
        """The caller owns the unit of work: a rollback takes definition and row back."""
        with app.app_context():
            before = db.session.query(TransactionTemplate).count()
            period = _period(seed_user, seed_periods_today, 4)
            place_one_off(
                _spec(seed_user), period,
                row_to_place("162.25"), scenario_id=seed_user["scenario"].id,
            )
            db.session.rollback()

            assert db.session.query(TransactionTemplate).count() == before
            assert db.session.query(Transaction).filter_by(
                name="Kayla's Kindle",
            ).count() == 0


class TestPlacingARowOfAnExistingDefinition:
    """``place_row_of``: the shape a bank-born envelope takes across paychecks."""

    def test_a_second_paycheck_takes_its_own_row_of_the_same_definition(
        self, app, seed_user, seed_periods_today,
    ):
        """Two rows, one definition, each dated on its own paycheck's start."""
        with app.app_context():
            first = _period(seed_user, seed_periods_today, 4)
            second = _period(seed_user, seed_periods_today, 6)
            row = place_one_off(
                _spec(seed_user, is_envelope=True),
                first, row_to_place("0.00"), scenario_id=seed_user["scenario"].id,
            )
            later = place_row_of(
                row.template, second, row_to_place("25.00"),
                scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()

            assert later.template_id == row.template_id
            assert later.id != row.id
            assert later.pay_period_id == seed_periods_today[6].id
            assert later.due_date == second.start_date
            assert later.occurs_on is None
            assert later.recurs is False
            assert later.tracks_purchases is True
            # What the second costs is its own, and says nothing of the first.
            assert resolved_amount(later) == Decimal("25.00")
            assert resolved_amount(row) == Decimal("0.00")
            assert states_no_price(row.template)
            assert db.session.query(Transaction).filter_by(
                template_id=row.template_id,
            ).count() == 2

    def test_the_five_derived_columns_are_the_maintain_twins_statement(
        self, app, seed_user, seed_periods_today,
    ):
        """A row as born equals what ``unruled_row_fields`` says of it, at its own amount.

        The structural half of ONE statement: the producer and the maintain
        twin read the same function, so a mutation that spelled the five
        columns a second way in either would part here.
        """
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            row = place_one_off(
                _spec(seed_user, is_envelope=True),
                period, row_to_place("162.25"), scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()

            said = unruled_row_fields(
                row.template, RowDates(None, None, None, off_a_card=period.start_date),
                AmountOwnership.own(Decimal("162.25")),
            )
            assert row.account_id == said.account_id
            assert row.name == said.name
            assert row.category_id == said.category_id
            assert row.transaction_type_id == said.transaction_type_id
            assert row.amount_ownership == said.amount_ownership
            assert row.stated_due_date == said.due_date


class TestAMovedRowOffACard:
    """``dates_after_move`` off a card: a day given stays, and none follows the paycheck."""

    def test_a_row_given_no_day_follows_its_paycheck(
        self, app, seed_user, seed_periods_today,
    ):
        """It states none still, so it is due on the new paycheck's first day."""
        with app.app_context():
            source = _period(seed_user, seed_periods_today, 2)
            target = _period(seed_user, seed_periods_today, 3)
            dates = dates_after_move(
                _moved(shown=source.start_date), target.start_date,
            )
            assert dates == PlacedDates(None, None)
            assert dates.shown_in(target.start_date) == target.start_date

    def test_a_day_given_stays_the_old_payday_included(
        self, app, seed_user, seed_periods_today,
    ):
        """Its old paycheck's first day, given, stays: it is no longer read as none."""
        with app.app_context():
            source = _period(seed_user, seed_periods_today, 2)
            target = _period(seed_user, seed_periods_today, 3)
            for given in (source.start_date, source.start_date + timedelta(days=6)):
                dates = dates_after_move(
                    _moved(shown=given, given=given), target.start_date,
                )
                assert dates == PlacedDates(given, None)
                assert dates.shown_in(target.start_date) == given

    def test_a_day_typed_beside_the_move_stands_the_old_payday_included(
        self, app, seed_user, seed_periods_today,
    ):
        """Whatever the row held, given or not."""
        with app.app_context():
            source = _period(seed_user, seed_periods_today, 2)
            target = _period(seed_user, seed_periods_today, 3)
            held = source.start_date + timedelta(days=6)
            for typed in (source.start_date, source.start_date + timedelta(days=3)):
                assert dates_after_move(
                    _moved(shown=held, given=held, typed=typed), target.start_date,
                ) == PlacedDates(typed, None)
                assert dates_after_move(
                    _moved(shown=held, typed=typed), target.start_date,
                ) == PlacedDates(typed, None)

    def test_the_day_it_came_onto_a_card_goes_where_no_card_counts_it(
        self, app, seed_user, seed_periods_today,
    ):
        """Moved as an envelope, it is due on its new paycheck's first day.

        A paycheck begun before it was added included: an envelope is.
        """
        with app.app_context():
            source = _period(seed_user, seed_periods_today, 2)
            earlier = _period(seed_user, seed_periods_today, 1)
            added = source.start_date + timedelta(days=3)
            dates = dates_after_move(
                RowToMove(typed=None, given=None, shown=added, on_card_from=added),
                earlier.start_date,
            )
            assert dates == PlacedDates(None, None)
            assert dates.shown_in(earlier.start_date) == earlier.start_date


class TestAMovedRowOnACard:
    """``dates_after_move`` on a card: ruling#2976, its clauses one by one.

    The paychecks start Jan 16 and Jan 30, and today is Jan 22.  Each case holds for a day
    given and for one worked out alike.  The doors and the money are
    ``tests/test_routes/test_card_row_moved.py``.
    """

    _SOURCE_START = date(2026, 1, 16)
    _TODAY = date(2026, 1, 22)

    def _dates(self, held, payday=date(2026, 1, 30), **row):
        """The dates a row given *held* is left with, moved to the paycheck beginning *payday*.

        And the same day due where *held* is worked out, not given.
        """
        row.setdefault("typed", None)
        row.setdefault("card_today", self._TODAY)
        given = dates_after_move(RowToMove(given=held, shown=held, **row), payday)
        worked_out = dates_after_move(
            RowToMove(given=None, shown=held, on_card_from=held, **row), payday,
        )
        assert worked_out.shown_in(payday) == given.shown_in(payday)
        return given

    def _after(self, seed_user, seed_periods, held, target_index, **row):
        """The day a row due *held* is due, moved to the paycheck at *target_index*."""
        payday = _period(seed_user, seed_periods, target_index).start_date
        return self._dates(held, payday, **row).shown_in(payday)

    def test_a_bill_whose_date_has_passed_keeps_it(self, seed_user, seed_periods):
        """Jan 20 has passed, so it stays, moved to either paycheck."""
        assert self._after(seed_user, seed_periods, date(2026, 1, 20), 2) == date(2026, 1, 20)
        assert self._after(seed_user, seed_periods, date(2026, 1, 20), 0) == date(2026, 1, 20)

    def test_a_passed_bills_day_is_written_as_one_given(self):
        """It says when the bill was bought, so it no longer follows a paycheck."""
        assert self._dates(date(2026, 1, 20)).stated == date(2026, 1, 20)

    def test_a_bill_dated_today_keeps_it(self, seed_user, seed_periods):
        """Today reads as passed: a row added today moves as it would tomorrow."""
        assert self._after(seed_user, seed_periods, self._TODAY, 2) == self._TODAY

    def test_a_bill_dated_ahead_follows_to_a_paycheck_not_started(
        self, seed_user, seed_periods,
    ):
        """Dated Jan 23, a day ahead: Jan 30's paycheck has not started, so Jan 30."""
        assert self._after(seed_user, seed_periods, date(2026, 1, 23), 2) == date(2026, 1, 30)

    def test_a_bill_that_follows_states_no_day_and_came_on_today(self):
        """Nobody gave it the new one, and a true-up since it was added must not hold it."""
        assert self._dates(date(2026, 1, 23)) == PlacedDates(None, self._TODAY)

    def test_one_given_the_day_it_follows_to_keeps_it_as_given(self):
        """Jan 30 into Jan 30's paycheck, or today into one begun: nothing about it moves."""
        ahead = date(2026, 1, 30)
        assert self._dates(ahead, ahead) == PlacedDates(ahead, None)
        assert self._dates(
            self._TODAY, self._SOURCE_START, is_extra_payment=True,
        ) == PlacedDates(self._TODAY, None)

    def test_a_bill_dated_ahead_follows_to_a_paycheck_started_or_ended(
        self, seed_user, seed_periods,
    ):
        """Dated Jan 30, moved to Jan 16's (started) or Jan 2's (ended): today, Jan 22."""
        assert self._after(seed_user, seed_periods, date(2026, 1, 30), 1) == self._TODAY
        assert self._after(seed_user, seed_periods, date(2026, 1, 30), 0) == self._TODAY

    def test_an_envelope_until_the_move_follows_whatever_its_date(
        self, seed_user, seed_periods,
    ):
        """Jan 20 has passed, but no card counted an envelope from it: Jan 30, then today."""
        assert self._after(
            seed_user, seed_periods, date(2026, 1, 20), 2, was_envelope=True,
        ) == date(2026, 1, 30)
        assert self._after(
            seed_user, seed_periods, date(2026, 1, 20), 1, was_envelope=True,
        ) == self._TODAY

    def test_an_extra_payment_follows_whatever_its_date(self, seed_user, seed_periods):
        """Dated before, on and after today alike: Jan 30's first day, then today."""
        for held in (date(2026, 1, 20), self._TODAY, date(2026, 1, 25)):
            assert self._after(
                seed_user, seed_periods, held, 2, is_extra_payment=True,
            ) == date(2026, 1, 30)
            assert self._after(
                seed_user, seed_periods, held, 1, is_extra_payment=True,
            ) == self._TODAY

    def test_a_date_typed_in_the_same_save_stands(self, seed_user, seed_periods):
        """Typed, it stands on a bill or a payment, the source's first day included."""
        for extra in (False, True):
            for typed in (date(2026, 2, 3), self._SOURCE_START):
                assert self._after(
                    seed_user, seed_periods, date(2026, 1, 25), 2,
                    typed=typed, is_extra_payment=extra,
                ) == typed

    def test_an_extra_payment_means_nothing_off_a_card(self):
        """With no ``card_today``, a Jan 20 given it stays as any other day does."""
        held = date(2026, 1, 20)
        assert dates_after_move(RowToMove(
            typed=None, given=held, shown=held, is_extra_payment=True,
        ), date(2026, 1, 30)) == PlacedDates(held, None)


class TestTheOneWriterOfAPlacedRowsDate:
    """``state_dates``: the day it is due and the day it came onto its card, as one act."""

    def test_a_row_takes_the_day_and_loses_it(
        self, app, seed_user, seed_periods_today,
    ):
        """A day given, then none, and the row shows its payday again."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            row = place_one_off(
                _spec(seed_user), period,
                row_to_place("162.25"), scenario_id=seed_user["scenario"].id,
            )
            moved_to = period.start_date + timedelta(days=9)
            state_dates(row, PlacedDates(moved_to, None))
            db.session.commit()
            db.session.refresh(row)
            assert row.stated_due_date == moved_to
            assert row.due_date == moved_to

            state_dates(row, PlacedDates(None, None))
            db.session.commit()
            db.session.refresh(row)
            assert row.stated_due_date is None
            assert row.due_date == period.start_date

    def test_the_day_it_came_onto_its_card_goes_with_it(
        self, app, seed_user, seed_periods_today,
    ):
        """One nobody gave a day is due the day it came onto its card."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            row = place_one_off(
                _spec(seed_user), period, row_to_place("162.25", due_date=period.start_date),
                scenario_id=seed_user["scenario"].id,
            )
            came = period.start_date + timedelta(days=3)
            state_dates(row, PlacedDates(None, came))
            db.session.commit()
            db.session.refresh(row)
            assert (row.stated_due_date, row.on_card_from) == (None, came)
            assert row.due_date == came


class TestMoneySetAsideIsOneOpenAmountAPaycheck:
    """``meets_an_open_pot_in``: whether a paycheck already holds some of a row's item."""

    @staticmethod
    def _two(seed_user, seed_periods_today, *, is_envelope=True):
        """Two of one item, in the fourth and the fifth of the owner's paychecks."""
        scenario_id = seed_user["scenario"].id
        here, there = (
            _period(seed_user, seed_periods_today, index) for index in (4, 5)
        )
        row = place_one_off(
            _spec(seed_user, is_envelope=is_envelope), here,
            row_to_place("40.00"), scenario_id=scenario_id,
        )
        other = place_row_of(
            row.template, there, row_to_place("25.00"), scenario_id=scenario_id,
        )
        db.session.commit()
        return row, here, other, there

    @staticmethod
    def _met(row, period):
        """Whether *period* holds an open amount of *row*'s item, *row* itself aside."""
        return meets_an_open_pot_in(
            row.template, period.period_id, scenario_id=row.scenario_id, besides=row,
        )

    def test_an_open_one_is_met_where_it_is_and_nowhere_else(
        self, app, seed_user, seed_periods_today,
    ):
        """Its own paycheck holds only itself."""
        with app.app_context():
            row, here, _other, there = self._two(seed_user, seed_periods_today)

            assert self._met(row, there) is True
            assert self._met(row, here) is False

    def test_a_bill_there_is_no_money_set_aside(self, app, seed_user, seed_periods_today):
        """An unpaid purchase of the item holds no open amount."""
        with app.app_context():
            row, _here, _other, there = self._two(
                seed_user, seed_periods_today, is_envelope=False,
            )

            assert self._met(row, there) is False

    @pytest.mark.parametrize("gone", ["paid", "deleted"])
    def test_one_that_is_closed_or_gone_is_not_met(
        self, app, seed_user, seed_periods_today, gone,
    ):
        """No money is set aside in one that is paid, nor in one taken off the grid."""
        with app.app_context():
            row, _here, other, there = self._two(seed_user, seed_periods_today)
            if gone == "paid":
                transaction_service.settle_transaction(other)
            else:
                other.is_deleted = True
            db.session.commit()

            assert self._met(row, there) is False

class TestTheAmountAnItemShows:
    """``amounts_planned_last``: what the newest purchase of an item was planned to cost."""

    @staticmethod
    def _bought_at(seed_user, seed_periods_today, *amounts, name="Kayla's Kindle"):
        """*name*'s purchases at *amounts*, oldest first, each in a paycheck of its own."""
        scenario_id = seed_user["scenario"].id
        first, *later = amounts
        rows = [place_one_off(
            _spec(seed_user, name=name), _period(seed_user, seed_periods_today, 4),
            row_to_place(first), scenario_id=scenario_id,
        )]
        rows += [
            place_row_of(
                rows[0].template, _period(seed_user, seed_periods_today, index),
                row_to_place(amount), scenario_id=scenario_id,
            )
            for index, amount in enumerate(later, start=5)
        ]
        db.session.commit()
        return rows

    def test_one_planned_at_nothing_is_passed_over(
        self, app, seed_user, seed_periods_today,
    ):
        """$16.00, then $6.35, then a bank line's $0.00: $6.35."""
        with app.app_context():
            rows = self._bought_at(
                seed_user, seed_periods_today, "16.00", "6.35", "0.00",
            )
            item_id = rows[0].template_id

            assert amounts_planned_last([item_id]) == {item_id: Decimal("6.35")}

    def test_an_item_with_no_amount_answers_none(
        self, app, seed_user, seed_periods_today,
    ):
        """Its one purchase budgets nothing, so there is no amount to show."""
        with app.app_context():
            rows = self._bought_at(seed_user, seed_periods_today, "0.00")

            assert amounts_planned_last([rows[0].template_id]) == EMPTY_DICT

    def test_a_deleted_one_is_read_only_where_no_other_is_left(
        self, app, seed_user, seed_periods_today,
    ):
        """$6.35 deleted beside $16.00 answers $16.00; with both put away, $6.35."""
        with app.app_context():
            older, newer = self._bought_at(
                seed_user, seed_periods_today, "16.00", "6.35",
            )
            item_id = older.template_id
            newer.is_deleted = True
            db.session.commit()
            assert amounts_planned_last([item_id]) == {item_id: Decimal("16.00")}

            older.is_deleted = True
            db.session.commit()
            assert amounts_planned_last([item_id]) == {item_id: Decimal("6.35")}

    def test_each_item_answers_its_own(
        self, app, seed_user, seed_periods_today,
    ):
        """Two items asked of together, and one not asked of is left out."""
        with app.app_context():
            one, other, _unasked = (
                self._bought_at(
                    seed_user, seed_periods_today, amount, name=name,
                )[0].template_id
                for name, amount in (("Book", "16.00"), ("Pens", "6.35"), ("Lamp", "99.00"))
            )

            assert amounts_planned_last([one, other]) == {
                one: Decimal("16.00"), other: Decimal("6.35"),
            }

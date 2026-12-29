"""
Shekel Budget App -- the ONE producer of a one-off (plan step balance:X-bi-7b)

Ruling **R-BAL20**: every plan item has exactly one definition, so a one-off
is a RULE-LESS definition plus its placed row.  ``app.services.one_off`` is
the one door that mints that shape, and these cases grade each clause of what
it states against the ruling that states it:

* the DEFINITION carries the name, category, type, account, owner and both
  flags, and has no rule (``recurs`` is ``False`` on it and on its row);
* the PRICE lives on the definition as ONE version, its first price, with no
  date (**R-BAL21**, step#5313); the row states no figure and resolves through
  amount rule 3 to the stated amount -- and keeps resolving to it on any date,
  because a first price answers every day before the next change;
* a row nobody gave a DUE DATE states none and answers no occurrence, and is
  due on the first day of the paycheck it is in (step#6536's first Decision);
  one given a day keeps it, a payday included, and answers it (**R-BAL25**);
* the row is born Projected and unflagged (``is_override`` False,
  **R-BAL28**), priced ``derived(TEMPLATE)``;
* a definition may carry NO category (**R-BAL24**, migration
  ``9c1e4b7a2d3f``), which the bank door needs;
* :func:`place_row_of` places a SECOND row of the same definition in another
  paycheck, which is the shape a bank-born envelope takes at ``X-f6c``.

Every case builds through the producer and reads back through the app's own
readers (``resolved_amount`` is the one resolver), never through a hand-built
row -- a control routed round the door would grade a shape the app never
writes.
"""
from datetime import date, timedelta
from decimal import Decimal

from app import ref_cache
from app.enums import AmountSourceEnum, StatusEnum, TxnTypeEnum
from app.extensions import db
from app.models.template_amount_version import TemplateAmountVersion
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services.one_off import (
    OneOffToPlace,
    PlacedDates,
    RowToMove,
    another_row_answers,
    dates_after_move,
    day_answered,
    place_one_off,
    place_row_of,
    restate_price,
    state_dates,
)
from app.services.pay_calendar import calendar_for
from app.services.amount_ownership import state_own_amount
from app.services.card_row_dates import RowDates
from app.services.recurrence_engine import unruled_row_fields
from app.services.template_amount_service import amount_as_of, amount_versions
from tests._test_helpers import (
    is_an_envelope,
    leftover_answer_for,
    resolved_amount,
    row_to_place,
)
from tests._definition_price import newest_price


def _spec(seed_user, *, is_envelope=False, **overrides):
    """Return a Kayla's Kindle spec on the seed account, with *overrides*."""
    fields = {
        "user_id": seed_user["user"].id,
        "account_id": seed_user["account"].id,
        "transaction_type_id": ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        "name": "Kayla's Kindle",
        "amount": Decimal("162.25"),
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
                period, row_to_place(), scenario_id=seed_user["scenario"].id,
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

    def test_the_series_holds_one_version_with_no_date(
        self, app, seed_user, seed_periods_today,
    ):
        """R-BAL21: one version, the first price, which names no day (step#5313)."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            row = place_one_off(
                _spec(seed_user), period,
                row_to_place(), scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()

            versions = amount_versions(row.template)
            assert len(versions) == 1
            assert versions[0].effective_date is None
            assert Decimal(str(versions[0].amount)) == Decimal("162.25")
            assert newest_price(row.template) == Decimal("162.25")

    def test_the_row_states_no_figure_and_resolves_to_the_amount_on_any_date(
        self, app, seed_user, seed_periods_today,
    ):
        """Amount rule 3 prices it; a one-version series is flat everywhere."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            row = place_one_off(
                _spec(seed_user), period,
                row_to_place(), scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()

            assert row.estimated_amount is None
            assert row.amount_source_id == ref_cache.amount_source_id(
                AmountSourceEnum.TEMPLATE,
            )
            assert resolved_amount(row) == Decimal("162.25")
            # Flat on every date, so a moved due date prices nothing differently.
            for offset in (-400, -1, 0, 1, 400):
                assert amount_as_of(
                    row.template, row.due_date + timedelta(days=offset),
                ) == Decimal("162.25")

    def test_a_row_given_no_day_states_none_and_is_due_on_its_paychecks_start(
        self, app, seed_user, seed_periods_today,
    ):
        """The day it is due is worked out, so no column says somebody gave it."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            row = place_one_off(
                _spec(seed_user), period,
                row_to_place(), scenario_id=seed_user["scenario"].id,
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
                row_to_place(due_date=period.start_date), scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()

            db.session.refresh(row)
            assert row.stated_due_date == period.start_date
            assert row.occurs_on == period.start_date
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
                row_to_place(on_card_from=added), scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()

            db.session.refresh(row)
            assert row.stated_due_date is None
            assert row.occurs_on is None
            assert row.due_date == added

    def test_a_stated_due_date_is_honoured_and_dates_no_price(
        self, app, seed_user, seed_periods_today,
    ):
        """The owner's day wins over the paycheck's start, and the price has no day."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            stated = period.start_date + timedelta(days=6)
            row = place_one_off(
                _spec(seed_user), period, row_to_place(due_date=stated),
                scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()

            assert row.due_date == stated
            assert row.occurs_on == stated
            assert amount_versions(row.template)[0].effective_date is None

    def test_the_row_is_born_projected_unflagged_and_the_owners(
        self, app, seed_user, seed_periods_today,
    ):
        """Projected, ``is_override`` False (R-BAL28), the spec's scenario and owner."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            row = place_one_off(
                _spec(seed_user), period,
                row_to_place(), scenario_id=seed_user["scenario"].id,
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
                period, row_to_place(), scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()

            assert row.template.category_id is None
            assert row.category_id is None
            assert resolved_amount(row) == Decimal("162.25")

    def test_a_zero_amount_is_a_legal_price(
        self, app, seed_user, seed_periods_today,
    ):
        """A bank-born envelope budgets nothing, because nothing budgeted it."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            row = place_one_off(
                _spec(seed_user, amount=Decimal("0.00")),
                period, row_to_place(), scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()

            assert resolved_amount(row) == Decimal("0.00")
            assert len(amount_versions(row.template)) == 1

    def test_nothing_is_committed_by_the_producer(
        self, app, seed_user, seed_periods_today,
    ):
        """The caller owns the unit of work: a rollback takes definition and row back."""
        with app.app_context():
            before = db.session.query(TransactionTemplate).count()
            period = _period(seed_user, seed_periods_today, 4)
            place_one_off(
                _spec(seed_user), period,
                row_to_place(), scenario_id=seed_user["scenario"].id,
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
                _spec(seed_user, is_envelope=True, amount=Decimal("0.00")),
                first, row_to_place(), scenario_id=seed_user["scenario"].id,
            )
            later = place_row_of(
                row.template, second, row_to_place(), scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()

            assert later.template_id == row.template_id
            assert later.id != row.id
            assert later.pay_period_id == seed_periods_today[6].id
            assert later.due_date == second.start_date
            assert later.occurs_on is None
            assert later.recurs is False
            assert later.tracks_purchases is True
            assert resolved_amount(later) == Decimal("0.00")
            # Still ONE version: placing a row states no new price.
            assert len(amount_versions(row.template)) == 1
            assert db.session.query(Transaction).filter_by(
                template_id=row.template_id,
            ).count() == 2

    def test_the_five_derived_columns_are_the_maintain_twins_statement(
        self, app, seed_user, seed_periods_today,
    ):
        """A row as born equals what ``unruled_row_fields`` says about it.

        The structural half of ONE statement: the producer and the maintain
        twin read the same function, so a mutation that spelled the five
        columns a second way in either would part here.
        """
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            row = place_one_off(
                _spec(seed_user, is_envelope=True),
                period, row_to_place(), scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()

            said = unruled_row_fields(
                row.template, RowDates(None, None, None, off_a_card=period.start_date),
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
    """``state_dates``: the day given and the occurrence it answers, as one act (R-BAL25)."""

    def test_both_columns_take_the_day_and_both_lose_it(
        self, app, seed_user, seed_periods_today,
    ):
        """One call, two columns: a day given, then none, and the row shows its payday."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            row = place_one_off(
                _spec(seed_user), period,
                row_to_place(), scenario_id=seed_user["scenario"].id,
            )
            moved_to = period.start_date + timedelta(days=9)
            state_dates(row, PlacedDates(moved_to, None))
            db.session.commit()
            db.session.refresh(row)
            assert row.stated_due_date == moved_to
            assert row.occurs_on == moved_to
            assert row.due_date == moved_to

            state_dates(row, PlacedDates(None, None))
            db.session.commit()
            db.session.refresh(row)
            assert row.stated_due_date is None
            assert row.occurs_on is None
            assert row.due_date == period.start_date

    def test_a_day_the_row_already_states_re_keys_nothing(
        self, app, seed_user, seed_periods_today,
    ):
        """A cleared cadence's survivor answers another day than it is due, and keeps it."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            due = period.start_date + timedelta(days=2)
            row = place_one_off(
                _spec(seed_user), period,
                row_to_place(due_date=due), scenario_id=seed_user["scenario"].id,
            )
            row.occurs_on = period.start_date
            db.session.commit()

            state_dates(row, PlacedDates(due, None))
            db.session.commit()
            db.session.refresh(row)
            assert row.stated_due_date == due
            assert row.occurs_on == period.start_date


class TestAnItemIsDueOnceADay:
    """``another_row_answers`` and ``day_answered``: the sibling refusal's one question."""

    def test_a_row_given_no_day_takes_the_day_it_is_due(
        self, app, seed_user, seed_periods_today,
    ):
        """No index sees it, so the question does: a repeat added later would."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            scenario_id = seed_user["scenario"].id
            row = place_one_off(
                _spec(seed_user), period,
                row_to_place(), scenario_id=scenario_id,
            )
            db.session.commit()

            assert day_answered(row) == period.start_date
            assert another_row_answers(row.template_id, scenario_id, period.start_date)
            assert not another_row_answers(
                row.template_id, scenario_id, period.start_date, except_row_id=row.id,
            )
            assert not another_row_answers(
                row.template_id, scenario_id, period.start_date + timedelta(days=1),
            )

    def test_a_row_given_a_day_takes_that_one_and_not_its_payday(
        self, app, seed_user, seed_periods_today,
    ):
        """Its paycheck's first day is free for a sibling."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            scenario_id = seed_user["scenario"].id
            given = period.start_date + timedelta(days=5)
            row = place_one_off(
                _spec(seed_user), period,
                row_to_place(due_date=given), scenario_id=scenario_id,
            )
            db.session.commit()

            assert day_answered(row) == given
            assert another_row_answers(row.template_id, scenario_id, given)
            assert not another_row_answers(
                row.template_id, scenario_id, period.start_date,
            )

    def test_a_dated_row_answering_no_occurrence_takes_no_day(
        self, app, seed_user, seed_periods_today,
    ):
        """The line a carry adds to a repeating item is dated and claims no day."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            scenario_id = seed_user["scenario"].id
            given = period.start_date + timedelta(days=5)
            row = place_one_off(
                _spec(seed_user), period,
                row_to_place(due_date=given), scenario_id=scenario_id,
            )
            row.occurs_on = None
            db.session.commit()

            assert day_answered(row) is None
            assert not another_row_answers(row.template_id, scenario_id, given)


class TestRestatePrice:
    """``restate_price``: the definition takes the figure, the row reads it (R-BAL29 / R-BAL37)."""

    def test_the_definitions_one_version_takes_the_figure_and_the_row_stays_derived(
        self, app, seed_user, seed_periods_today,
    ):
        """Kayla's Kindle `$162.25` -> `$170.00`: one version, TEMPLATE-priced, no flag."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            row = place_one_off(
                _spec(seed_user), period,
                row_to_place(), scenario_id=seed_user["scenario"].id,
            )
            restate_price(row, Decimal("170.00"))
            db.session.commit()
            db.session.refresh(row)
            assert [(v.effective_date, v.amount) for v in amount_versions(row.template)] == [
                (None, Decimal("170.00")),
            ]
            assert newest_price(row.template) == Decimal("170.00")
            assert row.estimated_amount is None
            assert row.amount_source_id == ref_cache.amount_source_id(
                AmountSourceEnum.TEMPLATE,
            )
            assert row.is_override is False
            assert resolved_amount(row) == Decimal("170.00")

    def test_a_detached_row_is_re_attached(
        self, app, seed_user, seed_periods_today,
    ):
        """R-BAL37: the interim's OWN + flag row goes back to its definition."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            row = place_one_off(
                _spec(seed_user), period,
                row_to_place(), scenario_id=seed_user["scenario"].id,
            )
            state_own_amount(row, Decimal("170.00"))
            row.is_override = True
            db.session.commit()

            restate_price(row, Decimal("180.00"))
            db.session.commit()
            db.session.refresh(row)
            assert row.estimated_amount is None
            assert row.is_override is False
            assert resolved_amount(row) == Decimal("180.00")
            assert newest_price(row.template) == Decimal("180.00")

    def test_the_version_the_rows_own_date_reads_is_the_one_corrected(
        self, app, seed_user, seed_periods_today,
    ):
        """A cleared cadence's several versions: the row's date picks the version."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            row = place_one_off(
                _spec(seed_user), period,
                row_to_place(), scenario_id=seed_user["scenario"].id,
            )
            later = row.due_date + timedelta(days=30)
            row.template.amount_versions.append(TemplateAmountVersion(
                series_number=1, effective_date=later, amount=Decimal("200.00"),
            ))
            db.session.commit()

            restate_price(row, Decimal("170.00"))
            db.session.commit()
            db.session.refresh(row)
            assert [(v.effective_date, v.amount) for v in amount_versions(row.template)] == [
                (None, Decimal("170.00")),
                (later, Decimal("200.00")),
            ]
            assert resolved_amount(row) == Decimal("170.00")


class TestTheSeriesRowIsTheDefinitions:
    """The version row belongs to the minted definition and goes with it."""

    def test_the_version_names_the_definition(
        self, app, seed_user, seed_periods_today,
    ):
        """One ``template_amount_versions`` row, keyed on the new definition."""
        with app.app_context():
            period = _period(seed_user, seed_periods_today, 4)
            row = place_one_off(
                _spec(seed_user), period,
                row_to_place(), scenario_id=seed_user["scenario"].id,
            )
            db.session.commit()

            stored = db.session.query(TemplateAmountVersion).filter_by(
                transaction_template_id=row.template_id,
            ).all()
            assert len(stored) == 1
            assert stored[0].effective_date is None

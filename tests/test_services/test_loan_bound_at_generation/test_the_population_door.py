"""The route-shaped paths: new periods filled on a pass opened after the write, through the
regenerate, remove-and-extend and reset doors.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.extensions import db
from app.services import pay_period_admin
from app.services.period_population import populate_periods_from_active_templates
from app.services.recurrence import ClosesOn
from app.services.recurring_definition import resolved_definition
from tests._empty import EMPTY_LIST
from tests._test_helpers import freeze_today, rhythm_of

from ._helpers import (
    PAYOFF,
    INSTALLMENTS,
    _ctx,
    _short_loan,
    _payment,
    _generate,
    _occurrences_stored,
)


class TestThePopulationDoor:
    """The route-shaped paths: new periods filled on a pass opened after the write."""

    @pytest.mark.usefixtures("seed_periods")
    def test_the_regenerate_door_keeps_every_installments_row(self, app, seed_user):
        """A rebuild leaves no hole: each installment is the row it was (ruling#5682).

        Today is 2026-02-01, inside the period opening 2026-01-30, and the tail from
        2026-02-13 is rebuilt.  The installments fall on the 15th of February, March and
        April, dates no payday moves, so the same three rows stand, the loan stops where
        it did, and the pass the route opens afterwards has nothing to write.
        """
        with app.app_context():
            user_id = seed_user["user"].id
            loan = _short_loan(seed_user, db.session)
            template = _payment(db.session, seed_user, loan)
            db.session.commit()
            _generate(template, _ctx(seed_user))
            db.session.commit()
            before = resolved_definition(template, _ctx(seed_user)).closing
            ids = {row.id for row in template.transfers}

            rebuilt = pay_period_admin.regenerate_pay_periods(
                user_id, date(2026, 2, 13), 8, rhythm_of(14),
            )
            db.session.flush()
            assert _occurrences_stored(template) == list(INSTALLMENTS)
            after = _ctx(seed_user)
            assert resolved_definition(template, after).closing == before

            assert populate_periods_from_active_templates(
                after, {period.id for period in rebuilt},
            ) == 0
            db.session.commit()
            db.session.refresh(template)
            assert {row.id for row in template.transfers} == ids

    def test_a_tail_removed_and_added_back_reads_the_same_stop_in_the_hole(
        self, app, seed_user, seed_periods,
    ):
        """Plan ledger row D46's question, asked of the loan door's own payment.

        The rows stand; the not-yet-started tail is removed and its rows go with
        it; the tail is recorded again, and a pass opened in that hole -- the one
        the route opens for the repopulation (ruling R-R38) -- reads the loan with
        every removed slot AHEAD of it, and the estimate re-synthesises each at the
        price the row carried.  So the stop read in the hole is the stop read
        before, and the rows come back exactly as they were.  A payment whose
        slot is already past sits in a period that has started, which these
        doors keep; the RESET door does not, and the case after this one is
        that door.  *The rebuild door made this hole until task#5692.*
        """
        with app.app_context():
            user_id = seed_user["user"].id
            loan = _short_loan(seed_user, db.session)
            template = _payment(db.session, seed_user, loan)
            db.session.commit()
            _generate(template, _ctx(seed_user))
            db.session.commit()
            before = resolved_definition(template, _ctx(seed_user)).closing

            # Today is 2026-02-01, inside the period opening 2026-01-30; the
            # tail from 2026-02-13 goes and every installment's row with it.
            pay_period_admin.truncate_pay_periods(
                user_id, seed_periods[2].id, confirm_discard=True,
            )
            added = pay_period_admin.extend_pay_periods(user_id, 8)
            db.session.flush()
            assert _occurrences_stored(template) == EMPTY_LIST, (
                "precondition: the removal took every installment's row"
            )
            in_the_hole = _ctx(seed_user)
            assert resolved_definition(template, in_the_hole).closing == before

            created = populate_periods_from_active_templates(
                in_the_hole, {period.id for period in added},
            )
            db.session.commit()

            assert created == len(INSTALLMENTS)
            assert _occurrences_stored(template) == list(INSTALLMENTS)
            assert resolved_definition(template, _ctx(seed_user)).closing == before

    def test_the_reset_door_writes_no_row_past_the_loans_life(
        self, app, seed_user, seed_periods, monkeypatch,
    ):
        """Plan ledger row D46 as a control: the hole holds a PAST slot's row too.

        ``reset_pay_periods`` wipes STARTED periods, so when the read is
        2026-03-01 the February installment's row is gone when the pass the
        route opens reads the loan.  On the tree this module was first cut
        against, the estimate priced no slot behind ``as_of`` (finding B-9's
        rule), so that pass read the payoff one installment LATE -- ``ClosesOn
        (2026-05-15)`` -- and generation bounded by it wrote FOUR rows where
        the column, synced before the wipe, had bounded HEAD's at three: the
        regression that held the first build.  Ruling **R-R64** (shipped at
        R16-b-2) has the plan price every occurrence no row in any state
        answers, past or future, so the hole is invisible to the fold and
        this door writes the loan's three installments and nothing past
        them.  Measured on this tree 2026-09-11: closing ``2026-04-15`` in
        the hole, 3 rows created, ``2026-04-15`` after.
        """
        with app.app_context():
            user_id = seed_user["user"].id
            loan = _short_loan(seed_user, db.session)
            template = _payment(db.session, seed_user, loan)
            db.session.commit()
            # Generated on TODAY (2026-02-01), with every installment ahead
            # of the read, so the three rows exist whatever a past slot is
            # priced at; what this case grades is the RESET below, read on a
            # day the February slot is behind.
            _generate(template, _ctx(seed_user))
            db.session.commit()
            assert _occurrences_stored(template) == list(INSTALLMENTS)

            in_march = date(2026, 3, 1)
            freeze_today(monkeypatch, in_march)
            before = resolved_definition(
                template, _ctx(seed_user, in_march),
            ).closing
            assert before.derived == ClosesOn(on=PAYOFF)

            rebuilt = pay_period_admin.reset_pay_periods(
                user_id, seed_periods[0].start_date, len(seed_periods),
                rhythm_of(14),
            )
            db.session.flush()
            assert _occurrences_stored(template) == EMPTY_LIST, (
                "precondition: the reset took every row, the past one too"
            )
            in_the_hole = _ctx(seed_user, in_march)
            assert resolved_definition(template, in_the_hole).closing == before

            created = populate_periods_from_active_templates(
                in_the_hole, {period.id for period in rebuilt},
            )
            db.session.commit()

            assert created == len(INSTALLMENTS)
            assert _occurrences_stored(template) == list(INSTALLMENTS)
            assert resolved_definition(
                template, _ctx(seed_user, in_march),
            ).closing == before

    def test_new_periods_past_the_payoff_are_filled_only_while_the_loan_owes(
        self, app, seed_user, seed_periods,
    ):
        """``populate_periods_from_active_templates`` over the whole schedule.

        The extend door's shape (ruling R-R38): the periods exist, the pass is
        opened, the batch is filled.  Every period is offered here, so the
        May paycheck is in the window and the only thing keeping the
        ``PAST_PAYOFF`` row out of it is the loan's own stop.
        """
        with app.app_context():
            loan = _short_loan(seed_user, db.session)
            template = _payment(db.session, seed_user, loan)
            db.session.commit()
            ctx = _ctx(seed_user)

            created = populate_periods_from_active_templates(
                ctx, {period.id for period in seed_periods},
            )
            db.session.commit()

            assert created == len(INSTALLMENTS)
            assert _occurrences_stored(template) == list(INSTALLMENTS)

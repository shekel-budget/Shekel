"""A row's covering movement through its settle and undo: the write, the balance it is, the undo
that takes it away and the settle after it, the seam's own guarantee, the move that reads no
record, the row's counter and the zero settlement.
"""

from datetime import timedelta
from decimal import Decimal

from sqlalchemy import inspect

from app import ref_cache
from app.enums import MovementFigureSourceEnum, SettledDayBasisEnum, StatusEnum
from app.extensions import db
from app.models.transaction_entry import TransactionEntry
from app.services import entry_service, row_valuation, status_seam, transaction_service
from app.services.money_moved import DayKnown, HappenedDay, moved_on, share_of
from app.services.cash_ledger._amounts import _entry_aware_amount
from app.services.entry_service import EntryDetails
from app.services.transaction_service._row_rules import settles_from_entries
from app.services.transaction_service import settle_from_entries
from app.utils.dates import display_today
from tests._empty import EMPTY_DICT, EMPTY_LIST
from tests._events import in_balance
from tests._ledger_reads import (
    ledger_net,
    linked_key_of,
)
from tests._paid_on import paid_on
from tests._test_helpers import (
    an_entered_day,
    capture_sql_statements,
    create_savings_account,
    planted_basis,
    state_template_price,
    typed,
)
# Pylint: ``shekel-private-module-import`` -- the one way a test types a balance for a day
# (``tests/_matched_payment.py`` imports it so too).
# pylint: disable-next=shekel-private-module-import
from tests.test_services.test_statement_match._builders import an_assertion

from ._helpers import _source, _bill, _settle, _revert, _only_movement, _per_day, _latest_anchor


class TestASettleWritesTheMovementItRecords:
    """The write, column by column."""

    def test_a_ticked_bill_holds_one_resolved_movement(
        self, app, seed_user, seed_periods,
    ):
        """A ``$148.32`` bill ticked paid is one movement today, priced by its plan."""
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            _settle(txn)
            db.session.flush()

            movement = _only_movement(txn)
            assert movement.amount == Decimal("148.32")
            assert movement.figure_source_id == _source(
                MovementFigureSourceEnum.RESOLVED,
            )
            assert movement.description == txn.name
            assert movement.purchased_on == display_today()
            assert movement.settled_on == display_today()
            assert movement.settled_day_basis_id == ref_cache.settled_day_basis_id(
                SettledDayBasisEnum.ENTERED,
            )
            assert movement.reconciled_by_id is None
            assert movement.account_id == txn.account_id
            assert movement.user_id == txn.user_id
            # The movement IS the row's record (plan step X-bi-4b-2).
            assert status_seam.recorded_settlement(txn) == status_seam.Settlement(
                Decimal("148.32"), MovementFigureSourceEnum.RESOLVED,
            )

    def test_where_its_two_days_part_it_happened_on_the_banks(
        self, app, seed_user, seed_periods,
    ):
        """A bill the bank took on day 5 whose own column says day 2 happened on day 5.

        The database takes the pair and no door writes it, so nothing the app makes tells
        the two columns apart: a card's interest and cash back read the bank's day of a
        payment (the Decision on step#6231) until step#6238 gives it a day of its own.
        """
        with app.app_context():
            opened = seed_periods[0].start_date
            bank_day = opened + timedelta(days=5)
            txn = _bill(seed_user, seed_periods[0])
            _settle(txn, settle_day=an_entered_day(bank_day))
            movement = _only_movement(txn)
            movement.purchased_on = opened + timedelta(days=2)
            db.session.commit()

            assert share_of(movement).happened == HappenedDay(bank_day, DayKnown.BY_THE_BANK)

    def test_a_typed_correction_is_a_typed_movement(
        self, app, seed_user, seed_periods,
    ):
        """The same bill paid at a typed ``$150.00`` is a ``$150.00`` movement a person wrote."""
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            _settle(txn, submitted=typed(Decimal("150.00")))
            db.session.flush()

            movement = _only_movement(txn)
            assert movement.amount == Decimal("150.00")
            assert movement.figure_source_id == _source(
                MovementFigureSourceEnum.TYPED,
            )

    def test_a_callers_settle_day_is_the_movements_day(
        self, app, seed_user, seed_periods,
    ):
        """The reconcile panel's tick: an asserted day, stated by the caller."""
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            in_balance(
                an_assertion(seed_user, observed_on=seed_periods[0].start_date), txn,
            )

            movement = _only_movement(txn)
            assert movement.settled_on == seed_periods[0].start_date
            assert movement.purchased_on == seed_periods[0].start_date
            assert movement.settled_day_basis_id == ref_cache.settled_day_basis_id(
                SettledDayBasisEnum.ASSERTED,
            )


class TestTheMovementIsTheBalance:
    """The fold reads the movement and nothing of the row (ruling R-BAL80).

    Through plan step ``X-bi-3e`` this class graded ruling R-FM's identity --
    the fold's per-day sums were IDENTICAL with and without the movement,
    because the row's own leg booked whatever the movement did not.  Since
    ``balance:X-bi-4a`` the row's leg is not a fact, and under ruling
    **R-BAL81** it is not a price either: the row is WORTH what its covering
    movement moves (``money_moved.payment_of``, the matcher's one
    valuation of a settled row).  Delete the movement around the seam and
    the fold reads NOTHING for the row and the matcher prices it at
    nothing -- the same answer from both readers, stated by the movement.
    The inverse of the identity, and the control that would fail if a
    row-leg fact came back.  (Through X-bi-4a's first cut the control
    asserted the deleted ``settled_cash_leg`` still priced the whole bill
    without its movement -- the row-leg reader R-BAL81 deleted.)
    """

    def test_the_fold_reads_the_movement_and_nothing_without_it(
        self, app, seed_user, seed_periods,
    ):
        """The balance falls by the movement's ``$148.32``, and by nothing once it is deleted."""
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            _settle(txn)
            db.session.flush()
            account_id, scenario_id = txn.account_id, txn.scenario_id

            # The row is worth its covering movement (R-BAL81) and the fold
            # reads that movement.
            assert paid_on(txn, txn.account_id) == Decimal("-148.32")
            with_movement = _per_day(moved_on(account_id, scenario_id))
            assert with_movement == {display_today(): Decimal("-148.32")}

            # The CONTROL: delete the movement around the seam.  The row is
            # worth nothing to the matcher and the fold reads none of it.
            movement = _only_movement(txn)
            # Deleted, THEN out of the list: the list no longer deletes (R-CC64;
            # rule-5 re-expression, developer-confirmed 2026-09-23).
            db.session.delete(movement)
            txn.entries.remove(movement)
            db.session.flush()
            db.session.expire(txn)
            assert paid_on(txn, txn.account_id) == Decimal("0")
            without = _per_day(moved_on(account_id, scenario_id))
            assert without == EMPTY_DICT

    def test_the_ledgers_cash_net_moves_by_the_figure(
        self, app, seed_user, seed_periods,
    ):
        """The settle verb's movement books the figure on the cash line.

        Measured as a DELTA: the fixture's own opening correction already
        sits on the same cash ledger.
        """
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            cash = linked_key_of(db.session, txn.account_id)
            before = ledger_net(db.session, cash, txn.scenario_id)
            _settle(txn)
            db.session.flush()
            after = ledger_net(db.session, cash, txn.scenario_id)
            assert after - before == Decimal("-148.32")


class TestAnUndoTakesThePaymentAwayAndASettleWritesANewOne:
    """Leaving the settled band removes the payment; the next settle prices from the plan.

    step#6229's first Decision, under ruling#2030 ("Undo payment" removes that
    payment and its figure and reopens the bill): a payment is stored only
    while its row is paid.  From plan step **X-bi-3e-2** until then a revert
    un-dated the movement and kept it, and a re-settle re-dated the same one
    (ruling **R-BAL61**); each case below whose expected value changed says what
    it was.  Every undo here goes through the door production uses
    (``transaction_service.apply_requested_status``); the seam's own half is
    graded alone in :class:`TestTheBareSeamTakesThePaymentAway`.
    """

    def test_an_undo_removes_a_resolved_payment_and_its_lines_go(
        self, app, seed_user, seed_periods,
    ):
        """``$148.32`` paid and undone: no movement is left, and the ledger is as before."""
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            cash = linked_key_of(db.session, txn.account_id)
            before = ledger_net(db.session, cash, txn.scenario_id)
            _settle(txn)
            db.session.flush()
            movement_id = _only_movement(txn).id
            assert ledger_net(db.session, cash, txn.scenario_id) - before == Decimal("-148.32")

            _revert(txn)
            db.session.flush()

            assert txn.entries == EMPTY_LIST
            assert db.session.get(TransactionEntry, movement_id) is None
            assert ledger_net(db.session, cash, txn.scenario_id) == before

    def test_an_undo_removes_a_typed_figure_with_its_payment(
        self, app, seed_user, seed_periods,
    ):
        """A typed ``$150.00`` goes with the payment it recorded: the row records nothing."""
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            _settle(txn, submitted=typed(Decimal("150.00")))
            db.session.flush()
            movement_id = _only_movement(txn).id

            _revert(txn)
            db.session.flush()

            assert db.session.get(TransactionEntry, movement_id) is None
            assert status_seam.recorded_settlement(txn) is None

    def test_an_undo_removes_a_payment_a_statement_was_linked_to(
        self, app, seed_user, seed_periods,
    ):
        """The link goes with the payment, on the row and on the movement alike."""
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            _settle(txn)
            db.session.flush()
            anchor = _latest_anchor(txn.account_id)
            status_seam.record_clearing(txn, anchor.id)
            db.session.flush()
            assert _only_movement(txn).reconciled_by_id == anchor.id

            _revert(txn)
            db.session.flush()

            assert txn.entries == EMPTY_LIST

    def test_an_undone_bill_is_worth_its_estimate(
        self, app, seed_user, seed_periods,
    ):
        """The projection reads the plan again, ``$148.32``, whatever was typed as paid."""
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            _settle(txn, submitted=typed(Decimal("150.00")))
            db.session.flush()
            _revert(txn)
            db.session.flush()
            db.session.expire(txn)
            assert txn.entries == EMPTY_LIST
            assert _entry_aware_amount(txn, planted_basis(txn)) == Decimal("148.32")

    def test_a_settle_after_an_undo_books_the_plan_on_a_new_movement(
        self, app, seed_user, seed_periods,
    ):
        """Typed ``$150.00``, undone, paid with nothing typed: the plan's ``$148.32``.

        It booked the typed ``$150.00`` again, on the same movement, while a
        revert kept the payment (R-BAL61).
        """
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            _settle(txn, submitted=typed(Decimal("150.00")))
            db.session.flush()
            first_id = _only_movement(txn).id
            _revert(txn)
            db.session.flush()

            booked_a_human_figure = _settle(txn)
            db.session.flush()

            movement = _only_movement(txn)
            assert movement.id != first_id
            assert movement.amount == Decimal("148.32")
            assert movement.figure_source_id == _source(MovementFigureSourceEnum.RESOLVED)
            assert movement.settled_on == display_today()
            assert movement.purchased_on == display_today()
            assert movement.settled_day_basis_id == ref_cache.settled_day_basis_id(
                SettledDayBasisEnum.ENTERED,
            )
            assert booked_a_human_figure is False

    def test_a_settle_after_an_undo_books_on_the_rows_own_account(
        self, app, seed_user, seed_periods,
    ):
        """Paid, undone, the row moved to Second Checking, paid: ``-148.32`` there alone.

        The row's account is where it is expected to be paid from (R-CC16), and
        nothing of the undone payment is left to say otherwise.  Under ruling
        **R-CC42** the payment was kept on Checking and the settle booked it
        there, ``-148.32`` on Checking and nothing on Second Checking.  Naming
        Checking as the account it was paid from still books it on Checking.
        """
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            _settle(txn)
            db.session.flush()
            old_account_id, scenario_id = txn.account_id, txn.scenario_id
            _revert(txn)
            db.session.flush()

            moved_to = create_savings_account(
                seed_user, db.session, "Second Checking", Decimal("0.00"),
            )
            db.session.flush()
            txn.account_id = moved_to.id
            db.session.flush()

            _settle(txn)
            db.session.flush()

            assert _only_movement(txn).account_id == moved_to.id
            on_the_new = _per_day(moved_on(moved_to.id, scenario_id))
            on_the_old = _per_day(moved_on(old_account_id, scenario_id))
            assert on_the_new[display_today()] == Decimal("-148.32")
            assert display_today() not in on_the_old

            _revert(txn)
            db.session.flush()
            transaction_service.settle_transaction(
                txn, tender_account_id=old_account_id,
            )
            db.session.flush()
            assert _only_movement(txn).account_id == old_account_id
            on_the_new = _per_day(moved_on(moved_to.id, scenario_id))
            on_the_old = _per_day(moved_on(old_account_id, scenario_id))
            assert on_the_old[display_today()] == Decimal("-148.32")
            assert display_today() not in on_the_new

    def test_a_settle_after_an_undo_takes_the_plans_new_price(
        self, app, seed_user, seed_periods,
    ):
        """The definition is re-priced to ``$160.00`` meanwhile, and that is what is booked."""
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            _settle(txn)
            db.session.flush()
            _revert(txn)
            db.session.flush()
            # The definition is re-priced; a derived row is worth its plan.
            state_template_price(txn.template, Decimal("160.00"))
            db.session.flush()

            _settle(txn)
            db.session.flush()

            movement = _only_movement(txn)
            assert movement.amount == Decimal("160.00")
            assert row_valuation.settled_figure(txn) == Decimal("160.00")
            assert movement.figure_source_id == _source(
                MovementFigureSourceEnum.RESOLVED,
            )
            assert movement.settled_on == display_today()

    def test_a_settle_after_an_undo_is_dated_on_its_own_day(
        self, app, seed_user, seed_periods,
    ):
        """Paid on the first day, undone, paid three days later: dated three days later."""
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            first_day = seed_periods[0].start_date
            _settle(txn, settle_day=an_entered_day(first_day))
            db.session.flush()
            assert _only_movement(txn).purchased_on == first_day
            _revert(txn)
            db.session.flush()

            later = first_day + timedelta(days=3)
            _settle(txn, settle_day=an_entered_day(later))
            db.session.flush()

            movement = _only_movement(txn)
            assert movement.purchased_on == later
            assert movement.settled_on == later

    def test_an_envelope_paid_with_no_purchases_is_undone_and_paid_again(
        self, app, seed_user, seed_periods,
    ):
        """What it HOLDS picks the act, never its tracking box: its payment goes.

        A ``$100.00`` envelope marked paid with nothing spent holds a payment
        and no purchase.  Undone, it holds neither; paid again, the plan's
        ``$100.00``.
        """
        with app.app_context():
            envelope = _bill(seed_user, seed_periods[0], "100.00", is_envelope=True)
            _settle(envelope)
            db.session.flush()
            first_id = _only_movement(envelope).id
            assert envelope.purchases == EMPTY_LIST

            _revert(envelope)
            db.session.flush()
            assert envelope.entries == EMPTY_LIST

            _settle(envelope)
            db.session.flush()
            movement = _only_movement(envelope)
            assert movement.id != first_id
            assert movement.amount == Decimal("100.00")

    def test_an_envelope_closed_empty_then_given_purchases_sums_the_purchases(
        self, app, seed_user, seed_periods,
    ):
        """Closed at ``$100.00``, nothing spent, undone, ``$60.00`` bought: closes at $60.00."""
        with app.app_context():
            envelope = _bill(seed_user, seed_periods[0], "100.00", is_envelope=True)
            _settle(envelope)
            db.session.flush()
            close = _only_movement(envelope)
            assert close.amount == Decimal("100.00")
            assert close.figure_source_id == _source(
                MovementFigureSourceEnum.RESOLVED,
            )

            _revert(envelope)
            db.session.flush()
            assert envelope.entries == EMPTY_LIST
            assert settles_from_entries(envelope) is False

            entry_service.create_entry(
                envelope.id, seed_user["user"].id,
                EntryDetails(
                    figure=typed(Decimal("60.00")), description="Kroger",
                    purchased_on=seed_periods[0].start_date,
                ),
            )
            db.session.flush()
            assert [entry.amount for entry in envelope.purchases] == [Decimal("60.00")]
            assert settles_from_entries(envelope) is True
            _settle(envelope)
            db.session.flush()

            assert status_seam.recorded_settlement(envelope) == status_seam.Settlement(
                None, None,
            )
            assert sum(e.amount for e in envelope.entries) == Decimal("60.00")
            assert envelope.covering_movements == EMPTY_LIST

    def test_an_envelope_closed_from_its_purchases_reopens_with_them(
        self, app, seed_user, seed_periods,
    ):
        """An undo takes the payment, and purchases are none: both stay (ruling R-BAL375).

        ``$40.00`` and ``$20.00`` bought, closed at ``$60.00``, undone: the two
        purchases stand, and it closes at ``$60.00`` again.
        """
        with app.app_context():
            envelope = _bill(seed_user, seed_periods[0], "100.00", is_envelope=True)
            for amount, shop in (("40.00", "Kroger"), ("20.00", "Aldi")):
                entry_service.create_entry(
                    envelope.id, seed_user["user"].id,
                    EntryDetails(
                        figure=typed(Decimal(amount)), description=shop,
                        purchased_on=seed_periods[0].start_date,
                    ),
                )
            db.session.flush()
            _settle(envelope)
            db.session.flush()
            bought = sorted(entry.id for entry in envelope.entries)
            assert envelope.covering_movements == EMPTY_LIST

            _revert(envelope)
            db.session.flush()
            assert sorted(entry.id for entry in envelope.entries) == bought

            _settle(envelope)
            db.session.flush()
            assert row_valuation.settled_figure(envelope) == Decimal("60.00")
            assert envelope.covering_movements == EMPTY_LIST

    def test_an_envelope_with_purchases_holds_no_covering_movement(
        self, app, seed_user, seed_periods,
    ):
        """One paid from its ``$60.00`` of purchases gets no payment beside them."""
        with app.app_context():
            envelope = _bill(seed_user, seed_periods[0], "100.00", is_envelope=True)
            entry_service.create_entry(
                envelope.id, seed_user["user"].id,
                EntryDetails(
                    figure=typed(Decimal("60.00")), description="Kroger",
                    purchased_on=seed_periods[0].start_date,
                ),
            )
            db.session.flush()
            settle_from_entries(envelope)
            db.session.flush()
            assert len(envelope.entries) == 1
            assert envelope.covering_movements == EMPTY_LIST


class TestTheBareSeamTakesThePaymentAway:
    """What the SEAM alone guarantees on an undo, apart from any door.

    ``status_seam.apply_status_change`` takes the movement off the books, so
    no door that moves a status can leave a payment under an unpaid row.
    """

    def test_the_seam_alone_removes_the_movement(
        self, app, seed_user, seed_periods,
    ):
        """A typed ``$150.00`` payment, the bare seam: the row holds nothing after it."""
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            _settle(txn, submitted=typed(Decimal("150.00")))
            db.session.flush()
            movement_id = _only_movement(txn).id

            status_seam.apply_status_change(
                txn, ref_cache.status_id(StatusEnum.PROJECTED),
            )
            db.session.flush()

            assert txn.entries == EMPTY_LIST
            assert db.session.get(TransactionEntry, movement_id) is None


class TestAMoveOutsideTheBandReadsNoRecord:
    """A move with neither end in the settled band reads no covering movement.

    Which moves keep a payment record in step is
    ``balance_predicates.touches_settled_band``: the seam asks it before it
    assigns the status and calls the covering arm only for a move it answers
    True for, as the transfer's status writer asks it before it loads the
    sides' records (``test_no_path_reads_a_sides_record_alone``'s cancel
    case, task#2138).  The restore case holds a bill paid and undone, whose
    family a call of the arm would load.  Graded at the bare seam,
    chosen while a transaction's door loaded the row's entries for its ledger
    reconcile whatever the seam read (until task#3097).  Measured at step#6230: calling the
    arm for every move fails the restore case, and the predicate answering True
    for a cancel fails the transfer's.

    **A row's cancel reads the family once, and could not tell since
    step#6230**: ruling#2033 refuses the cancel of a plan that holds a
    purchase, which the row's own list says.  Its case pinned no read at all
    until then, and pins the one that refusal costs now.
    """

    @staticmethod
    def _undone_bill(seed_user, period):
        """A bill settled at a typed ``$150.00`` and undone: no payment, its family unloaded."""
        txn = _bill(seed_user, period)
        _settle(txn, submitted=typed(Decimal("150.00")))
        db.session.flush()
        _revert(txn)
        db.session.flush()
        db.session.expire_all()
        return txn

    def test_a_cancel_reads_the_rows_entries_once(
        self, app, seed_user, seed_periods,
    ):
        """Projected -> Cancelled asks for the row's purchases, in one statement."""
        with app.app_context():
            row = self._undone_bill(seed_user, seed_periods[0])

            _, statements = capture_sql_statements(
                lambda: status_seam.apply_status_change(
                    row, ref_cache.status_id(StatusEnum.CANCELLED),
                ),
            )

            assert row.status_id == ref_cache.status_id(StatusEnum.CANCELLED)
            assert len([
                sql for sql, _ in statements
                if "FROM budget.transaction_entries" in sql
            ]) == 1
            assert row.entries == EMPTY_LIST

    def test_a_restore_reads_none_of_the_rows_entries(
        self, app, seed_user, seed_periods,
    ):
        """Cancelled -> Projected leaves the row's entries unloaded, and the row holds none."""
        with app.app_context():
            row = self._undone_bill(seed_user, seed_periods[0])
            status_seam.apply_status_change(
                row, ref_cache.status_id(StatusEnum.CANCELLED),
            )
            db.session.flush()
            db.session.expire_all()

            status_seam.apply_status_change(
                row, ref_cache.status_id(StatusEnum.PROJECTED),
            )

            assert row.status_id == ref_cache.status_id(StatusEnum.PROJECTED)
            assert "entries" in inspect(row).unloaded
            db.session.flush()
            assert row.entries == EMPTY_LIST


class TestARecordThatMovesMarksItsRow:
    """The row's counter follows its record, and only a change.

    Plan step ``balance:X-bi-4b-2``.  The settled figure lives on the
    covering movement alone, so a figure correction writes this table and
    nothing of the row; the row's optimistic-lock counter is what a stale
    popover is caught by (``version_id``), and through ``X-bi-4b-1`` the
    seam's write of the row's own figure columns moved it for free.  The
    covering writer now marks the ROW modified whenever its record nets a
    change -- and not otherwise, because a mark that moved for an identical
    re-record would turn every second tab into a spurious 409.  Graded at
    the seam, on the session's own dirty state, with the SECOND identical
    write as its own case: a producer right the first time can be wrong on
    the repeat.  The route-tier controls are the two
    ``test_a_stale_tab_cannot_overwrite_a_figure_correction`` cases
    (``test_full_edit_settle_door.test_the_transaction_patch``,
    ``test_transfers.test_actual_box``).
    """

    @staticmethod
    def _re_record(txn, amount):
        """Hand the seam an identity re-settle stating *amount* as typed."""
        status_seam.apply_status_change(
            txn, txn.status_id,
            settlement=status_seam.Settlement(
                Decimal(amount), MovementFigureSourceEnum.TYPED,
            ),
        )

    def test_a_re_record_that_changes_the_figure_marks_the_row(
        self, app, seed_user, seed_periods,
    ):
        """A paid bill's figure changed to ``$150.00`` raises the row's version by one."""
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            _settle(txn)
            db.session.flush()
            version = txn.version_id
            assert not db.session.is_modified(txn)

            self._re_record(txn, "150.00")

            assert db.session.is_modified(txn), (
                "the record moved and the row stayed clean"
            )
            db.session.flush()
            assert txn.version_id == version + 1
            assert row_valuation.settled_figure(txn) == Decimal("150.00")

    def test_an_identical_second_re_record_marks_nothing(
        self, app, seed_user, seed_periods,
    ):
        """The second time: the same figure and source again nets no change."""
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            _settle(txn)
            db.session.flush()
            self._re_record(txn, "150.00")
            db.session.flush()
            version = txn.version_id
            assert not db.session.is_modified(txn)

            self._re_record(txn, "150.00")

            assert not db.session.is_modified(txn), (
                "an identical re-record marked the row"
            )
            db.session.flush()
            assert txn.version_id == version

    def test_a_withdrawal_marks_the_row(self, app, seed_user, seed_periods):
        """A typed ``$0.00`` over a covered bill deletes the movement: a change."""
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            _settle(txn)
            db.session.flush()
            version = txn.version_id
            assert not db.session.is_modified(txn)

            self._re_record(txn, "0.00")

            assert db.session.is_modified(txn)
            db.session.flush()
            assert txn.version_id == version + 1
            assert txn.covering_movements == EMPTY_LIST


class TestAZeroSettlementWritesNoMovement:
    """Zero movements is a legal count; a movement of nothing is not one."""

    def test_a_bill_budgeted_at_zero_settles_with_no_movement(
        self, app, seed_user, seed_periods,
    ):
        """The reachable case: Mark Paid on a `$0.00` bill.

        ``ck_transaction_entries_positive_amount`` is ``<> 0``, so a mirror
        written at zero was an IntegrityError where yesterday it was a 200
        (adversarial review, 2026-09-16).  R-BAL40's cutover arm, applied to
        the go-forward writer.
        """
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0], "0.00")
            _settle(txn)
            db.session.flush()
            assert txn.status.is_settled
            assert row_valuation.settled_figure(txn) == Decimal("0.00")
            assert txn.covering_movements == EMPTY_LIST

    def test_a_typed_zero_over_a_covered_bill_withdraws_the_movement(
        self, app, seed_user, seed_periods,
    ):
        """Its ``$148.32`` retyped as ``$0.00`` deletes the movement."""
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            _settle(txn)
            db.session.flush()
            movement_id = _only_movement(txn).id
            status_seam.apply_status_change(
                txn, txn.status_id,
                settlement=status_seam.Settlement.from_settle(
                    Decimal("148.32"), typed(Decimal("0.00")),
                    status_seam.recorded_settlement(txn),
                ),
            )
            db.session.flush()
            assert txn.covering_movements == EMPTY_LIST
            assert db.session.get(TransactionEntry, movement_id) is None

"""Who wrote a movement's figure: the source a correction takes, the evidence an identity re-submit
keeps, the purchase doors, the mark, the catalogue and the retained read.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
import sqlalchemy.exc

from app import ref_cache
from app.enums import MovementFigureSourceEnum, SettledDayBasisEnum, TxnTypeEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.transaction_entry import TransactionEntry
from app.services import (
    cash_ledger,
    entry_service,
    money_writer,
    row_valuation,
    status_seam,
    transaction_service,
    transfer_service,
)
from app.services.entry_service import EntryDetails
from app.services.settle_day import recorded_settle_day
from app.services.statement_match import PurchaseCreation
from app.services.transfer_legs import parent_of
from app.utils.dates import display_today
from tests._cards import add_card
from tests._empty import EMPTY_LIST, EMPTY_TUPLE
from tests._events import (
    WhoSaid,
    event,
    event_of,
    in_balance,
    matches,
    paid,
    purchases_of,
    shown,
    unmatched,
)
from tests._filed_lines import add_purchase
from tests._ledger_rows import an_assertion
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    an_asserted_day,
    an_entered_day,
    an_observed_day,
    one_off_row_of,
    priced_alone,
    settle_day_columns,
    typed,
    leftover_answer_for,
)

from ._helpers import (
    _source,
    _bill,
    _settle,
    _revert,
    _only_movement,
    _legs_of,
    _settled_pair,
)


def _born_from_a_line(seed_user, envelope, day):
    """The $12.79 purchase the match page adds to *envelope* from a line posted on *day*."""
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="-12.79", posted_on=day,
        description="KROGER #123",
    )
    add_purchase(
        seed_user, PurchaseCreation(line_id=line.id, transaction_id=envelope.id),
    )
    [born] = purchases_of(envelope)
    return db.session.get(TransactionEntry, born.ref)


def _left_with_the_banks_figure(seed_user, envelope, day):
    """A purchase in *envelope* holding the bank's $12.79, which no match names.

    The match page made it from checking's line of *day*.  He named it, which keeps it when
    the match is undone, and then said it was put on his card, which clears the posting day.
    The undo makes the figure his own since step#7253, so what an undo left before that, and
    his books still hold, is written here.
    """
    add_card(seed_user)
    entry = _born_from_a_line(seed_user, envelope, day)
    [match] = matches()
    entry_service.update_entry(entry.id, seed_user["user"].id, description="Kroger fuel")
    unmatched(match)
    assert matches() == EMPTY_TUPLE
    entry_service.update_entry(entry.id, seed_user["user"].id, on_card=True)
    money_writer.edit(entry.id, figure=money_writer.Figure(
        entry.amount, MovementFigureSourceEnum.OBSERVED,
    ))
    db.session.flush()
    assert (entry.amount, entry.figure_source_id, recorded_settle_day(entry)) == (
        Decimal("12.79"), _source(MovementFigureSourceEnum.OBSERVED), None,
    )
    return entry


class TestTheSourceFollowsWhoStatedTheFigure:
    """A corrected figure is labelled by WHO STATED it, never by the day.

    Ruling **R-BAL61** (plan step X-bi-3e-1): the seam used to infer the
    writer from the day's basis beside the figure -- an ``observed`` day made
    the figure the bank's -- and the premise was measured false on every row
    kind.  The writer states it now, as one value with the figure
    (:class:`~app.services.stated_figure.StatedFigure`, ruling **R-BAL69**).
    """

    def test_a_bank_repriced_bill_is_observed(
        self, app, seed_user, seed_periods,
    ):
        """The bill is matched to a line of $148.40, and takes its figure as the bank's.

        The seam mapped ``corrected`` to ``typed`` regardless of the day, so
        a bill the matcher repriced from a bank line carried a figure stamped
        as a person's (adversarial review, 2026-09-16); then it inferred
        ``observed`` from the day.  The matcher STATES it now.
        """
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            shown(
                txn, Decimal("-148.40"), seed_periods[0].start_date,
                difference=Decimal("-0.08"),
            )
            movement = _only_movement(txn)
            assert movement.amount == Decimal("148.40")
            assert movement.figure_source_id == _source(
                MovementFigureSourceEnum.OBSERVED,
            )

    def test_a_figure_typed_over_a_bank_observed_day_is_typed(
        self, app, seed_user, seed_periods,
    ):
        """BAL-508's class on a bill: the person's figure beside the bank's day.

        The reconcile-then-correct shape ruling R-BAL61 measured (5 settled
        rows on the 2026-09-18 restore): the matcher confirmed the DAY, and
        a person later typed the figure through the popover, with no match on it.
        An undo left the bank's day until step#7253, and his books still hold
        payments it left so: that day is written here.  The old
        inference (``_source_of`` over the day's basis) labelled that figure
        the bank's; delete this leaf's change and this fails.
        """
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            _settle(txn)
            db.session.flush()
            paid_by_hand = _only_movement(txn)
            assert paid_by_hand.figure_source_id == _source(
                MovementFigureSourceEnum.RESOLVED,
            )
            money_writer.state_bank_day(
                {paid_by_hand.id: an_observed_day(paid_by_hand.settled_on)},
            )
            transaction_service.apply_requested_status(
                txn, txn.status_id,
                stated=transaction_service.StatedRecord(figure=typed(Decimal("148.40"))),
            )
            db.session.flush()
            movement = _only_movement(txn)
            assert movement.amount == Decimal("148.40")
            assert movement.settled_day_basis_id == ref_cache.settled_day_basis_id(
                SettledDayBasisEnum.OBSERVED,
            ), "the bank's day still stands; only the figure's writer changed"
            assert movement.figure_source_id == _source(
                MovementFigureSourceEnum.TYPED,
            )

    def test_a_paid_bill_matched_at_another_figure_reads_the_banks(
        self, app, seed_user, seed_periods,
    ):
        """A bill already paid, $148.32, matched to a line of $148.40.

        The record keeps what was put down and who said it (step#7252), and
        what is read of it is the line's, named as the bank's.
        """
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            _settle(txn)
            db.session.flush()
            put_down = _only_movement(txn).figure_source_id
            assert put_down != _source(MovementFigureSourceEnum.OBSERVED)
            shown(
                event_of(txn), Decimal("-148.40"), seed_periods[0].start_date,
                difference=Decimal("-0.08"),
            )
            movement = _only_movement(txn)
            assert (movement.amount, movement.figure_source_id) == (
                Decimal("148.32"), put_down,
            )
            read = status_seam.recorded_settlement(txn)
            assert (read.amount, read.source) == (
                Decimal("148.40"), MovementFigureSourceEnum.OBSERVED,
            )


class TestTheMirrorNeverLowersEvidence:
    """An identity re-submit leaves a bank-observed movement standing."""

    def test_a_bank_line_on_the_ticks_own_day_is_read_as_the_banks(
        self, app, seed_user, seed_periods,
    ):
        """Finding N-332: a day the bank confirms is no longer a bound.

        The panel ticked the bill on an asserted day, and a bank line then
        confirms that very day.  It reads as the bank's, over the tick's day,
        which stays on the record with its balance (step#7252).
        """
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            day = seed_periods[0].start_date + timedelta(days=1)
            in_balance(an_assertion(seed_user, observed_on=day), txn)
            movement = _only_movement(txn)
            assert movement.settled_day_basis_id == ref_cache.settled_day_basis_id(
                SettledDayBasisEnum.ASSERTED,
            )
            link_before = movement.reconciled_by_id
            assert link_before is not None

            shown(event_of(txn), Decimal("-148.32"), day)

            same = _only_movement(txn)
            assert recorded_settle_day(same) == an_observed_day(day)
            assert (same.settled_on, same.settled_day_basis_id) == (
                day, an_asserted_day(day).basis_id,
            )
            assert same.reconciled_by_id == link_before

    def test_a_save_that_says_nothing_of_the_day_keeps_what_the_bank_showed(
        self, app, seed_user, seed_periods,
    ):
        """Ticked in a balance, then shown by the bank that same day: both stay.

        The payment's day is its own, so a save naming no day has none to write over it.
        """
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            day = seed_periods[0].start_date + timedelta(days=1)
            in_balance(an_assertion(seed_user, observed_on=day), txn)
            shown(event_of(txn), Decimal("-148.32"), day)
            link = _only_movement(txn).reconciled_by_id
            assert link is not None

            status_seam.apply_status_change(txn, txn.status_id)
            db.session.flush()

            same = _only_movement(txn)
            assert recorded_settle_day(same) == an_observed_day(day)
            assert (same.settled_on, same.settled_day_basis_id) == (
                day, an_asserted_day(day).basis_id,
            )
            assert same.reconciled_by_id == link

    def test_an_amount_typed_on_a_close_at_nothing_makes_a_clean_payment(
        self, app, seed_user, seed_periods,
    ):
        """Paid, corrected to $0.00, then given $148.32 again.

        $0.00 says there was no payment.  The second is on the day the bill was closed, as a
        day the owner gave, and no balance is said to have it, as after an undo and a new
        Paid (step#6236).  One ticked in a balance is not corrected to $0.00 at all:
        ``test_a_ticked_payment_cannot_be_nothing``.
        """
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            day = seed_periods[0].start_date + timedelta(days=1)
            first = paid(txn, on=day)

            for amount in ("0.00", "148.32"):
                transaction_service.apply_requested_status(
                    txn, txn.status_id,
                    stated=transaction_service.StatedRecord(figure=typed(Decimal(amount))),
                )
                db.session.flush()

            again = _only_movement(txn)
            assert again.id != first.ref
            assert again.amount == Decimal("148.32")
            assert again.settled_on == day
            assert again.settled_day_basis_id == ref_cache.settled_day_basis_id(
                SettledDayBasisEnum.ENTERED,
            )
            assert again.reconciled_by_id is None

    def test_a_settle_day_correction_moves_the_movements_day(
        self, app, seed_user, seed_periods,
    ):
        """The day before the balance's own: that balance had it, so the tick stands."""
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            day = seed_periods[0].start_date + timedelta(days=1)
            in_balance(an_assertion(seed_user, observed_on=day), txn)
            assert _only_movement(txn).reconciled_by_id is not None
            moved_to = day - timedelta(days=1)

            status_seam.apply_status_change(
                txn, txn.status_id,
                settle_day=an_entered_day(moved_to),
            )
            db.session.flush()

            same = _only_movement(txn)
            assert same.settled_on == moved_to
            assert same.purchased_on == moved_to
            assert same.reconciled_by_id is not None

    def test_a_settle_day_after_the_balance_ends_the_tick(
        self, app, seed_user, seed_periods,
    ):
        """The day after the balance's own: it had not got the money."""
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            day = seed_periods[0].start_date + timedelta(days=1)
            in_balance(an_assertion(seed_user, observed_on=day), txn)
            assert _only_movement(txn).reconciled_by_id is not None

            status_seam.apply_status_change(
                txn, txn.status_id,
                settle_day=an_entered_day(day + timedelta(days=1)),
            )
            db.session.flush()

            assert _only_movement(txn).reconciled_by_id is None


class TestThePurchaseDoorsStateTheSource:
    """Who wrote the figure, by the door that wrote it."""

    def test_a_hand_typed_purchase_is_typed(self, app, seed_user, seed_periods):
        """A ``$12.79`` purchase typed in by hand has a figure a person wrote."""
        with app.app_context():
            envelope = _bill(seed_user, seed_periods[0], "100.00", is_envelope=True)
            entry = entry_service.create_entry(
                envelope.id, seed_user["user"].id,
                EntryDetails(
                    figure=typed(Decimal("12.79")), description="Kroger",
                    purchased_on=seed_periods[0].start_date,
                ),
            )
            entry = db.session.get(TransactionEntry, entry.side.id)
            assert entry.figure_source_id == _source(MovementFigureSourceEnum.TYPED)

    def test_a_purchase_born_from_a_bank_line_is_observed(
        self, app, seed_user, seed_periods,
    ):
        """The door that adds a line as a purchase STATES the bank wrote it (R-BAL61)."""
        with app.app_context():
            envelope = _bill(seed_user, seed_periods[0], "100.00", is_envelope=True)
            entry = _born_from_a_line(seed_user, envelope, seed_periods[0].start_date)
            assert entry.figure_source_id == _source(MovementFigureSourceEnum.OBSERVED)

    def test_a_human_amount_edit_makes_a_bank_figure_typed(
        self, app, seed_user, seed_periods,
    ):
        """A bank line's purchase retyped as ``$12.97`` becomes a figure a person wrote."""
        with app.app_context():
            envelope = _bill(seed_user, seed_periods[0], "100.00", is_envelope=True)
            entry = _left_with_the_banks_figure(
                seed_user, envelope, seed_periods[0].start_date,
            )
            entry_service.update_entry(
                entry.id, seed_user["user"].id, figure=typed(Decimal("12.97")),
            )
            assert entry.figure_source_id == _source(MovementFigureSourceEnum.TYPED)

    def test_a_bank_confirmation_of_the_day_alone_leaves_a_typed_figure_typed(
        self, app, seed_user, seed_periods,
    ):
        """INVERTED at plan step X-bi-3e-1 (ruling R-BAL61).

        This door RAISED a typed figure to ``observed`` whenever a submission
        carried an ``observed`` day, figure written or not -- and every
        bank-observed day ever written onto a settled row on production was
        exactly this, a day-only confirmation.  A match that confirms the day
        writes no figure, so nothing about who wrote it changed.
        """
        with app.app_context():
            envelope = _bill(seed_user, seed_periods[0], "100.00", is_envelope=True)
            entry = entry_service.create_entry(
                envelope.id, seed_user["user"].id,
                EntryDetails(
                    figure=typed(Decimal("12.79")), description="Kroger",
                    purchased_on=seed_periods[0].start_date,
                ),
            )
            entry = db.session.get(TransactionEntry, entry.side.id)
            db.session.flush()
            shown(event(entry.id), Decimal("-12.79"), seed_periods[0].start_date)
            assert recorded_settle_day(entry) == an_observed_day(
                seed_periods[0].start_date,
            ), "the day IS confirmed; the figure's writer is not the question"
            assert entry.figure_source_id == _source(MovementFigureSourceEnum.TYPED)

    def test_a_figure_typed_beside_a_day_said_again_is_typed(
        self, app, seed_user, seed_periods,
    ):
        """BAL-508's class on a purchase, through the PATCH's own shape.

        The entry PATCH re-submits the whole form, so a person re-pricing a
        purchase the bank wrote sends its recorded day back unchanged beside
        the new figure (``submitted_settle_day``'s echo).  The figure says
        ``typed`` itself, whatever the day beside it is.

        *The day was the bank's own until step#7252.*  A purchase no match names
        holds none of those now; a bill does, and
        ``test_a_figure_typed_over_a_bank_observed_day_is_typed`` keeps that case.
        """
        with app.app_context():
            envelope = _bill(seed_user, seed_periods[0], "100.00", is_envelope=True)
            entry = _left_with_the_banks_figure(
                seed_user, envelope, seed_periods[0].start_date,
            )
            posted = an_entered_day(seed_periods[0].start_date + timedelta(days=1))
            entry_service.update_entry(entry.id, seed_user["user"].id, settle_day=posted)
            entry_service.update_entry(
                entry.id, seed_user["user"].id,
                figure=typed(Decimal("13.00")),
                settle_day=recorded_settle_day(entry),
            )
            assert entry.amount == Decimal("13.00")
            assert recorded_settle_day(entry) == posted
            assert entry.figure_source_id == _source(MovementFigureSourceEnum.TYPED)

    def test_a_purchase_matched_at_another_figure_reads_the_banks(
        self, app, seed_user, seed_periods,
    ):
        """Typed at $12.79, its line $12.97: read as the bank's, and kept as typed."""
        with app.app_context():
            envelope = _bill(seed_user, seed_periods[0], "100.00", is_envelope=True)
            entry = entry_service.create_entry(
                envelope.id, seed_user["user"].id,
                EntryDetails(
                    figure=typed(Decimal("12.79")), description="Kroger",
                    purchased_on=seed_periods[0].start_date,
                ),
            )
            entry = db.session.get(TransactionEntry, entry.side.id)
            db.session.flush()
            shown(
                event(entry.id), Decimal("-12.97"), seed_periods[0].start_date,
                difference=Decimal("-0.18"),
            )
            assert (entry.amount, entry.figure_source_id) == (
                Decimal("12.79"), _source(MovementFigureSourceEnum.TYPED),
            )
            [read] = event(entry.id).shares
            assert (read.amount, read.said_by) == (Decimal("12.97"), WhoSaid.BANK)

    def test_a_day_only_edit_on_the_owners_word_leaves_the_source_alone(
        self, app, seed_user, seed_periods,
    ):
        """A bank line's purchase given another day keeps a figure the bank wrote."""
        with app.app_context():
            envelope = _bill(seed_user, seed_periods[0], "100.00", is_envelope=True)
            entry = _left_with_the_banks_figure(
                seed_user, envelope, seed_periods[0].start_date,
            )
            entry_service.update_entry(
                entry.id, seed_user["user"].id,
                settle_day=an_entered_day(seed_periods[0].start_date + timedelta(days=1)),
            )
            assert entry.figure_source_id == _source(MovementFigureSourceEnum.OBSERVED)


class TestTheRecordIsMarkedAndTheSeamsAlone:
    """``covers_settlement``: found by the mark, held to one, closed to the doors."""

    def test_a_second_record_on_one_row_is_refused_by_the_index(
        self, app, seed_user, seed_periods,
    ):
        """The partial unique index, driven."""
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            _settle(txn)
            db.session.flush()
            movement = _only_movement(txn)
            assert movement.covers_settlement is True
            db.session.add(TransactionEntry(
                transaction_id=txn.id, account_id=txn.account_id, owner_id=txn.user_id,
                user_id=seed_user["user"].id, amount=Decimal("1.00"),
                description="second record", purchased_on=movement.settled_on,
                covers_settlement=True,
                figure_source_id=_source(MovementFigureSourceEnum.TYPED),
                **settle_day_columns(movement.settled_on),
            ))
            with pytest.raises(sqlalchemy.exc.IntegrityError) as exc:
                db.session.flush()
            assert "uq_transaction_entries_one_settlement_record" in str(exc.value)
            db.session.rollback()

    def test_the_entry_doors_refuse_the_record(
        self, app, seed_user, seed_periods,
    ):
        """A payment can be neither edited nor deleted through the purchase doors, and stays."""
        with app.app_context():
            envelope = _bill(seed_user, seed_periods[0], "100.00", is_envelope=True)
            _settle(envelope)
            db.session.flush()
            record = _only_movement(envelope)
            with pytest.raises(ValidationError, match="payment record"):
                entry_service.update_entry(
                    record.id, seed_user["user"].id,
                    settle_day=an_entered_day(record.settled_on - timedelta(days=1)),
                )
            with pytest.raises(ValidationError, match="payment record"):
                entry_service.delete_entry(record.id, seed_user["user"].id)
            assert db.session.get(TransactionEntry, record.id) is not None

    def test_a_figure_typed_over_a_real_purchase_is_refused(
        self, app, seed_user, seed_periods,
    ):
        """The door path that once produced a stored figure beside a purchase.

        An envelope with a bank-born purchase is settled, its *Track
        individual purchases* is unticked on the settled row, and a figure is
        typed over it.  Through plan step ``X-bi-3e`` that wrote a
        ``corrected`` record beside the real purchase, and this case graded
        that the seam wrote its OWN movement rather than overwriting the
        purchase as its mirror.  Ruling **R-BAL78** (plan step
        ``balance:X-bi-4a``) makes the state UNREPRESENTABLE: the purchases
        ARE the figure, a stated figure over them would be counted beside
        them by a fold that reads movements alone, so the seam refuses the
        record and the row stands exactly as it was -- settled on its
        purchases, the purchase untouched, no second movement.
        """
        with app.app_context():
            # A bank-born envelope as the bank door mints one since X-bi-7b-3
            # (``statement_match._container._create_envelope`` on the
            # producer): a rule-less definition's placed row, whose flag is
            # the DEFINITION's (ruling R-BAL36) -- which is where the
            # popover's untick lands, below.
            envelope = one_off_row_of(
                seed_periods[0],
                name="Kayla's Spending Money",
                amount=Decimal("100.00"),
                user_id=seed_user["user"].id,
                account_id=seed_user["account"].id,
                scenario_id=seed_user["scenario"].id,
                transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
                category_id=seed_user["categories"]["Rent"].id,
                is_envelope=True,
            )
            db.session.flush()
            purchase = entry_service.create_entry(
                envelope.id, seed_user["user"].id,
                EntryDetails(
                    figure=typed(Decimal("57.96")), description="Walmart",
                    purchased_on=seed_periods[0].start_date,
                ),
            )
            db.session.flush()
            _settle(envelope)
            db.session.flush()
            assert envelope.covering_movements == EMPTY_LIST
            # Put there past the doors: a save that would make a bill of a paycheck
            # holding purchases is refused (step#6530).
            envelope.template.leftover_answer_id = leftover_answer_for()
            db.session.flush()
            assert envelope.tracks_purchases is False
            # The DOOR refuses first: a row holding purchases takes its figure
            # from them whatever the flag says (``settles_from_entries``).
            with pytest.raises(ValidationError, match="takes its figure from the purchases"):
                transaction_service.apply_requested_status(
                    envelope, envelope.status_id,
                    stated=transaction_service.StatedRecord(figure=typed(Decimal("999.99"))),
                )
            # The SEAM refuses on its own, for a caller around the door.
            with pytest.raises(ValidationError, match="records its money as purchases"):
                status_seam.apply_status_change(
                    envelope, envelope.status_id,
                    settlement=status_seam.Settlement(
                        amount=Decimal("999.99"),
                        source=MovementFigureSourceEnum.TYPED,
                    ),
                )
            db.session.flush()

            assert status_seam.recorded_settlement(envelope) == status_seam.Settlement(
                None, None,
            )
            assert envelope.covering_movements == EMPTY_LIST
            kept = db.session.get(TransactionEntry, purchase.side.id)
            assert kept.amount == Decimal("57.96")
            assert kept.description == "Walmart"
            assert kept.covers_settlement is False


class TestTheCatalogueIsSeededAndResolvable:
    """Three members, each a row, none absent."""

    @pytest.mark.parametrize("member", list(MovementFigureSourceEnum))
    def test_each_member_resolves(self, app, member):
        """Each kind of source has a row of its own."""
        with app.app_context():
            assert isinstance(_source(member), int)

    def test_a_movement_stating_no_source_is_refused_at_flush(
        self, app, seed_user, seed_periods,
    ):
        """NOT NULL with no default: the constraint, driven."""
        with app.app_context():
            envelope = _bill(seed_user, seed_periods[0], "100.00", is_envelope=True)
            db.session.add(TransactionEntry(
                transaction_id=envelope.id, account_id=envelope.account_id,
                owner_id=envelope.user_id, user_id=seed_user["user"].id, amount=Decimal("5.00"),
                description="bare", purchased_on=date(2026, 1, 5),
            ))
            with pytest.raises(sqlalchemy.exc.IntegrityError) as exc:
                db.session.flush()
            assert "figure_source_id" in str(exc.value)
            db.session.rollback()


class TestTheRecordTakesTheSourceOffTheMovement:
    """``recorded_settlement`` reads the figure AND who wrote it off the
    covering movement, and a settled row with none records its entries.

    Plan step X-bi-3e-1 (ruling **R-BAL61**): the row stores no writer, so
    the record's source is the movement's.  Plan step
    ``balance:X-bi-4b-1`` (rulings **R-BAL80**, **R-BAL82**): the FIGURE is
    the movement's too, and a settled row holding no movement -- a ``$0.00``
    figure, whose movement ``ck_transaction_entries_positive_amount`` admits
    no row for -- is a close of nothing, read as a record stating no figure
    (``Settlement(None, None)``) exactly as an envelope's ``purchases``
    record is; undone, it records nothing at all.  Ruling **R-BAL70**'s cutover
    mapping (``derived`` -> ``resolved``, ``corrected`` -> ``typed`` off the
    row's basis column) answered that row through ``X-bi-4a`` and retired
    with the column read; the two ``$0.00`` cases below pinned it and pin
    R-BAL82 now.
    """

    def test_a_typed_correction_reads_typed_off_its_movement(
        self, app, seed_user, seed_periods,
    ):
        """A bill paid at a typed ``$150.00`` reads back as ``$150.00``, written by a person."""
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            _settle(txn, submitted=typed(Decimal("150.00")))
            db.session.flush()
            retained = status_seam.recorded_settlement(txn)
            assert retained.amount == Decimal("150.00")
            assert retained.source is MovementFigureSourceEnum.TYPED
            assert retained.stated

    def test_a_typed_zero_record_is_a_close_of_nothing_and_an_undo_leaves_none(
        self, app, seed_user, seed_periods,
    ):
        """A ``$0.00`` typed figure holds no movement: a close of nothing.

        ``ck_transaction_entries_positive_amount`` admits no movement of
        nothing (``TestAZeroSettlementWritesNoMovement``), so the row records
        its entries -- none -- and the typed figure's writer is stored nowhere
        (R-BAL70 accepted that; R-BAL82 follows it through).  Worked as the
        ruling was put: 'Water' budgeted `$148.32` here, closed at a typed
        `$0.00`, then undone -- the panel used to OFFER and re-book `$0.00`
        (the ``corrected`` column a revert kept), and offers the plan now
        unless the owner re-types `$0.00`.
        """
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            _settle(txn)
            db.session.flush()
            transaction_service.apply_requested_status(
                txn, txn.status_id,
                stated=transaction_service.StatedRecord(figure=typed(Decimal("0.00"))),
            )
            db.session.flush()
            assert txn.covering_movements == EMPTY_LIST
            assert row_valuation.settled_figure(txn) == Decimal("0")
            retained = status_seam.recorded_settlement(txn)
            assert retained.amount is None
            assert retained.source is None

            _revert(txn)
            db.session.flush()
            assert status_seam.recorded_settlement(txn) is None
            basis = cash_ledger.derived_amount_basis(
                seed_user["user"].id, seed_user["scenario"].id,
            )
            assert priced_alone(
                transaction_service.settle_amounts_by_key, txn, basis,
            ) == Decimal("148.32")

    def test_a_derived_zero_record_is_a_close_of_nothing(
        self, app, seed_user, seed_periods,
    ):
        """A ``$0.00`` bill ticked paid holds no movement, and its record states no figure."""
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0], "0.00")
            _settle(txn)
            db.session.flush()
            assert txn.covering_movements == EMPTY_LIST
            assert row_valuation.settled_figure(txn) == Decimal("0")
            retained = status_seam.recorded_settlement(txn)
            assert retained == status_seam.Settlement(None, None)
            assert not retained.stated

    def test_a_purchases_record_reads_no_source(
        self, app, seed_user, seed_periods,
    ):
        """An envelope paid from its ``$12.79`` purchase has a record that states no figure."""
        with app.app_context():
            envelope = _bill(seed_user, seed_periods[0], "100.00", is_envelope=True)
            entry_service.create_entry(
                envelope.id, seed_user["user"].id,
                EntryDetails(
                    figure=typed(Decimal("12.79")), description="Kroger",
                    purchased_on=seed_periods[0].start_date,
                ),
            )
            _settle(envelope)
            db.session.flush()
            retained = status_seam.recorded_settlement(envelope)
            assert retained == status_seam.Settlement(None, None)
            assert not retained.stated

    def test_each_leg_of_a_corrected_transfer_holds_one_record_and_reads_typed_off_the_transfer(
        self, app, seed_user, seed_periods,
    ):
        """Each leg holds one record, and its retained read is the transfer's figure and source.

        Read through ``status_seam.recorded_settlement`` of the leg's parent,
        the read the transfer settle takes its retained record by
        (ruling#1983); it was the leg-shaped twin ``recorded_leg_settlement``
        from plan step balance:X-bi-6-4d-2, which hung each side's record off
        the transfer, and ``recorded_settlement`` off each shadow until then
        (ruling R-BAL167 class 4).  The figure and who wrote it are stored once on the
        TRANSFER since that step's 4d-4 half; each side's record carried
        them until then and states neither now.  Named
        ``test_both_legs_of_a_corrected_transfer_read_typed_off_their_movements``
        until that half.
        """
        with app.app_context():
            xfer, _, _ = _settled_pair(seed_user, seed_periods[0])
            transfer_service.update_transfer(
                xfer.id, seed_user["user"].id, figure=typed(Decimal("480.00")),
            )
            db.session.flush()
            for leg in _legs_of(xfer):
                _only_movement(leg)
                assert leg.transfer.settled_figure == Decimal("480.00")
                assert leg.transfer.settled_figure_source_id == _source(
                    MovementFigureSourceEnum.TYPED,
                )
                retained = status_seam.recorded_settlement(parent_of(leg))
                assert retained.amount == Decimal("480.00")
                assert retained.source is MovementFigureSourceEnum.TYPED


class TestABanksFigureGoesWithTheUndo:
    """Who wrote a figure is the payment's fact, and an undo takes the payment away.

    step#6229's first Decision.  From leaf X-bi-3e-2 until then a revert kept
    the payment, and the bank's figure re-settled ``observed`` on the same row
    (ruling R-BAL61).
    """

    def test_an_undone_bank_figure_is_not_booked_by_the_next_settle(
        self, app, seed_user, seed_periods,
    ):
        """The bank's ``$148.40``, undone, paid with nothing stated: the plan's ``$148.32``."""
        with app.app_context():
            txn = _bill(seed_user, seed_periods[0])
            shown(
                txn, Decimal("-148.40"), seed_periods[0].start_date,
                difference=Decimal("-0.08"),
            )
            first = _only_movement(txn)
            first_id = first.id
            assert first.figure_source_id == _source(
                MovementFigureSourceEnum.OBSERVED,
            )
            unmatched(matches()[0])
            assert status_seam.recorded_settlement(txn) is None
            _settle(txn)
            db.session.flush()
            movement = _only_movement(txn)
            assert movement.id != first_id
            assert movement.amount == Decimal("148.32")
            assert movement.figure_source_id == _source(
                MovementFigureSourceEnum.RESOLVED,
            )
            assert movement.settled_on == display_today()

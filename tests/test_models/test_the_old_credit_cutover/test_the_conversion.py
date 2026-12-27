"""What the cutover writes for each old row: what the door writing that fact today writes.

Migration ``3dc073ccf390``'s total rule (its docstring), graded on rows planted
in the old shapes and converted by the shipped ``upgrade``:

* **a row in status Credit** reads as a Credit press writes one today
  (``transaction_service.mark_as_credit``): a twin row pressed beside it ends
  column for column the same, on the day the press gives it
  (``transaction_service.credit_day``) at its CC Payback's figure;
* **a row in status Credit its owner deleted** reads as deleting a row pressed
  Credit leaves one today (``transaction_service.delete_transaction``);
* **a purchase carrying the CC flag** reads as the CC tick moves one
  (``entry_service.update_entry`` with ``on_card``): a twin purchase moved by
  the door ends the same, and its envelope stays Paid at the same figure;
* **each CC Payback** is deleted with its payment and that payment's clearing
  link;
* **the proof after the write**, the downgrade, and the books-boundary
  triggers' events, which a later migration of the same deploy needs fired.

**The example**: $800.00 of Groceries dated Jan 3 2026 in the Jan 2 paycheck,
its CC Payback in the Jan 16 one, on the owner's Visa, whose books open before
the Jan 2 paycheck.
"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.extensions import db
from app.models.transaction import Transaction
from app.services import entry_service, transaction_service
from app.services.grid_view_service import drawn_status
from app.services.row_valuation import settled_figure
from tests._cards import DRAWN_CREDIT, add_card
from tests._test_helpers import (
    an_entered_day,
    append_balance_assertion,
    load_migration_module,
    run_migration_callable,
    step_down_through_the_old_credit_drop,
    typed,
)

from ._helpers import (
    EIGHT_HUNDRED,
    JAN_3,
    JAN_5,
    M,
    database_today,
    deleted_old_credit,
    envelope,
    groceries,
    is_hidden,
    movement,
    movements_of,
    old_credit,
    old_flagged_purchase,
    purchase_details,
    recurring_bill,
    ref_id,
    row_exists,
    row_record,
    scalar,
    undo_the_payback,
    upgrade,
)

#: The later revisions whose downgrades the hand revert runs on top of, in order: two
#: drop what it needs, and the last lets a due date be empty.
_THE_LATER_DROPS = (
    load_migration_module("b7bf7238c785_every_row_names_a_definition_and_a_due_date.py"),
    load_migration_module("41dcb2a1f33f_credit_leaves_the_status_list.py"),
    load_migration_module("e5a91c7d3f28_a_due_date_may_be_empty.py"),
)

_PAYBACK_CATEGORIES = (
    "SELECT count(*) FROM budget.categories "
    "WHERE group_name = 'Credit Card' AND item_name = 'Payback'"
)

#: The old shapes are planted below step#1034's column drop, which head
#: no longer holds the columns of (``below_the_old_credit_drop``).
pytestmark = pytest.mark.usefixtures("below_the_old_credit_drop")

_JAN_20 = date(2026, 1, 20)


def _covering(card, owner_id, amount, day, source):
    """The one movement a Credit press records: *amount* on *card* on *day*, by *source*."""
    return {
        "account_id": card.id, "owner_id": owner_id, "user_id": owner_id,
        "amount": amount, "description": "Groceries",
        "purchased_on": day, "settled_on": day,
        "settled_day_basis_id": ref_id("settled_day_bases", "entered"),
        "reconciled_by_id": None, "is_credit": False, "covers_settlement": True,
        "figure_source_id": ref_id("movement_figure_sources", source),
        "credit_payback_id": None,
    }


def _payment_id(row_id):
    """The id of the one movement *row_id* holds, by SQL."""
    return scalar(
        "SELECT id FROM budget.transaction_entries WHERE transaction_id = :id",
        id=row_id,
    )


class TestACreditRow:
    """Paid, on the card, on the press's day, at the payback's figure; the payback gone."""

    def test_it_ends_as_a_credit_press_writes_one_today(self, seed_user, seed_periods):
        """Its payback Projected: Paid Jan 3 entered, one $800.00 ``resolved`` payment on the Visa.

        The twin, the same $800.00 row pressed Credit through the door, holds the
        same payment, and the converted row is drawn Credit as the pressed one is.
        The converted row says Jan 3 itself too, as every row did until step#6236.
        """
        card = add_card(seed_user)
        owner_id = seed_user["user"].id
        old, payback = old_credit(seed_user, seed_periods[0])
        pressed = groceries(seed_user, seed_periods[0])
        db.session.commit()
        transaction_service.mark_as_credit(pressed)
        db.session.commit()
        payback_id = payback.id

        upgrade()

        assert row_record(old.id) == ("Paid", JAN_3, "entered")
        assert row_record(pressed.id)[0] == "Paid"
        assert movements_of(old.id) == [
            _covering(card, owner_id, EIGHT_HUNDRED, JAN_3, "resolved"),
        ] == movements_of(pressed.id)
        assert drawn_status(db.session.get(Transaction, old.id)) == DRAWN_CREDIT
        assert not row_exists(payback_id)

    def test_a_paid_paybacks_payment_is_what_went_on_the_card(
        self, seed_user, seed_periods,
    ):
        """Its payback Paid Jan 20 at $812.40 typed and cleared: $812.40 ``typed`` on the Visa.

        The payment, and the clearing link to checking's Jan 25 balance it
        carried (staged by SQL, the column the reconcile tick writes), go with
        the payback; the balance itself stays.
        """
        card = add_card(seed_user)
        old, payback = old_credit(seed_user, seed_periods[0])
        transaction_service.settle_transaction(
            payback, submitted=typed(Decimal("812.40")),
            settle_day=an_entered_day(_JAN_20),
        )
        db.session.commit()
        payment_id = _payment_id(payback.id)
        balance = append_balance_assertion(
            db.session, seed_user["account"], "1000.00",
            at=datetime(2026, 1, 25, 17, tzinfo=timezone.utc),
        )
        db.session.execute(text(
            "UPDATE budget.transaction_entries SET reconciled_by_id = :balance "
            "WHERE id = :id"
        ), {"balance": balance.id, "id": payment_id})
        db.session.commit()
        payback_id, balance_id = payback.id, balance.id

        upgrade()

        assert row_record(old.id) == ("Paid", JAN_3, "entered")
        assert movements_of(old.id) == [
            _covering(card, seed_user["user"].id, Decimal("812.40"), JAN_3, "typed"),
        ]
        assert not row_exists(payback_id)
        assert movement(payment_id) is None
        assert scalar(
            "SELECT EXISTS (SELECT 1 FROM budget.account_anchor_history "
            "WHERE id = :id)", id=balance_id,
        )

    def test_a_date_not_yet_come_is_today(self, seed_user, seed_periods):
        """Dated 30 days ahead: Paid today on the card, as a press today would date it.

        A settle day cannot be in the future (``transaction_service.credit_day``).
        Today is the database's, which the migration reads, so the row's day
        lies between the database's today before the upgrade and after it.
        """
        add_card(seed_user)
        before = database_today()
        ahead, _ = old_credit(
            seed_user, seed_periods[0], due_date=before + timedelta(days=30),
        )

        upgrade()

        ahead_day = row_record(ahead.id)[1]
        assert before <= ahead_day <= database_today()
        [ahead_movement] = movements_of(ahead.id)
        assert ahead_movement["purchased_on"] == ahead_movement["settled_on"] == ahead_day


class TestACreditRowItsOwnerDeleted:
    """Paid on the press's day, hidden still, nothing on the card."""

    def test_it_ends_as_deleting_a_row_pressed_credit_today_leaves_one(
        self, seed_user, seed_periods,
    ):
        """The $80.00 Internet bill's Jan 2 row, pressed Credit and deleted, old and new.

        The twin is pressed and deleted through today's doors: its press puts
        $80.00 on the Visa and its delete takes it off, so neither row holds a
        payment, both are Paid on the bill's own date, and both stay hidden.
        The twin says that date in ``closed_on``, which step#6236 gives the old
        row from its ``settled_on``.
        """
        add_card(seed_user)
        old = deleted_old_credit(seed_user, seed_periods[0])
        twin = recurring_bill(seed_user, seed_periods[0], name="Water")
        db.session.commit()
        transaction_service.mark_as_credit(twin)
        db.session.commit()
        assert [m["amount"] for m in movements_of(twin.id)] == [Decimal("80.00")]
        transaction_service.delete_transaction(twin, seed_user["user"].id)
        db.session.commit()
        assert old.due_date == twin.due_date

        upgrade()

        assert row_record(old.id) == ("Paid", old.due_date, "entered")
        assert (row_record(twin.id)[0], twin.closed_on) == ("Paid", old.due_date)
        assert movements_of(old.id) == [] == movements_of(twin.id)
        assert is_hidden(old.id) is True is is_hidden(twin.id)

    def test_it_needs_no_card(self, seed_user, seed_periods, capsys):
        """Its owner holds no card and no other old row: converted, nothing refused.

        Nothing of it goes on a card, so none has to exist.
        """
        old = deleted_old_credit(seed_user, seed_periods[0])

        upgrade()

        assert row_record(old.id) == ("Paid", old.due_date, "entered")
        assert (movements_of(old.id), is_hidden(old.id)) == ([], True)
        assert (
            "put 0 Credit row(s) and 0 purchase(s) ticked CC on the card; "
            "deleted 0 CC Payback row(s).  Marked 1 deleted Credit row(s) Paid."
        ) in capsys.readouterr().out


class TestAFlaggedPurchase:
    """On the card, unflagged, unlinked, undated; its envelope Paid at the same figure."""

    def test_it_ends_as_the_cc_tick_moves_one(
        self, seed_user, seed_companion, seed_periods,
    ):
        """Kroger $60.00 flagged by the owner and Aldi $40.00 by the companion, the envelope Paid.

        Both go on the OWNER's Visa (the companion holds no card; a purchase's
        owner is its row's).  The twin, a $60.00 Kroger on checking moved by
        the CC tick's door, ends identical to Kroger: its posting day voided
        with the account it recorded.  The envelope still reads 60.00 + 40.00
        = $100.00 Paid, and its $100.00 payback is gone.
        """
        card = add_card(seed_user)
        owner_id = seed_user["user"].id
        old_envelope = envelope(seed_user, seed_periods[0])
        kroger = old_flagged_purchase(old_envelope, owner_id, "60.00")
        aldi = old_flagged_purchase(old_envelope, seed_companion["user"].id, "40.00")
        db.session.commit()
        transaction_service.settle_transaction(old_envelope)
        db.session.commit()
        payback_id = scalar(
            "SELECT id FROM budget.transactions WHERE credit_payback_for_id = :id",
            id=old_envelope.id,
        )
        twin_envelope = envelope(seed_user, seed_periods[0], name="Other Groceries")
        db.session.commit()
        twin = entry_service.create_entry(
            twin_envelope.id, owner_id, purchase_details("60.00"),
        )
        db.session.commit()
        entry_service.update_entry(twin.side.id, owner_id, on_card=True)
        db.session.commit()
        assert movement(kroger.id)["settled_on"] == JAN_5
        assert settled_figure(old_envelope) == Decimal("100.00")

        upgrade()

        moved = movement(kroger.id)
        assert moved == movement(twin.side.id)
        assert (
            moved["account_id"], moved["is_credit"], moved["credit_payback_id"],
            moved["settled_on"], moved["settled_day_basis_id"],
            moved["reconciled_by_id"], moved["amount"], moved["purchased_on"],
        ) == (card.id, False, None, None, None, None, Decimal("60.00"), JAN_5)
        assert (
            movement(aldi.id)["account_id"], movement(aldi.id)["user_id"],
            movement(aldi.id)["is_credit"],
        ) == (card.id, seed_companion["user"].id, False)
        assert row_record(old_envelope.id)[0] == "Paid"
        assert settled_figure(db.session.get(Transaction, old_envelope.id)) == Decimal("100.00")
        assert not row_exists(payback_id)


class TestTheProof:
    """The write is proved before it commits, and a false proof aborts it."""

    def test_an_old_row_left_is_refused(self, seed_user, seed_periods):
        """Nothing converted: the Credit row and its payback are named."""
        add_card(seed_user)
        row, payback = old_credit(seed_user, seed_periods[0])

        with pytest.raises(
            RuntimeError,
            match=(
                r"^2 row\(s\) of the old Credit shape are left after the "
                rf"conversion, so nothing was committed: a CC Payback row "
                rf"{payback.id}; a row in status Credit {row.id}\.$"
            ),
        ):
            M.refuse_unless_converted(db.session.connection(), [], [], [])

    def test_a_row_or_purchase_written_otherwise_than_planned_is_refused(
        self, seed_user, seed_periods,
    ):
        """After the upgrade, a plan saying $800.01, or another card, does not stand."""
        card = add_card(seed_user)
        row, _ = old_credit(seed_user, seed_periods[0])
        kroger = old_flagged_purchase(
            envelope(seed_user, seed_periods[0]), seed_user["user"].id,
        )
        db.session.commit()
        upgrade()
        planned_row = {
            "id": row.id, "card_id": card.id, "day": JAN_3,
            "figure": Decimal("800.01"),
            "figure_source_id": ref_id("movement_figure_sources", "resolved"),
        }

        with pytest.raises(
            RuntimeError,
            match=rf"^budget\.transactions {row.id} does not stand as the conversion wrote it",
        ):
            M.refuse_unless_converted(db.session.connection(), [planned_row], [], [])
        with pytest.raises(
            RuntimeError,
            match=rf"^budget\.transaction_entries {kroger.id} does not stand as the conversion",
        ):
            M.refuse_unless_converted(
                db.session.connection(), [],
                [{"id": kroger.id, "card_id": seed_user["account"].id}], [],
            )

    def test_a_deleted_row_holding_a_payment_is_refused(self, seed_user, seed_periods):
        """A live row planned as a deleted one: Paid on its day, and not hidden with nothing."""
        add_card(seed_user)
        row, _ = old_credit(seed_user, seed_periods[0])
        upgrade()

        with pytest.raises(
            RuntimeError,
            match=rf"^budget\.transactions {row.id} does not stand as the conversion wrote it",
        ):
            M.refuse_unless_converted(
                db.session.connection(), [], [], [{"id": row.id, "day": JAN_3}],
            )

    def test_a_write_reaching_no_row_is_refused(self):
        """A planned row that is not there: no statement writes it, and that is refused."""
        with pytest.raises(
            RuntimeError, match=r"^0 row\(s\) written for .* where one was planned",
        ):
            M.convert(db.session.connection(), [], [{"id": -1, "card_id": -1}], [])


def _every_row():
    """Every row of both tables, each column as stored, by id, by SQL."""
    return [
        db.session.execute(text(
            f"SELECT to_jsonb(r) FROM budget.{table} r ORDER BY r.id"
        )).scalars().all()
        for table in ("transactions", "transaction_entries")
    ]


class TestTheDowngrade:
    """Nothing stored in the budget after the upgrade says what the old rows were."""

    def test_it_refuses_naming_the_restore_and_the_sql_that_reverts_it(self):
        """The downgrade raises, naming the pre-deploy dump and quoting :data:`HAND_REVERT_SQL`."""
        with pytest.raises(NotImplementedError, match="Restore the pre-deploy dump") as raised:
            M.downgrade()
        assert M.HAND_REVERT_SQL in str(raised.value)

    def test_the_sql_it_quotes_puts_back_every_row_the_upgrade_wrote(
        self, seed_user, seed_periods,
    ):
        """Upgraded, then reverted by hand: both tables as they were, every column.

        Planted: a Credit row whose payback is Projected; one whose payback is
        Paid, its payment cleared by checking's Jan 25 balance; one its owner
        deleted, which no payback names; an envelope
        Paid at its two flagged purchases; and beside them an unflagged
        purchase still linked to that envelope's payback (staged by SQL: no
        constraint forbids the link without the flag, and the payback's
        deletion clears it through the key's ``ON DELETE SET NULL``).

        **By way of head**, where a deploy leaves it: ``b7bf7238c785`` drops the
        old columns and deletes the paybacks' category, which nothing uses by
        then, ``41dcb2a1f33f`` deletes Credit's ``ref.statuses`` row, and their
        downgrades put back empty columns, no category, and Credit under a new
        id.  So the revert finds neither the category the paybacks name nor the
        status id the audit log holds, and puts both right.
        """
        add_card(seed_user)
        owner_id = seed_user["user"].id
        old_credit(seed_user, seed_periods[0])
        _, paid = old_credit(seed_user, seed_periods[0])
        transaction_service.settle_transaction(
            paid, submitted=typed(Decimal("812.40")), settle_day=an_entered_day(_JAN_20),
        )
        db.session.commit()
        balance = append_balance_assertion(
            db.session, seed_user["account"], "1000.00",
            at=datetime(2026, 1, 25, 17, tzinfo=timezone.utc),
        )
        db.session.execute(text(
            "UPDATE budget.transaction_entries SET reconciled_by_id = :balance "
            "WHERE id = :id"
        ), {"balance": balance.id, "id": _payment_id(paid.id)})
        deleted_old_credit(seed_user, seed_periods[0])
        weekly = envelope(seed_user, seed_periods[0])
        old_flagged_purchase(weekly, owner_id, "60.00")
        old_flagged_purchase(weekly, owner_id, "40.00")
        db.session.commit()
        publix = entry_service.create_entry(
            weekly.id, owner_id, purchase_details("25.00", description="Publix"),
        )
        db.session.commit()
        transaction_service.settle_transaction(weekly)
        db.session.execute(text(
            "UPDATE budget.transaction_entries SET credit_payback_id = "
            "(SELECT id FROM budget.transactions WHERE credit_payback_for_id = :envelope) "
            "WHERE id = :id"
        ), {"envelope": weekly.id, "id": publix.side.id})
        db.session.commit()
        before = _every_row()

        upgrade()
        assert _every_row() != before
        old_id = ref_id("statuses", "Credit")
        for later in _THE_LATER_DROPS:
            run_migration_callable(later.upgrade, db.session)
        step_down_through_the_old_credit_drop(db.session)
        new_id = ref_id("statuses", "Credit")
        assert new_id != old_id, "the case reverts under the id the log holds"
        assert scalar(_PAYBACK_CATEGORIES) == 0, "the case reverts with the category there"
        db.session.connection().exec_driver_sql(M.HAND_REVERT_SQL)
        db.session.commit()

        for row in before[0]:
            if row["status_id"] == old_id:
                row["status_id"] = new_id
        assert _every_row() == before

    def test_it_finds_an_upgrade_that_deleted_no_payback(self, seed_user, seed_periods):
        """The last CC Payback deleted is an older Undo CC's: that row is left as it was.

        Groceries was pressed Credit and undone before the release: its
        payback deleted, itself Projected.  Kroger $60.00 is flagged and its
        payback already gone (each staged by SQL).  The upgrade moves Kroger
        alone, and the revert puts Kroger alone back.
        """
        add_card(seed_user)
        kroger = old_flagged_purchase(
            weekly := envelope(seed_user, seed_periods[0]), seed_user["user"].id,
        )
        undo_the_payback(weekly)
        db.session.commit()
        undone, _ = old_credit(seed_user, seed_periods[0])
        undo_the_payback(undone)
        db.session.execute(text(
            "UPDATE budget.transactions SET status_id = :projected WHERE id = :id"
        ), {"projected": ref_id("statuses", "Projected"), "id": undone.id})
        db.session.commit()
        before = _every_row()

        upgrade()
        assert movement(kroger.id)["is_credit"] is False
        db.session.connection().exec_driver_sql(M.HAND_REVERT_SQL)
        db.session.commit()

        assert _every_row() == before


def _upgrade_uncommitted():
    """Run the revision's ``upgrade`` on the test connection and leave its transaction open."""
    with patch.object(M.op, "get_bind", return_value=db.session.connection()):
        M.upgrade()


_ALTER = "ALTER TABLE budget.transactions ADD COLUMN probe_after_the_conversion integer"


class TestTheBooksBoundaryEventsAreFired:
    """A later migration of the same deploy may alter both movement tables after the conversion."""

    def test_the_upgrade_leaves_no_pending_event_to_refuse_an_alter(
        self, seed_user, seed_periods,
    ):
        """Converted and not yet committed, as a deploy's migrations run: the ALTER is legal."""
        add_card(seed_user)
        old_credit(seed_user, seed_periods[0])

        _upgrade_uncommitted()
        db.session.execute(text(_ALTER))

        db.session.rollback()

    def test_without_firing_them_the_alter_is_refused(self, seed_user, seed_periods):
        """The control: the same writes, their events left queued: PostgreSQL refuses the ALTER."""
        add_card(seed_user)
        old_credit(seed_user, seed_periods[0])
        bind = db.session.connection()
        M.refuse_unconvertible(bind)
        M.convert(
            bind, M.credit_rows_on_the_card(bind), M.flagged_purchases_on_the_card(bind),
            M.deleted_credit_rows(bind),
        )

        with pytest.raises(DBAPIError, match="pending trigger events"):
            db.session.execute(text(_ALTER))

        db.session.rollback()

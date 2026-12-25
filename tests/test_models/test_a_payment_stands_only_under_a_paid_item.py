"""step#6229: a payment record stands only under a paid item, and always has a day.

Migration ``a3e58c0d7b16``, the card's first Decision (ruling#2030) and
ruling#6497.  Undoing a payment removes it, so nothing un-paid holds one, and the
database refuses the state from any writer:

* a CHECK refuses a payment with no day, and leaves a purchase with none alone;
* the band rule's row arm (:mod:`app.side_band_infrastructure`) refuses a
  payment under a row that is not settled, whichever of the two is written.  It
  is one way: an envelope closed from its purchases and a ``$0.00`` close are
  paid and hold no payment.

The transfer's half is graded beside the rest of its band, in
``test_a_transfer_side_s_record_follows_its_status.py``; two transactions at once
in ``test_cc5_4a4_row_lock_races/test_the_database_locks.py``.

Each state is planted around every door, by the bare ORM or raw SQL, and a
refusal of the deferred rule is asked of COMMIT.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import exc as sa_exc
from sqlalchemy import text

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db as _db
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.models.transfer import Transfer
from app.services import entry_service, transaction_service, transfer_service
from tests._matched_payment import matched_and_reverted
from tests._test_helpers import (
    constraint_name_from,
    create_account_of_type,
    create_envelope_txn,
    create_transfer,
    figure_source_columns,
    generate_row_of,
    leave_a_kept_payment,
    load_migration_module,
    make_expense_template,
    refused_by_database_rule,
    run_migration_callable,
    settle_day_columns,
    step_down_through_the_payment_rule,
    typed,
)

_MIGRATION = load_migration_module(
    "a3e58c0d7b16_a_payment_stands_only_under_a_paid_item.py",
)

#: The CHECK's name.
_DATED = "ck_transaction_entries_payment_record_is_dated"

#: The row arm's refusal, as the database words it.
_UNPAID = r"transaction \d+ is not settled but holds a payment record"


def _bill(seed_user, name="Hotel"):
    """A Projected $120.00 bill, committed."""
    template = make_expense_template(
        _db.session, seed_user, amount="120.00", name=name, category_key="Rent",
    )
    row = generate_row_of(template, seed_user["bootstrap_period"])
    _db.session.commit()
    return row


def _paid_bill(seed_user, name="Hotel"):
    """The $120.00 bill, paid through the app's own door and committed."""
    row = _bill(seed_user, name)
    transaction_service.settle_transaction(row)
    _db.session.commit()
    return row


def _groceries(seed_user):
    """A Projected $80.00 envelope, committed."""
    row = create_envelope_txn(
        seed_user, _db.session, seed_user["bootstrap_period"],
        "Groceries", Decimal("80.00"),
    )
    _db.session.commit()
    return row


def _entry(row, *, covers=True, dated=True):
    """Stage a $40.00 entry under *row*: its payment or a purchase, dated or not."""
    day = row.pay_period.start_date + timedelta(days=1)
    entry = TransactionEntry(
        **figure_source_columns(),
        **settle_day_columns(day if dated else None),
        transaction_id=row.id,
        account_id=row.account_id,
        owner_id=row.user_id,
        user_id=row.user_id,
        amount=Decimal("40.00"),
        description="Planted",
        purchased_on=day,
        covers_settlement=covers,
    )
    _db.session.add(entry)
    return entry


def _set_status(row, status):
    """Write *row*'s status in raw SQL, around the seam."""
    _db.session.execute(
        text("UPDATE budget.transactions SET status_id = :status WHERE id = :id"),
        {"status": ref_cache.status_id(status), "id": row.id},
    )


def _take_off(row):
    """Delete every entry *row* holds, in raw SQL."""
    _db.session.execute(
        text("DELETE FROM budget.transaction_entries WHERE transaction_id = :id"),
        {"id": row.id},
    )


def _commit_refused():
    """Expect the next COMMIT to be refused by the row arm, then roll back."""
    with refused_by_database_rule(_UNPAID):
        _db.session.commit()
    _db.session.rollback()


class TestAPaymentHasADay:
    """The CHECK, asked of the record itself whatever it is under."""

    @pytest.mark.parametrize("paid", [False, True], ids=["waiting", "paid"])
    def test_a_payment_with_no_day_is_refused(self, app, seed_user, paid):
        """Under a waiting row it is what a set-back used to keep; under a paid one, a lost day."""
        del app
        row = _bill(seed_user)
        if paid:
            _set_status(row, StatusEnum.DONE)
        _entry(row, dated=False)
        with pytest.raises(sa_exc.IntegrityError) as excinfo:
            _db.session.flush()
        _db.session.rollback()
        assert constraint_name_from(excinfo.value) == _DATED

    @pytest.mark.parametrize("income", [False, True], ids=["from-side", "to-side"])
    def test_a_transfer_sides_payment_with_no_day_is_refused(
        self, app, seed_user, income,
    ):
        """Both sides of a paid $500.00 transfer, one of them losing its day."""
        del app
        xfer = _paid_transfer(seed_user)
        link = "income_transfer_id" if income else "expense_transfer_id"
        with pytest.raises(sa_exc.IntegrityError) as excinfo:
            _db.session.execute(
                text(
                    "UPDATE budget.transaction_entries SET settled_on = NULL, "
                    f"settled_day_basis_id = NULL WHERE {link} = :id"
                ),
                {"id": xfer.id},
            )
        _db.session.rollback()
        assert constraint_name_from(excinfo.value) == _DATED

    def test_a_purchase_with_no_day_stands(self, app, seed_user):
        """CONTROL: a purchase the bank has not taken yet, on a waiting envelope."""
        del app
        row = _groceries(seed_user)
        _entry(row, covers=False, dated=False)
        _db.session.commit()
        (purchase,) = _db.session.get(Transaction, row.id).entries
        assert purchase.settled_on is None
        assert purchase.amount == Decimal("40.00")


class TestAPaymentNeedsAPaidRow:
    """The row arm, from the payment's side and from the row's."""

    @pytest.mark.parametrize(
        "status", [StatusEnum.PROJECTED, StatusEnum.CANCELLED],
        ids=["waiting", "cancelled"],
    )
    def test_a_payment_written_under_an_unpaid_row_is_refused(
        self, app, seed_user, status,
    ):
        """The payment arrives by its INSERT."""
        del app
        row = _bill(seed_user)
        _set_status(row, status)
        _db.session.commit()
        _entry(row)
        _commit_refused()

    def test_a_payment_moved_onto_an_unpaid_row_is_refused(self, app, seed_user):
        """The payment arrives by an UPDATE of the row it names."""
        del app
        paid = _paid_bill(seed_user)
        waiting = _bill(seed_user, "Electric")
        _db.session.execute(
            text("UPDATE budget.transaction_entries SET transaction_id = :onto "
                 "WHERE transaction_id = :off"),
            {"onto": waiting.id, "off": paid.id},
        )
        _commit_refused()

    def test_a_purchase_turned_into_a_payment_is_refused(self, app, seed_user):
        """The payment arrives by an UPDATE of the mark, on a waiting envelope's purchase."""
        del app
        row = _groceries(seed_user)
        purchase = _entry(row, covers=False)
        _db.session.commit()
        _db.session.execute(
            text("UPDATE budget.transaction_entries SET covers_settlement = TRUE "
                 "WHERE id = :id"),
            {"id": purchase.id},
        )
        _commit_refused()

    @pytest.mark.parametrize(
        "status", [StatusEnum.PROJECTED, StatusEnum.CANCELLED],
        ids=["set-back", "cancelled"],
    )
    def test_a_paid_row_leaving_paid_with_its_payment_is_refused(
        self, app, seed_user, status,
    ):
        """The row's side: its status moves and its payment stays."""
        del app
        row = _paid_bill(seed_user)
        _set_status(row, status)
        _commit_refused()

    def test_the_row_set_back_first_and_its_payment_taken_off_commits(
        self, app, seed_user,
    ):
        """CONTROL: an undo in one save, the row written before its payment goes."""
        del app
        row = _paid_bill(seed_user)
        _set_status(row, StatusEnum.PROJECTED)
        _take_off(row)
        _db.session.commit()
        assert _db.session.get(Transaction, row.id).entries == []

    def test_the_payment_written_before_the_row_is_paid_commits(
        self, app, seed_user,
    ):
        """CONTROL: a settle in one save, the payment written before the status."""
        del app
        row = _bill(seed_user)
        _entry(row)
        _db.session.flush()
        _set_status(row, StatusEnum.DONE)
        _db.session.commit()
        assert len(_db.session.get(Transaction, row.id).entries) == 1


class TestAPaidRowMayHoldNoPayment:
    """One way only: paid does not mean holding a payment record."""

    def test_an_envelope_closed_from_its_purchases_commits(self, app, seed_user):
        """$80.00 Groceries holding a $40.00 purchase, closed: paid, and no payment record."""
        del app
        row = _groceries(seed_user)
        day = seed_user["bootstrap_period"].start_date + timedelta(days=1)
        entry_service.create_entry(
            row.id, seed_user["user"].id,
            entry_service.EntryDetails(
                figure=typed(Decimal("40.00")), description="KROGER",
                purchased_on=day,
            ),
        )
        _db.session.commit()
        transaction_service.settle_transaction(row)
        _db.session.commit()

        row = _db.session.get(Transaction, row.id)
        assert row.status.is_settled
        assert [entry.covers_settlement for entry in row.entries] == [False]

    def test_a_close_of_nothing_commits(self, app, seed_user):
        """A bill closed at $0.00: paid, and holding nothing at all."""
        del app
        row = _bill(seed_user)
        transaction_service.settle_transaction(row, submitted=typed(Decimal("0.00")))
        _db.session.commit()

        row = _db.session.get(Transaction, row.id)
        assert row.status.is_settled
        assert row.entries == []


def _paid_transfer(seed_user):
    """A $500.00 Checking to Savings transfer, paid through its service and committed."""
    opened = seed_user["bootstrap_period"].start_date
    savings = create_account_of_type(
        seed_user, _db.session, "Savings", "Emergency Savings", observed_on=opened,
    )
    xfer = create_transfer(
        seed_user, seed_user["account"], savings,
        seed_user["bootstrap_period"], amount=Decimal("500.00"),
    )
    _db.session.commit()
    transfer_service.settle_transfer(xfer.id, seed_user["user"].id)
    _db.session.commit()
    return _db.session.get(Transfer, xfer.id)


def _cancelled_leftover(item):
    """Leave *item*'s payment as a set-back then a Cancel left it, committed."""
    leave_a_kept_payment(item)
    table = "transfers" if isinstance(item, Transfer) else "transactions"
    _db.session.execute(
        text(f"UPDATE budget.{table} SET status_id = :cancelled WHERE id = :id"),
        {"cancelled": ref_cache.status_id(StatusEnum.CANCELLED), "id": item.id},
    )
    _db.session.commit()


def _payments():
    """Return every stored payment record's id, in order."""
    return _db.session.execute(text(
        "SELECT id FROM budget.transaction_entries "
        "WHERE covers_settlement ORDER BY id"
    )).scalars().all()


class TestTheUpgrade:
    """``a3e58c0d7b16`` over the leftovers it was ruled for (ruling#6497)."""

    def test_the_leftovers_go_and_nothing_else_does(
        self, app, seed_user, capsys,
    ):
        """A cancelled bill's and a cancelled transfer's go, each printed by name.

        A paid bill's payment and a waiting envelope's un-dated purchase stay.
        """
        del app
        kept = _paid_bill(seed_user, "Rent")
        envelope = _groceries(seed_user)
        purchase = _entry(envelope, covers=False, dated=False)
        _db.session.commit()
        kept_ids = [entry.id for entry in kept.entries]
        purchase_id = purchase.id
        bill, xfer = _paid_bill(seed_user, "Streaming"), _paid_transfer(seed_user)
        for item in (bill, xfer):
            _cancelled_leftover(item)
        assert len(_payments()) == len(kept_ids) + 3
        version = _db.session.get(Transfer, xfer.id).version_id
        capsys.readouterr()

        run_migration_callable(_MIGRATION.upgrade, _db.session)
        _db.session.expire_all()

        assert _payments() == kept_ids
        assert _db.session.get(TransactionEntry, purchase_id) is not None
        cancelled = ref_cache.status_id(StatusEnum.CANCELLED)
        assert _db.session.get(Transaction, bill.id).status_id == cancelled
        stored = _db.session.get(Transfer, xfer.id)
        assert stored.status_id == cancelled
        assert (stored.settled_figure, stored.settled_figure_source_id) == (None, None)
        assert stored.version_id == version + 1
        said = capsys.readouterr().out
        assert (
            "deleted 3 payment record(s) with no day, under 2 cancelled item(s)"
        ) in said
        assert f"Streaming (transaction {bill.id}, " in said
        assert ": 120.00)" in said
        assert said.count(f"(transfer {xfer.id}, ") == 2
        assert said.count(": 500.00)") == 2

    def test_a_database_with_none_upgrades_and_holds_the_rule(
        self, app, seed_user, capsys,
    ):
        """Down and up over a paid bill: nothing deleted, and both refusals are back."""
        del app
        paid = _paid_bill(seed_user)
        held = _payments()
        step_down_through_the_payment_rule(_db.session)
        capsys.readouterr()
        run_migration_callable(_MIGRATION.upgrade, _db.session)
        assert "deleted 0 payment record(s)" in capsys.readouterr().out
        assert _payments() == held

        _set_status(paid, StatusEnum.PROJECTED)
        _commit_refused()
        _entry(_bill(seed_user, "Electric"), dated=False)
        with pytest.raises(sa_exc.IntegrityError):
            _db.session.flush()
        _db.session.rollback()


class TestTheUpgradeRefuses:
    """A record nobody ruled on stops it, named, and nothing is written."""

    @staticmethod
    def _refused(match):
        """Run the upgrade, expecting its census to refuse with *match*; nothing goes."""
        held = _payments()
        with pytest.raises(RuntimeError, match=match) as excinfo:
            run_migration_callable(_MIGRATION.upgrade, _db.session)
        _db.session.rollback()
        assert "Nothing was written" in str(excinfo.value)
        assert _payments() == held

    def test_one_under_a_waiting_bill(self, app, seed_user):
        """Set back and never cancelled: what it was paid is not the migration's to delete."""
        del app
        row = _paid_bill(seed_user)
        leave_a_kept_payment(row)
        _db.session.commit()
        self._refused(
            rf"Hotel \(transaction {row.id}, .*: 120\.00\): the payment has no "
            "day and its item is not cancelled",
        )

    def test_one_a_bank_line_is_matched_to(self, app, seed_user):
        """Its item cancelled, but a bank line still names it: the line would be lost with it."""
        del app
        row, _line, _visa = matched_and_reverted(seed_user, card=False)
        _set_status(row, StatusEnum.CANCELLED)
        _db.session.commit()
        self._refused(
            rf"Hotel \(transaction {row.id}, .*: the payment has no day and a "
            "bank line is matched to it",
        )

    def test_a_dated_one_under_an_unpaid_row(self, app, seed_user):
        """The state the new trigger refuses, already stored: it grades no stored row."""
        del app
        row = _paid_bill(seed_user)
        step_down_through_the_payment_rule(_db.session)
        _set_status(row, StatusEnum.PROJECTED)
        _db.session.commit()
        self._refused(
            rf"Hotel \(transaction {row.id}, .*: its item is not paid and the "
            "payment has a day",
        )


class TestTheDowngrade:
    """It lifts both refusals and says what it does not bring back."""

    def test_the_old_state_is_storable_and_the_deleted_are_not_restored(
        self, app, seed_user, capsys,
    ):
        """Up over a leftover, then down: the record stays gone, kept in the audit log."""
        del app
        row = _paid_bill(seed_user)
        _cancelled_leftover(row)
        (leftover,) = _payments()
        run_migration_callable(_MIGRATION.upgrade, _db.session)
        capsys.readouterr()

        run_migration_callable(_MIGRATION.downgrade, _db.session)

        assert "are NOT restored" in capsys.readouterr().out
        assert _payments() == []
        logged = _db.session.execute(
            text("SELECT old_data->>'amount' FROM system.audit_log "
                 "WHERE table_name = 'transaction_entries' "
                 "AND operation = 'DELETE' AND row_id = :id"),
            {"id": leftover},
        ).scalars().all()
        assert logged == ["120.00"]
        _entry(row, dated=False)
        _db.session.commit()
        assert len(_payments()) == 1

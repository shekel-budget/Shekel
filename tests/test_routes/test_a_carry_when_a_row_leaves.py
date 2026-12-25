"""What becomes of carried money when one of its two rows leaves the plan.

Plan step balance:X-ax, task#3993 (ruling#3979).  Carry Forward Unpaid settles an
envelope and links it to the next paycheck's row, which is worth its own amount plus what the
envelope did not spend.  Either row can leave afterwards:

* the NEXT row, cancelled or deleted: the carried money goes with it and the old envelope
  stays paid at what it spent;
* the OLD envelope, deleted: its carry comes out of the next paycheck.

And three doors remove rows the owner did not point at -- a schedule edit, an archive, a
paycheck's removal -- so each treats a row holding a carry as holding something.

Every figure is worked by hand from two `$100.00` budgets, one per paycheck, with `$40.00`
spent in the first: `$60.00` is carried and the next row is worth ``100 + 60 = $160.00``.
"""

import re
from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import PayPeriodDiscardRequired, PayPeriodRemovalRefused
from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.services import (
    carry_forward_service,
    pay_period_admin,
    transaction_service,
)
from app.services.balance_at import BalanceContext
from app.services.pay_calendar import calendar_for
from app.services.row_valuation import settled_figure
from app.utils.dates import display_today
from tests._test_helpers import (
    cadence_payload,
    create_account_of_type,
    figure_source_columns,
    generate_row_of,
    make_expense_template,
    record_paydays_across_a_hole,
    resolved_amount,
    rhythm_of,
    leftover_answer_for,
)
from tests._test_helpers import clear_the_schedule


def _carry(seed_user, source_period, target_period):
    """Carry *source_period*'s unpaid rows into *target_period* and commit."""
    carry_forward_service.carry_forward_unpaid(
        source_period.id, target_period.id, seed_user["scenario"].id,
        balance_ctx=BalanceContext.build(seed_user["user"].id),
    )
    db.session.commit()


def _spend(seed_user, row, amount):
    """Record one purchase of *amount* on *row*, on its payday, and commit."""
    db.session.add(TransactionEntry(
        **figure_source_columns(),
        transaction_id=row.id, account_id=row.account_id,
        owner_id=row.user_id, user_id=seed_user["user"].id,
        amount=Decimal(amount), description="Kroger",
        purchased_on=row.pay_period.start_date,
    ))
    db.session.commit()


def _carried(seed_user, periods, spent="40.00"):
    """Return ``(source, target)``: a `$100.00` envelope carried from the first period on.

    Args:
        seed_user: The owner.
        periods: The source's period and the target's, in that order.
        spent: What the source spent; `$40.00` carries `$60.00`.
    """
    template = make_expense_template(
        db.session, seed_user, amount="100.00", name="Spending Money",
        category_key="Groceries", is_envelope=True,
    )
    source = generate_row_of(template, periods[0])
    target = generate_row_of(template, periods[1])
    _spend(seed_user, source, spent)
    _carry(seed_user, periods[0], periods[1])
    assert source.rolled_into is target, "fixture: the carry is linked"
    assert resolved_amount(target) == Decimal("200.00") - Decimal(spent)
    return source, target


def _row(row_id):
    """Return the row as the database holds it now, or ``None``."""
    db.session.expire_all()
    return db.session.get(Transaction, row_id)


def _delete(client, row):
    """Press Delete on *row*'s card, naming the purchases its dialog named."""
    return client.delete(
        f"/transactions/{row.id}",
        query_string={"shown_purchases": ",".join(
            str(entry.id) for entry in row.purchases
        )},
    )


def _flashes(client):
    """The session's pending flash messages, raw."""
    with client.session_transaction() as sess:
        return [message for _category, message in sess.get("_flashes", [])]


def _assert_the_source_stands_paid(source_id, spent="40.00"):
    """The old envelope is still paid at what it spent, whatever its target did."""
    source = _row(source_id)
    assert source.is_deleted is False
    assert source.status_id == ref_cache.status_id(StatusEnum.DONE)
    assert settled_figure(source) == Decimal(spent)


class TestTheNextRowLeaves:
    """ruling#3979: allowed, and the carried money goes with it."""

    def test_cancelled(self, app, auth_client, seed_user, seed_periods):
        """Cancelled, it holds back nothing; the old envelope stays paid at `$40.00`."""
        with app.app_context():
            source, target = _carried(seed_user, seed_periods)
            cancelled = ref_cache.status_id(StatusEnum.CANCELLED)

            response = auth_client.patch(
                f"/transactions/{target.id}", data={"status_id": cancelled},
            )

            assert response.status_code == 200, response.data.decode()
            assert _row(target.id).status_id == cancelled
            _assert_the_source_stands_paid(source.id)

    def test_deleted_and_brought_back(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """A recurring row is hidden with its link, so un-archiving brings `$160.00` back.

        The delete leaves a tombstone, and the carry is a link ON THE SOURCE
        naming it, so the restored row is worth what it was.
        """
        with app.app_context():
            source, target = _carried(seed_user, seed_periods)
            template_id = target.template_id

            assert _delete(auth_client, target).status_code == 200

            assert _row(target.id).is_deleted is True
            _assert_the_source_stands_paid(source.id)

            auth_client.post(f"/templates/{template_id}/archive")
            auth_client.post(f"/templates/{template_id}/unarchive")

            restored = _row(target.id)
            assert restored.is_deleted is False
            assert resolved_amount(restored) == Decimal("160.00")

    def test_removed_for_good(self, app, auth_client, seed_user, seed_periods):
        """A definition that stopped repeating deletes its rows outright, link and all.

        Nothing regenerates the row, so the delete takes it out of the table
        (``Transaction.recurs``); the key that refuses to strand a carry must
        not be what answers the owner.
        """
        with app.app_context():
            source, target = _carried(seed_user, seed_periods)
            clear_the_schedule(target.template)
            db.session.commit()
            source_id, target_id = source.id, target.id

            response = _delete(auth_client, target)

            assert response.status_code == 200, response.data.decode()
            assert _row(target_id) is None
            assert _row(source_id).rolled_into_id is None
            _assert_the_source_stands_paid(source_id)


class TestTheOldEnvelopeLeaves:
    """Its budget left the plan with it, so the next paycheck drops to its own."""

    def test_its_carry_comes_out_of_the_next_paycheck(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """`$160.00` falls to `$100.00`, and no link outlives the delete."""
        with app.app_context():
            source, target = _carried(seed_user, seed_periods)

            assert _delete(auth_client, source).status_code == 200

            gone = _row(source.id)
            assert gone.is_deleted is True
            assert gone.rolled_into_id is None
            assert resolved_amount(_row(target.id)) == Decimal("100.00")

    def test_a_middle_envelope_takes_both_carries_out(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Carried twice, the middle one deleted: the third is worth its own `$100.00`.

        * the first spends `$40.00` of `$100.00`: the second is worth `$160.00`;
        * the second spends nothing: the third is worth ``100 + 160 = $260.00``.

        The first still names the deleted second, which holds back nothing.
        """
        with app.app_context():
            first, second = _carried(seed_user, seed_periods)
            third = generate_row_of(first.template, seed_periods[2])
            db.session.commit()
            _carry(seed_user, seed_periods[1], seed_periods[2])
            assert resolved_amount(third) == Decimal("260.00")

            assert _delete(auth_client, second).status_code == 200

            assert resolved_amount(_row(third.id)) == Decimal("100.00")
            _assert_the_source_stands_paid(first.id)

    def _question(self, client, row):
        """Return the sentence *row*'s delete dialog asks."""
        page = client.get(f"/transactions/{row.id}/full-edit").data.decode()
        found = re.search(r'hx-confirm="([^"]*)"\s+hx-vals=', page)
        assert found is not None, page
        return " ".join(found.group(1).split())

    def test_the_dialog_says_so(self, app, auth_client, seed_user, seed_periods):
        """The figure and the paycheck it comes out of, before the press."""
        with app.app_context():
            source, target = _carried(seed_user, seed_periods)
            payday = seed_periods[1].start_date.strftime("%b %-d")
            said = (
                f"The $60.00 it carried into the {payday} paycheck comes out "
                "of that paycheck too."
            )

            assert said in self._question(auth_client, source)
            assert "it carried into" not in self._question(auth_client, target)

    @pytest.mark.parametrize(("spent", "worth", "leaves", "left"), [
        ("130.00", "130.00", "30.00", "100.00"),
        ("20.00", "240.00", "60.00", "180.00"),
    ])
    def test_the_dialog_names_the_paycheck_that_moves(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, app, auth_client, seed_user, seed_periods,
        spent, worth, leaves, left,
    ):
        """The next one is paid and carried on, so the one after it is what moves.

        The first spends `$40.00`, so the second is worth `$160.00`.  Then, by
        what the second spends:

        * `$130.00`: it carries on ``160 - 130 = $30.00`` and the third is worth
          `$130.00`.  With the first deleted its budget is its own `$100.00`,
          overspent, and it carries on nothing: `$30.00` leaves, and the third
          is worth `$100.00`.
        * `$20.00`: it carries on ``160 - 20 = $140.00`` and the third is worth
          `$240.00`.  With the first deleted it carries on ``100 - 20 =
          $80.00``: `$60.00` leaves, and the third is worth `$180.00`.

        The dialog says that figure and that day; the delete is then what it
        said.

        Pylint: too-many-arguments, too-many-positional-arguments -- pytest
        hands a case its fixtures and its figures by name.
        """
        with app.app_context():
            first, second = _carried(seed_user, seed_periods)
            third = generate_row_of(first.template, seed_periods[2])
            _spend(seed_user, second, spent)
            _carry(seed_user, seed_periods[1], seed_periods[2])
            assert resolved_amount(third) == Decimal(worth)
            payday = seed_periods[2].start_date.strftime("%b %-d")

            assert (
                f"The ${leaves} it carried into the {payday} paycheck comes out "
                "of that paycheck too."
            ) in self._question(auth_client, first)

            assert _delete(auth_client, _row(first.id)).status_code == 200
            assert resolved_amount(_row(third.id)) == Decimal(left)

    def test_the_dialog_is_silent_once_the_money_was_spent(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The next row is paid and carried nothing on: no plan moves."""
        with app.app_context():
            source, target = _carried(seed_user, seed_periods)
            transaction_service.settle_transaction(target)
            db.session.commit()

            assert "it carried into" not in self._question(auth_client, source)

    @pytest.mark.parametrize("gone", ["deleted", "cancelled"])
    def test_the_dialog_is_silent_once_that_row_has_gone(
        self, app, auth_client, seed_user, seed_periods, gone,
    ):
        """The money already left with the next row, so there is none to take out."""
        with app.app_context():
            source, target = _carried(seed_user, seed_periods)
            if gone == "deleted":
                _delete(auth_client, target)
            else:
                auth_client.patch(f"/transactions/{target.id}", data={
                    "status_id": ref_cache.status_id(StatusEnum.CANCELLED),
                })

            assert "it carried into" not in self._question(
                auth_client, _row(source.id),
            )

    def test_the_dialog_is_silent_about_an_envelope_spent_whole(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Linked (ruling#3976) and carrying `$0.00`: nothing to say."""
        with app.app_context():
            source, _target = _carried(seed_user, seed_periods, spent="100.00")

            assert "it carried into" not in self._question(auth_client, source)


class TestAScheduleEditKeepsARowHoldingACarry:
    """The maintain pass retires a row its rule stopped naming, unless it holds something."""

    def test_the_rule_stops_naming_its_paycheck(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Stopped the day before this paycheck: the carried-into row is kept whole.

        The current paycheck's row holds `$60.00` and the edit's rule no longer
        names it.  An empty row would retire, a hard delete the link's key
        refuses, so the edit answered with a server error.  The edit made the
        repeat every other paycheck from the NEXT one until a next due date typed
        for a later paycheck left the ones before it alone (ruling#5860).
        """
        with app.app_context():
            user_id = seed_user["user"].id
            calendar = calendar_for(user_id)
            today = calendar.span_containing(display_today())
            current = db.session.get(PayPeriod, today.period_id)
            before = db.session.get(PayPeriod, calendar.span_containing(
                today.start_date - timedelta(days=1),
            ).period_id)
            _source, target = _carried(seed_user, [before, current])
            template = target.template

            response = auth_client.post(f"/templates/{template.id}", data={
                "name": "Spending Money",
                "amount": "100.00",
                "leftover_answer_id": leftover_answer_for(is_envelope=True),
                "account_id": str(seed_user["account"].id),
                **cadence_payload(states_a_start=False),
                "recurrence_end_mode": "on_date",
                "end_date": (today.start_date - timedelta(days=1)).isoformat(),
            })

            assert response.status_code == 302, response.data.decode()
            kept = _row(target.id)
            assert kept is not None, "the row holding the carry was retired"
            assert kept.is_deleted is False
            assert resolved_amount(kept) == Decimal("160.00")
            assert any(
                "money carried from another paycheck" in message
                for message in _flashes(auth_client)
            ), _flashes(auth_client)


class TestAnArchiveKeepsARowHoldingACarry:
    """Archiving hides only rows that hold nothing, and says which stay."""

    def test_the_row_stays_and_the_empty_one_goes(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The carried-into row is kept at `$160.00`; the next one is hidden."""
        with app.app_context():
            _source, target = _carried(seed_user, seed_periods)
            empty = generate_row_of(target.template, seed_periods[2])
            db.session.commit()

            auth_client.post(f"/templates/{target.template_id}/archive")

            assert _flashes(auth_client) == [
                "Recurring transaction 'Spending Money' archived. 1 projected "
                "transaction(s) removed; the row holding money carried from "
                "another paycheck stays on your budget."
            ]
            assert _row(empty.id).is_deleted is True
            kept = _row(target.id)
            assert kept.is_deleted is False
            assert resolved_amount(kept) == Decimal("160.00")


class TestRemovingThePaychecksThemselves:
    """The schedule's doors count a row holding a carry as one the owner would lose."""

    def _schedule(self, seed_user):
        """Return four paychecks, every one of them still to come."""
        periods = record_paydays_across_a_hole(
            user_id=seed_user["user"].id,
            first_payday=display_today() + timedelta(days=14),
            num_periods=4, rhythm=rhythm_of(14),
        )
        db.session.commit()
        return periods

    def test_a_truncated_tail_asks_first_then_lets_the_money_go(
        self, app, seed_user,
    ):
        """One row counted; confirmed, the paycheck goes and the source stays paid."""
        with app.app_context():
            periods = self._schedule(seed_user)
            user_id = seed_user["user"].id
            source, target = _carried(
                seed_user, [seed_user["bootstrap_period"], periods[2]],
            )
            source_id, target_id = source.id, target.id

            with pytest.raises(PayPeriodDiscardRequired) as asked:
                pay_period_admin.truncate_pay_periods(
                    user_id, keep_through_period_id=periods[1].id,
                )
            assert asked.value.count == 1
            assert _row(target_id) is not None

            removed = pay_period_admin.truncate_pay_periods(
                user_id, keep_through_period_id=periods[1].id,
                confirm_discard=True,
            )
            db.session.commit()

            assert removed == 2
            assert _row(target_id) is None
            assert _row(source_id).rolled_into_id is None
            _assert_the_source_stands_paid(source_id)

    def test_a_hidden_row_holding_one_goes_without_asking(
        self, app, auth_client, seed_user,
    ):
        """Deleted already, it is nothing the owner would lose, and it still lets go."""
        with app.app_context():
            periods = self._schedule(seed_user)
            source, target = _carried(
                seed_user, [seed_user["bootstrap_period"], periods[2]],
            )
            source_id, target_id = source.id, target.id
            _delete(auth_client, target)

            pay_period_admin.truncate_pay_periods(
                seed_user["user"].id, keep_through_period_id=periods[1].id,
            )
            db.session.commit()

            assert _row(target_id) is None
            assert _row(source_id).rolled_into_id is None

    def test_the_earliest_paychecks_are_refused_while_one_holds_it(
        self, app, seed_user, seed_periods,
    ):
        """Carried money in a removed paycheck is named, and nothing goes.

        The source settled in a paycheck removed with it, so both are named,
        each for its own reason: the owner paid the one and never touched the
        other, which holds the carried money.
        """
        with app.app_context():
            _source, target = _carried(seed_user, seed_periods)

            with pytest.raises(PayPeriodRemovalRefused) as refused:
                pay_period_admin.remove_earlier_pay_periods(
                    seed_user["user"].id, seed_periods[2].id,
                )

            paid, carried = (
                period.start_date.isoformat() for period in seed_periods[:2]
            )
            assert str(refused.value) == (
                f"The {paid} paycheck holds 1 item you entered or changed "
                f"(Spending Money). The {carried} paycheck holds 1 item with "
                "money carried from another paycheck (Spending Money). "
                "Delete or move them first."
            )
            db.session.rollback()
            assert _row(target.id) is not None

    def test_a_row_held_for_both_reasons_is_named_once(
        self, app, seed_user, seed_periods,
    ):
        """A purchase on the carried-into row makes it the owner's, said once."""
        with app.app_context():
            _source, target = _carried(seed_user, seed_periods)
            _spend(seed_user, target, "5.00")
            db.session.commit()

            with pytest.raises(PayPeriodRemovalRefused) as refused:
                pay_period_admin.remove_earlier_pay_periods(
                    seed_user["user"].id, seed_periods[2].id,
                )

            said = str(refused.value)
            assert said.count("1 item you entered or changed") == 2
            assert "carried from another paycheck" not in said


class TestAnAccountTakesItsHiddenRowsWithIt:
    """A hidden row left on an account that is deleted lets its carry go first."""

    def test_a_hidden_target_whose_envelope_is_on_another_account(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The definition visited Holiday, its row was deleted there, and it moved back.

        An account move re-files a definition's unpaid rows and never a deleted
        one, so the hidden row stays on Holiday while the envelope that carried
        into it was paid from Checking.
        """
        with app.app_context():
            source, target = _carried(seed_user, seed_periods)
            holiday = create_account_of_type(
                seed_user, db.session, "Savings", "Holiday",
                anchor_balance=Decimal("0.00"),
            )
            target.account_id = holiday.id
            db.session.commit()
            _delete(auth_client, target)
            source_id, target_id = source.id, target.id

            response = auth_client.post(f"/accounts/{holiday.id}/hard-delete")

            assert response.status_code == 302, response.data.decode()
            assert _flashes(auth_client) == [
                "Account 'Holiday' permanently deleted.",
            ]
            assert _row(target_id) is None
            assert _row(source_id).rolled_into_id is None
            _assert_the_source_stands_paid(source_id)

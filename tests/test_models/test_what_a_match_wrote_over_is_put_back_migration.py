"""Migration ``e94b7c1d5a38``: what a match wrote over goes back on each payment and purchase.

step#7252.  A match writes nothing over what the owner gave since this step, so its state is
made here two ways:

* **the revision's own downgrade**, which writes each line's word over his as the older app's
  match did.  What it leaves is asserted by hand, and the upgrade then has to bring back exactly
  what stood before (:class:`TestDownAndUpAgain`);
* **the older app's write itself**, in SQL (:func:`_written_over`), for what the downgrade does
  not do: the older match ended a tick.

No page reads the stored copy of a matched record, so what is compared is the tables; what an
account comes to is asked where a tick could move it.

Day 0 is the first day of the owner's bootstrap paycheck.
"""

import json
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from typing import NamedTuple

import pytest
from sqlalchemy import text

from app.extensions import db
from tests._cards import add_card
from tests._events import bought, entered_at, event_of, matched, paid, payment_of, shown
from tests._ledger_rows import a_transaction, an_assertion
from tests._shared_lines import bills_on_one_line
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    append_balance_assertion,
    create_account_of_type,
    create_settled_transfer,
    create_transfer,
    left_unexplained,
    load_migration_module,
    restate_account_opening,
    run_migration_callable,
    seam_cash_balance_at,
)

_MIGRATION = load_migration_module(
    "e94b7c1d5a38_what_a_match_wrote_over_is_put_back.py",
)


def _down():
    """Write every line's word over its records, as the app before this step stored it."""
    run_migration_callable(_MIGRATION.downgrade, db.session)
    db.session.expire_all()


def _up():
    """Put back what was written over."""
    run_migration_callable(_MIGRATION.upgrade, db.session)
    db.session.expire_all()


class _Stored(NamedTuple):
    """What one record stores.

    Attributes:
        bank_day: The day its money moved at the bank, or ``None``.
        known: How that day is known.
        bought_on: The day it was bought or paid.
        amount: How much; a transfer's side holds none.
        said_by: Who said the amount.
        ticked_in: The typed balance said to have it.
        not_out_of: The typed balance it was said not to be out of.
    """

    bank_day: object
    known: str | None
    bought_on: object
    amount: Decimal | None
    said_by: str | None
    ticked_in: int | None = None
    not_out_of: int | None = None


def _records():
    """``{record id: what it stores}``, of every payment and purchase."""
    return {
        row.id: _Stored(*row[1:]) for row in db.session.execute(text(
            "SELECT e.id, e.settled_on, b.name, e.purchased_on, e.amount, s.name, "
            "       e.reconciled_by_id, e.after_balance_id "
            "  FROM budget.transaction_entries e "
            "  LEFT JOIN ref.settled_day_bases b ON b.id = e.settled_day_basis_id "
            "  LEFT JOIN ref.movement_figure_sources s ON s.id = e.figure_source_id "
            " ORDER BY e.id"
        ))
    }


def _transfer_amount(transfer):
    """How much *transfer* is stored to have moved, and who said so."""
    return tuple(db.session.execute(text(
        "SELECT t.settled_figure, s.name FROM budget.transfers t "
        "  JOIN ref.movement_figure_sources s ON s.id = t.settled_figure_source_id "
        " WHERE t.id = :id"
    ), {"id": transfer.id}).one())


def _side(transfer, account):
    """The id of *transfer*'s record on *account*."""
    return db.session.execute(text(
        "SELECT id FROM budget.transaction_entries WHERE account_id = :account "
        "   AND :id IN (expense_transfer_id, income_transfer_id)"
    ), {"account": account.id, "id": transfer.id}).scalar_one()


def _written_over(ref, line_day):
    """Store *line_day* on record *ref* as the older app's match did, ending its tick.

    One write, as every match on production left in the log (measured 2026-12-28).
    """
    db.session.execute(text(
        "UPDATE budget.transaction_entries "
        "   SET settled_on = :day, purchased_on = least(purchased_on, :day), "
        "       settled_day_basis_id = "
        "           (SELECT id FROM ref.settled_day_bases WHERE name = 'observed'), "
        "       reconciled_by_id = NULL "
        " WHERE id = :id"
    ), {"day": line_day, "id": ref})
    db.session.commit()
    db.session.expire_all()


def _ticked(ref, balance, day):
    """Say record *ref* was in *balance*, on *day*: a tick, on whichever balance."""
    db.session.execute(text(
        "UPDATE budget.transaction_entries "
        "   SET settled_on = :day, reconciled_by_id = :balance, settled_day_basis_id = "
        "           (SELECT id FROM ref.settled_day_bases WHERE name = 'asserted') "
        " WHERE id = :id"
    ), {"day": day, "balance": balance.id, "id": ref})
    db.session.commit()
    db.session.expire_all()


def _noon(day):
    """Noon in New York on *day*, or 1 PM in summer: the same day there and in UTC."""
    return datetime.combine(day, time(17), tzinfo=timezone.utc)


@pytest.fixture(name="day")
def _day(seed_user):
    """``day(n)``: *n* days after the first of the owner's bootstrap paycheck."""
    first = seed_user["bootstrap_period"].start_date
    return lambda after: first + timedelta(days=after)


@pytest.fixture(name="groceries")
def _groceries(seed_user):
    """An envelope on checking to record purchases under."""
    return a_transaction(
        seed_user, name="Groceries", amount="400.00", is_envelope=True, template=False,
    )


class TestDownAndUpAgain:
    """The line's word over each kind of record, and then what stood before, exactly."""

    def test_a_bill_and_a_paycheck(self, seed_user, day):
        """Water, $25.00 on day 0, on a line of $25.50 on day 2; $500.00 in, for $500.00.

        Who said an amount changes only where the amount does.
        """
        water = paid(
            a_transaction(seed_user, name="Water", amount="25.00", template=False), on=day(0),
        )
        shown(water, Decimal("-25.50"), day(2), difference=Decimal("-0.50"))
        pay = paid(
            a_transaction(
                seed_user, name="Pay", amount="500.00", income=True, template=False,
            ), on=day(3),
        )
        shown(pay, Decimal("500.00"), day(1))
        db.session.commit()
        before = _records()
        assert before[water.ref] == _Stored(
            day(0), "entered", day(0), Decimal("25.00"), "resolved",
        )

        _down()
        assert _records() == {
            water.ref: _Stored(day(2), "observed", day(2), Decimal("25.50"), "observed"),
            pay.ref: _Stored(day(1), "observed", day(1), Decimal("500.00"), "resolved"),
        }
        _up()
        assert _records() == before

    def test_purchases_and_a_refund(self, seed_user, groceries, day):
        """Bought by day 0, or on a day after its line posted, which the line then says.

        The third was bought on day 4 by his word, on a line posted on day 2 that says day 1.
        """
        fish = bought(groceries, Decimal("40.00"), day(0), bank_day=day(1))
        shown(fish, Decimal("-41.00"), day(2), difference=Decimal("-1.00"))
        refund = bought(groceries, Decimal("-30.00"), day(0))
        shown(refund, Decimal("30.00"), day(2))
        bread = bought(groceries, Decimal("6.00"), day(4))
        matched(a_bank_line(
            seed_user, an_import(seed_user), amount="-6.00", posted_on=day(2),
            transaction_on=day(1),
        ), bread)
        db.session.commit()
        before = _records()
        assert before[bread.ref] == _Stored(None, None, day(4), Decimal("6.00"), "typed")

        _down()
        assert _records() == {
            fish.ref: _Stored(day(2), "observed", day(0), Decimal("41.00"), "observed"),
            refund.ref: _Stored(day(2), "observed", day(0), Decimal("-30.00"), "typed"),
            bread.ref: _Stored(day(2), "observed", day(1), Decimal("6.00"), "typed"),
        }
        _up()
        assert _records() == before

    @pytest.mark.parametrize(("pressed", "stored"), [(0, 0), (4, 2)])
    def test_a_transfer(self, seed_user, day, pressed, stored):
        """$50.00 to Savings, and checking's line says $50.75 on day 2.

        The amount is the transfer's.  The day Paid was pressed stays unless the bank took the
        money by then, and savings' side, matched to nothing, is left alone.
        """
        checking = seed_user["account"]
        savings = create_account_of_type(seed_user, db.session, "Savings", "Savings")
        sent = create_settled_transfer(
            seed_user, checking, savings, seed_user["bootstrap_period"],
            amount=Decimal("50.00"), settled_on=day(pressed),
        )
        shown(
            sent, Decimal("-50.75"), day(2), account=checking, difference=Decimal("-0.75"),
        )
        db.session.commit()
        before, side = _records(), _side(sent, checking)
        assert before[side] == _Stored(None, None, day(pressed), None, None)
        assert _transfer_amount(sent) == (Decimal("50.00"), "resolved")

        _down()
        assert _records() == before | {
            side: _Stored(day(2), "observed", day(stored), None, None),
        }
        assert _transfer_amount(sent) == (Decimal("50.75"), "observed")
        _up()
        assert _records() == before
        assert _transfer_amount(sent) == (Decimal("50.00"), "resolved")

    def test_two_bills_on_one_line(self, seed_user):
        """$100.00 each on a line of $200.05: the $0.05 is the first's, and only it changes."""
        _line, bills = bills_on_one_line(
            seed_user, "-200.05", 2, difference="-0.05", lands_on=0,
        )
        db.session.commit()
        first, second = (payment_of(bill).ref for bill in bills)
        before = _records()

        _down()
        assert [_records()[ref].amount for ref in (first, second)] == [
            Decimal("100.05"), Decimal("100.00"),
        ]
        _up()
        assert _records() == before

    def test_a_day_changed_between_two_trips(self, groceries, day):
        """What comes back is what the line's word last replaced, not what it first did."""
        fish = bought(groceries, Decimal("40.00"), day(0), bank_day=day(1))
        shown(fish, Decimal("-41.00"), day(3), difference=Decimal("-1.00"))
        db.session.commit()
        _down()
        _up()
        db.session.execute(text(
            "UPDATE budget.transaction_entries SET settled_on = :day, amount = 39.00 "
            " WHERE id = :id"
        ), {"day": day(2), "id": fish.ref})
        db.session.commit()
        before = _records()
        assert before[fish.ref] == _Stored(
            day(2), "entered", day(0), Decimal("39.00"), "typed",
        )

        _down()
        assert _records()[fish.ref].amount == Decimal("41.00")
        _up()
        assert _records() == before

    def test_an_amount_typed_between_two_matches(self, groceries, day):
        """$40.00, matched, undone in the older app, typed again as $45.00, and matched again.

        An undo there left the bank's day, so only the amount was his when the second match
        came, and $45.00 is what that one replaced.
        """
        fish = bought(groceries, Decimal("40.00"), day(0), bank_day=day(1))
        shown(fish, Decimal("-46.00"), day(2), difference=Decimal("-6.00"))
        db.session.commit()
        before = _records()
        _down()
        for amount, said_by in (("45.00", "typed"), ("46.00", "observed")):
            db.session.execute(text(
                "UPDATE budget.transaction_entries SET amount = :amount, figure_source_id = "
                "(SELECT id FROM ref.movement_figure_sources WHERE name = :said_by) "
                " WHERE id = :id"
            ), {"amount": amount, "said_by": said_by, "id": fish.ref})
            db.session.commit()

        _up()
        assert _records() == {
            fish.ref: before[fish.ref]._replace(amount=Decimal("45.00")),
        }

    def test_what_the_match_itself_paid_is_left(self, seed_user, day):
        """An open bill or transfer its line paid held nothing: the bank's word is all there is."""
        checking = seed_user["account"]
        water = a_transaction(seed_user, name="Water", amount="25.00", template=False)
        shown(water, Decimal("-25.00"), day(2))
        savings = create_account_of_type(seed_user, db.session, "Savings", "Savings")
        sent = create_transfer(
            seed_user, checking, savings, seed_user["bootstrap_period"], Decimal("50.00"),
        )
        shown(sent, Decimal("-50.00"), day(2), account=checking)
        db.session.commit()
        before = _records()
        for ref in (payment_of(water).ref, _side(sent, checking)):
            assert before[ref].known == "observed"

        _up()
        assert _records() == before
        _down()
        assert _records() == before


    def test_a_bill_undone_and_then_paid_by_its_line_is_left(self, seed_user, day):
        """Until step#6229 an undone bill kept its payment, with no day, and a match dated it.

        The database refuses such a payment now, so the row the log held of one is planted.
        """
        water = a_transaction(seed_user, name="Water", amount="25.00", template=False)
        shown(water, Decimal("-25.00"), day(2))
        db.session.commit()
        ref, before = payment_of(water).ref, _records()
        db.session.execute(text(
            "INSERT INTO system.audit_log (table_schema, table_name, operation, row_id, "
            "                              old_data, new_data) "
            "SELECT 'budget', 'transaction_entries', 'UPDATE', id, "
            "       to_jsonb(e) || jsonb_build_object('settled_on', NULL, 'amount', 20.00, "
            "           'settled_day_basis_id', NULL, 'purchased_on', CAST(:day AS date)), "
            "       to_jsonb(e) FROM budget.transaction_entries e WHERE id = :id"
        ), {"id": ref, "day": day(0)})

        _up()
        assert _records() == before


class TestATick:
    """A match ended it; it goes back with its day, unless a figure would move."""

    @pytest.mark.parametrize(("typed_for", "goes_back"), [
        pytest.param((6,), True, id="the first typed after its line"),
        pytest.param((4, 6), True, id="a later one, and an earlier already has it"),
        pytest.param((6, 2), False, id="one typed before its line posted"),
        pytest.param((6, 6), False, id="another of the same day already has it"),
    ])
    def test_on_a_card(self, seed_user, groceries, day, typed_for, goes_back):
        """$40.00 bought on day 1, ticked in the last one typed, and its line posts on day 3.

        Whether the tick goes back or stays in the log, the card owes the same every day.
        """
        card = add_card(seed_user)
        balances = [
            an_assertion(seed_user, observed_on=day(on), balance=f"-{100 + n}.00", account=card)
            for n, on in enumerate(typed_for)
        ]
        fish = bought(groceries, Decimal("40.00"), day(1), account=card)
        shown(fish, Decimal("-40.00"), day(3), account=card)
        _ticked(fish.ref, balances[-1], day(1))
        before = _records()[fish.ref]
        _written_over(fish.ref, day(3))
        owed = self._owed(seed_user, card, day)

        _up()

        after = _records()[fish.ref]
        assert after == before._replace(
            ticked_in=balances[-1].id if goes_back else None,
        )
        assert self._owed(seed_user, card, day) == owed

    @staticmethod
    def _owed(seed_user, card, day):
        """What *card* owes at the end of each of eight days."""
        return [
            seam_cash_balance_at(card, seed_user["scenario"].id, day(n)) for n in range(8)
        ]

    @pytest.mark.parametrize("case", [
        pytest.param(("40.00", 2, True), id="spent, in one typed before its line posted"),
        pytest.param(("-30.00", 2, False), id="a refund, in one typed before its line posted"),
        pytest.param(("-30.00", 4, True), id="a refund, in one typed after its line posted"),
    ])
    def test_on_checking_a_typed_balance_only_checks(self, seed_user, groceries, day, case):
        """What the balance does not explain is the same with the tick back, or it stays.

        Spent and unticked, $40.00 is taken off as not posted yet, as the tick has it.  A
        refund still to come is in no balance but the one it is ticked in.
        """
        amount, typed_for, goes_back = case
        typed = an_assertion(seed_user, observed_on=day(typed_for))
        item = bought(groceries, Decimal(amount), day(1))
        shown(item, -Decimal(amount), day(3))
        self._put_back(seed_user, item.ref, typed, day(3), goes_back)

    @pytest.mark.parametrize("goes_back", [True, False])
    def test_on_checking_what_was_entered_after_the_balance(
        self, seed_user, groceries, day, goes_back,
    ):
        """$1,000.00 is typed on day 1 over records of $1,000.00, and $40.00 spent that day.

        Entered before the balance was typed, it counts, tick or none.  Entered after, the two
        had matched, so it is left out unless it is ticked.
        """
        typed = append_balance_assertion(
            db.session, seed_user["account"], Decimal("1000.00"), _noon(day(1)),
        )
        fish = bought(groceries, Decimal("40.00"), day(1))
        entered_at(fish, _noon(day(1)) + timedelta(hours=-1 if goes_back else 1))
        shown(fish, Decimal("-40.00"), day(1))
        self._put_back(seed_user, fish.ref, typed, day(1), goes_back)

    @pytest.mark.parametrize("goes_back", [True, False])
    def test_on_checking_a_bill_paid_after_the_balance(self, seed_user, day, goes_back):
        """A $25.00 bill ticked in what was typed for day 2, and its line posts on day 3.

        Its payment was put down on day 1, or on day 3: spent by the balance's day, or not.
        """
        typed = append_balance_assertion(
            db.session, seed_user["account"], Decimal("1000.00"), _noon(day(2)),
            recorded_at=_noon(day(5)),
        )
        water = paid(
            a_transaction(seed_user, name="Water", amount="25.00", template=False), on=day(1),
        )
        entered_at(water, _noon(day(1 if goes_back else 3)))
        shown(water, Decimal("-25.00"), day(3))
        self._put_back(seed_user, water.ref, typed, day(3), goes_back)

    @pytest.mark.parametrize("what", ["paycheck", "transfer"])
    def test_on_checking_other_money_that_came_in(self, seed_user, day, what):
        """$500.00 of pay, or $50.00 from Savings, ticked for day 2 and posted day 3: it stays."""
        checking = seed_user["account"]
        typed = an_assertion(seed_user, observed_on=day(2))
        if what == "paycheck":
            came = paid(a_transaction(
                seed_user, name="Pay", amount="500.00", income=True, template=False,
            ), on=day(1))
            ref = came.ref
            shown(came, Decimal("500.00"), day(3))
        else:
            sent = create_settled_transfer(
                seed_user, create_account_of_type(seed_user, db.session, "Savings", "Savings"),
                checking, seed_user["bootstrap_period"],
                amount=Decimal("50.00"), settled_on=day(1),
            )
            shown(sent, Decimal("50.00"), day(3), account=checking)
            came, ref = event_of(sent), _side(sent, checking)
        entered_at(came, _noon(day(1)))
        self._put_back(seed_user, ref, typed, day(3), False)

    @staticmethod
    def _put_back(seed_user, ref, typed, posted_on, goes_back):
        """Tick record *ref* in *typed*, match it as the older app did, and run the migration.

        *goes_back* is whether the tick does.  What *typed* does not explain moves in neither
        case, and it would have moved had one that stays gone back.
        """
        _ticked(ref, typed, min(typed.observed_on, posted_on))
        before = _records()[ref]
        _written_over(ref, posted_on)
        unexplained = left_unexplained(seed_user["account"])

        _up()
        assert _records()[ref] == before._replace(
            ticked_in=typed.id if goes_back else None,
        )
        assert left_unexplained(seed_user["account"]) == unexplained
        if not goes_back:
            db.session.execute(text(
                "UPDATE budget.transaction_entries SET reconciled_by_id = :typed WHERE id = :id"
            ), {"typed": typed.id, "id": ref})
            db.session.expire_all()
            assert left_unexplained(seed_user["account"]) != unexplained

    def test_one_he_took_back_since_stays_taken_back(self, seed_user, groceries, day):
        """The older match kept it, and he unticked it after: the later word."""
        typed = an_assertion(seed_user, observed_on=day(2))
        fish = bought(groceries, Decimal("40.00"), day(1))
        shown(fish, Decimal("-40.00"), day(3))
        _ticked(fish.ref, typed, day(2))
        db.session.execute(text(
            "UPDATE budget.transaction_entries SET settled_on = :day, settled_day_basis_id = "
            "(SELECT id FROM ref.settled_day_bases WHERE name = 'observed') WHERE id = :id"
        ), {"day": day(3), "id": fish.ref})
        db.session.execute(text(
            "UPDATE budget.transaction_entries SET reconciled_by_id = NULL WHERE id = :id"
        ), {"id": fish.ref})

        _up()
        assert _records()[fish.ref] == _Stored(
            day(2), "asserted", day(1), Decimal("40.00"), "typed",
        )


class TestWhatStaysInTheLog:
    """A value today's rules refuse, and one changed since, with the words that are printed."""

    def test_no_day_for_a_purchase_ticked_since(self, seed_user, groceries, day, capsys):
        """It had no day, its line gave it day 3, and he then ticked it: a tick needs a day."""
        typed = an_assertion(seed_user, observed_on=day(4))
        fish = bought(groceries, Decimal("40.00"), day(0))
        shown(fish, Decimal("-40.00"), day(3))
        db.session.commit()
        _written_over(fish.ref, day(3))
        db.session.execute(text(
            "UPDATE budget.transaction_entries SET reconciled_by_id = :balance WHERE id = :id"
        ), {"balance": typed.id, "id": fish.ref})
        db.session.commit()
        before = _records()

        _up()
        assert _records() == before
        assert "Left in the audit log: bank day 1." in capsys.readouterr().out

    def test_an_amount_beside_the_one_that_takes_the_rest(self, seed_user, capsys):
        """$101.00 stored for the first of two bills on a $200.00 line, and $100.00 before.

        The second takes the rest and reads $99.00.  $100.00 put back on the first would make
        that $100.00.
        """
        _line, bills = bills_on_one_line(seed_user, "-200.00", 2)
        db.session.commit()
        first = payment_of(bills[0]).ref
        paid_on = _records()[first].bought_on
        db.session.execute(text(
            "UPDATE budget.transaction_entries SET amount = 100.00, settled_day_basis_id = "
            "(SELECT id FROM ref.settled_day_bases WHERE name = 'entered') WHERE id = :id"
        ), {"id": first})
        db.session.commit()
        db.session.execute(text(
            "UPDATE budget.transaction_entries SET amount = 101.00, figure_source_id = "
            "(SELECT id FROM ref.movement_figure_sources WHERE name = 'observed'), "
            "settled_day_basis_id = "
            "(SELECT id FROM ref.settled_day_bases WHERE name = 'observed') WHERE id = :id"
        ), {"id": first})
        db.session.commit()

        _up()
        assert _records()[first] == _Stored(
            paid_on, "entered", paid_on, Decimal("101.00"), "observed",
        )
        assert "Left in the audit log: amount 1." in capsys.readouterr().out

    @pytest.mark.parametrize(("column", "since"), [
        ("reconciled_by_id", "after_balance_id"), ("after_balance_id", "reconciled_by_id"),
    ])
    def test_one_balance_cannot_both_have_the_money_and_not(
        self, seed_user, day, capsys, column, since,
    ):
        """What he said of a balance before the match, and the opposite of the same one since."""
        checking = seed_user["account"]
        savings = create_account_of_type(seed_user, db.session, "Savings", "Savings")
        typed = an_assertion(seed_user, observed_on=day(4))
        sent = create_settled_transfer(
            seed_user, checking, savings, seed_user["bootstrap_period"],
            amount=Decimal("50.00"), settled_on=day(1),
        )
        shown(sent, Decimal("-50.00"), day(2), account=checking)
        side = _side(sent, checking)
        named = {"balance": typed.id, "id": side}
        db.session.execute(text(
            f"UPDATE budget.transaction_entries SET {column} = :balance WHERE id = :id"
        ), named)
        db.session.commit()
        db.session.execute(text(
            "UPDATE budget.transaction_entries SET settled_on = :day, settled_day_basis_id = "
            "(SELECT id FROM ref.settled_day_bases WHERE name = 'observed'), "
            f"{column} = NULL WHERE id = :id"
        ), {**named, "day": day(2)})
        db.session.commit()
        db.session.execute(text(
            f"UPDATE budget.transaction_entries SET {since} = :balance WHERE id = :id"
        ), named)
        db.session.commit()
        before = _records()

        _up()
        assert _records()[side] == before[side]._replace(bank_day=None, known=None)
        assert "Left in the audit log: " in capsys.readouterr().out

    def test_a_day_its_accounts_books_no_longer_reach(
        self, seed_user, groceries, day, capsys,
    ):
        """Its own day was day 1; the books were then said to open on day 2.

        The older app allowed that, since it stored the line's day 3.  The tick said with the
        day stays behind with it, and the deploy goes on.
        """
        checking = seed_user["account"]
        typed = an_assertion(seed_user, observed_on=day(1))
        fish = bought(groceries, Decimal("40.00"), day(1))
        shown(fish, Decimal("-40.00"), day(3))
        _ticked(fish.ref, typed, day(1))
        _written_over(fish.ref, day(3))
        restate_account_opening(db.session, checking, day(2))
        db.session.commit()
        before = _records()

        _up()

        assert _records() == before
        assert "Left in the audit log: bank day 1, tick 1." in capsys.readouterr().out

    def test_a_purchase_date_put_right_since_the_match(self, groceries, day):
        """He bought it on day 0 by his first word and on day 1 by his last."""
        fish = bought(groceries, Decimal("40.00"), day(0), bank_day=day(2))
        shown(fish, Decimal("-40.00"), day(3))
        db.session.commit()
        _written_over(fish.ref, day(3))
        db.session.execute(text(
            "UPDATE budget.transaction_entries SET purchased_on = :day WHERE id = :id"
        ), {"day": day(1), "id": fish.ref})

        _up()
        assert _records()[fish.ref] == _Stored(
            day(2), "entered", day(1), Decimal("40.00"), "typed",
        )

    def test_a_day_before_the_purchase_date_put_right_since(self, groceries, day, capsys):
        """Its bank day was day 1, and he has since said it was bought on day 2."""
        fish = bought(groceries, Decimal("40.00"), day(0), bank_day=day(1))
        shown(fish, Decimal("-40.00"), day(3))
        db.session.commit()
        _written_over(fish.ref, day(3))
        db.session.execute(text(
            "UPDATE budget.transaction_entries SET purchased_on = :day WHERE id = :id"
        ), {"day": day(2), "id": fish.ref})
        db.session.commit()
        before = _records()

        _up()
        assert _records() == before
        assert "Left in the audit log: bank day 1." in capsys.readouterr().out


class TestARecordMadeAfterItsMatch:
    """Each paid row was given a record of its own months later, already on the bank's day."""

    @pytest.mark.parametrize("paid_by_him", [True, False])
    def test_its_day_is_on_the_log_of_the_row_it_was_made_for(
        self, seed_user, day, capsys, paid_by_him,
    ):
        """Water was paid on day 1 by his word, and its line says day 2; or the line paid it.

        The older schema kept the day on the bill's own row, so its log row is planted as that
        schema's trigger wrote it, and the record's own put after the match.
        """
        water = a_transaction(seed_user, name="Water", amount="25.00", template=False)
        shown(water, Decimal("-25.00"), day(2))
        db.session.commit()
        ref = payment_of(water).ref
        bases = dict(db.session.execute(text(
            "SELECT name, id FROM ref.settled_day_bases"
        )).all())
        db.session.execute(text(
            "UPDATE system.audit_log SET executed_at = executed_at + interval '2 days' "
            " WHERE table_name = 'transaction_entries' AND row_id = :id"
        ), {"id": ref})
        db.session.execute(text(
            "INSERT INTO system.audit_log (table_schema, table_name, operation, row_id, "
            "                              old_data, new_data, executed_at) "
            "SELECT 'budget', 'transactions', 'UPDATE', :plan, CAST(:old AS jsonb), "
            "       CAST(:new AS jsonb), min(created_at) FROM budget.statement_matches"
        ), {
            "plan": water.id,
            "old": json.dumps({
                "settled_on": day(1).isoformat() if paid_by_him else None,
                "settled_day_basis_id": bases["entered"] if paid_by_him else None,
                "reconciled_by_id": None,
            }),
            "new": json.dumps({
                "settled_on": day(2).isoformat(), "settled_day_basis_id": bases["observed"],
                "reconciled_by_id": None,
            }),
        })
        before = _records()[ref]

        _up()
        assert _records()[ref] == (before._replace(
            bank_day=day(1), known="entered", bought_on=day(1),
        ) if paid_by_him else before)
        assert "Left in the audit log: nothing." in capsys.readouterr().out


class TestNotYetOutOfABalance:
    """What he said of the balance typed for checking, and a line dated before it."""

    @pytest.mark.parametrize(("typed_for", "ends"), [(4, True), (2, False)])
    def test_the_older_app_ends_it_and_it_comes_back(self, seed_user, day, typed_for, ends):
        """$50.00 to Savings, not yet out of what was typed; its line posts on day 2.

        The line of the balance's own day does not say the hour, so his word stood there.
        """
        checking = seed_user["account"]
        savings = create_account_of_type(seed_user, db.session, "Savings", "Savings")
        typed = an_assertion(seed_user, observed_on=day(typed_for))
        sent = create_settled_transfer(
            seed_user, checking, savings, seed_user["bootstrap_period"],
            amount=Decimal("50.00"), settled_on=day(1),
        )
        shown(sent, Decimal("-50.00"), day(2), account=checking)
        side = _side(sent, checking)
        db.session.execute(text(
            "UPDATE budget.transaction_entries SET after_balance_id = :balance WHERE id = :id"
        ), {"balance": typed.id, "id": side})
        db.session.commit()
        before = _records()

        _down()
        assert _records()[side].not_out_of == (None if ends else typed.id)
        _up()
        assert _records() == before

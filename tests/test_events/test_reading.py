"""Each reading of :mod:`tests._events` follows the one stored fact it names.

Every other test of money that moved will trust these readings, so a reading that looks at
the wrong column would be wrong everywhere at once.  Each case here builds one event with a
value of its own in every column that can have one, checks the whole of what is read against
literals, and then changes ONE stored fact by SQL and requires the reading of that fact, and no
other, to change.
"""

from dataclasses import replace
from decimal import Decimal

import pytest
from sqlalchemy import text

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import money_writer
from app.services.entry_service import EntryDetails, create_entry
from app.services.statement_match import accept_match
from tests import _events
from tests._cards import add_card
from tests._events import (
    BankDay,
    Event,
    HowKnown,
    Kind,
    Match,
    Plan,
    Record,
    Share,
    Side,
    WrongDay,
    all_events,
    bought,
    event,
    event_of,
    events_of,
    in_balance,
    match_on,
    matches,
    payment_of,
    purchases_of,
    share_for,
    shown,
    side_on,
)
from tests._ledger_rows import an_assertion
from tests._match_submission import a_submission
from tests._plans import a_plan, day_of, savings_of
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    create_settled_transfer,
    create_transfer,
)

#: The tables, by the word for what a row of each is.
_TABLES = {
    "event": "financial_events", "side": "financial_event_sides",
    "share": "financial_event_shares",
}


def _purchase(seed_user):
    """An envelope holding one $40.25 purchase, made on day 2, that the bank took on day 3."""
    envelope = a_plan(seed_user, "Groceries", "200.00", is_envelope=True)
    bought(
        envelope, Decimal("40.25"), day_of(seed_user, 2),
        bank_day=day_of(seed_user, 3), description="Kroger",
    )
    db.session.commit()
    return envelope


def _bill(seed_user):
    """A $120.00 bill the owner paid on day 1."""
    bill = a_plan(seed_user, "Electric", "120.00")
    _events.paid(bill, on=day_of(seed_user, 1))
    db.session.commit()
    return bill


def _transfer(seed_user, **settled):
    """A $500.00 transfer from checking to savings, Paid pressed on day 2."""
    transfer = create_settled_transfer(
        seed_user, seed_user["account"], savings_of(seed_user),
        seed_user["bootstrap_period"], amount=Decimal("500.00"), settled_on=day_of(seed_user, 2),
        **settled,
    )
    db.session.commit()
    return transfer


def _the_event():
    """The id of the one event stored, whatever it is."""
    return db.session.execute(text("SELECT id FROM budget.financial_events")).scalar_one()


def _change(what, of_event, *, on=None, **columns):
    """Change *columns* of one stored row by SQL, behind the session's back.

    Args:
        what: Which of the three it is, by its word in :data:`_TABLES`.
        of_event: The event it is, or is of.
        on: The account a transfer's side is on.
        columns: What to store.
    """
    sets = ", ".join(f"{name} = :{name}" for name in columns)
    where = "id" if what == "event" else "event_id"
    on_it = "" if on is None else " AND account_id = :on"
    changed = db.session.execute(
        text(f"UPDATE budget.{_TABLES[what]} SET {sets} WHERE {where} = :event{on_it}"),
        {**columns, "event": of_event, "on": on},
    )
    assert changed.rowcount == 1, f"changed {changed.rowcount} rows, not the one {what}"


def _delete(of_event):
    """Delete the stored event *of_event* by SQL, with its sides and its share."""
    db.session.execute(
        text("DELETE FROM budget.financial_events WHERE id = :event"), {"event": of_event},
    )


def _write_beside(of_event, amount):
    """Write one more purchase like the stored *of_event*, of *amount*, by SQL."""
    db.session.execute(text(
        "WITH event AS (INSERT INTO budget.financial_events"
        " (owner_id, recorded_by_id, description, occurred_on)"
        " SELECT owner_id, recorded_by_id, 'Aldi', occurred_on"
        " FROM budget.financial_events WHERE id = :event RETURNING id)"
        ", side AS (INSERT INTO budget.financial_event_sides (event_id, owner_id, account_id)"
        " SELECT event.id, owner_id, account_id"
        " FROM event, budget.financial_event_sides WHERE event_id = :event)"
        " INSERT INTO budget.financial_event_shares"
        " (event_id, owner_id, transaction_id, amount, is_purchase)"
        " SELECT event.id, owner_id, transaction_id, :amount, is_purchase"
        " FROM event, budget.financial_event_shares WHERE event_id = :event"
    ), {"event": of_event, "amount": amount})


class TestAPurchase:
    """A purchase holds both of its days, each in its own column."""

    def test_every_fact_of_it_is_read(self, seed_user):
        """The whole event, against literals.  A page names it by its side."""
        envelope = _purchase(seed_user)
        [stored_id] = db.session.execute(
            text("SELECT id FROM budget.financial_event_sides"),
        ).scalars()

        assert events_of(envelope) == (Event(
            record=Record(
                ref=stored_id, version=1,
                owner_id=seed_user["user"].id, recorded_by_id=seed_user["user"].id,
            ),
            kind=Kind.PURCHASE, description="Kroger",
            sides=(Side(
                seed_user["account"].id, None,
                BankDay(day_of(seed_user, 3), HowKnown.OWNER),
            ),),
            shares=(Share(Plan(envelope.id), Decimal("40.25")),),
            held_happened_on=day_of(seed_user, 2),
        ),)

    @pytest.mark.parametrize("fact", ["happened_on", "bank_day"])
    def test_a_change_to_one_day_changes_that_day_alone(self, seed_user, fact):
        """Each day has a column of its own."""
        before = event_of(_purchase(seed_user))
        [side] = before.sides
        (what, columns), after = {
            "happened_on": (
                ("event", {"occurred_on": day_of(seed_user, 1)}),
                replace(before, held_happened_on=day_of(seed_user, 1)),
            ),
            "bank_day": (
                ("side", {"stated_bank_day": day_of(seed_user, 5)}),
                replace(before, sides=(replace(
                    side, held_bank_day=BankDay(day_of(seed_user, 5), HowKnown.OWNER),
                ),)),
            ),
        }[fact]

        _change(what, _the_event(), **columns)

        assert before != after
        assert event(before.ref) == after

    def test_a_purchase_the_bank_has_not_taken_has_no_bank_day(self, seed_user):
        """No day stored reads as none, and the day it happened still answers."""
        envelope = _purchase(seed_user)
        _change("side", _the_event(), stated_bank_day=None)

        assert event_of(envelope).side.bank_day is None
        assert event_of(envelope).happened_on == day_of(seed_user, 2)

    def test_a_purchase_that_is_gone_reads_as_none(self, seed_user):
        """An event is asked for by what a page names it by, before and after it goes."""
        ref = event_of(_purchase(seed_user)).ref
        _delete(_the_event())

        assert event(ref) is None
        assert not all_events()


class TestAPurchaseOrAPayment:
    """The facts the two store alike, each in one column."""

    @pytest.mark.parametrize("build", [_purchase, _bill])
    @pytest.mark.parametrize("fact", [
        "amount", "account", "description", "recorded_by", "version",
    ])
    def test_a_change_to_one_column_changes_that_fact_alone(
        self, seed_user, seed_second_user, build, fact,
    ):
        """Each column, changed on its own by SQL, moves its own fact and nothing else."""
        savings = savings_of(seed_user)
        before = event_of(build(seed_user))
        [side], [share] = before.sides, before.shares
        other_user = seed_second_user["user"].id
        (what, columns), after = {
            "amount": (
                ("share", {"amount": Decimal("7.10")}),
                replace(before, shares=(replace(share, amount=Decimal("7.10")),)),
            ),
            "account": (
                ("side", {"account_id": savings.id}),
                replace(before, sides=(replace(side, account_id=savings.id),)),
            ),
            "description": (
                ("event", {"description": "Aldi"}), replace(before, description="Aldi"),
            ),
            "recorded_by": (
                ("event", {"recorded_by_id": other_user}),
                replace(before, record=replace(before.record, recorded_by_id=other_user)),
            ),
            "version": (
                ("event", {"version_id": 9}),
                replace(before, record=replace(before.record, version=9)),
            ),
        }[fact]

        _change(what, _the_event(), **columns)

        assert before != after
        assert event(before.ref) == after

    @pytest.mark.parametrize("build, said", [
        (_purchase, {}), (_bill, {"occurred_on": None}),
    ])
    def test_the_balance_it_was_in(self, seed_user, build, said):
        """Where nobody gave a day of the bank's, the balance it was in gives its own."""
        ref = event_of(build(seed_user)).ref
        balance = an_assertion(seed_user, observed_on=day_of(seed_user, 5))
        if said:
            _change("event", _the_event(), **said)

        _change("side", _the_event(), stated_bank_day=None, in_balance_id=balance.id)

        assert event(ref).side == Side(
            seed_user["account"].id, balance.id, BankDay(day_of(seed_user, 5), HowKnown.BALANCE),
        )

    @pytest.mark.parametrize("on_a_card", [True, False])
    def test_a_day_the_owner_gave_beside_a_balance(self, seed_user, on_a_card):
        """A purchase's posting day is still the owner's word: no tick stores it so (step#6891).

        A tick that wrongly said so, on a card or on checking, is told from a right one.
        """
        account = add_card(seed_user) if on_a_card else seed_user["account"]
        envelope = a_plan(seed_user, "Groceries", "200.00", is_envelope=True)
        ref = bought(
            envelope, Decimal("40.25"), day_of(seed_user, 2),
            account=account, bank_day=day_of(seed_user, 3),
        ).ref
        balance = an_assertion(seed_user, observed_on=day_of(seed_user, 5), account=account)

        _change("side", _the_event(), in_balance_id=balance.id)

        assert event(ref).side == Side(
            account.id, balance.id, BankDay(day_of(seed_user, 3), HowKnown.OWNER),
        )

    def test_a_payment_a_cards_list_ticked_is_on_its_own_date(self, seed_user):
        """On a card the balance is how its day is known, and the day is the payment's own."""
        card = add_card(seed_user)
        bill = a_plan(seed_user, "Electric", "120.00", account=card)
        ref = _events.paid(bill, on=day_of(seed_user, 1)).ref
        balance = an_assertion(seed_user, observed_on=day_of(seed_user, 5), account=card)

        _change("side", _the_event(), stated_bank_day=None, in_balance_id=balance.id)

        assert event(ref).side == Side(
            card.id, balance.id, BankDay(day_of(seed_user, 1), HowKnown.BALANCE),
        )

    @pytest.mark.parametrize("on_a_card", [True, False])
    def test_a_payment_the_owner_dated_beside_a_balance(self, seed_user, on_a_card):
        """His one day is still the day it happened, and not the bank's nor the balance's."""
        account = add_card(seed_user) if on_a_card else seed_user["account"]
        bill = a_plan(seed_user, "Electric", "120.00", account=account)
        ref = _events.paid(bill, on=day_of(seed_user, 1)).ref
        balance = an_assertion(seed_user, observed_on=day_of(seed_user, 5), account=account)

        _change("side", _the_event(), in_balance_id=balance.id)

        assert event(ref).happened_on == day_of(seed_user, 1)
        with pytest.raises(WrongDay, match="ask happened_on"):
            _ = event(ref).side.bank_day


class TestAPayment:
    """A payment is given one day, and what gave it says which of the two it is."""

    def test_every_fact_of_it_is_read(self, seed_user):
        """Paid on day 1 with no figure typed: the plan's figure, on the day it happened."""
        bill = _bill(seed_user)
        paid = event_of(bill)
        [stored_id] = db.session.execute(
            text("SELECT id FROM budget.financial_event_sides"),
        ).scalars()

        assert paid.record == Record(
            ref=stored_id, version=1,
            owner_id=seed_user["user"].id, recorded_by_id=seed_user["user"].id,
        )
        assert (paid.kind, paid.description) == (Kind.PAYMENT, "Electric")
        assert paid.shares == (Share(Plan(bill.id), Decimal("120.00")),)
        assert (paid.side.account_id, paid.side.in_balance_id) == (seed_user["account"].id, None)
        assert paid.happened_on == day_of(seed_user, 1)

    def test_a_day_the_owner_gave_is_not_the_banks(self, seed_user):
        """After Paid the bank has said nothing, so asking for its day fails by name."""
        paid = event_of(_bill(seed_user))

        with pytest.raises(WrongDay, match="ask happened_on"):
            _ = paid.side.bank_day

    def test_a_day_the_bank_gave_is_not_the_day_it_happened(self, seed_user):
        """A line shows the bill he paid on day 1 on day 4, so asking the first fails by name."""
        bill = _bill(seed_user)
        shown(bill, Decimal("-120.00"), day_of(seed_user, 4))

        paid = event_of(bill)
        assert paid.side.bank_day == BankDay(day_of(seed_user, 4), HowKnown.BANK)
        with pytest.raises(WrongDay, match="ask the side's bank_day"):
            _ = paid.happened_on

    def test_a_days_balance_is_not_the_day_it_happened(self, seed_user):
        """Known by day 5's balance alone: that is the bank's day, and he gave none."""
        bill = _bill(seed_user)
        balance = an_assertion(seed_user, observed_on=day_of(seed_user, 5))
        _change("event", _the_event(), occurred_on=None)
        _change("side", _the_event(), stated_bank_day=None, in_balance_id=balance.id)

        paid = event_of(bill)
        assert paid.side.bank_day == BankDay(day_of(seed_user, 5), HowKnown.BALANCE)
        with pytest.raises(WrongDay, match="ask the side's bank_day"):
            _ = paid.happened_on

    def test_its_two_stored_days_must_agree(self, seed_user):
        """The app writes one day twice, so a copy left behind fails whoever reads it."""
        bill = _bill(seed_user)
        _change("side", _the_event(), stated_bank_day=day_of(seed_user, 4))

        with pytest.raises(AssertionError, match="stores two days"):
            event_of(bill)

    def test_a_payment_is_told_from_a_purchase(self, seed_user):
        """The share's own word alone moves an event from one list to the other.

        Nothing the plan says does: not that it closed on a day of its own, nor that it is open
        again (the first Decision on step#6239).
        """
        bill = _bill(seed_user)
        ref = event_of(bill).ref
        assert (payment_of(bill).ref, purchases_of(bill)) == (ref, ())

        for of_the_plan in ("closed_on = :day", "closed_on = NULL, status_id = :projected"):
            db.session.execute(
                text(f"UPDATE budget.transactions SET {of_the_plan} WHERE id = :id"),
                {
                    "day": day_of(seed_user, 1), "id": bill.id,
                    "projected": ref_cache.status_id(StatusEnum.PROJECTED),
                },
            )
            assert (payment_of(bill).ref, purchases_of(bill)) == (ref, ())

        db.session.execute(
            text("UPDATE budget.financial_event_shares SET is_purchase = TRUE "
                 "WHERE transaction_id = :id"),
            {"id": bill.id},
        )
        db.session.expire_all()

        assert payment_of(bill) is None
        assert [one.ref for one in purchases_of(bill)] == [ref]


class TestATransfer:
    """A transfer is one event with two sides and one amount."""

    def test_paid_with_no_evidence_it_happened_that_day(self, seed_user):
        """The whole event, both sides worked out from the day Paid was pressed."""
        transfer = _transfer(seed_user)

        worked_out = BankDay(day_of(seed_user, 2), HowKnown.WORKED_OUT)
        assert events_of(transfer) == (Event(
            record=Record(
                ref=None, version=None,
                owner_id=seed_user["user"].id, recorded_by_id=seed_user["user"].id,
            ),
            kind=Kind.TRANSFER, description="Checking to Savings",
            sides=(
                Side(seed_user["account"].id, None, worked_out),
                Side(transfer.to_account_id, None, worked_out),
            ),
            shares=(Share(Plan(transfer.id, is_transfer=True), Decimal("500.00")),),
            held_happened_on=day_of(seed_user, 2),
        ),)
        with pytest.raises(AssertionError, match="has no one side"):
            _ = event_of(transfer).side

    @pytest.mark.parametrize("fact", ["amount", "recorded_by", "neither, only the order"])
    def test_a_change_to_one_column_changes_that_fact_alone(
        self, seed_user, seed_second_user, fact,
    ):
        """And which side was saved first is no fact: the one the money left comes first."""
        transfer = _transfer(seed_user)
        before, other_user = event_of(transfer), seed_second_user["user"].id
        left_by = {"on": seed_user["account"].id}
        [share] = before.shares
        (what, columns), after = {
            "amount": (
                ("share", {"amount": Decimal("7.10")}),
                replace(before, shares=(replace(share, amount=Decimal("7.10")),)),
            ),
            "recorded_by": (
                ("event", {"recorded_by_id": other_user}),
                replace(before, record=replace(before.record, recorded_by_id=other_user)),
            ),
            "neither, only the order": (("side", {"id": 2_000_000_000, **left_by}), before),
        }[fact]

        _change(what, _the_event(), **columns)

        assert event_of(transfer) == after

    def test_it_is_called_what_its_plan_is_called(self, seed_user):
        """It has no name of its own to go stale."""
        transfer = _transfer(seed_user)
        before = event_of(transfer)

        db.session.execute(
            text("UPDATE budget.transfers SET name = 'Sweep' WHERE id = :id"), {"id": transfer.id},
        )
        db.session.expire(transfer, ["name"])

        assert event_of(transfer) == replace(before, description="Sweep")

    def test_each_side_reads_its_own_day(self, seed_user):
        """One side the bank showed on day 6: the other, which nobody gave a day, moved then
        too, and the day it happened is no longer held."""
        transfer = _transfer(seed_user)
        shown(
            transfer, Decimal("500.00"), day_of(seed_user, 6), account=transfer.to_account,
        )

        moved = event_of(transfer)
        assert side_on(moved, transfer.to_account_id).bank_day == BankDay(
            day_of(seed_user, 6), HowKnown.BANK,
        )
        assert side_on(moved, seed_user["account"]).bank_day == BankDay(
            day_of(seed_user, 6), HowKnown.WORKED_OUT,
        )
        with pytest.raises(WrongDay, match="ask the side's bank_day"):
            _ = moved.happened_on

    def test_two_bank_lines_on_one_day_do_not_say_when_it_happened(self, seed_user):
        """The sides agree on day 6 because both banks showed it then, which is still the
        banks' day and not the day the owner moved the money."""
        transfer = _transfer(seed_user)
        for account, amount in (
            (transfer.from_account, "-500.00"), (transfer.to_account, "500.00"),
        ):
            shown(transfer, Decimal(amount), day_of(seed_user, 6), account=account)

        moved = event_of(transfer)
        assert [side.bank_day for side in moved.sides] == [
            BankDay(day_of(seed_user, 6), HowKnown.BANK),
        ] * 2
        with pytest.raises(WrongDay, match="ask the side's bank_day"):
            _ = moved.happened_on

    def test_one_with_a_side_missing_is_refused(self, seed_user):
        """Money that arrived from nowhere is a broken row, not an event."""
        transfer = _transfer(seed_user)
        db.session.execute(
            text("DELETE FROM budget.financial_event_sides WHERE from_transfer_id = :id"),
            {"id": transfer.id},
        )

        with pytest.raises(AssertionError, match="not one on each account"):
            event_of(Plan(transfer.id, is_transfer=True))

    def test_the_amount_is_what_moved(self, seed_user):
        """What the owner said moved, and not the $500.00 planned."""
        transfer = _transfer(seed_user, settled_amount=Decimal("480.15"))

        assert share_for(event_of(transfer), transfer) == Share(
            Plan(transfer.id, is_transfer=True), Decimal("480.15"),
        )

    @pytest.mark.parametrize("which", [0, 1], ids=["the side it left", "the side it reached"])
    def test_a_balance_the_money_was_not_in_is_one_sides(self, seed_user, which):
        """Each moves its own side alone, to that balance's day, before which the money had not
        moved there."""
        transfer = _transfer(seed_user)
        account = (transfer.from_account, transfer.to_account)[which]
        balance = an_assertion(seed_user, observed_on=day_of(seed_user, 5), account=account)
        before = event_of(transfer)
        assert [side.after_balance_id for side in before.sides] == [None, None]

        _change("side", _the_event(), on=account.id, after_balance_id=balance.id)

        sides = list(before.sides)
        sides[which] = replace(
            sides[which], after_balance_id=balance.id,
            held_bank_day=BankDay(day_of(seed_user, 5), HowKnown.WORKED_OUT),
        )
        assert event_of(transfer) == replace(
            before, sides=tuple(sides), held_happened_on=sides[0].held_bank_day.day,
        )

    def test_a_transfer_not_paid_has_no_event(self, seed_user):
        """A plan alone moves nothing, and asking for its one event says so."""
        transfer = create_transfer(
            seed_user, seed_user["account"], savings_of(seed_user), seed_user["bootstrap_period"],
        )
        db.session.commit()

        assert not events_of(transfer)
        with pytest.raises(AssertionError, match="expected one event"):
            event_of(transfer)

    def test_a_side_is_not_an_event(self, seed_user):
        """Naming one side's stored row as an event fails and says what to ask, and so does
        the name a transfer does not have."""
        moved = event_of(_transfer(seed_user))
        side_id = db.session.execute(
            text("SELECT min(id) FROM budget.financial_event_sides"),
        ).scalar_one()

        with pytest.raises(AssertionError, match="one side of a transfer"):
            event(side_id)
        with pytest.raises(AssertionError, match="a transfer has no ref"):
            event(moved.ref)

    @pytest.mark.parametrize("read", [payment_of, purchases_of])
    def test_it_holds_no_purchase_and_no_payment(self, seed_user, read):
        """Asked for either, a transfer that moved $500.00 does not answer that nothing did."""
        transfer = _transfer(seed_user)

        for plan in (transfer, Plan(transfer.id, is_transfer=True)):
            with pytest.raises(AssertionError, match="read it with event_of"):
                read(plan)


def test_a_plan_that_is_not_saved_is_refused():
    """It has no id, and no id is every other plan's."""
    with pytest.raises(AssertionError, match="is not saved"):
        events_of(Transaction())


class TestThePlansLoadedList:
    """A plan whose loaded money is stale fails the check that reads it."""

    @pytest.mark.parametrize("act", ["written", "deleted", "changed"])
    def test_a_stale_list_is_refused(self, seed_user, act):
        """The list was loaded, and then money came, went or changed behind it."""
        envelope = _purchase(seed_user)
        stored = _the_event()
        assert len(envelope.shares) == 1
        assert len(events_of(envelope)) == 1, "a list that agrees passes"

        if act == "written":
            _write_beside(stored, Decimal("3.00"))
        elif act == "deleted":
            _delete(stored)
        else:
            _change("share", stored, amount=Decimal("99.99"))

        with pytest.raises(AssertionError, match="list stale"):
            events_of(envelope)
        assert [one.amount for one in events_of(Plan(envelope.id))] == {
            "written": [Decimal("40.25"), Decimal("3.00")], "deleted": [],
            "changed": [Decimal("99.99")],
        }[act], "by id there is no list to compare, and the stored rows answer"

    @pytest.mark.parametrize("which", [0, 1], ids=["the side it left", "the side it reached"])
    def test_either_side_of_a_transfer_is_compared(self, seed_user, which):
        """With its sides loaded, each is held to what is stored."""
        transfer = _transfer(seed_user)
        assert len(transfer.event.sides) == 2
        assert event_of(transfer).amount == Decimal("500.00"), "one that agrees passes"

        _change(
            "side", transfer.event.id, stated_bank_day=day_of(seed_user, 6),
            on=(transfer.from_account_id, transfer.to_account_id)[which],
        )

        with pytest.raises(AssertionError, match="list stale"):
            events_of(transfer)

    def test_a_transfer_whose_money_is_gone_is_refused(self, seed_user):
        """Its one event is loaded and no longer stored."""
        transfer = _transfer(seed_user)
        assert transfer.event is not None

        _delete(transfer.event.id)

        with pytest.raises(AssertionError, match="list stale"):
            events_of(transfer)

    def test_a_plan_no_session_holds_is_not_compared(self, seed_user):
        """Its list is what it was when it was let go."""
        envelope = _purchase(seed_user)
        assert len(envelope.shares) == 1
        db.session.expunge(envelope)
        _delete(_the_event())

        assert not events_of(envelope)

    def test_the_purchase_door_leaves_the_list_fresh(self, seed_user):
        """A purchase recorded through the app's door is on the row's list at once.

        ``create_entry`` expires the list for this; without that line the row is read
        without its new purchase for the rest of the request.
        """
        envelope = _purchase(seed_user)
        assert len(envelope.shares) == 1

        create_entry(envelope.id, seed_user["user"].id, EntryDetails(
            figure=Decimal("8.40"), description="Aldi", purchased_on=day_of(seed_user, 2),
        ))

        assert [one.amount for one in purchases_of(envelope)] == [
            Decimal("40.25"), Decimal("8.40"),
        ]

    def test_the_tick_leaves_the_list_fresh(self, seed_user):
        """A loaded purchase says it was in the balance as soon as it is ticked.

        Written behind the session's back, the row would say for the rest of the request that
        the bank has not taken it.
        """
        envelope = a_plan(seed_user, "Groceries", "200.00", is_envelope=True)
        purchase = bought(envelope, Decimal("40.25"), day_of(seed_user, 2))
        balance = an_assertion(seed_user, observed_on=day_of(seed_user, 5))
        assert [
            side.in_balance_id for share in envelope.shares for side in share.event.sides
        ] == [None]

        in_balance(balance, purchase)

        assert event_of(envelope).side.in_balance_id == balance.id

    def test_money_staged_on_the_list_agrees_with_it(self, seed_user):
        """The read flushes what the session holds, so the staged one is on both sides."""
        envelope = _purchase(seed_user)
        assert len(envelope.shares) == 1
        money_writer.record(
            envelope, (money_writer.NewSide(envelope.account_id, None),),
            money_writer.NewEvent(
                Decimal("5.00"), envelope.user_id, is_purchase=True, name="Aldi",
                own_day=day_of(seed_user, 2),
            ),
        )
        assert len(envelope.shares) == 2

        assert [one.amount for one in events_of(envelope)] == [Decimal("40.25"), Decimal("5.00")]


class TestAMatch:
    """A match names its bank lines and what they are, by the words a page uses."""

    def test_an_accepted_match_is_read_from_both_ends(self, seed_user):
        """The line and the payment are in it, and a line nobody matched is in none."""
        bill = _bill(seed_user)
        statement = an_import(seed_user)
        line = a_bank_line(
            seed_user, statement, amount="-120.00", posted_on=day_of(seed_user, 2),
            description="ELECTRIC CO",
        )
        alone = a_bank_line(
            seed_user, statement, amount="-9.99", posted_on=day_of(seed_user, 2),
            description="NOBODY",
        )
        db.session.commit()
        assert not matches()

        scope = a_scope(seed_user)
        accept_match(
            a_submission(scope, line=line, transactions=[bill]), scope, filed_at_import=False,
        )
        db.session.commit()

        accepted = Match(
            account_id=seed_user["account"].id, line_ids=frozenset({line.id}),
            event_refs=frozenset({event_of(bill).ref}), transfer_ids=frozenset(),
            filed_at_import=False,
        )
        assert matches() == (accepted,)
        assert match_on(line.id) == accepted
        assert match_on(alone.id) is None
        assert event_of(bill).side.bank_day == BankDay(day_of(seed_user, 2), HowKnown.BANK)

        db.session.execute(text("UPDATE budget.statement_matches SET filed_at_import = true"))
        assert match_on(line.id) == replace(accepted, filed_at_import=True)

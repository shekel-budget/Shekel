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
from app.enums import MovementFigureSourceEnum, SettledDayBasisEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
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
    WhoSaid,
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
    side_on,
)
from tests._test_helpers import (
    create_settled_transfer,
    create_transfer,
    typed,
)

# Pylint: ``shekel-private-module-import`` -- the one way a test stages a bank line, a
# balance and an accepted match (``tests/_matched_payment.py`` imports them so too).
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_scope,
    a_submission,
    an_assertion,
    an_import,
)

from ._plans import a_plan, day_of, savings_of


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
        seed_user, db.session, seed_user["account"], savings_of(seed_user),
        seed_user["bootstrap_period"], amount=Decimal("500.00"), settled_on=day_of(seed_user, 2),
        **settled,
    )
    db.session.commit()
    return transfer


def _change(ref, *, by="id", **columns):
    """Change *columns* of the stored movement *ref* by SQL, behind the session's back.

    A transfer's side is named by the transfer's id and *by* the side's link to it.
    """
    sets = ", ".join(f"{name} = :{name}" for name in columns)
    db.session.execute(
        text(f"UPDATE budget.transaction_entries SET {sets} WHERE {by} = :ref"),
        {**columns, "ref": ref},
    )


def _delete(ref, *, by="id"):
    """Delete the stored movement *ref* by SQL, named as :func:`_change` names it."""
    db.session.execute(
        text(f"DELETE FROM budget.transaction_entries WHERE {by} = :ref"), {"ref": ref},
    )


def _basis(member):
    """The stored id of how a day is known."""
    return ref_cache.settled_day_basis_id(member)


class TestAPurchase:
    """A purchase holds both of its days, each in its own column."""

    def test_every_fact_of_it_is_read(self, app, seed_user):
        """The whole event, against literals."""
        del app
        envelope = _purchase(seed_user)
        [stored_id] = db.session.execute(
            text("SELECT id FROM budget.transaction_entries"),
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
            shares=(Share(Plan(envelope.id), Decimal("40.25"), WhoSaid.OWNER),),
            held_happened_on=day_of(seed_user, 2),
        ),)

    @pytest.mark.parametrize("fact", ["happened_on", "bank_day", "known"])
    def test_a_change_to_one_day_changes_that_day_alone(self, app, seed_user, fact):
        """Each day has a column of its own, and how the bank's is known has another."""
        del app
        before = event_of(_purchase(seed_user))
        [side] = before.sides
        columns, after = {
            "happened_on": (
                {"purchased_on": day_of(seed_user, 1)},
                replace(before, held_happened_on=day_of(seed_user, 1)),
            ),
            "bank_day": (
                {"settled_on": day_of(seed_user, 5)},
                replace(before, sides=(replace(
                    side, held_bank_day=BankDay(day_of(seed_user, 5), HowKnown.OWNER),
                ),)),
            ),
            "known": (
                {"settled_day_basis_id": _basis(SettledDayBasisEnum.OBSERVED)},
                replace(before, sides=(replace(
                    side, held_bank_day=BankDay(day_of(seed_user, 3), HowKnown.BANK),
                ),)),
            ),
        }[fact]

        _change(before.ref, **columns)

        assert before != after
        assert event(before.ref) == after

    def test_a_purchase_the_bank_has_not_taken_has_no_bank_day(self, app, seed_user):
        """No day stored reads as none, and the day it happened still answers."""
        del app
        envelope = _purchase(seed_user)
        _change(event_of(envelope).ref, settled_on=None, settled_day_basis_id=None)

        assert event_of(envelope).side.bank_day is None
        assert event_of(envelope).happened_on == day_of(seed_user, 2)

    def test_a_purchase_that_is_gone_reads_as_none(self, app, seed_user):
        """An event is asked for by what a page names it by, before and after it goes."""
        del app
        ref = event_of(_purchase(seed_user)).ref
        _delete(ref)

        assert event(ref) is None
        assert not all_events()


class TestAPurchaseOrAPayment:
    """The facts the two store alike, each in one column."""

    @pytest.mark.parametrize("build", [_purchase, _bill])
    @pytest.mark.parametrize("fact", [
        "amount", "said_by", "account", "description", "recorded_by", "version",
    ])
    def test_a_change_to_one_column_changes_that_fact_alone(
        self, app, seed_user, seed_second_user, build, fact,
    ):
        """Each column, changed on its own by SQL, moves its own fact and nothing else."""
        del app
        savings = savings_of(seed_user)
        before = event_of(build(seed_user))
        [side], [share] = before.sides, before.shares
        other_user = seed_second_user["user"].id
        columns, after = {
            "amount": (
                {"amount": Decimal("7.10")},
                replace(before, shares=(replace(share, amount=Decimal("7.10")),)),
            ),
            "said_by": (
                {"figure_source_id": ref_cache.movement_figure_source_id(
                    MovementFigureSourceEnum.OBSERVED,
                )},
                replace(before, shares=(replace(share, said_by=WhoSaid.BANK),)),
            ),
            "account": (
                {"account_id": savings.id},
                replace(before, sides=(replace(side, account_id=savings.id),)),
            ),
            "description": ({"description": "Aldi"}, replace(before, description="Aldi")),
            "recorded_by": (
                {"user_id": other_user},
                replace(before, record=replace(before.record, recorded_by_id=other_user)),
            ),
            "version": (
                {"version_id": 9}, replace(before, record=replace(before.record, version=9)),
            ),
        }[fact]

        _change(before.ref, **columns)

        assert before != after
        assert event(before.ref) == after

    @pytest.mark.parametrize("build", [_purchase, _bill])
    @pytest.mark.parametrize("member, known", [
        (SettledDayBasisEnum.OBSERVED, HowKnown.BANK),
        (SettledDayBasisEnum.ASSERTED, HowKnown.BALANCE),
    ])
    def test_the_balance_it_was_in(self, app, seed_user, build, member, known):
        """The link names the balance, and says nothing of the day beside it."""
        del app
        ref = event_of(build(seed_user)).ref
        balance = an_assertion(seed_user, observed_on=day_of(seed_user, 5))
        _change(ref, settled_day_basis_id=_basis(member))
        before = event(ref)
        assert before.side.in_balance_id is None

        _change(ref, reconciled_by_id=balance.id)

        day = db.session.execute(
            text("SELECT settled_on FROM budget.transaction_entries WHERE id = :ref"),
            {"ref": ref},
        ).scalar_one()
        assert event(ref).side == Side(
            seed_user["account"].id, balance.id, BankDay(day, known),
        )

    @pytest.mark.parametrize("on_a_card", [True, False])
    def test_a_day_the_owner_gave_beside_a_balance(self, app, seed_user, on_a_card):
        """A purchase's posting day is still the owner's word: no tick stores it so (step#6891).

        A tick that wrongly said so, on a card or on checking, is told from a right one.
        """
        del app
        account = add_card(seed_user) if on_a_card else seed_user["account"]
        envelope = a_plan(seed_user, "Groceries", "200.00", is_envelope=True)
        ref = bought(
            envelope, Decimal("40.25"), day_of(seed_user, 2),
            account=account, bank_day=day_of(seed_user, 3),
        ).ref
        balance = an_assertion(seed_user, observed_on=day_of(seed_user, 5), account=account)

        _change(ref, reconciled_by_id=balance.id)

        assert event(ref).side == Side(
            account.id, balance.id, BankDay(day_of(seed_user, 3), HowKnown.OWNER),
        )

    def test_a_payment_on_a_card_dated_beside_a_balance(self, app, seed_user):
        """On a card the balance is how its day is known: its tick stores the two together."""
        del app
        card = add_card(seed_user)
        bill = a_plan(seed_user, "Electric", "120.00", account=card)
        ref = _events.paid(bill, on=day_of(seed_user, 1)).ref
        balance = an_assertion(seed_user, observed_on=day_of(seed_user, 5), account=card)

        _change(ref, reconciled_by_id=balance.id)

        assert event(ref).side == Side(
            card.id, balance.id, BankDay(day_of(seed_user, 1), HowKnown.BALANCE),
        )

    def test_a_payment_the_owner_dated_beside_a_balance(self, app, seed_user):
        """Off a card its one day is still the day it happened, and not the bank's."""
        del app
        ref = event_of(_bill(seed_user)).ref
        balance = an_assertion(seed_user, observed_on=day_of(seed_user, 5))

        _change(ref, reconciled_by_id=balance.id)

        assert event(ref).happened_on == day_of(seed_user, 1)
        with pytest.raises(WrongDay, match="ask happened_on"):
            _ = event(ref).side.bank_day


class TestAPayment:
    """A payment has one stored day, and what made it says which of the two it is."""

    def test_every_fact_of_it_is_read(self, app, seed_user):
        """Paid on day 1 with no figure typed: the plan's figure, on the day it happened."""
        del app
        bill = _bill(seed_user)
        paid = event_of(bill)
        [stored_id] = db.session.execute(
            text("SELECT id FROM budget.transaction_entries"),
        ).scalars()

        assert paid.record == Record(
            ref=stored_id, version=1,
            owner_id=seed_user["user"].id, recorded_by_id=seed_user["user"].id,
        )
        assert (paid.kind, paid.description) == (Kind.PAYMENT, "Electric")
        assert paid.shares == (Share(Plan(bill.id), Decimal("120.00"), WhoSaid.PLAN),)
        assert (paid.side.account_id, paid.side.in_balance_id) == (seed_user["account"].id, None)
        assert paid.happened_on == day_of(seed_user, 1)

    def test_a_day_the_owner_gave_is_not_the_banks(self, app, seed_user):
        """After Paid the bank has said nothing, so asking for its day fails by name."""
        del app
        paid = event_of(_bill(seed_user))

        with pytest.raises(WrongDay, match="ask happened_on"):
            _ = paid.side.bank_day

    @pytest.mark.parametrize("member, known", [
        (SettledDayBasisEnum.OBSERVED, HowKnown.BANK),
        (SettledDayBasisEnum.ASSERTED, HowKnown.BALANCE),
    ])
    def test_a_day_the_bank_gave_is_not_the_day_it_happened(self, app, seed_user, member, known):
        """The bank's day was written over the owner's, so asking for that one fails by name."""
        del app
        bill = _bill(seed_user)
        _change(
            event_of(bill).ref, settled_on=day_of(seed_user, 4), purchased_on=day_of(seed_user, 4),
            settled_day_basis_id=_basis(member),
        )

        paid = event_of(bill)
        assert paid.side.bank_day == BankDay(day_of(seed_user, 4), known)
        with pytest.raises(WrongDay, match="ask the side's bank_day"):
            _ = paid.happened_on

    def test_its_two_stored_days_must_agree(self, app, seed_user):
        """The app writes one day twice, so a copy left behind fails whoever reads it."""
        del app
        bill = _bill(seed_user)
        _change(event_of(bill).ref, settled_on=day_of(seed_user, 4))

        with pytest.raises(AssertionError, match="stores two days"):
            event_of(bill)

    def test_a_payment_is_told_from_a_purchase(self, app, seed_user):
        """The mark alone moves an event from one list to the other."""
        del app
        bill = _bill(seed_user)
        ref = event_of(bill).ref
        assert (payment_of(bill).ref, purchases_of(bill)) == (ref, ())

        _change(ref, covers_settlement=False)

        assert payment_of(bill) is None
        assert [one.ref for one in purchases_of(bill)] == [ref]


class TestATransfer:
    """A transfer is one event with two sides, and its amount is the transfer's own."""

    def test_paid_with_no_evidence_it_happened_that_day(self, app, seed_user):
        """The whole event, both sides worked out from the day Paid was pressed."""
        del app
        transfer = _transfer(seed_user)

        worked_out = BankDay(day_of(seed_user, 2), HowKnown.WORKED_OUT)
        assert events_of(transfer) == (Event(
            record=Record(
                ref=None, version=None,
                owner_id=seed_user["user"].id, recorded_by_id=seed_user["user"].id,
            ),
            kind=Kind.TRANSFER, description="Transfer to Savings",
            sides=(
                Side(seed_user["account"].id, None, worked_out),
                Side(transfer.to_account_id, None, worked_out),
            ),
            shares=(
                Share(Plan(transfer.id, is_transfer=True), Decimal("500.00"), WhoSaid.PLAN),
            ),
            held_happened_on=day_of(seed_user, 2),
        ),)
        with pytest.raises(AssertionError, match="has no one side"):
            _ = event_of(transfer).side

    @pytest.mark.parametrize("fact", ["description", "recorded_by", "neither, only the order"])
    def test_a_change_to_the_side_it_left_by_changes_that_fact_alone(
        self, app, seed_user, seed_second_user, fact,
    ):
        """What both sides store is read off the one the money left, whichever was saved first."""
        del app
        transfer = _transfer(seed_user)
        before, other_user = event_of(transfer), seed_second_user["user"].id
        columns, after = {
            "description": ({"description": "Sweep"}, replace(before, description="Sweep")),
            "recorded_by": (
                {"user_id": other_user},
                replace(before, record=replace(before.record, recorded_by_id=other_user)),
            ),
            "neither, only the order": ({"id": 2_000_000_000}, before),
        }[fact]

        _change(transfer.id, by="expense_transfer_id", **columns)

        assert event_of(transfer) == after

    def test_each_side_reads_its_own_day(self, app, seed_user):
        """One side the bank showed on day 6: the other, which nobody gave a day, moved then
        too, and the day it happened is no longer held."""
        del app
        transfer = _transfer(seed_user)
        _change(
            transfer.id, by="income_transfer_id", settled_on=day_of(seed_user, 6),
            purchased_on=day_of(seed_user, 6), settled_day_basis_id=_basis(
                SettledDayBasisEnum.OBSERVED,
            ),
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

    def test_two_bank_lines_on_one_day_do_not_say_when_it_happened(self, app, seed_user):
        """The sides agree on day 6 because both banks showed it then, which is still the
        banks' day and not the day the owner moved the money."""
        del app
        transfer = _transfer(seed_user)
        for link in ("expense_transfer_id", "income_transfer_id"):
            _change(
                transfer.id, by=link, settled_on=day_of(seed_user, 6),
                purchased_on=day_of(seed_user, 6), settled_day_basis_id=_basis(
                    SettledDayBasisEnum.OBSERVED,
                ),
            )

        moved = event_of(transfer)
        assert [side.bank_day for side in moved.sides] == [
            BankDay(day_of(seed_user, 6), HowKnown.BANK),
        ] * 2
        with pytest.raises(WrongDay, match="ask the side's bank_day"):
            _ = moved.happened_on

    def test_one_with_a_side_missing_is_refused(self, app, seed_user):
        """Money that arrived from nowhere is a broken row, not an event."""
        del app
        transfer = _transfer(seed_user)
        _delete(transfer.id, by="expense_transfer_id")

        with pytest.raises(AssertionError, match="not one on each account"):
            event_of(transfer)

    def test_the_amount_is_the_transfers(self, app, seed_user):
        """The figure is read off the transfer, where the owner's correction is stored."""
        del app
        transfer = _transfer(seed_user, settled_amount=Decimal("480.15"))

        assert share_for(event_of(transfer), transfer) == Share(
            Plan(transfer.id, is_transfer=True), Decimal("480.15"), WhoSaid.OWNER,
        )

    @pytest.mark.parametrize("which", [0, 1], ids=["the side it left", "the side it reached"])
    def test_a_balance_the_money_was_not_in_is_one_sides(self, app, seed_user, which):
        """What checking's balance had not let go of is on that side's record, and what the
        balance of the other account had not received is on the transfer: each moves its own
        side alone, to that balance's day, before which the money had not moved there."""
        del app
        transfer = _transfer(seed_user)
        account = (transfer.from_account, transfer.to_account)[which]
        balance = an_assertion(seed_user, observed_on=day_of(seed_user, 5), account=account)
        before = event_of(transfer)
        assert [side.after_balance_id for side in before.sides] == [None, None]

        if which == 0:
            _change(transfer.id, by="expense_transfer_id", after_balance_id=balance.id)
        else:
            db.session.execute(
                text("UPDATE budget.transfers SET after_balance_id = :balance WHERE id = :id"),
                {"balance": balance.id, "id": transfer.id},
            )

        sides = list(before.sides)
        sides[which] = replace(
            sides[which], after_balance_id=balance.id,
            held_bank_day=BankDay(day_of(seed_user, 5), HowKnown.WORKED_OUT),
        )
        assert event_of(transfer) == replace(
            before, sides=tuple(sides), held_happened_on=sides[0].held_bank_day.day,
        )

    def test_a_transfer_not_paid_has_no_event(self, app, seed_user):
        """A plan alone moves nothing, and asking for its one event says so."""
        del app
        transfer = create_transfer(
            seed_user, seed_user["account"], savings_of(seed_user), seed_user["bootstrap_period"],
        )
        db.session.commit()

        assert not events_of(transfer)
        with pytest.raises(AssertionError, match="expected one event"):
            event_of(transfer)

    def test_a_side_is_not_an_event(self, app, seed_user):
        """Naming one side's stored row as an event fails and says what to ask, and so does
        the name a transfer does not have."""
        del app
        moved = event_of(_transfer(seed_user))
        side_id = db.session.execute(
            text("SELECT min(id) FROM budget.transaction_entries"),
        ).scalar_one()

        with pytest.raises(AssertionError, match="one side of a transfer"):
            event(side_id)
        with pytest.raises(AssertionError, match="a transfer has no ref"):
            event(moved.ref)

    @pytest.mark.parametrize("read", [payment_of, purchases_of])
    def test_it_holds_no_purchase_and_no_payment(self, app, seed_user, read):
        """Asked for either, a transfer that moved $500.00 does not answer that nothing did."""
        del app
        transfer = _transfer(seed_user)

        for plan in (transfer, Plan(transfer.id, is_transfer=True)):
            with pytest.raises(AssertionError, match="read it with event_of"):
                read(plan)


def test_a_plan_that_is_not_saved_is_refused(app):
    """It has no id, and no id is every other plan's."""
    del app
    with pytest.raises(AssertionError, match="is not saved"):
        events_of(Transaction())


class TestThePlansLoadedList:
    """A plan whose loaded movements are stale fails the check that reads it."""

    @pytest.mark.parametrize("act", ["written", "deleted", "changed"])
    def test_a_stale_list_is_refused(self, app, seed_user, act):
        """The list was loaded, and then a movement came, went or changed behind it."""
        del app
        envelope = _purchase(seed_user)
        ref = event_of(envelope).ref
        assert len(envelope.entries) == 1
        assert len(events_of(envelope)) == 1, "a list that agrees passes"

        if act == "written":
            db.session.add(TransactionEntry(
                transaction_id=envelope.id, account_id=envelope.account_id,
                owner_id=envelope.user_id, user_id=envelope.user_id,
                amount=Decimal("3.00"), description="Aldi", purchased_on=day_of(seed_user, 2),
                figure_source_id=envelope.entries[0].figure_source_id,
            ))
            db.session.flush()
        elif act == "deleted":
            _delete(ref)
        else:
            _change(ref, amount=Decimal("99.99"))

        with pytest.raises(AssertionError, match="list stale"):
            events_of(envelope)
        assert [one.amount for one in events_of(Plan(envelope.id))] == {
            "written": [Decimal("40.25"), Decimal("3.00")], "deleted": [],
            "changed": [Decimal("99.99")],
        }[act], "by id there is no list to compare, and the stored rows answer"

    @pytest.mark.parametrize("loaded, link", [
        ("expense_movements", "expense_transfer_id"), ("income_movements", "income_transfer_id"),
    ])
    @pytest.mark.parametrize("act", [_delete, _change])
    def test_either_side_of_a_transfer_is_compared(self, app, seed_user, loaded, link, act):
        """With one side's list loaded, that side is held to what is stored."""
        del app
        transfer = _transfer(seed_user)
        assert len(getattr(transfer, loaded)) == 1
        assert event_of(transfer).amount == Decimal("500.00"), "a list that agrees passes"

        act(transfer.id, by=link, **({} if act is _delete else {"description": "Sweep"}))

        with pytest.raises(AssertionError, match="list stale"):
            events_of(transfer)

    def test_a_plan_no_session_holds_is_not_compared(self, app, seed_user):
        """Its list is what it was when it was let go."""
        del app
        envelope = _purchase(seed_user)
        assert len(envelope.entries) == 1
        db.session.expunge(envelope)
        _delete(event_of(Plan(envelope.id)).ref)

        assert not events_of(envelope)

    def test_the_purchase_door_leaves_the_list_fresh(self, app, seed_user):
        """A purchase recorded through the app's door is on the row's list at once.

        ``create_entry`` expires the list for this; without that line the row is read
        without its new purchase for the rest of the request.
        """
        del app
        envelope = _purchase(seed_user)
        assert len(envelope.entries) == 1

        create_entry(envelope.id, seed_user["user"].id, EntryDetails(
            figure=typed(Decimal("8.40")), description="Aldi", purchased_on=day_of(seed_user, 2),
        ))

        assert [one.amount for one in purchases_of(envelope)] == [
            Decimal("40.25"), Decimal("8.40"),
        ]

    def test_the_tick_leaves_the_list_fresh(self, app, seed_user):
        """A loaded purchase says it was in the balance as soon as it is ticked.

        Written behind the session's back, the row would say for the rest of the request that
        the bank has not taken it.
        """
        del app
        envelope = a_plan(seed_user, "Groceries", "200.00", is_envelope=True)
        purchase = bought(envelope, Decimal("40.25"), day_of(seed_user, 2))
        balance = an_assertion(seed_user, observed_on=day_of(seed_user, 5))
        assert [entry.settled_on for entry in envelope.entries] == [None]

        in_balance(balance, purchase)

        assert event_of(envelope).side.in_balance_id == balance.id

    def test_a_movement_staged_on_the_list_agrees_with_it(self, app, seed_user):
        """The read flushes what the session holds, so the staged one is on both sides."""
        del app
        envelope = _purchase(seed_user)
        kept = envelope.entries[0]
        envelope.entries.append(TransactionEntry(
            account_id=envelope.account_id, owner_id=envelope.user_id,
            user_id=envelope.user_id, amount=Decimal("5.00"), description="Aldi",
            purchased_on=day_of(seed_user, 2), figure_source_id=kept.figure_source_id,
        ))

        assert [one.amount for one in events_of(envelope)] == [Decimal("40.25"), Decimal("5.00")]


class TestAMatch:
    """A match names its bank lines and what they are, by the words a page uses."""

    def test_an_accepted_match_is_read_from_both_ends(self, app, seed_user):
        """The line and the payment are in it, and a line nobody matched is in none."""
        del app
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
        accept_match(a_submission(scope, lines=[line], transactions=[bill]), scope)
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

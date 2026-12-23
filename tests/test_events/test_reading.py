"""Each reading of :mod:`tests._events` follows the one stored fact it names.

Every other test of money that moved will trust these readings, so a reading that looks at
the wrong column would be wrong everywhere at once.  Each case here builds one event with a
value of its own in every column, checks the whole of what is read against literals, and then
changes ONE column by SQL and requires the reading of that fact, and no other, to change.

The days are the owner's bootstrap paycheck's first day and those after it, so nothing here
depends on the day it runs.
"""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text

from app import ref_cache
from app.enums import MovementFigureSourceEnum, SettledDayBasisEnum, TxnTypeEnum
from app.extensions import db
from app.models.transaction_entry import TransactionEntry
from app.services.entry_service import EntryDetails, create_entry
from app.services.statement_match import accept_match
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
    event,
    event_of,
    events_of,
    match_on,
    matches,
    payment_of,
    purchases_of,
    share_for,
    side_on,
)
from tests._test_helpers import (
    add_entry,
    create_account_of_type,
    create_settled_transfer,
    create_transfer,
    one_off_row_of,
    settle_cash_row,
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


def _day(seed_user, after=0):
    """The bootstrap paycheck's first day, or the day *after* that many days."""
    return seed_user["bootstrap_period"].start_date + timedelta(days=after)


def _row(seed_user, name, amount, *, is_envelope=False):
    """A planned expense on checking in the bootstrap paycheck."""
    return one_off_row_of(
        seed_user["bootstrap_period"], name=name, amount=amount,
        user_id=seed_user["user"].id, account_id=seed_user["account"].id,
        scenario_id=seed_user["scenario"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
        is_envelope=is_envelope,
    )


def _purchase(seed_user):
    """An envelope holding one $40.25 purchase, made on day 2, that the bank took on day 3."""
    envelope = _row(seed_user, "Groceries", "200.00", is_envelope=True)
    add_entry(
        db.session, seed_user, envelope, Decimal("40.25"), _day(seed_user, 2),
        settled_on=_day(seed_user, 3), description="Kroger",
    )
    db.session.commit()
    return envelope


def _bill(seed_user):
    """A $120.00 bill the owner paid on day 1."""
    bill = settle_cash_row(
        _row(seed_user, "Electric", "120.00"), settled_on=_day(seed_user, 1),
    )
    db.session.commit()
    return bill


def _savings(seed_user):
    """The owner's savings account."""
    account = create_account_of_type(seed_user, db.session, "Savings", "Savings")
    db.session.commit()
    return account


def _change(ref, **columns):
    """Change *columns* of the stored movement *ref* by SQL, behind the session's back."""
    sets = ", ".join(f"{name} = :{name}" for name in columns)
    db.session.execute(
        text(f"UPDATE budget.transaction_entries SET {sets} WHERE id = :ref"),
        {**columns, "ref": ref},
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
                BankDay(_day(seed_user, 3), HowKnown.OWNER),
            ),),
            shares=(Share(Plan(envelope.id), Decimal("40.25"), WhoSaid.OWNER),),
            held_happened_on=_day(seed_user, 2),
        ),)

    @pytest.mark.parametrize("fact", [
        "amount", "happened_on", "bank_day", "known", "said_by", "account", "balance",
        "description", "recorded_by", "version",
    ])
    def test_a_change_to_one_column_changes_that_fact_alone(
        self, app, seed_user, seed_second_user, fact,
    ):
        """Each column, changed on its own by SQL, moves its own fact and nothing else."""
        del app
        envelope = _purchase(seed_user)
        savings = _savings(seed_user)
        balance = an_assertion(seed_user, observed_on=_day(seed_user, 3))
        before = event_of(envelope)
        [side], [share] = before.sides, before.shares
        other_user = seed_second_user["user"].id
        columns, after = {
            "amount": (
                {"amount": Decimal("-7.10")},
                replace(before, shares=(replace(share, amount=Decimal("-7.10")),)),
            ),
            "happened_on": (
                {"purchased_on": _day(seed_user, 1)},
                replace(before, held_happened_on=_day(seed_user, 1)),
            ),
            "bank_day": (
                {"settled_on": _day(seed_user, 5)},
                replace(before, sides=(replace(
                    side, held_bank_day=BankDay(_day(seed_user, 5), HowKnown.OWNER),
                ),)),
            ),
            "known": (
                {"settled_day_basis_id": _basis(SettledDayBasisEnum.OBSERVED)},
                replace(before, sides=(replace(
                    side, held_bank_day=BankDay(_day(seed_user, 3), HowKnown.BANK),
                ),)),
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
            "balance": (
                {"reconciled_by_id": balance.id},
                replace(before, sides=(replace(side, in_balance_id=balance.id),)),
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

    def test_a_purchase_the_bank_has_not_taken_has_no_bank_day(self, app, seed_user):
        """No day stored reads as none, and the day it happened still answers."""
        del app
        envelope = _purchase(seed_user)
        _change(event_of(envelope).ref, settled_on=None, settled_day_basis_id=None)

        assert event_of(envelope).side.bank_day is None
        assert event_of(envelope).happened_on == _day(seed_user, 2)

    def test_a_purchase_that_is_gone_reads_as_none(self, app, seed_user):
        """An event is asked for by what a page names it by, before and after it goes."""
        del app
        ref = event_of(_purchase(seed_user)).ref
        db.session.execute(
            text("DELETE FROM budget.transaction_entries WHERE id = :ref"), {"ref": ref},
        )

        assert event(ref) is None
        assert not all_events()


class TestAPayment:
    """A payment has one stored day, and what made it says which of the two it is."""

    def test_every_fact_of_it_is_read(self, app, seed_user):
        """Paid on day 1 with no figure typed: the plan's figure, on the day it happened."""
        del app
        bill = _bill(seed_user)
        paid = event_of(bill)

        assert (paid.kind, paid.amount, paid.description) == (
            Kind.PAYMENT, Decimal("120.00"), "Electric",
        )
        assert share_for(paid, bill) == Share(Plan(bill.id), Decimal("120.00"), WhoSaid.PLAN)
        assert side_on(paid, seed_user["account"]).in_balance_id is None
        assert paid.happened_on == _day(seed_user, 1)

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
            event_of(bill).ref, settled_on=_day(seed_user, 4), purchased_on=_day(seed_user, 4),
            settled_day_basis_id=_basis(member),
        )

        paid = event_of(bill)
        assert paid.side.bank_day == BankDay(_day(seed_user, 4), known)
        with pytest.raises(WrongDay, match="ask the side's bank_day"):
            _ = paid.happened_on

    def test_a_payment_set_back_to_open_has_neither_day(self, app, seed_user):
        """The bank has not taken it, and the day it happened is not kept."""
        del app
        bill = _bill(seed_user)
        _change(event_of(bill).ref, settled_on=None, settled_day_basis_id=None)

        assert event_of(bill).side.bank_day is None
        with pytest.raises(WrongDay, match="holds no day"):
            _ = event_of(bill).happened_on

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
        """Both sides are worked out from the day Paid was pressed."""
        del app
        savings = _savings(seed_user)
        transfer = create_settled_transfer(
            seed_user, db.session, seed_user["account"], savings,
            seed_user["bootstrap_period"], amount=Decimal("500.00"),
            settled_on=_day(seed_user, 2),
        )
        db.session.commit()

        moved = event_of(transfer)
        worked_out = BankDay(_day(seed_user, 2), HowKnown.WORKED_OUT)
        assert (moved.ref, moved.kind, moved.record.version) == (None, Kind.TRANSFER, None)
        assert moved.sides == (
            Side(seed_user["account"].id, None, worked_out), Side(savings.id, None, worked_out),
        )
        assert moved.shares == (
            Share(Plan(transfer.id, is_transfer=True), Decimal("500.00"), WhoSaid.PLAN),
        )
        assert moved.happened_on == _day(seed_user, 2)

    def test_each_side_reads_its_own_day(self, app, seed_user):
        """One side the bank showed on day 6: that side alone changes, and the day it
        happened is no longer held."""
        del app
        savings = _savings(seed_user)
        transfer = create_settled_transfer(
            seed_user, db.session, seed_user["account"], savings,
            seed_user["bootstrap_period"], settled_on=_day(seed_user, 2),
        )
        db.session.commit()
        db.session.execute(
            text(
                "UPDATE budget.transaction_entries SET settled_on = :day, "
                "settled_day_basis_id = :basis WHERE income_transfer_id = :transfer"
            ),
            {
                "day": _day(seed_user, 6), "transfer": transfer.id,
                "basis": _basis(SettledDayBasisEnum.OBSERVED),
            },
        )

        moved = event_of(transfer)
        assert side_on(moved, savings).bank_day == BankDay(_day(seed_user, 6), HowKnown.BANK)
        assert side_on(moved, seed_user["account"]).bank_day == BankDay(
            _day(seed_user, 2), HowKnown.WORKED_OUT,
        )
        with pytest.raises(WrongDay, match="ask the side's bank_day"):
            _ = moved.happened_on

    def test_two_bank_lines_on_one_day_do_not_say_when_it_happened(self, app, seed_user):
        """The sides agree on day 6 because both banks showed it then, which is still the
        banks' day and not the day the owner moved the money."""
        del app
        transfer = create_settled_transfer(
            seed_user, db.session, seed_user["account"], _savings(seed_user),
            seed_user["bootstrap_period"], settled_on=_day(seed_user, 2),
        )
        db.session.commit()
        db.session.execute(
            text(
                "UPDATE budget.transaction_entries SET settled_on = :day, "
                "settled_day_basis_id = :basis"
            ),
            {"day": _day(seed_user, 6), "basis": _basis(SettledDayBasisEnum.OBSERVED)},
        )

        moved = event_of(transfer)
        assert [side.bank_day for side in moved.sides] == [
            BankDay(_day(seed_user, 6), HowKnown.BANK),
        ] * 2
        with pytest.raises(WrongDay, match="ask the side's bank_day"):
            _ = moved.happened_on

    def test_the_amount_is_the_transfers(self, app, seed_user):
        """The figure is read off the transfer, where the owner's correction is stored."""
        del app
        savings = _savings(seed_user)
        transfer = create_settled_transfer(
            seed_user, db.session, seed_user["account"], savings,
            seed_user["bootstrap_period"], amount=Decimal("500.00"),
            settled_amount=Decimal("480.15"), settled_on=_day(seed_user, 2),
        )
        db.session.commit()

        assert share_for(event_of(transfer), transfer) == Share(
            Plan(transfer.id, is_transfer=True), Decimal("480.15"), WhoSaid.OWNER,
        )

    def test_a_transfer_not_paid_has_no_event(self, app, seed_user):
        """A plan alone moves nothing, and asking for its one event says so."""
        del app
        transfer = create_transfer(
            seed_user, seed_user["account"], _savings(seed_user), seed_user["bootstrap_period"],
        )
        db.session.commit()

        assert not events_of(transfer)
        with pytest.raises(AssertionError, match="expected one event"):
            event_of(transfer)

    def test_a_side_is_not_an_event(self, app, seed_user):
        """Naming one side's stored row as an event fails and says what to ask."""
        del app
        create_settled_transfer(
            seed_user, db.session, seed_user["account"], _savings(seed_user),
            seed_user["bootstrap_period"], settled_on=_day(seed_user, 2),
        )
        db.session.commit()
        side_id = db.session.execute(
            text("SELECT min(id) FROM budget.transaction_entries"),
        ).scalar_one()

        with pytest.raises(AssertionError, match="one side of a transfer"):
            event(side_id)


class TestThePlansLoadedList:
    """A plan whose loaded movements are stale fails the check that reads it."""

    @pytest.mark.parametrize("act", ["written", "deleted"])
    def test_a_stale_list_is_refused(self, app, seed_user, act):
        """The list was loaded, and then a movement came or went behind it."""
        del app
        envelope = _purchase(seed_user)
        ref = event_of(envelope).ref
        assert len(envelope.entries) == 1
        assert len(events_of(envelope)) == 1, "a list that agrees passes"

        if act == "written":
            add_entry(db.session, seed_user, envelope, Decimal("3.00"), _day(seed_user, 2))
        else:
            db.session.execute(
                text("DELETE FROM budget.transaction_entries WHERE id = :ref"), {"ref": ref},
            )

        with pytest.raises(AssertionError, match="left the plan's list stale"):
            events_of(envelope)
        assert len(events_of(Plan(envelope.id))) == (2 if act == "written" else 0), (
            "by id there is no list to compare, and the stored rows answer"
        )

    def test_the_purchase_door_leaves_the_list_fresh(self, app, seed_user):
        """A purchase recorded through the app's door is on the row's list at once.

        ``create_entry`` expires the list for this; without that line the row is read
        without its new purchase for the rest of the request.
        """
        del app
        envelope = _purchase(seed_user)
        assert len(envelope.entries) == 1

        create_entry(envelope.id, seed_user["user"].id, EntryDetails(
            figure=typed(Decimal("8.40")), description="Aldi", purchased_on=_day(seed_user, 2),
        ))

        assert [one.amount for one in purchases_of(envelope)] == [
            Decimal("40.25"), Decimal("8.40"),
        ]

    def test_a_movement_staged_on_the_list_agrees_with_it(self, app, seed_user):
        """The read flushes what the session holds, so the staged one is on both sides."""
        del app
        envelope = _purchase(seed_user)
        kept = envelope.entries[0]
        envelope.entries.append(TransactionEntry(
            account_id=envelope.account_id, owner_id=envelope.user_id,
            user_id=envelope.user_id, amount=Decimal("5.00"), description="Aldi",
            purchased_on=_day(seed_user, 2), figure_source_id=kept.figure_source_id,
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
            seed_user, statement, amount="-120.00", posted_on=_day(seed_user, 2),
            description="ELECTRIC CO",
        )
        alone = a_bank_line(
            seed_user, statement, amount="-9.99", posted_on=_day(seed_user, 2),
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
        assert event_of(bill).side.bank_day == BankDay(_day(seed_user, 2), HowKnown.BANK)

"""A matched record's day and amount are its bank line's, whatever the record stores (step#7250).

A record stores what was put down, which a match leaves as it is (step#7252:
:class:`TestWhatWasPutDownStands`).  Every other case here moves what is stored well away from
the line (``spoil_what_is_stored``: nine days and $1,000.00 further) and requires every reader to
answer the line's, so a reader of the stored copy fails.  Once the match is undone, what is
stored is what is read.

Everything is recorded on day 0 and its line posts on day 2.  Each kind of record moves its own
figure, so a sum with one sign wrong cannot come out right:

* **Water**, a bill, $25.00 out; **Paycheck**, $500.00 in;
* under **Groceries**, a $40.00 purchase, out, and a $30.00 refund, in;
* a $50.00 transfer to Savings, out, and a $20.00 one from Savings, in.

Together, on one line of checking's: 500.00 + 30.00 + 20.00 - 25.00 - 40.00 - 50.00 = $435.00.
"""

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services import entry_service, money_writer, status_seam
from app.services.balance_at import BalanceContext
from app.services.money_moved import (
    holds_money,
    moved_on,
    on_its_way,
    payment_of,
    purchases_of,
    spent_on,
)
from app.services.statement_match import ReviewScope, accept_match
from app.services.transfer_legs import leg_of
from tests import _events as events
from tests._empty import EMPTY_LIST
from tests._events import BankDay, HowKnown
from tests._ledger_rows import a_transaction
from tests._match_submission import a_submission
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    an_entered_day,
    append_balance_assertion,
    capture_sql_statements,
    create_account_of_type,
    create_settled_transfer,
    spoil_what_is_stored,
    typed,
)


def _day(seed_user, after=0):
    """Day *after*: that many days from the first of the owner's bootstrap paycheck."""
    return seed_user["bootstrap_period"].start_date + timedelta(days=after)


class _Books:
    """Checking and Savings, and one record of any kind the docstring names, made as asked."""

    def __init__(self, seed_user):
        """Open Savings; Groceries is an envelope on checking."""
        self.seed_user = seed_user
        self.checking = seed_user["account"]
        self.savings = create_account_of_type(seed_user, db.session, "Savings", "Savings")
        self.groceries = self._plan("Groceries", "200.00", is_envelope=True)

    def _plan(self, name, amount, **said):
        """An open plan of day 0's paycheck, on checking unless *said* otherwise."""
        return a_transaction(self.seed_user, name=name, amount=amount, template=False, **said)

    def make(self, kind):
        """Record one of *kind* on day 0; return ``(what a match names, its id on checking)``."""
        return {
            "bill": self._bill, "paycheck": self._paycheck, "purchase": self._purchase,
            "refund": self._refund, "sent": self._sent, "received": self._received,
        }[kind]()

    def _bill(self):
        """Water."""
        return self._paid(self._plan("Water", "25.00"))

    def _paycheck(self):
        """The paycheck."""
        return self._paid(self._plan("Paycheck", "500.00", income=True))

    def _paid(self, plan):
        """Press Paid or Received on *plan* for day 0."""
        payment = events.paid(plan, on=_day(self.seed_user))
        return payment, payment.ref

    def _purchase(self, amount="40.00"):
        """The purchase, or one of another *amount*."""
        day = _day(self.seed_user)
        purchase = events.bought(self.groceries, Decimal(amount), day, bank_day=day)
        return purchase, purchase.ref

    def _refund(self):
        """The refund."""
        return self._purchase("-30.00")

    def _sent(self):
        """The transfer to Savings."""
        return self.moved(self.checking, self.savings, "50.00")

    def _received(self):
        """The transfer from Savings."""
        return self.moved(self.savings, self.checking, "20.00")

    def gift(self):
        """A $30.00 gift received in Savings on day 0; return its payment."""
        return self._paid(self._plan("Gift", "30.00", income=True, account=self.savings))[0]

    def moved(self, paying, receiving, amount):
        """Record a transfer of *amount* on day 0; return it and its id on checking."""
        transfer = create_settled_transfer(
            self.seed_user, paying, receiving, self.seed_user["bootstrap_period"],
            amount=Decimal(amount), settled_on=_day(self.seed_user),
        )
        return transfer, self.record_of(transfer, self.checking)

    @staticmethod
    def record_of(transfer, account):
        """The id of *transfer*'s record on *account*."""
        return payment_of(leg_of(transfer, account.id)).side.id

    def match(self, account, amount, *what, after=2, difference=None):
        """Match *what* to a line of *account*'s for *amount*, posted *after* days from day 0.

        *difference* is what the line says more than *what* comes to, where that is agreed.
        """
        line = a_bank_line(
            self.seed_user, an_import(self.seed_user, account), amount=amount,
            posted_on=_day(self.seed_user, after),
        )
        events.matched(line, *what, difference=difference)
        db.session.commit()
        return line

    def read(self, account):
        """What the balance of *account* counts: ``{record id: (how much, the bank's day)}``."""
        return {
            share.side.id: (share.amount, share.side.bank_day.civil)
            for share in moved_on(account.id, self.seed_user["scenario"].id)
        }


@pytest.fixture(name="books")
def _books(seed_user) -> _Books:
    """The module docstring's accounts."""
    return _Books(seed_user)


def _record_of(what):
    """*what* as it is recorded now: a purchase by itself, else the one event of its plan."""
    if isinstance(what, events.Event) and what.kind is events.Kind.PURCHASE:
        return events.event(what.ref)
    return events.event_of(_plan_of(what))


def _noon(seed_user, after):
    """Noon of day *after*, New York time."""
    return datetime.combine(_day(seed_user, after), time(17), tzinfo=UTC)


def _plan_of(what):
    """The plan *what* was for: the transfer itself, or the row of a payment or purchase."""
    if isinstance(what, Transfer):
        return what
    return db.session.get(Transaction, what.shares[0].plan.id)


#: The statements :func:`moved_on` makes of an account holding purchases and transfers: one for
#: the plan rows' records, one for the transfers' sides.
_READS = 2

#: What each kind moves on checking.
_CASH = {
    "bill": Decimal("-25.00"),
    "paycheck": Decimal("500.00"),
    "purchase": Decimal("-40.00"),
    "refund": Decimal("30.00"),
    "sent": Decimal("-50.00"),
    "received": Decimal("20.00"),
}

#: What is spent on each kind's plan, in the plan's own direction.
_SPENT = {
    "bill": Decimal("25.00"),
    "paycheck": Decimal("500.00"),
    "purchase": Decimal("40.00"),
    "refund": Decimal("-30.00"),
    "sent": Decimal("50.00"),
    "received": Decimal("20.00"),
}


class TestAlone:
    """One record on its line is the whole of it."""

    @pytest.mark.parametrize("kind", _CASH)
    def test_it_is_the_lines_amount_on_the_lines_day(self, books, seed_user, kind):
        """In what the balance counts, and in what was spent on its plan."""
        what, record = books.make(kind)
        books.match(books.checking, str(_CASH[kind]), what)
        spoil_what_is_stored([record])

        assert books.read(books.checking) == {record: (_CASH[kind], _day(seed_user, 2))}
        assert spent_on(_plan_of(what)) == _SPENT[kind]

    def test_a_transfers_other_side_moved_the_same(self, books, seed_user):
        """Checking's line says how much on both accounts.

        Savings has no evidence of its own, so its day is the one checking's line gave it as
        the match was made, and no line of its own is read for it.
        """
        transfer, record = books.make("sent")
        books.match(books.checking, "-50.00", transfer)
        spoil_what_is_stored([record])

        assert books.read(books.checking) == {
            record: (Decimal("-50.00"), _day(seed_user, 2)),
        }
        assert books.read(books.savings) == {
            books.record_of(transfer, books.savings): (Decimal("50.00"), _day(seed_user, 2)),
        }

    def test_a_line_says_a_purchase_reached_the_bank_where_nothing_else_does(
        self, books, seed_user,
    ):
        """Its own day taken away, the balance counts it still and it is not on its way."""
        purchase, record = books.make("purchase")
        books.match(books.checking, "-40.00", purchase)
        spoil_what_is_stored([record], day=None)

        assert books.read(books.checking) == {
            record: (Decimal("-40.00"), _day(seed_user, 2)),
        }
        assert on_its_way(books.checking.id, seed_user["scenario"].id) == EMPTY_LIST

    def test_of_two_lines_it_is_both_amounts_on_the_later_day(self, books, seed_user):
        """$25.00 taken on day 2 and $15.00 on day 5: a $40.00 purchase, gone by day 5."""
        purchase, record = books.make("purchase")
        held = an_import(seed_user, books.checking)
        scope = ReviewScope.build(
            BalanceContext.build(seed_user["user"].id), books.checking.id,
        )
        accept_match(a_submission(scope, entries=[purchase], lines=[
            a_bank_line(seed_user, held, amount=amount, posted_on=_day(seed_user, after))
            for amount, after in (("-25.00", 2), ("-15.00", 5))
        ]), scope)
        db.session.commit()
        spoil_what_is_stored([record])

        assert books.read(books.checking) == {
            record: (Decimal("-40.00"), _day(seed_user, 5)),
        }

    def test_a_query_of_transfers_reads_the_line_too(self, books):
        """$0.00 stored, $50.00 on the line: money moved for it."""
        transfer, record = books.make("sent")
        books.match(books.checking, "-50.00", transfer)
        spoil_what_is_stored([record], amount=-50)

        assert [
            one.id for one in db.session.query(Transfer).filter(holds_money(Transfer))
        ] == [transfer.id]


class TestTheDayItWasBought:
    """His own day, unless the bank took the money before it (step#7252).

    Each purchase is matched and then made to store day 4 as the day he bought it.
    """

    def _bought(self, books, *posted_and_stated):
        """Match the $40.00 purchase to lines, each ``(day posted, day stated or None)``."""
        seed_user, last = books.seed_user, len(posted_and_stated) - 1
        purchase = events.bought(books.groceries, Decimal("40.00"), _day(seed_user))
        held = an_import(seed_user, books.checking)
        scope = ReviewScope.build(
            BalanceContext.build(seed_user["user"].id), books.checking.id,
        )
        accept_match(a_submission(scope, entries=[purchase], lines=[
            a_bank_line(
                seed_user, held, amount="-1.00" if at < last else f"-{40 - last}.00",
                posted_on=_day(seed_user, posted),
                transaction_on=None if stated is None else _day(seed_user, stated),
            )
            for at, (posted, stated) in enumerate(posted_and_stated)
        ]), scope)
        spoil_what_is_stored([purchase.ref], day=None, bought=_day(seed_user, 4))
        db.session.commit()

    @pytest.mark.parametrize("lines, bought", [
        pytest.param([(6, 5)], 4, id="posted after it: his own, whatever day the line states"),
        pytest.param([(4, 1)], 4, id="posted on it: his own"),
        pytest.param([(3, 1)], 1, id="posted before it: the day the line states"),
        pytest.param([(3, None)], 3, id="posted before it, no day stated: the day it posted"),
        pytest.param([(3, 9)], 3, id="a day stated after the posting is not believed"),
        pytest.param([(3, 2), (6, 5)], 2, id="two lines, his day between: the first refutes it"),
        pytest.param([(5, 3), (6, 1)], 4, id="two lines, both after it: his own"),
    ])
    def test_the_bank_answers_only_where_it_refutes_his(self, books, seed_user, lines, bought):
        """What every reader of the purchase is told."""
        self._bought(books, *lines)

        (share,) = purchases_of(books.groceries)

        assert share.happened.day == _day(seed_user, bought)

    def test_a_list_is_by_the_day_shown(self, books, seed_user):
        """Bought day 4 by his word and day 1 by the bank's: listed before one of day 2."""
        milk = events.bought(books.groceries, Decimal("3.00"), _day(seed_user, 2))
        db.session.commit()
        self._bought(books, (3, 1))

        listed = [share.side.id for share in purchases_of(books.groceries)]

        assert listed[-1] == milk.ref and len(listed) == 2


class TestNotYetOutOfABalance:
    """What he said of checking's balance stands, and a line dated before it answers (step#7252).

    $50.00 sent to Savings, and checking's balance typed for day 4.  He says the $50.00 had not
    left it yet.
    """

    @pytest.mark.parametrize("posted, stands", [
        pytest.param(3, False, id="taken the day before: it was out of that balance"),
        pytest.param(4, True, id="taken that day: the line does not say the hour"),
        pytest.param(5, True, id="taken the day after: it was in it still"),
    ])
    def test_the_line_answers_while_it_is_matched(self, books, seed_user, posted, stands):
        """And what he said is there again once the match is undone."""
        transfer, record = books.make("sent")
        line = books.match(books.checking, "-50.00", transfer, after=posted)
        typed_for = append_balance_assertion(
            db.session, books.checking, "1000.00",
            _noon(seed_user, 4),
        ).id
        money_writer.not_in_balance(record, typed_for)
        db.session.commit()

        assert self._said_of(transfer, books) == (typed_for if stands else None)

        events.unmatched(events.match_on(line.id))

        assert self._said_of(transfer, books) == typed_for

    @staticmethod
    def _said_of(transfer, books):
        """The balance *transfer*'s money is said to have been in still, as readers ask it."""
        return payment_of(leg_of(transfer, books.checking.id)).side.after_balance_id


class TestAmongOthers:
    """On a line several records share, one is what the others leave of it."""

    @pytest.mark.parametrize("last", _CASH)
    def test_each_kind_takes_what_the_other_five_leave(self, books, seed_user, last):
        """All six on one $435.00 line, each kind recorded last in its turn.

        The newest takes the rest where nothing differs, so this grades every kind as the one
        worked out and as one of those taken away from the line.
        """
        made = {
            kind: books.make(kind) for kind in [*(one for one in _CASH if one != last), last]
        }
        books.match(books.checking, "435.00", *(what for what, _ in made.values()))
        records = {kind: record for kind, (_, record) in made.items()}
        assert max(records.values()) == records[last]
        spoil_what_is_stored([records[last]])
        spoil_what_is_stored([records[one] for one in _CASH if one != last], amount=0)

        assert books.read(books.checking) == {
            records[kind]: (cash, _day(seed_user, 2)) for kind, cash in _CASH.items()
        }

    def test_a_transfer_among_them_moved_what_its_other_line_says(self, books, seed_user):
        """Checking's line says $50.00 left, so Savings' $80.00 line leaves the gift $30.00.

        Read off what the transfer stores, the gift would be 80.00 - 1050.00.
        """
        transfer, sent = books.make("sent")
        books.match(books.checking, "-50.00", transfer)
        gift = books.gift()
        books.match(books.savings, "80.00", transfer, gift, after=3)
        spoil_what_is_stored([sent, gift.ref])

        assert books.read(books.savings) == {
            books.record_of(transfer, books.savings): (Decimal("50.00"), _day(seed_user, 3)),
            gift.ref: (Decimal("30.00"), _day(seed_user, 3)),
        }

    def test_a_transfer_sharing_both_its_lines_moved_what_it_stores(self, books, seed_user):
        """Water shares Checking's $75.00 with a $50.00 transfer, the gift Savings' $80.00.

        Neither line says how much the transfer was, so what it stores does: 75.00 - 50.00 =
        $25.00 of water, and 80.00 - 50.00 = $30.00 of gift.
        """
        transfer, sent = books.make("sent")
        water, paid = books.make("bill")
        gift = books.gift()
        books.match(books.checking, "-75.00", transfer, water)
        books.match(books.savings, "80.00", transfer, gift, after=3)
        spoil_what_is_stored([paid, gift.ref])

        assert books.read(books.checking) == {
            sent: (Decimal("-50.00"), _day(seed_user, 2)),
            paid: (Decimal("-25.00"), _day(seed_user, 2)),
        }
        assert books.read(books.savings) == {
            books.record_of(transfer, books.savings): (Decimal("50.00"), _day(seed_user, 3)),
            gift.ref: (Decimal("30.00"), _day(seed_user, 3)),
        }


class TestWhatADoorComparesWith:
    """A save is compared with what the pages show, which is the line's word."""

    def test_the_writer_takes_what_the_page_shows_as_no_change(self, books, seed_user):
        """$40.00 on day 2, said again by a save: neither is refused as another than the bank's."""
        purchase, record = books.make("purchase")
        books.match(books.checking, "-40.00", purchase)
        spoil_what_is_stored([record])

        money_writer.edit(record, figure=typed(Decimal("40.00")))
        money_writer.state_bank_day({record: an_entered_day(_day(seed_user, 2))})

        assert books.read(books.checking) == {
            record: (Decimal("-40.00"), _day(seed_user, 2)),
        }

    @pytest.mark.parametrize("kind", ["bill", "sent"])
    def test_a_plans_record_is_the_lines_amount(self, books, kind):
        """What a move of the payment to another account writes again is what moved."""
        what, record = books.make(kind)
        books.match(books.checking, str(_CASH[kind]), what)
        spoil_what_is_stored([record])

        assert status_seam.recorded_settlement(_plan_of(what)).amount == _SPENT[kind]


class TestWhatWasPutDownStands:
    """A match, and a save while it stands, store nothing of the bank's over what was put down.

    What is stored shows again once the match is undone, so each case undoes it and asks for
    the whole of the record as it was: the days, the amount and who said each, the balance it
    is ticked in, and its version.
    """

    @pytest.mark.parametrize("kind", _CASH)
    def test_undone_it_is_as_it_was(self, books, seed_user, kind):
        """A line $1.50 out of each record's own figure, two days later: read, then gone."""
        what, record = books.make(kind)
        plan = _plan_of(what)
        before, version = _record_of(what), plan.version_id
        says = _CASH[kind] - Decimal("1.50")

        line = books.match(
            books.checking, str(says), what, difference=Decimal("-1.50"),
        )

        assert books.read(books.checking) == {record: (says, _day(seed_user, 2))}
        assert _record_of(what) != before

        events.unmatched(events.match_on(line.id))
        db.session.commit()

        assert (_record_of(what), plan.version_id) == (before, version)

    @pytest.mark.parametrize("bought, posted, line_on", [
        pytest.param(4, None, 2, id="bought after the line, and never seen by the bank"),
        pytest.param(4, 5, 2, id="bought after the line, and posted on a day he typed"),
        pytest.param(1, None, 2, id="never seen by the bank"),
        pytest.param(0, 1, 2, id="posted on a day he typed"),
    ])
    def test_a_purchases_own_days_come_back(self, books, seed_user, bought, posted, line_on):
        """The day he bought it, and the day he said it posted or that he said none."""
        purchase = events.bought(
            books.groceries, Decimal("40.00"), _day(seed_user, bought),
            bank_day=None if posted is None else _day(seed_user, posted),
        )
        line = books.match(books.checking, "-40.00", purchase, after=line_on)
        matched = events.event(purchase.ref)
        assert matched.side.bank_day.day == _day(seed_user, line_on)
        assert matched.happened_on == _day(seed_user, min(bought, line_on))

        events.unmatched(events.match_on(line.id))

        assert events.event(purchase.ref) == purchase

    def test_a_tick_in_a_balance_comes_back_with_its_day(self, books, seed_user):
        """Ticked in checking's balance of day 3; its line posted on day 5."""
        ticked = self._ticked(books, seed_user, balance_on=3)
        line = books.match(books.checking, "-40.00", ticked, after=5)
        assert events.event(ticked.ref).side.bank_day.day == _day(seed_user, 5)

        events.unmatched(events.match_on(line.id))

        assert events.event(ticked.ref) == ticked

    @pytest.mark.parametrize("kind", ["purchase", "refund"])
    def test_a_save_of_what_the_page_shows_stores_none_of_it(self, books, seed_user, kind):
        """Its form posts the line's amount and both the line's days, with a new name.

        Bought on day 0 by his word and by the bank's on day 0 too: the day it posted, the
        amount and who said it are what a save would overwrite.
        """
        what, record = books.make(kind)
        says = _SPENT[kind] + Decimal("1.50")
        line = books.match(
            books.checking, str(-says), what, difference=Decimal("-1.50"),
        )

        entry_service.update_entry(
            record, seed_user["user"].id, description="Renamed", figure=typed(says),
            purchased_on=_day(seed_user), settle_day=an_entered_day(_day(seed_user, 2)),
        )
        db.session.commit()
        events.unmatched(events.match_on(line.id))

        saved = events.event(record)
        assert saved.description == "Renamed"
        assert (saved.shares, saved.sides, saved.happened_on) == (
            what.shares, what.sides, what.happened_on,
        )

    def test_a_bought_day_the_bank_gives_is_not_stored_by_a_save(self, books, seed_user):
        """Bought on day 4 by his word, on a line of day 2: the form posts day 2 back."""
        purchase = events.bought(books.groceries, Decimal("40.00"), _day(seed_user, 4))
        line = books.match(books.checking, "-40.00", purchase)

        entry_service.update_entry(
            purchase.ref, seed_user["user"].id, description="Renamed",
            purchased_on=_day(seed_user, 2),
        )
        db.session.commit()
        events.unmatched(events.match_on(line.id))

        assert events.event(purchase.ref).happened_on == _day(seed_user, 4)

    @pytest.mark.parametrize("kind", ["bill", "sent"])
    def test_a_save_of_a_plan_stores_none_of_it(self, books, seed_user, kind):
        """The bill's page and the transfer's post the line's amount and day too."""
        what, record = books.make(kind)
        before = _record_of(what)
        says = _SPENT[kind] + Decimal("1.50")
        line = books.match(
            books.checking, str(-says), what, difference=Decimal("-1.50"),
        )

        money_writer.edit(record, figure=typed(says))
        money_writer.state_bank_day({record: an_entered_day(_day(seed_user, 2))})
        db.session.commit()
        events.unmatched(events.match_on(line.id))

        assert _record_of(what) == before

    @pytest.mark.parametrize("bought, then", [
        pytest.param(3, (3, HowKnown.BALANCE), id="still in the balance: posted by then"),
        pytest.param(5, None, id="after the balance: it cannot have held it"),
    ])
    def test_a_later_bought_day_moves_a_ticks_day_or_ends_the_tick(
        self, books, seed_user, bought, then,
    ):
        """On a card: ticked with its own day, 1, in the balance of day 4; its line of day 6."""
        card = create_account_of_type(
            seed_user, db.session, "Credit Card", "Visa", Decimal("0.00"), _day(seed_user),
        )
        purchase = events.bought(
            books.groceries, Decimal("40.00"), _day(seed_user, 1), account=card,
        )
        balance = append_balance_assertion(
            db.session, card, "-40.00", _noon(seed_user, 4),
        )
        ticked = events.in_balance(balance, purchase)
        assert ticked.side.bank_day.day == _day(seed_user, 1)
        line = books.match(card, "-40.00", ticked, after=6)

        entry_service.update_entry(
            ticked.ref, seed_user["user"].id, purchased_on=_day(seed_user, bought),
        )
        db.session.commit()
        assert events.event(ticked.ref).side.bank_day.day == _day(seed_user, 6)
        events.unmatched(events.match_on(line.id))

        saved = events.event(ticked.ref)
        assert saved.happened_on == _day(seed_user, bought)
        if then is None:
            assert (saved.side.bank_day, saved.side.in_balance_id) == (None, None)
        else:
            after, known = then
            assert saved.side.bank_day == BankDay(_day(seed_user, after), known)
            assert saved.side.in_balance_id == balance.id

    def test_a_later_bought_day_ends_an_earlier_posting_day_he_typed(self, books, seed_user):
        """Posted on day 1 by his word, its line on day 4, and now bought on day 3."""
        purchase = events.bought(
            books.groceries, Decimal("40.00"), _day(seed_user), bank_day=_day(seed_user, 1),
        )
        line = books.match(books.checking, "-40.00", purchase, after=4)

        entry_service.update_entry(
            purchase.ref, seed_user["user"].id, purchased_on=_day(seed_user, 3),
        )
        db.session.commit()
        events.unmatched(events.match_on(line.id))

        saved = events.event(purchase.ref)
        assert (saved.happened_on, saved.side.bank_day) == (_day(seed_user, 3), None)

    @staticmethod
    def _ticked(books, seed_user, *, balance_on):
        """A $40.00 purchase of day 0, ticked in the balance typed for checking that day."""
        purchase = events.bought(books.groceries, Decimal("40.00"), _day(seed_user))
        return events.in_balance(
            append_balance_assertion(
                db.session, books.checking, "960.00", _noon(seed_user, balance_on),
            ),
            purchase,
        )


class TestInTheSameRequest:
    """The line's word comes with the match and goes with it, for a record already in memory."""

    @pytest.mark.parametrize("kind", ["bill", "sent"])
    def test_once_undone_what_is_stored_is_read_again(self, books, seed_user, kind):
        """$1,000.00 more and nine days after day 0, and that is what each now reads.

        The records are held in memory across the undo, as a page's are, so one that kept what
        the line said when it was loaded fails here.
        """
        what, record = books.make(kind)
        line = books.match(books.checking, str(_CASH[kind]), what)
        spoil_what_is_stored([record])
        held = moved_on(books.checking.id, seed_user["scenario"].id)
        assert [share.amount for share in held] == [_CASH[kind]]

        events.unmatched(events.match_on(line.id))

        assert books.read(books.checking) == {
            record: (_CASH[kind] - Decimal("1000.00"), _day(seed_user, 9)),
        }

    def test_a_record_in_memory_reads_the_line_it_is_matched_to(self, books, seed_user):
        """Loaded while unmatched, then matched: it has the line's word before any commit.

        The word itself is asked, beside the figures that come of it.  Its amount is read again
        with it.
        """
        what, _record = books.make("bill")
        moved_on(books.checking.id, seed_user["scenario"].id)
        (held,) = [one for one in db.session if hasattr(type(one), "line_day")]
        assert held.line_day is None
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-25.00", posted_on=_day(seed_user, 2),
        )

        events.matched(line, what)

        assert held.line_day == _day(seed_user, 2)


@pytest.mark.parametrize("pairs", [1, 4])
def test_reading_more_matched_records_asks_nothing_more(books, seed_user, pairs):
    """Two matched records or eight, the same statements: each comes with its line's word."""
    for after in range(pairs):
        purchase, _ = books.make("purchase")
        books.match(books.checking, "-40.00", purchase, after=after)
        transfer, _ = books.moved(books.checking, books.savings, f"{50 + after}.00")
        books.match(books.checking, f"-{50 + after}.00", transfer, after=after)
    checking, scenario = books.checking.id, seed_user["scenario"].id
    db.session.expunge_all()

    shares, statements = capture_sql_statements(lambda: moved_on(checking, scenario))

    assert len(shares) == 2 * pairs
    assert len(statements) == _READS, [text for text, _ in statements]

"""A charge that would start a new item under the name of a bill just paid (step#8039).

**The example**: checking has $1,000.00 and sets $350.00 aside in Unplanned.  Electric is planned
at $120.00 and the bank took $70.00 on Jan 17, which paid it.  A charge of $50.00 on Jan 19 is put
in a new item called Electric, read on Jan 20.  It could be more of the bill or something extra,
so it is asked about.  Something extra comes out of Unplanned, as it did before the question:
$300.00 is left there, and the paycheck ends with $1,000.00 - $300.00 - $70.00 - $50.00 = $580.00.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.exceptions import ValidationError
from app.extensions import db
from app.models.template_amount_version import TemplateAmountVersion
from app.services.statement_match import (
    NewEnvelope,
    PurchaseCreation,
    file_new_swipes,
)
from app.services.statement_match._came_back import FormEcho
from app.services.statement_match._waiting import Standing
from tests._another_charge import (
    JAN_19,
    a_line,
    bank_took,
    electric_and_a_statement,
    left_in_unplanned,
    repeating_and_paid_in_full,
    taken_short,
)
from tests._cards import give_it_its_payment
from tests._electric_in_parts import (
    FIFTY,
    JAN_17,
    JAN_20,
    SEVENTY,
    paychecks_end,
    seventy_paid,
)
from tests._empty import EMPTY_TUPLE
from tests._events import matched, paid, payment_of, purchases_of
from tests._filed_lines import add_purchase
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, a_rule, an_import
from tests._test_helpers import (
    add_txn,
    freeze_today,
    generate_row_of,
    make_expense_template,
    one_off_row_of,
)
from tests.test_services.test_statement_match._the_page import only_line

#: A day after the last saved paycheck, so that a payment starting then moves no balance.
_LONG_AFTER = date(2026, 12, 31)

_ASKED = (
    r"Electric is also the name of a bill your bank took\.  Nothing was changed\.  "
    r"Say first whether this is more of that bill\.$"
)


@pytest.fixture(name="books", params=["checking", "card"])
def _books(request, seed_user, seed_periods, monkeypatch):
    """Electric, Paid at $120.00 and made $70.00 by its line; $350.00 in Unplanned."""
    freeze_today(monkeypatch, JAN_20)
    if request.param == "card":
        return _on_the_card(seed_user, seed_periods)
    books = repeating_and_paid_in_full(seed_user, seed_periods[1])
    matched(books.first, payment_of(books.bill), difference=FIFTY)
    db.session.commit()
    return books


def _on_the_card(seed_user, seed_periods):
    """The same bill put on a card, whose payment starts after every saved paycheck."""
    books = repeating_and_paid_in_full(seed_user, seed_periods[1], on_a_card=True)
    give_it_its_payment(books.account, seed_user["account"], since=_LONG_AFTER)
    matched(books.first, payment_of(books.bill), difference=FIFTY)
    db.session.commit()
    return books


@pytest.fixture(name="on_checking")
def _on_checking(seed_user, seed_periods, monkeypatch):
    """Electric, $120.00, Paid by a line of $70.00, and an import to hold more lines."""
    freeze_today(monkeypatch, JAN_20)
    books = electric_and_a_statement(seed_user, seed_periods)
    taken_short(books)
    return books


def _called(seed_user, line, name="Electric", **more):
    """The ADD that puts *line* in a new envelope called *name*, under Groceries."""
    return PurchaseCreation(
        line_id=line.id, new_envelope=NewEnvelope(
            name=name, category_id=seed_user["categories"]["Groceries"].id,
        ), **more,
    )


def _envelope(books, period, name="Electric"):
    """A one-time envelope called *name* in *period*, open at $80.00."""
    row = one_off_row_of(
        period, name=name, amount="80.00", is_envelope=True,
        user_id=books.seed_user["user"].id, account_id=books.seed_user["account"].id,
        scenario_id=books.seed_user["scenario"].id,
        transaction_type_id=books.bill.transaction_type_id,
        category_id=books.seed_user["categories"]["Groceries"].id,
    )
    db.session.commit()
    return row


def _electric_again(books):
    """A second bill called Electric, planned at $90.00, Paid by a line of $40.00 on Jan 18."""
    other = add_txn(db.session, books.seed_user, books.periods[1], "Electric", "90.00")
    paid(other, on=date(2026, 1, 18), amount=Decimal("40.00"))
    matched(a_line(books, "-40.00", date(2026, 1, 18)), payment_of(other))
    db.session.commit()
    return other


class TestANewItemOfABillsName:
    """Nothing is recorded until he says which it is."""

    @pytest.mark.parametrize("typed", ["Electric", " electric ", "ELECTRIC"])
    def test_is_asked_about(self, books, typed):
        """Capitals and spaces make no other name of it."""
        with pytest.raises(ValidationError, match=_ASKED):
            add_purchase(
                books.seed_user, _called(books.seed_user, books.second, typed),
                account=books.account,
            )
        db.session.rollback()

        assert bank_took(books.bill) == [(JAN_17, SEVENTY)]
        assert left_in_unplanned(books) == Decimal("350.00")

    def test_something_extra_is_saved_as_it_was_before_the_question(self, books):
        """An item of its own, out of Unplanned, and the bill is not touched."""
        on_checking = books.account is books.seed_user["account"]
        ends = Decimal("580.00") if on_checking else Decimal("700.00")

        made = add_purchase(
            books.seed_user,
            _called(books.seed_user, books.second, no_part_of=frozenset({books.bill.id})),
            account=books.account,
        )
        db.session.commit()

        assert made.envelope_created and made.transaction_id != books.bill.id
        assert made.amount == FIFTY
        assert bank_took(books.bill) == [(JAN_17, SEVENTY)]
        assert left_in_unplanned(books) == Decimal("300.00")
        assert paychecks_end(books.bill) == ends

    def test_one_he_made_before_is_asked_about_too(self, on_checking):
        """Picked from *Another envelope*, it starts an Electric in this paycheck all the same."""
        before = _envelope(on_checking, on_checking.periods[0])
        line = a_line(on_checking)
        put_there = PurchaseCreation(line_id=line.id, template_id=before.template_id)

        with pytest.raises(ValidationError, match=_ASKED):
            add_purchase(on_checking.seed_user, put_there)
        db.session.rollback()

        made = add_purchase(on_checking.seed_user, PurchaseCreation(
            line_id=line.id, template_id=before.template_id,
            no_part_of=frozenset({on_checking.bill.id}),
        ))
        assert made.template_id == before.template_id

    def test_a_bill_the_bank_took_in_full_is_asked_about_too(self, on_checking):
        """It may have cost more than was planned."""
        water = add_txn(
            db.session, on_checking.seed_user, on_checking.periods[1], "Water", "40.00",
        )
        paid(water, on=JAN_17, amount=Decimal("40.00"))
        matched(a_line(on_checking, "-40.00", JAN_17), payment_of(water))
        line = a_line(on_checking, "-15.00")

        with pytest.raises(ValidationError, match="Water is also the name of a bill"):
            add_purchase(
                on_checking.seed_user, _called(on_checking.seed_user, line, "Water"),
            )

    def test_two_bills_of_the_name_are_each_asked_about(self, on_checking):
        """Saying so of one leaves the other to ask about."""
        other = _electric_again(on_checking)
        line = a_line(on_checking, "-20.00")

        with pytest.raises(ValidationError, match=(
            "the name of 2 bills your bank took.*more of one of them"
        )):
            add_purchase(on_checking.seed_user, _called(on_checking.seed_user, line))
        db.session.rollback()
        with pytest.raises(ValidationError, match=_ASKED):
            add_purchase(on_checking.seed_user, _called(
                on_checking.seed_user, line, no_part_of=frozenset({other.id}),
            ))

    def test_a_rule_that_would_start_an_electric(self, on_checking):
        """Nobody is there to answer, so it waits on Reconcile, and the receipt says why."""
        a_rule(
            on_checking.seed_user, "Power Co", envelope_name="Electric",
            category_id=on_checking.seed_user["categories"]["Groceries"].id,
        )
        line = a_line(on_checking, "-20.00", merchant="Power Co")

        filing = file_new_swipes(a_scope(on_checking.seed_user), on_checking.statement.id)

        (refused,) = filing.outcome.refused
        assert refused.line_ids == (line.id,)
        assert "Electric is also the name of a bill your bank took" in refused.reason
        assert filing.outcome.applied == EMPTY_TUPLE
        assert only_line(on_checking.seed_user).standing is Standing.ALONE


class TestAnEnvelopeThePaycheckHas:
    """Its own button names it, and a typed name could mean either."""

    def test_pressing_it_asks_nothing(self, on_checking):
        """The $50.00 goes in the Electric envelope."""
        envelope = _envelope(on_checking, on_checking.periods[1])
        line = a_line(on_checking)

        add_purchase(on_checking.seed_user, PurchaseCreation(
            line_id=line.id, transaction_id=envelope.id,
        ))

        assert [one.amount for one in purchases_of(envelope)] == [FIFTY]

    def test_typing_its_name_asks(self, on_checking):
        """And something extra goes in it, as a typed name does."""
        envelope = _envelope(on_checking, on_checking.periods[1])
        line = a_line(on_checking)

        with pytest.raises(ValidationError, match=_ASKED):
            add_purchase(on_checking.seed_user, _called(on_checking.seed_user, line))
        db.session.rollback()
        made = add_purchase(on_checking.seed_user, _called(
            on_checking.seed_user, line, no_part_of=frozenset({on_checking.bill.id}),
        ))

        assert made.transaction_id == envelope.id


class TestWhatIsNotAskedAbout:
    """A name that could be no bill of his this charge is part of is saved with no question."""

    def _saved(self, books, line, name="Electric", account=None):
        """Put *line* in a new envelope called *name*; whether one was made."""
        return add_purchase(
            books.seed_user, _called(books.seed_user, line, name), account=account,
        ).envelope_created

    def test_another_name(self, on_checking):
        """Electrician is not Electric."""
        assert self._saved(on_checking, a_line(on_checking), "Electrician")

    def test_a_bill_taken_more_than_two_weeks_before(self, on_checking, monkeypatch):
        """Jan 17 is fifteen days before Feb 1."""
        freeze_today(monkeypatch, date(2026, 2, 2))

        assert self._saved(on_checking, a_line(on_checking, on=date(2026, 2, 1)))

    def test_a_refund(self, seed_user, seed_periods, monkeypatch):
        """$50.00 back on the card is no part of what Electric cost."""
        freeze_today(monkeypatch, JAN_20)
        books = _on_the_card(seed_user, seed_periods)
        back = a_bank_line(
            seed_user, an_import(seed_user, account=books.account), amount="50.00",
            posted_on=JAN_19, description="POWER CO",
        )
        db.session.commit()

        assert self._saved(books, back, account=books.account)

    def test_another_owners_bill(
        self, seed_user, seed_periods, seed_second_user, seed_second_periods, monkeypatch,
    ):
        """Their Electric was taken from their own account the same day."""
        freeze_today(monkeypatch, JAN_20)
        taken_short(electric_and_a_statement(seed_second_user, seed_second_periods))
        books = electric_and_a_statement(seed_user, seed_periods)
        db.session.delete(books.bill)

        assert self._saved(books, a_line(books))

    def test_a_bill_whose_payment_has_no_line_yet(
        self, seed_user, seed_periods, monkeypatch,
    ):
        """The charge is asked about as that payment (``test_a_bills_name_before_its_line.py``).

        Said to be none of it, it is saved, and not asked about a second time.
        """
        freeze_today(monkeypatch, JAN_20)
        books = electric_and_a_statement(seed_user, seed_periods)
        seventy_paid(books.bill)

        assert self._saved(books, a_line(books, "-20.00"))

    def test_a_bill_paid_in_part(self, seed_user, seed_periods, monkeypatch):
        """$50.00 of it is still to come, and the charge is asked about as that, and only so."""
        freeze_today(monkeypatch, JAN_20)
        books = electric_and_a_statement(seed_user, seed_periods)
        seventy_paid(books.bill)
        matched(a_line(books, "-70.00", JAN_17), payment_of(books.bill))
        db.session.commit()

        assert self._saved(books, a_line(books, "-20.00"))


class TestThePageAsks:
    """The line comes back with the bills to choose from."""

    def _came_back(self, books, creation):
        """The one waiting line, drawn after *creation* was refused."""
        return only_line(books.seed_user, echo=FormEcho(
            refused_adds=(creation,), reasons={creation.line_id: "Say first."},
        ))

    def test_the_bill_is_asked_about_and_is_no_second_button(self, on_checking):
        """What the bank took of what was planned, and the day."""
        line = a_line(on_checking, "-20.00")
        assert [bill.name for bill in only_line(
            on_checking.seed_user,
        ).choices.adding.bills] == ["Electric"]

        adding = self._came_back(
            on_checking, _called(on_checking.seed_user, line),
        ).choices.adding

        (asked,) = adding.asked
        assert (asked.transaction_id, asked.money.spent, asked.money.planned) == (
            on_checking.bill.id, SEVENTY, Decimal("120.00"),
        )
        assert adding.bills == EMPTY_TUPLE

    def test_one_he_has_answered_is_not_asked_again(self, on_checking):
        """His answer goes with whatever he presses next, and the button is there as before."""
        line = a_line(on_checking, "-20.00")

        drawn = self._came_back(on_checking, _called(
            on_checking.seed_user, line, no_part_of=frozenset({on_checking.bill.id}),
        ))

        assert drawn.choices.adding.asked == EMPTY_TUPLE
        assert drawn.no_part_of == (on_checking.bill.id,)
        assert [bill.name for bill in drawn.choices.adding.bills] == ["Electric"]

    def test_the_rest_of_the_bill_is_asked_about_by_its_own_yes_and_no(self, on_checking):
        """Exactly the $50.00 left: a No to it is the answer, and nothing asks twice."""
        line = a_line(on_checking)
        before = only_line(on_checking.seed_user)
        assert before.no_part_of == (on_checking.bill.id,)

        drawn = self._came_back(on_checking, _called(on_checking.seed_user, line))

        assert drawn.choices.adding.asked == EMPTY_TUPLE
        assert drawn.no_part_of == (on_checking.bill.id,)

    def test_a_line_no_press_was_refused_for_asks_nothing(self, on_checking):
        """Nothing is asked until a name is given."""
        a_line(on_checking, "-20.00")

        drawn = only_line(on_checking.seed_user)

        assert (drawn.choices.adding.asked, drawn.no_part_of) == (EMPTY_TUPLE, EMPTY_TUPLE)

    def test_a_bill_whose_plan_nothing_can_work_out(self, on_checking):
        """It is asked about by its name and its day alone, and has no button of its own."""
        propane = generate_row_of(make_expense_template(
            db.session, on_checking.seed_user, amount="45.00", name="Propane",
            category_key="Groceries",
        ), on_checking.periods[1])
        paid(propane, on=JAN_17, amount=Decimal("30.00"))
        matched(a_line(on_checking, "-30.00", JAN_17), payment_of(propane))
        db.session.query(TemplateAmountVersion).filter_by(
            transaction_template_id=propane.template_id,
        ).delete()
        db.session.commit()
        line = a_line(on_checking, "-20.00")

        adding = self._came_back(
            on_checking, _called(on_checking.seed_user, line, "Propane"),
        ).choices.adding

        assert [(one.name, one.money, one.last_taken_on) for one in adding.asked] == [
            ("Propane", None, JAN_17),
        ]
        assert [bill.name for bill in adding.bills] == ["Electric"]

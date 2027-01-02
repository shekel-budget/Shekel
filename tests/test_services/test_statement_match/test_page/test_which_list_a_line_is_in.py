"""Which of the page's lists each waiting line is in, and which ones need him.

His ruling#7756: one Yes covers the matches that change nothing he gave, and one that would
change an amount or a date he typed stands apart with its own.  A line one of his store rules
has an envelope for has its own Yes too; the rest ask what they were.
"""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from app.enums import StatusEnum
from app.extensions import db
from app.services.balance_at import BalanceContext
from app.services.statement_match import OpenedAsk
from app.services.statement_match._came_back import FormEcho
from app.services.statement_match._undisposed import awaiting_review_count
from app.services.statement_match._waiting import Standing
from app.services.statement_match._words import text_of
from tests._empty import EMPTY_TUPLE
from tests._events import entered_at, paid, paid_in_part
from tests._filed_lines import an_envelope
from tests._ledger_rows import a_purchase, a_transaction
from tests._plans import a_plan, day_of
from tests._settle_days import settle_instant_on
from tests._statement_rows import CARD_PAYMENT, a_bank_line, a_rule, an_import
from tests.test_services.test_statement_match._the_page import ids, only_line, waiting


@pytest.fixture(name="statement")
def _statement(seed_user):
    """The import the lines came in."""
    return an_import(seed_user)


def _line(seed_user, statement, merchant, amount, **more):
    """A bank line at *merchant*, posted on the paycheck's third day unless said."""
    more.setdefault("posted_on", day_of(seed_user, 2))
    return a_bank_line(
        seed_user, statement, amount=amount, merchant=merchant,
        description=f"POINT OF SALE DEBIT ({merchant})", **more,
    )


class TestAMatchThatChangesNothingHeGave:
    """It shares the one Yes."""

    def test_a_bill_not_paid_yet(self, seed_user, statement):
        """A Yes marks it paid, which the line says; the amount and its date stay his."""
        a_plan(seed_user, "Electricity", "180.00")
        _line(seed_user, statement, "Duke Energy", "-180.00")
        db.session.commit()

        line = only_line(seed_user)

        assert line.standing is Standing.TOGETHER
        assert text_of(line.suggested.says) == "your Electricity, not marked paid yet"
        assert line.suggested.changes == EMPTY_TUPLE
        assert not line.is_open

    def test_a_purchase_the_bank_took_two_days_later(self, seed_user, statement):
        """He never said when the bank took it, so nothing of his moves."""
        a_purchase(seed_user, an_envelope(seed_user), amount="50.00", description="Kroger")
        _line(seed_user, statement, "Kroger", "-50.00")
        db.session.commit()

        line = only_line(seed_user)

        assert line.standing is Standing.TOGETHER
        assert text_of(line.suggested.says) == "the one you put in Groceries"


class TestAMatchThatWouldChangeSomethingHeGave:
    """It has a Yes of its own, and says what it changes."""

    def test_an_amount(self, seed_user, statement):
        """$50.00 written down and $50.13 at the bank: within the 0.5% a near match allows."""
        a_purchase(seed_user, an_envelope(seed_user), amount="50.00", description="Kroger")
        _line(seed_user, statement, "Kroger", "-50.13")
        db.session.commit()

        line = only_line(seed_user)

        assert line.standing is Standing.ALONE
        assert line.suggested.changes == ("changes your amount from $50.00 to $50.13",)

    def test_the_day_he_bought_it(self, seed_user, statement):
        """He wrote down Jan 9 and the bank says it was made on Jan 6."""
        a_purchase(
            seed_user, an_envelope(seed_user), amount="50.00", description="Kroger",
            purchased_on=day_of(seed_user, 4),
        )
        _line(
            seed_user, statement, "Kroger", "-50.00",
            transaction_on=day_of(seed_user, 1),
        )
        db.session.commit()

        line = only_line(seed_user)

        assert line.standing is Standing.ALONE
        assert line.suggested.changes == ("moves the day you bought it, Jan 9, to Jan 6",)

    def test_a_day_he_typed(self, seed_user, statement):
        """He pressed Paid and picked Jan 6; the bank took it on Jan 7."""
        bill = a_plan(seed_user, "Electricity", "180.00", due_date=day_of(seed_user, 9))
        paid(bill, on=day_of(seed_user, 1))
        _line(seed_user, statement, "Duke Energy", "-180.00")
        db.session.commit()

        line = only_line(seed_user)

        assert line.standing is Standing.ALONE
        assert line.suggested.changes == ("moves the day you typed, Jan 6, to Jan 7",)


class TestADayShekelGave:
    """Pressing Paid gives today, and a payment on a card is given its own date: not his word."""

    def test_the_day_paid_was_pressed(self, seed_user, statement):
        """Paid pressed on Jan 6, with no day picked: the record says Jan 6, and so does when
        it was recorded, so moving it to Jan 7 changes nothing he typed."""
        bill = a_plan(seed_user, "Electricity", "180.00", due_date=day_of(seed_user, 9))
        entered_at(paid(bill, on=day_of(seed_user, 1)), settle_instant_on(day_of(seed_user, 1)))
        _line(seed_user, statement, "Duke Energy", "-180.00")
        db.session.commit()

        assert only_line(seed_user).standing is Standing.TOGETHER

    def test_the_bills_own_date(self, seed_user, statement):
        """The day recorded is the day the bill is due."""
        bill = a_plan(seed_user, "Electricity", "180.00", due_date=day_of(seed_user, 1))
        paid(bill, on=day_of(seed_user, 1))
        _line(seed_user, statement, "Duke Energy", "-180.00")
        db.session.commit()

        assert only_line(seed_user).standing is Standing.TOGETHER

    def test_a_day_he_typed_that_is_the_banks(self, seed_user, statement):
        """He typed the day the bank took it, so a Yes changes nothing."""
        bill = a_plan(seed_user, "Electricity", "180.00", due_date=day_of(seed_user, 9))
        paid(bill, on=day_of(seed_user, 2))
        _line(seed_user, statement, "Duke Energy", "-180.00")
        db.session.commit()

        assert only_line(seed_user).standing is Standing.TOGETHER


class TestALineAStoresRuleHasAPlaceFor:
    """A new purchase, so never in the shared Yes."""

    def test_has_its_own_yes_that_says_where(self, seed_user, statement):
        """The rule puts Kroger in Groceries, and this paycheck has one."""
        groceries = an_envelope(seed_user)
        a_rule(seed_user, "Kroger", template_id=groceries.template_id)
        _line(seed_user, statement, "Kroger", "-41.10")
        db.session.commit()

        line = only_line(seed_user)

        assert line.standing is Standing.ALONE
        assert line.suggested is None
        assert text_of(line.suggested_add.says) == "add it to Groceries, your rule for this store"
        assert not line.is_open

    def test_asks_what_it_was_where_it_could_be_a_purchase_he_has(self, seed_user, statement):
        """$60.00 at Kroger is written down and the bank shows $41.10: a person decides."""
        groceries = an_envelope(seed_user)
        a_rule(seed_user, "Kroger", template_id=groceries.template_id)
        a_purchase(seed_user, groceries, amount="60.00", description="Kroger")
        _line(seed_user, statement, "Kroger", "-41.10")
        db.session.commit()

        line = only_line(seed_user)

        assert line.standing is Standing.UNANSWERED
        assert line.suggested_add is None
        assert [row.name for row in line.choices.adding.already_held.rows] == [
            "Groceries: Kroger",
        ]
        assert [one.name for one in line.choices.adding.envelopes] == ["Groceries"]

    def test_asks_what_it_was_where_the_search_was_not_finished(self, seed_user, statement):
        """33 paid items on the line's day are too many to look for several that add up to it.

        A Yes would say it is none of them, which nobody looked; Groceries is a button still.
        """
        a_rule(seed_user, "Kroger", template_id=an_envelope(seed_user).template_id)
        for number in range(33):
            a_transaction(
                seed_user, name=f"Bill {number}", amount=f"{number + 111}.00",
                status=StatusEnum.DONE, settled_on=day_of(seed_user, 2),
            )
        _line(seed_user, statement, "Kroger", "-41.10")
        db.session.commit()

        line = only_line(seed_user)

        assert line.standing is Standing.UNANSWERED
        assert line.suggested_add is None
        (why,) = line.choices.reasons
        assert "too many of your items fall on" in why
        assert [one.name for one in line.choices.adding.envelopes] == ["Groceries"]


def test_a_payment_to_another_account_of_his_is_not_counted(seed_user, statement):
    """It has a heading of its own and does not need him.

    One payment to a card and one line nothing answers for: one line needs him.
    """
    a_card = _line(
        seed_user, statement, "Capital One", "-300.00", source_category=CARD_PAYMENT,
    )
    lunch = _line(seed_user, statement, "La Cocina", "-31.34", sequence_in_group=1)
    db.session.commit()

    lines = waiting(seed_user)

    assert ids(lines.pays_another) == [a_card.id]
    assert ids(lines.unanswered) == [lunch.id]
    assert lines.count == 1
    assert lines.pays_another[0].choices.reasons == EMPTY_TUPLE


def test_the_count_is_the_badges(seed_user, statement):
    """The grid's badge counts the same lines.

    A match, a rule's line, one nothing answers for, and a payment that is not counted.
    """
    a_plan(seed_user, "Electricity", "180.00")
    a_rule(seed_user, "Kroger", template_id=an_envelope(seed_user).template_id)
    _line(seed_user, statement, "Duke Energy", "-180.00")
    _line(seed_user, statement, "Kroger", "-41.10", sequence_in_group=1)
    _line(seed_user, statement, "La Cocina", "-31.34", sequence_in_group=2)
    _line(
        seed_user, statement, "Capital One", "-300.00", sequence_in_group=3,
        source_category=CARD_PAYMENT,
    )
    db.session.commit()

    lines = waiting(seed_user)

    assert [len(each) for each in (
        lines.together, lines.alone, lines.unanswered, lines.pays_another,
    )] == [1, 1, 1, 1]
    assert lines.count == 3
    assert lines.count == awaiting_review_count(
        seed_user["account"].id, BalanceContext.build(seed_user["user"].id),
    )


def test_the_order_is_the_banks_day_and_then_the_newest_line(seed_user, statement):
    """Each list is newest bank day first.

    Two on one day keep one order from draw to draw.
    """
    first = _line(seed_user, statement, "La Cocina", "-31.34")
    second = _line(seed_user, statement, "Target", "-12.00")
    newest = _line(
        seed_user, statement, "Shell", "-20.00", posted_on=day_of(seed_user, 5),
    )
    db.session.commit()

    lines = waiting(seed_user).unanswered
    assert ids(lines) == [newest.id, second.id, first.id]
    # The page's script compares the order as text, where a ninth line must not beat a tenth.
    ninth, tenth = (
        replace(lines[0], line=replace(lines[0].line, line_id=number)) for number in (9, 10)
    )
    assert tenth.order > ninth.order


class TestALineThatCameBack:
    """A press that recorded nothing for it leaves it in its list, with the reason."""

    def test_leaves_the_shared_yes(self, seed_user, statement):
        """The Yes that just failed for it is not offered with the others again."""
        a_plan(seed_user, "Electricity", "180.00")
        a_plan(seed_user, "Water", "60.00")
        power = _line(seed_user, statement, "Duke Energy", "-180.00")
        water = _line(seed_user, statement, "City Water", "-60.00", sequence_in_group=1)
        db.session.commit()

        lines = waiting(seed_user, echo=FormEcho(reasons={power.id: "That bill changed."}))

        (refused,) = lines.alone
        assert (refused.line.line_id, refused.refusal, refused.is_open) == (
            power.id, "That bill changed.", True,
        )
        assert ids(lines.together) == [water.id]

    def test_one_the_page_was_asked_to_open_stays_where_it_was(self, seed_user, statement):
        """The link that opens a line is no refusal."""
        a_plan(seed_user, "Electricity", "180.00")
        power = _line(seed_user, statement, "Duke Energy", "-180.00")
        db.session.commit()

        line = only_line(seed_user, echo=FormEcho(opened=OpenedAsk(line_id=power.id)))

        assert (line.standing, line.is_open, line.refusal) == (Standing.TOGETHER, True, None)


class TestMoneyComingIn:
    """A deposit is asked about like any other line."""

    def test_says_received_and_not_paid(self, seed_user, statement):
        """The paycheck is planned and not received."""
        a_transaction(
            seed_user, name="Paycheck", amount="1200.00", income=True, template=False,
        )
        _line(seed_user, statement, "Employer", "1200.00")
        db.session.commit()

        line = only_line(seed_user)

        assert text_of(line.suggested.says) == "your Paycheck, not marked received yet"

    @pytest.mark.parametrize("always_ask", [False, True])
    def test_no_item_of_his_asks_what_it_was(self, seed_user, statement, always_ask):
        """R-HX: nothing says what the $0.15 is, nor does a rule that says to ask every time."""
        an_envelope(seed_user)
        if always_ask:
            a_rule(seed_user, "Dividend Earned", always_ask=True)
        _line(seed_user, statement, "Dividend Earned", "0.15")
        db.session.commit()

        line = only_line(seed_user)

        assert (line.standing, line.suggested_add) == (Standing.UNANSWERED, None)
        assert line.choices.reasons == EMPTY_TUPLE
        assert line.choices.adding.envelopes == EMPTY_TUPLE, "income goes in none"

    def test_a_store_that_gives_some_back_puts_it_where_its_purchases_go(
        self, seed_user, statement,
    ):
        """R-HT(a): $0.15 back from a store his rule puts in Groceries is a refund there."""
        groceries = an_envelope(seed_user)
        a_rule(seed_user, "Amazon", template_id=groceries.template_id)
        _line(seed_user, statement, "Amazon", "0.15")
        db.session.commit()

        line = only_line(seed_user)

        assert line.standing is Standing.ALONE
        assert text_of(line.suggested_add.says) == "add it to Groceries, your rule for this store"
        assert line.choices.adding.envelopes[0].value == str(groceries.id)

    def test_part_of_a_deposit_already_received_is_still_the_same_item(
        self, seed_user, statement,
    ):
        """$200.00 of $1,200.00 came earlier; the bank shows the other $1,000.00."""
        pay = a_transaction(
            seed_user, name="Paycheck", amount="1200.00", income=True, template=False,
        )
        paid_in_part(pay, Decimal("200.00"), on=day_of(seed_user, 1))
        line = _line(
            seed_user, statement, "Employer", "1000.00",
            posted_on=day_of(seed_user, 1) + timedelta(days=3),
        )
        db.session.commit()

        assert ids(waiting(seed_user).together) == [line.id]

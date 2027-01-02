"""Which suggestions are certain enough to be made with nobody looking.

step#7760, and the Decisions on it.  Josh picked that every exact match makes itself at import
(ruling#7756).  Each case stages a real page, checks that it suggests the match the case is about,
and then asks which of its suggestions need nobody.  A wrong one is money recorded against the
wrong item with no press, so each way a suggestion waits has its own case, and beside it the same
page without the one thing that made it wait.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.enums import StatusEnum
from app.extensions import db
from app.services.statement_match import review_set
from app.services.statement_match._certain import certain_matches
from tests._cadences import EVERY_PERIOD, WEEKLY
from tests._cards import add_card
from tests._empty import EMPTY_LIST
from tests._events import paid
from tests._filed_lines import an_envelope
from tests._ledger_rows import a_purchase, a_transaction, an_unpriced_bill
from tests._plans import a_plan, day_of
from tests._recurring_items import recurring_item
from tests._review_pass import a_scope
from tests._statement_rows import CARD_PAYMENT, a_bank_line, an_import
from tests._test_helpers import a_later_period, create_transfer, generate_row_of


@pytest.fixture(name="statement")
def _statement(seed_user):
    """The import the lines came in."""
    return an_import(seed_user)


@pytest.fixture(name="line")
def _line(seed_user, statement):
    """Stage one bank line of the import, on the paycheck's third day unless said."""
    staged = []

    def stage(merchant, amount, **more):
        more.setdefault("posted_on", day_of(seed_user, 2))
        staged.append(a_bank_line(
            seed_user, statement, amount=amount, merchant=merchant,
            sequence_in_group=len(staged),
            description=f"POINT OF SALE DEBIT ({merchant})", **more,
        ))
        return staged[-1]

    return stage


def _suggested(review):
    """Return the lines a page suggests a match for, in the order they were staged."""
    return sorted(one.line.line_id for one in review.proposals)


def _certain(seed_user, suggested, *, among=None):
    """Return the lines whose match needs nobody, having checked what the page suggests.

    Args:
        seed_user: The seeded user bundle.
        suggested: Every line the page must suggest a match for, or the case is about nothing.
        among: The lines that may be matched; all of them unless said.
    """
    db.session.commit()
    scope = a_scope(seed_user)
    review = review_set(scope)
    assert _suggested(review) == [line.id for line in suggested], "what the page suggests"
    may = {line.id for line in (suggested if among is None else among)}
    return sorted(one.line.line_id for one in certain_matches(scope, review, may))


def _ids(*lines):
    """Return the ids of *lines*, in the order they were staged."""
    return [line.id for line in lines]


class TestTheOnlyPairThatChangesNothing:
    """It needs nobody."""

    def test_a_purchase_he_wrote_down(self, seed_user, line):
        """$50.00 at Kroger on both sides, and nothing else at $50.00."""
        a_purchase(seed_user, an_envelope(seed_user), amount="50.00", description="Kroger")
        kroger = line("Kroger", "-50.00")

        assert _certain(seed_user, [kroger]) == _ids(kroger)

    def test_a_bill_not_paid_yet_that_does_not_name_the_company(self, seed_user, line):
        """The amount is the evidence: most of his items do not hold the bank's name."""
        a_plan(seed_user, "Electricity", "180.00")
        power = line("Duke Energy", "-180.00")

        assert _certain(seed_user, [power]) == _ids(power)

    def test_only_a_line_that_may_be_matched(self, seed_user, line):
        """An older line that still waits is his to answer (ruling#7981)."""
        a_plan(seed_user, "Electricity", "180.00")
        a_plan(seed_user, "Water", "45.00")
        power, water = line("Duke Energy", "-180.00"), line("City", "-45.00")

        assert _certain(seed_user, [power, water], among=[water]) == _ids(water)

    def test_an_item_with_no_amount_holds_nothing_back(self, seed_user, line):
        """A bill Shekel cannot price says nothing about a line whose item was found."""
        an_unpriced_bill(seed_user, seed_user["account"])
        a_plan(seed_user, "Electricity", "180.00")
        power = line("Duke Energy", "-180.00")

        assert _certain(seed_user, [power]) == _ids(power)


class TestAMatchThatWouldChangeSomethingHeGave:
    """It waits for its own Yes (ruling#7756)."""

    def test_an_amount(self, seed_user, line):
        """$50.00 written down and $50.13 at the bank."""
        a_purchase(seed_user, an_envelope(seed_user), amount="50.00", description="Kroger")

        assert _certain(seed_user, [line("Kroger", "-50.13")]) == EMPTY_LIST

    def test_a_day_he_typed(self, seed_user, line):
        """He typed the paycheck's second day, and the bank took it on the third."""
        bill = a_plan(seed_user, "Electricity", "180.00", due_date=day_of(seed_user, 9))
        paid(bill, on=day_of(seed_user, 1))

        assert _certain(seed_user, [line("Duke Energy", "-180.00")]) == EMPTY_LIST


class TestSeveralItemsOrMoneySetAside:
    """An amount they come to by chance marks the wrong things paid."""

    def test_two_items_that_add_up(self, seed_user, line):
        """$52.00 and $12.50 are $64.50, and so is a charge at a hardware store."""
        for name, amount in (("Phone", "52.00"), ("Music", "12.50")):
            a_transaction(
                seed_user, name=name, amount=amount, status=StatusEnum.DONE,
                settled_on=day_of(seed_user, 2),
            )

        assert _certain(seed_user, [line("Hardware", "-64.50")]) == EMPTY_LIST

    def test_an_envelope_he_planned_and_bought_nothing_from(self, seed_user, line):
        """$100.00 from the cash machine is not the $100.00 set aside for the month."""
        a_plan(seed_user, "Allowance", "100.00", is_envelope=True)

        assert _certain(seed_user, [line("Cash machine", "-100.00")]) == EMPTY_LIST


class TestASecondThingThatFits:
    """Which is which is his to say."""

    def test_two_bills_of_one_amount(self, seed_user, line):
        """One $45.00 line, and $45.00 each for water and the phone."""
        a_plan(seed_user, "Water", "45.00")
        a_plan(seed_user, "Phone", "45.00")

        assert _certain(seed_user, [line("City", "-45.00")]) == EMPTY_LIST

    def test_a_bill_another_suggestion_takes(self, seed_user, line):
        """Two lines and two bills, each pair found: either line could be either bill."""
        a_plan(seed_user, "Water", "45.00")
        a_plan(seed_user, "Phone", "45.00")
        lines = [line("City", "-45.00"), line("Telephone", "-45.00")]

        assert _certain(seed_user, lines) == EMPTY_LIST

    def test_two_lines_of_one_amount(self, seed_user, line):
        """One water bill, and two lines of $45.00 it could be."""
        a_plan(seed_user, "Water", "45.00")
        line("City", "-45.00")
        suggested = line("Shoes", "-45.00", posted_on=day_of(seed_user, 5))

        assert _certain(seed_user, [suggested]) == EMPTY_LIST

    def test_an_older_line_counts_too(self, seed_user, line):
        """It may not be matched here, and the item could be it all the same."""
        a_plan(seed_user, "Water", "45.00")
        a_plan(seed_user, "Phone", "45.00")
        older, newer = line("City", "-45.00"), line("Telephone", "-45.00")

        assert _certain(seed_user, [older, newer], among=[newer]) == EMPTY_LIST

    def test_a_planned_envelope_is_no_second_item(self, seed_user, line):
        """It is no payment, so it is nothing the line could be."""
        a_plan(seed_user, "Allowance", "45.00", is_envelope=True)
        a_plan(seed_user, "Water", "45.00")
        water = line("City", "-45.00")

        assert _certain(seed_user, [water]) == _ids(water)

    def test_a_payments_line_and_another(self, seed_user, line):
        """One $300.00 transfer to the card, its payment line, and a $300.00 line of a shop.

        The page looks for a payment's transfer first and by itself, so the search that found the
        pair saw no second line.
        """
        create_transfer(
            seed_user, seed_user["account"], add_card(seed_user),
            seed_user["bootstrap_period"], amount=Decimal("300.00"),
        )
        payment = line("Capital One", "-300.00", source_category=CARD_PAYMENT)

        assert _certain(seed_user, [payment]) == _ids(payment)

        line("Furniture", "-300.00", posted_on=day_of(seed_user, 4))

        assert _certain(seed_user, [payment]) == EMPTY_LIST


class TestTheSamePurchaseSeveralTimes:
    """Whichever is paired with which, the same is stored."""

    def _buy(self, seed_user, envelope, times, **more):
        """Write down the same $6.25 purchase *times* times."""
        for _ in range(times):
            a_purchase(seed_user, envelope, amount="6.25", description="Market", **more)

    def test_as_many_lines_as_purchases(self, seed_user, line):
        """Three of each, all of one day: 3 x $6.25 = $18.75 on both sides."""
        self._buy(seed_user, an_envelope(seed_user), 3)
        lines = [line("Market", "-6.25") for _ in range(3)]

        assert _certain(seed_user, lines) == _ids(*lines)

    def test_a_line_more_than_purchases(self, seed_user, line):
        """Three purchases and four lines: three are matched, and the fourth is left."""
        self._buy(seed_user, an_envelope(seed_user), 3)
        for _ in range(4):
            line("Market", "-6.25")
        db.session.commit()
        scope = a_scope(seed_user)
        review = review_set(scope)

        made = certain_matches(scope, review, set(_suggested(review)))

        assert len(made) == 3
        assert [one.amount for one in review.unmatched] == [Decimal("-6.25")]

    def test_the_day_each_was_made_may_differ(self, seed_user, line):
        """The bank says one was made the day before; both posted on one day."""
        self._buy(seed_user, an_envelope(seed_user), 2)
        lines = [
            line("Market", "-6.25", transaction_on=day_of(seed_user, made)) for made in (0, 1)
        ]

        assert _certain(seed_user, lines) == _ids(*lines)

    def test_lines_of_two_days_wait(self, seed_user, line):
        """The day the bank took each would be stored the other way round."""
        self._buy(seed_user, an_envelope(seed_user), 2)
        lines = [line("Market", "-6.25", posted_on=day_of(seed_user, on)) for on in (2, 3)]

        assert _certain(seed_user, lines) == EMPTY_LIST

    def test_lines_of_two_stores_wait(self, seed_user, line):
        """One may be a purchase he wrote down for the other."""
        self._buy(seed_user, an_envelope(seed_user), 2)
        lines = [line("Market", "-6.25"), line("Bakery", "-6.25")]

        assert _certain(seed_user, lines) == EMPTY_LIST

    def test_purchases_in_two_envelopes_wait(self, seed_user, line):
        """Groceries and Gas would each hold the other's line."""
        for name in ("Groceries", "Gas"):
            self._buy(seed_user, an_envelope(seed_user, name=name), 1)
        lines = [line("Market", "-6.25") for _ in range(2)]

        assert _certain(seed_user, lines) == EMPTY_LIST

    def test_two_bills_alike_wait(self, seed_user, line):
        """One would read paid and the other not, so which one it is matters."""
        for _ in range(2):
            a_plan(seed_user, "Parking", "6.25")
        assert _certain(seed_user, [line("Garage", "-6.25")]) == EMPTY_LIST


class TestABillOfOneAmountEveryPaycheck:
    """It is the one in the paycheck that holds the bank's day."""

    def test_this_paychecks_and_not_the_next_ones(self, seed_user, line):
        """$150.00 each paycheck: the line of this one is near the next one's plan too."""
        this = a_transaction(seed_user, name="Gym", amount="150.00")
        next_one = generate_row_of(this.template, a_later_period(seed_user))
        gym = line("Gym", "-150.00", posted_on=day_of(seed_user, 9))
        db.session.commit()
        scope = a_scope(seed_user)

        [made] = certain_matches(scope, review_set(scope), {gym.id})

        assert next_one.id != this.id
        assert [row.row_id for row in made.rows] == [this.id]

    def test_two_bills_in_two_paychecks_wait(self, seed_user, line):
        """The next paycheck's is another bill of the same name and amount."""
        for paycheck in (seed_user["bootstrap_period"], a_later_period(seed_user)):
            a_transaction(seed_user, name="Gym", amount="150.00", period=paycheck)

        assert _certain(
            seed_user, [line("Gym", "-150.00", posted_on=day_of(seed_user, 9))],
        ) == EMPTY_LIST

    def test_a_transfer_he_makes_every_paycheck(self, seed_user, line):
        """$150.00 to savings each paycheck, told by the transfer it repeats."""
        a_later_period(seed_user)
        recurring_item(
            seed_user, "transfer", EVERY_PERIOD, seed_user["bootstrap_period"].start_date,
            "150.00",
        )
        saved = line("Savings", "-150.00", posted_on=day_of(seed_user, 9))
        db.session.commit()
        scope = a_scope(seed_user)
        review = review_set(scope)

        [made] = certain_matches(scope, review, {saved.id})

        assert [held.row.cash_amount for held in review.held_rows.rows] == [
            Decimal("-150.00"), Decimal("-150.00"),
        ]
        assert made.rows[0].period.covers(saved.posted_on)

    @pytest.mark.parametrize("shown", [1, 2])
    def test_two_in_one_paycheck_wait(self, seed_user, line, shown):
        """$25.00 a week is twice in one paycheck, and nothing says which week a line is.

        One line of them or both, each could be either.
        """
        recurring_item(
            seed_user, "bill", WEEKLY, seed_user["bootstrap_period"].start_date, "25.00",
        )

        assert _certain(
            seed_user, [line("Landlord", "-25.00") for _ in range(shown)],
        ) == EMPTY_LIST


class TestAStoresNameLeftOver:
    """An amount he typed wrongly can be another store's line."""

    def test_the_item_names_a_line_that_found_nothing(self, seed_user, line):
        """Food Lion is written down at $50.00 and was $54.12; Shell's $50.00 took it.

        Made, it would leave $54.12 to be filed beside it: $104.12 for one shop of $54.12.
        """
        a_purchase(seed_user, an_envelope(seed_user), amount="50.00", description="Food Lion")
        shell = line("Shell", "-50.00")

        assert _certain(seed_user, [shell]) == _ids(shell)

        line("Food Lion", "-54.12")

        assert _certain(seed_user, [shell]) == EMPTY_LIST

    def test_that_line_has_an_item_of_its_own(self, seed_user, line):
        """Food Lion's $54.12 is written down too, so nothing is left over."""
        groceries = an_envelope(seed_user)
        for amount in ("50.00", "54.12"):
            a_purchase(seed_user, groceries, amount=amount, description="Food Lion")
        lines = [line("Shell", "-50.00"), line("Food Lion", "-54.12")]

        assert _certain(seed_user, lines) == _ids(*lines)

    def test_another_item_names_this_store(self, seed_user, line):
        """Kroger's $40.00 line took a $40.00 gift; Kroger is written down at $45.00."""
        a_plan(seed_user, "Gift", "40.00")
        kroger = line("Kroger", "-40.00")

        assert _certain(seed_user, [kroger]) == _ids(kroger)

        a_purchase(seed_user, an_envelope(seed_user), amount="45.00", description="Kroger")

        assert _certain(seed_user, [kroger]) == EMPTY_LIST

    def test_that_item_has_a_line_of_its_own(self, seed_user, line):
        """One company bills two subscriptions, and only one is called by its name."""
        a_plan(seed_user, "Storage", "9.50")
        a_plan(seed_user, "Acme Music", "20.50")
        lines = [line("Acme", "-9.50"), line("Acme", "-20.50")]

        assert _certain(seed_user, lines) == _ids(*lines)


def test_a_line_near_no_item_is_no_match(seed_user, line):
    """Nothing is suggested, so nothing is certain: the bill is a month off."""
    a_plan(seed_user, "Electricity", "180.00")
    line("Duke Energy", "-180.00", posted_on=day_of(seed_user, 0) + timedelta(days=45))

    assert _certain(seed_user, []) == EMPTY_LIST

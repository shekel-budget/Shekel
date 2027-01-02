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
from app.models.transfer import Transfer
from app.services.one_off import place_row_of
from app.services.statement_match import review_set
from app.services.statement_match._certain import what_is_certain
from app.services.statement_match._suggested import suggested_matches
from app.services.transaction_service import delete_transaction
from app.services.transfer_service import delete_a_month
from tests._budgets import cancelled
from tests._cadences import EVERY_PERIOD, WEEKLY
from tests._cards import add_card
from tests._empty import EMPTY_LIST
from tests._events import events_of, matched, paid, paid_in_part
from tests._filed_lines import an_envelope
from tests._ledger_rows import a_purchase, a_transaction, an_unpriced_bill
from tests._plans import a_plan, day_of, savings_of
from tests._recurring_items import every_row_of, recurring_item
from tests._review_pass import a_scope
from tests._statement_rows import CARD_PAYMENT, a_bank_line, a_merchant, an_import
from tests._test_helpers import (
    a_later_period,
    create_account_via_service,
    create_transfer,
    derived_span,
    generate_row_of,
    repriced_by_the_owner,
    row_to_place,
)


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
    return sorted(one.line.line_id for one in what_is_certain(scope, review, may).matches)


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

    def test_what_an_account_was_opened_with(self, seed_user, line):
        """$200.00 to savings, opened at $1,000.00 the day before the bank shows it leaving.

        Whether the $1,000.00 had it is his to say: savings holds $1,000.00 or $1,200.00.
        """
        savings = create_account_via_service(
            seed_user, db.session, "Savings", "Savings", Decimal("1000.00"), day_of(seed_user, 1),
        )
        create_transfer(
            seed_user, seed_user["account"], savings, seed_user["bootstrap_period"],
            amount=Decimal("200.00"), due_date=day_of(seed_user, 1),
        )
        saved = line("To savings", "-200.00")

        assert _certain(seed_user, [saved]) == EMPTY_LIST

        scope = a_scope(seed_user)
        said = suggested_matches(scope, review_set(scope).proposals)[saved.id]
        assert (said.changes, said.asks) == ((), True), "the question is all it waits for"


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

        made = what_is_certain(scope, review, set(_suggested(review))).matches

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

    def test_lines_that_name_no_store_wait(self, seed_user, line):
        """Nothing says the two are one store's."""
        self._buy(seed_user, an_envelope(seed_user), 2)

        assert _certain(seed_user, [line(None, "-6.25") for _ in range(2)]) == EMPTY_LIST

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

        [made] = what_is_certain(scope, review_set(scope), {gym.id}).matches

        assert next_one.id != this.id
        assert [row.row_id for row in made.rows] == [this.id]

    def test_two_bills_in_two_paychecks_wait(self, seed_user, line):
        """The next paycheck's is another bill of the same name and amount, filed elsewhere."""
        for paycheck, category in (
            (seed_user["bootstrap_period"], "Groceries"), (a_later_period(seed_user), "Rent"),
        ):
            a_transaction(
                seed_user, name="Gym", amount="150.00", period=paycheck,
                category=seed_user["categories"][category],
            )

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

        [made] = what_is_certain(scope, review, {saved.id}).matches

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


def _paid_by_a_line(_seed_user, own, line):
    """Its own line came on the third day."""
    matched(line("Landlord", "-150.00"), own)


def _paid_from_savings(seed_user, own, _line):
    """He paid it from another account, whose statement this is not."""
    paid(own, on=day_of(seed_user, 2), account=savings_of(seed_user))


def _planned_at_another_amount(_seed_user, own, _line):
    """He typed $160.00 on this one."""
    repriced_by_the_owner(own, "160.00")


def _cancelled(_seed_user, own, _line):
    """He said there is none this paycheck."""
    cancelled(own)


def _deleted(seed_user, own, _line):
    """He deleted it, so its row is gone and its item remembers."""
    if isinstance(own, Transfer):
        delete_a_month(own.id, seed_user["user"].id)
    else:
        delete_transaction(own, seed_user["user"].id)


def _each_paycheck(seed_user, kind):
    """$150.00 every paycheck: this one's row and the next one's."""
    a_later_period(seed_user)
    definition = recurring_item(
        seed_user, kind, EVERY_PERIOD, seed_user["bootstrap_period"].start_date, "150.00",
    )
    own, following = sorted(
        every_row_of(definition).values(), key=lambda row: row.pay_period_id,
    )
    return own, following


def _added_to(item, period, seed_user, amount):
    """A purchase of *amount* added by itself to *item*'s row in *period*."""
    row = place_row_of(
        item, derived_span(period), row_to_place(amount), scenario_id=seed_user["scenario"].id,
    )
    db.session.commit()
    return row


class TestASecondPaymentInOnePaycheck:
    """The next paycheck's plan is not what it paid, and only he knows what it was."""

    @pytest.mark.parametrize("became, kind", [
        (_paid_by_a_line, "bill"),
        (_paid_by_a_line, "transfer"),
        (_paid_from_savings, "bill"),
        (_planned_at_another_amount, "bill"),
        (_cancelled, "bill"),
        (_deleted, "bill"),
        (_deleted, "transfer"),
    ])
    def test_whatever_became_of_this_paychecks_own(self, seed_user, line, became, kind):
        """The page still suggests the next one's, for him to say."""
        own, following = _each_paycheck(seed_user, kind)
        became(seed_user, own, line)
        second = line("Landlord", "-150.00", posted_on=day_of(seed_user, 9))

        assert _certain(seed_user, [second]) == EMPTY_LIST

        [suggested] = review_set(a_scope(seed_user)).proposals
        assert [row.row_id for row in suggested.rows] == [following.id]

    def test_this_paychecks_own_he_marked_paid(self, seed_user, line):
        """It is the line, and the next one's is no second thing it could be."""
        own, _following = _each_paycheck(seed_user, "bill")
        paid(own, on=day_of(seed_user, 9))
        rent = line("Landlord", "-150.00", posted_on=day_of(seed_user, 9))

        assert _certain(seed_user, [rent]) == _ids(rent)

        [suggested] = review_set(a_scope(seed_user)).proposals
        assert [row.transaction_id for row in suggested.rows] == [own.id]

    def test_a_paycheck_that_never_had_it(self, seed_user, line):
        """A monthly bill of the next paycheck, which the bank takes the day before."""
        a_transaction(
            seed_user, name="Insurance", amount="150.00", period=a_later_period(seed_user),
        )
        early = line("Geico", "-150.00", posted_on=day_of(seed_user, 13))

        assert _certain(seed_user, [early]) == _ids(early)

    def test_a_paycheck_with_only_a_purchase_of_that_name(self, seed_user, line):
        """The bill starts next paycheck.  This one holds $20.00 bought beside it, in its row."""
        bill = recurring_item(
            seed_user, "bill", EVERY_PERIOD, a_later_period(seed_user).start_date, "150.00",
        )
        _added_to(bill, seed_user["bootstrap_period"], seed_user, "20.00")
        early = line("Landlord", "-150.00", posted_on=day_of(seed_user, 13))

        assert _certain(seed_user, [early]) == _ids(early)

    def test_a_purchase_planned_next_paycheck(self, seed_user, line):
        """$16.00 in one row with this paycheck's $20.00, and no share of it: it is the line."""
        now = a_plan(seed_user, "Books", "20.00")
        planned = _added_to(now.template, a_later_period(seed_user), seed_user, "16.00")
        early = line("Shop", "-16.00", posted_on=day_of(seed_user, 13))

        assert _certain(seed_user, [early]) == _ids(early)

        [suggested] = review_set(a_scope(seed_user)).proposals
        assert [row.row_id for row in suggested.rows] == [planned.id]

    def test_a_payment_still_on_its_way(self, seed_user, line):
        """Sent on this paycheck's last day, it is as likely the line as the next one's plan."""
        own, _following = _each_paycheck(seed_user, "bill")
        paid(own, on=day_of(seed_user, 13))

        assert _certain(
            seed_user, [line("Landlord", "-150.00", posted_on=day_of(seed_user, 15))],
        ) == EMPTY_LIST

    def test_a_bill_numbered_as_the_transfer_is(self, seed_user, line):
        """This paycheck holds a bill, and the next a transfer whose item has the bill's number."""
        bill = a_plan(seed_user, "Water", "45.00")
        _number_the_next("transfer_templates", bill.template_id)
        transfer = create_transfer(
            seed_user, seed_user["account"], savings_of(seed_user), a_later_period(seed_user),
            amount=Decimal("150.00"),
        )
        early = line("To savings", "-150.00", posted_on=day_of(seed_user, 13))

        assert transfer.transfer_template_id == bill.template_id
        assert _certain(seed_user, [early]) == _ids(early)


def _bought_before(seed_user, envelope, name, its_line):
    """Write down a purchase that *its_line* was matched to."""
    a_purchase(seed_user, envelope, amount=str(-its_line.amount), description=name)
    matched(its_line, events_of(envelope)[-1])


def _number_the_next(table, number):
    """Have the next row of *table* take *number*, as another table's can: each has its count."""
    db.session.execute(
        db.text(f"SELECT setval(pg_get_serial_sequence('budget.{table}', 'id'), :n, false)"),
        {"n": number},
    )


class TestAStoresNameLeftOver:
    """An amount he typed wrongly can be another store's line."""

    @pytest.mark.parametrize("store", ["Shell", None])
    def test_the_item_names_a_line_that_found_nothing(self, seed_user, line, store):
        """Food Lion is written down at $50.00 and was $54.12; another line's $50.00 took it.

        Made, it would leave $54.12 to be filed beside it: $104.12 for one shop of $54.12.
        """
        a_purchase(seed_user, an_envelope(seed_user), amount="50.00", description="Food Lion")
        shell = line(store, "-50.00")

        assert _certain(seed_user, [shell]) == _ids(shell)

        line("Food Lion", "-54.12")

        assert _certain(seed_user, [shell]) == EMPTY_LIST

    def test_that_line_has_an_item_of_its_own(self, seed_user, line):
        """Food Lion's $54.12 is written down too, so nothing is left over."""
        groceries = an_envelope(seed_user)
        for amount in ("50.00", "54.12"):
            a_purchase(seed_user, groceries, amount=amount, description="Food Lion")
        lines = [line(None, "-50.00"), line("Food Lion", "-54.12")]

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


class TestAnotherStoresItem:
    """It waits wherever Shekel knows whose the item is (a Decision on the card)."""

    def test_the_item_names_a_store_the_bank_has_named(self, seed_user, line):
        """Food Lion's $20.00 has not reached the bank, and Shell's $20.00 is here first."""
        a_purchase(seed_user, an_envelope(seed_user), amount="20.00", description="Food Lion")
        shell = line("Shell", "-20.00")

        assert _certain(seed_user, [shell]) == _ids(shell)

        a_merchant(seed_user, "Food Lion")

        assert _certain(seed_user, [shell]) == EMPTY_LIST

    def test_that_stores_own_line_has_another_item(self, seed_user, line):
        """$50.00 and $54.12 at Food Lion: its own line is one, and Shell's is not the other."""
        groceries = an_envelope(seed_user)
        for amount in ("50.00", "54.12"):
            a_purchase(seed_user, groceries, amount=amount, description="Food Lion")
        shell, food = line("Shell", "-50.00"), line("Food Lion", "-54.12")

        assert _certain(seed_user, [shell, food]) == _ids(food)

    @pytest.mark.parametrize("bank_says, needs_nobody", [
        ("AMAZON MKTPL", True), ("WALMART.COM", False), (None, True),
    ])
    def test_one_store_under_two_spellings(self, seed_user, line, bank_says, needs_nobody):
        """It begins with the same word.  That two names end alike says nothing."""
        a_merchant(seed_user, "Amazon.com")
        a_purchase(seed_user, an_envelope(seed_user), amount="20.00", description="Amazon.com")
        one = line(bank_says, "-20.00")

        assert _certain(seed_user, [one]) == (_ids(one) if needs_nobody else EMPTY_LIST)

    @pytest.mark.parametrize("bank_says, needs_nobody", [
        ("Walmart Supercenter", True), ("Shell", False),
    ])
    def test_he_writes_less_than_the_bank(self, seed_user, line, bank_says, needs_nobody):
        """He writes Walmart, where the bank's name for the store is WALMART.COM."""
        a_merchant(seed_user, "WALMART.COM")
        a_purchase(seed_user, an_envelope(seed_user), amount="20.00", description="Walmart")
        one = line(bank_says, "-20.00")

        assert _certain(seed_user, [one]) == (_ids(one) if needs_nobody else EMPTY_LIST)

    def test_an_apostrophe_is_no_part_of_a_spelling(self, seed_user, line):
        """One bank writes BJ's and another BJS."""
        a_merchant(seed_user, "BJ's Wholesale")
        a_purchase(
            seed_user, an_envelope(seed_user), amount="20.00", description="BJ's Wholesale",
        )
        one = line("BJS FUEL", "-20.00")

        assert _certain(seed_user, [one]) == _ids(one)

    def test_an_item_that_names_the_lines_store_and_another(self, seed_user, line):
        """Kroger, bought out of an envelope called Amazon."""
        a_merchant(seed_user, "Amazon")
        a_purchase(
            seed_user, an_envelope(seed_user, name="Amazon"), amount="20.00",
            description="Kroger",
        )
        one = line("Kroger", "-20.00")

        assert _certain(seed_user, [one]) == _ids(one)

    @pytest.mark.parametrize("store, needs_nobody", [("City", True), ("Food Lion", False)])
    def test_who_the_bill_was_paid_to_before(self, seed_user, line, store, needs_nobody):
        """Water does not name the city, and last paycheck's was matched to the city's line."""
        water = a_transaction(seed_user, name="Water", amount="45.00")
        following = generate_row_of(water.template, a_later_period(seed_user))
        matched(line("City", "-45.00"), water)
        one = line(store, "-45.00", posted_on=day_of(seed_user, 16))

        assert _certain(seed_user, [one]) == (_ids(one) if needs_nobody else EMPTY_LIST)
        assert following.template_id == water.template_id

    @pytest.mark.parametrize("store, needs_nobody", [("Sofa World", True), ("Food Lion", False)])
    def test_who_the_first_part_was_paid_to(self, seed_user, line, store, needs_nobody):
        """A $500.00 couch added by itself, $200.00 of it paid: the other $300.00 its shop's."""
        couch = a_plan(seed_user, "Couch", "500.00")
        first = paid_in_part(couch, Decimal("200.00"), on=day_of(seed_user, 3))
        matched(line("Sofa World", "-200.00"), first)
        rest = line(store, "-300.00", posted_on=day_of(seed_user, 9))

        assert _certain(seed_user, [rest]) == (_ids(rest) if needs_nobody else EMPTY_LIST)

    def test_a_store_learned_from_an_earlier_purchase(self, seed_user, line):
        """The bank also says WM SUPERCENTER for Walmart, which his Yes to one of them showed."""
        a_merchant(seed_user, "WALMART.COM")
        groceries = an_envelope(seed_user)
        a_purchase(seed_user, groceries, amount="20.00", description="Walmart")
        one = line("WM SUPERCENTER", "-20.00")

        assert _certain(seed_user, [one]) == EMPTY_LIST

        _bought_before(seed_user, groceries, "Walmart", line("WM SUPERCENTER", "-31.00"))

        assert _certain(seed_user, [one]) == _ids(one)

    @pytest.mark.parametrize("store, needs_nobody", [
        ("Cafe Uno", True), ("Deli", True), ("Shell", False),
    ])
    def test_who_a_purchase_of_the_same_name_was_at(self, seed_user, line, store, needs_nobody):
        """Lunch names no store.  Earlier ones were the cafe's, the deli's, and no store's."""
        meals = an_envelope(seed_user)
        for before, amount in (("Cafe Uno", "-9.00"), ("Deli", "-8.00"), (None, "-7.00")):
            _bought_before(seed_user, meals, "Lunch", line(before, amount))
        a_purchase(seed_user, meals, amount="12.00", description="Lunch")
        one = line(store, "-12.00")

        assert _certain(seed_user, [one]) == (_ids(one) if needs_nobody else EMPTY_LIST)

    @pytest.mark.parametrize("envelope, name", [("Home", "Coffee"), ("Work", "Lunch")])
    def test_another_purchase_says_nothing(self, seed_user, line, envelope, name):
        """One of another name, or of the same name in another envelope."""
        envelopes = {one: an_envelope(seed_user, name=one) for one in ("Home", "Work")}
        _bought_before(seed_user, envelopes[envelope], name, line("Cafe Uno", "-9.00"))
        a_purchase(seed_user, envelopes["Home"], amount="12.00", description="Lunch")
        one = line("Shell", "-12.00")

        assert _certain(seed_user, [one]) == _ids(one)

    def test_who_another_bill_of_the_same_name_was_paid_to(self, seed_user, line):
        """The car's insurance and the house's, both called Insurance and in one row."""
        matched(line("Geico", "-150.00"), a_plan(seed_user, "Insurance", "150.00"))
        a_plan(seed_user, "Insurance", "90.00")
        house = line("State Farm", "-90.00")

        assert _certain(seed_user, [house]) == _ids(house)

    def test_who_a_bill_of_the_same_number_was_paid_to(self, seed_user, line):
        """A transfer's item and a bill's can have one number, and are not one thing."""
        bill = a_plan(seed_user, "Water", "45.00")
        matched(line("City", "-45.00"), bill)
        _number_the_next("transfer_templates", bill.template_id)
        transfer = create_transfer(
            seed_user, seed_user["account"], savings_of(seed_user), seed_user["bootstrap_period"],
            amount=Decimal("150.00"),
        )
        saved = line("To savings", "-150.00")

        assert transfer.transfer_template_id == bill.template_id
        assert _certain(seed_user, [saved]) == _ids(saved)

    def test_who_a_payment_numbered_as_the_plan_went_to(self, seed_user, line):
        """Trash went to the city, by a payment whose number is the water bill's own."""
        water, trash = a_plan(seed_user, "Water", "45.00"), a_plan(seed_user, "Trash", "20.00")
        _number_the_next("financial_event_sides", water.id)
        matched(line("City", "-20.00"), trash)
        one = line("Waterworks", "-45.00")

        assert events_of(trash)[0].ref == water.id
        assert _certain(seed_user, [one]) == _ids(one)

    def test_what_an_envelope_was_once_matched_to_says_nothing(self, seed_user, line):
        """Last paycheck's was one $60.00 line.  A purchase from this one's is its own store's."""
        treats = a_transaction(seed_user, name="Treats", amount="60.00", is_envelope=True)
        matched(line("Market", "-60.00"), treats)
        following = generate_row_of(treats.template, a_later_period(seed_user))
        a_purchase(
            seed_user, following, amount="12.00", description="Cheese",
            purchased_on=day_of(seed_user, 15),
        )
        cheese = line("Dairy Shop", "-12.00", posted_on=day_of(seed_user, 16))

        assert _certain(seed_user, [cheese]) == _ids(cheese)

        [suggested] = review_set(a_scope(seed_user)).proposals
        assert suggested.rows[0].definition is None


def test_a_line_near_no_item_is_no_match(seed_user, line):
    """Nothing is suggested, so nothing is certain: the bill is a month off."""
    a_plan(seed_user, "Electricity", "180.00")
    line("Duke Energy", "-180.00", posted_on=day_of(seed_user, 0) + timedelta(days=45))

    assert _certain(seed_user, []) == EMPTY_LIST

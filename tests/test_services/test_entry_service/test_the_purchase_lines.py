"""One purchase as its list draws it: the figure's direction, its days, and which marks it bears.

Three facts about a purchase's account are easy to take for one another, so each is asked of
the purchases that tell them apart: whether the account is a card, whether it is a card other
than the one its row lives on, and whether it is the row's account at all.
"""

from datetime import timedelta
from decimal import Decimal
from functools import partial

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.services import entry_service, money_writer
from app.services.entry_service import (
    ListViewer,
    build_entry_lists_dict,
    build_entry_sums_dict,
)
from app.services.money_moved import recorded_load
from app.services.movement_account import owner_accounts
from app.services.pay_calendar import calendar_for
from tests._cards import add_card
from tests._events import bought, paid_in_part, shown, undone_by
from tests._plans import a_plan, day_of, savings_of
from tests._test_helpers import (
    an_entered_day,
    capture_sql_statements,
    generate_row_of,
    leftover_answer_for,
    make_expense_template,
    money_of,
    parts_of,
)


def _lists(envelopes):
    """Return a call that builds the list of each of *envelopes*, as a page shows their owner."""
    owner_id = envelopes[0].user_id
    return partial(
        build_entry_lists_dict, envelopes, _money(envelopes),
        calendar_for(owner_id), owner_accounts(owner_id), ListViewer(owner_id),
    )


def _cells(envelopes):
    """Return a call that builds what the cell of each of *envelopes* says."""
    return partial(
        build_entry_sums_dict, parts_of(*envelopes), _money(envelopes),
        owner_accounts(envelopes[0].user_id),
    )


def _list_of(envelope):
    """Return *envelope*'s purchase list as its owner is shown it."""
    db.session.commit()
    return _lists([envelope])()[envelope.id]


def _money(envelopes):
    """Return what each of *envelopes* was to cost and was spent on it, by its row's id."""
    return {row.id: money_of(row) for row in envelopes}


def _on_cc(envelope):
    """Return what *envelope*'s cell says is on CC."""
    [part] = parts_of(envelope)
    return _cells([envelope])()[part.key]["credit"]


def _marks(line):
    """Return *line*'s account as the list marks it."""
    return line.account_name, line.account_is_card, line.on_a_card


@pytest.fixture(name="groceries")
def _groceries(seed_user):
    """An open $500.00 Groceries envelope on checking."""
    return a_plan(seed_user, "Groceries", "500.00", is_envelope=True)


class TestALine:
    """What one line says of one purchase."""

    def test_a_purchase_the_bank_has_taken(self, groceries, seed_user):
        """$42.17 at Kroger, bought on the first day and posted two days later."""
        bought(
            groceries, Decimal("42.17"), day_of(seed_user), bank_day=day_of(seed_user, 2),
            description="Kroger",
        )

        (line,) = _list_of(groceries).lines

        assert (line.version, line.name) == (1, "Kroger")
        assert line.amount == Decimal("42.17")
        assert (line.bought_on, line.posted_on) == (day_of(seed_user), day_of(seed_user, 2))
        assert line.account_id == groceries.account_id
        assert line.match is None

    def test_one_a_bank_line_is_matched_to(self, groceries, seed_user):
        """$42.17, whose line posted two days after it was bought: the list names that match."""
        match = shown(
            bought(groceries, Decimal("42.17"), day_of(seed_user)), Decimal("-42.17"),
            day_of(seed_user, 2),
        )

        (line,) = _list_of(groceries).lines

        assert line.posted_on == day_of(seed_user, 2)
        assert line.match.match_id == undone_by(match)
        assert {line.match.line.line_id} == match.line_ids

    def test_a_refund_not_yet_posted(self, groceries, seed_user):
        """$12.00 back is -$12.00 in the plan's direction, and no day has been seen for it."""
        bought(groceries, Decimal("-12.00"), day_of(seed_user, 1))

        (line,) = _list_of(groceries).lines

        assert (line.amount, line.posted_on) == (Decimal("-12.00"), None)

    def test_one_saved_again(self, groceries, seed_user):
        """The edit door takes the line's id, and the version counts the saves."""
        bought(groceries, Decimal("4.00"), day_of(seed_user), description="Milk")
        (before,) = _list_of(groceries).lines
        entry_service.update_entry(
            before.id, groceries.user_id, description="Milk and eggs",
        )

        (line,) = _list_of(groceries).lines

        assert (line.id, line.name, line.version) == (before.id, "Milk and eggs", 2)


class TestThePaychecksOfAList:
    """Which paychecks a list names, and what it says was spent in each (ruling#8058).

    Groceries is planned for the second of three paychecks here, so one is before it.
    """

    @pytest.fixture(name="paychecks")
    def _paychecks(self, seed_periods):
        """The three: the one before Groceries', its own, and the one after."""
        return seed_periods[:3]

    @pytest.fixture(name="planned")
    def _planned(self, seed_user, paychecks):
        """An open $500.00 Groceries in the second."""
        return generate_row_of(
            make_expense_template(
                db.session, seed_user, amount="500.00", name="Groceries", is_envelope=True,
            ), paychecks[1],
        )

    def test_each_holds_what_was_bought_in_it_the_first_ones_first(self, planned, paychecks):
        """$5.00 the day before the payday; then $6.00 on it and $7.00 the day after, $13.00."""
        payday = paychecks[1].start_date
        for amount, after in (("7.00", 1), ("5.00", -1), ("6.00", 0)):
            bought(planned, Decimal(amount), payday + timedelta(days=after))

        listed = _list_of(planned)

        assert [
            (held.paycheck.period_id, held.spent, [line.amount for line in held.lines])
            for held in listed.paychecks
        ] == [
            (paychecks[0].id, Decimal("5.00"), [Decimal("5.00")]),
            (paychecks[1].id, Decimal("13.00"), [Decimal("6.00"), Decimal("7.00")]),
        ]
        assert [line.amount for line in listed.lines] == [
            Decimal("5.00"), Decimal("6.00"), Decimal("7.00"),
        ]

    def test_a_payment_counts_in_its_paychecks_total_and_makes_no_heading(
        self, planned, paychecks,
    ):
        """$6.00 bought and $10.00 paid in one paycheck is $16.00 there, as its cell says.

        The $3.00 paid in the paycheck after is no purchase, so the list names none for it.  No
        page records a payment on an envelope that holds a purchase, so the writer stages both.
        """
        bought(planned, Decimal("6.00"), paychecks[1].start_date)
        for amount, paycheck in (("10.00", paychecks[1]), ("3.00", paychecks[2])):
            money_writer.record(
                planned,
                (money_writer.NewSide(planned.account_id, an_entered_day(paycheck.start_date)),),
                money_writer.NewEvent(
                    Decimal(amount), planned.user_id, is_purchase=False, name=planned.name,
                ),
            )

        [held] = _list_of(planned).paychecks

        assert held.paycheck.period_id == paychecks[1].id
        assert (held.spent, len(held.lines)) == (Decimal("16.00"), 1)


class TestItsAccount:
    """Which account it was paid from, and which of the two card marks it bears."""

    def test_under_an_envelope_on_checking(self, groceries, seed_user):
        """From checking, from Savings and on the Visa: only the Visa's is on a card."""
        savings, visa = savings_of(seed_user), add_card(seed_user)
        for amount, account in (("1.00", None), ("2.00", savings), ("3.00", visa)):
            bought(groceries, Decimal(amount), day_of(seed_user), account=account)

        purchases = _list_of(groceries)

        assert [_marks(line) for line in purchases.lines] == [
            (seed_user["account"].name, False, False),
            ("Savings", False, False),
            ("Visa", True, True),
        ]
        assert _on_cc(groceries) == Decimal("3.00")

    def test_under_an_envelope_on_the_card_itself(self, seed_user):
        """Its money is on a card, and its form draws no tick, so it bears no card mark."""
        dining = a_plan(
            seed_user, "Dining", "80.00", is_envelope=True, account=add_card(seed_user),
        )
        bought(dining, Decimal("19.50"), day_of(seed_user))

        assert [_marks(line) for line in _list_of(dining).lines] == [("Visa", True, False)]
        assert _on_cc(dining) == Decimal("0")


@pytest.mark.parametrize("drawing", [_cells, _lists], ids=["the cells", "the lists"])
def test_a_page_reads_no_account_again_for_what_it_draws(seed_user, drawing):
    """The page's one read of the owner's accounts answers for every purchase it draws.

    Three envelopes of two purchases each on a card since archived, which the session forgets as
    soon as nothing holds it: everything the test made is dropped before the page is built.
    """
    visa = add_card(seed_user)
    envelopes = [
        a_plan(seed_user, name, "500.00", is_envelope=True)
        for name in ("Groceries", "Dining", "Gifts")
    ]
    for envelope in envelopes:
        for _ in range(2):
            bought(envelope, Decimal("10.00"), day_of(seed_user), account=visa)
    visa.is_active = False
    ids = [envelope.id for envelope in envelopes]
    db.session.commit()
    db.session.expunge_all()

    draw = drawing(
        db.session.query(Transaction).options(recorded_load())
        .filter(Transaction.id.in_(ids)).all(),
    )
    drawn, statements = capture_sql_statements(draw)

    assert len(drawn) == 3
    assert not [text for text, _bound in statements if "FROM budget.accounts" in text]


def test_a_payment_beside_them_is_on_the_card_too(seed_user):
    """$300.00 of $500.00 put on the Visa as a bill, and $20.00 bought on it since.

    Made an envelope between the two, it has $320.00 on CC.  The list holds the $20.00
    alone, and $180.00 is left of the $500.00.
    """
    visa = add_card(seed_user)
    groceries = a_plan(seed_user, "Groceries", "500.00")
    paid_in_part(groceries, Decimal("300.00"), on=day_of(seed_user), account=visa)
    groceries.template.leftover_answer_id = leftover_answer_for(is_envelope=True)
    db.session.flush()
    bought(groceries, Decimal("20.00"), day_of(seed_user), account=visa)

    drawn = _list_of(groceries)

    assert _on_cc(groceries) == Decimal("320.00")
    assert [line.amount for line in drawn.lines] == [Decimal("20.00")]
    assert drawn.money.left == Decimal("180.00")

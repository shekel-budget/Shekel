"""An import adds a charge that is exactly the rest of a paid bill to that bill (step#8039).

ruling#8048: "Add it by itself when you import, as your exact matches will work".

**The example**: checking has $1,000.00 and sets $350.00 aside in Unplanned.  Electric is planned
at $120.00 and the bank took $70.00 on Jan 17, which paid it.  The next import shows a charge of
$50.00 on Jan 19, read on Jan 20.  Added to the bill, Unplanned keeps its $350.00 and the paycheck
ends with $1,000.00 - $350.00 - $120.00 = $530.00.  Where anything else could be that $50.00 the
line waits, and no store's rule files it.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import StatusEnum
from app.extensions import db
from app.services.statement_match import file_new_swipes
from app.services.statement_match._waiting import Standing
from app.services.statement_match._words import text_of
from tests._another_charge import (
    JAN_19,
    a_line,
    bank_took,
    electric_and_a_statement,
    left_in_unplanned,
    paid_at_its_first_charge,
    taken_short,
)
from tests._electric_in_parts import (
    FIFTY,
    JAN_17,
    JAN_20,
    SEVENTY,
    paychecks_end,
    stands_at,
)
from tests._empty import EMPTY_TUPLE
from tests._events import match_on, paid, purchases_of, unmatched
from tests._ledger_rows import a_purchase, an_unpriced_bill
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, a_rule, an_import
from tests._test_helpers import add_txn, freeze_today, one_off_row_of
from tests.test_services.test_statement_match._the_page import only_line, waiting

from ._helpers import _story

_LEFT_OF_ELECTRIC = "it is exactly what was left of Electric, a bill you paid"


@pytest.fixture(name="books")
def _books(seed_user, seed_periods, monkeypatch):
    """Electric, $120.00 and nothing paid, read on Jan 20, with an import to hold lines."""
    freeze_today(monkeypatch, JAN_20)
    return electric_and_a_statement(seed_user, seed_periods)


def _imported(books, statement=None):
    """Run the import's door for the lines its statement was the first to show; what it did."""
    filing = file_new_swipes(
        a_scope(books.seed_user, books.account), (statement or books.statement).id,
    )
    db.session.commit()
    return filing


def _a_bill(books, name, planned):
    """Another bill of the paycheck the lines are in."""
    return add_txn(db.session, books.seed_user, books.periods[1], name, planned)


def _an_envelope(books, name="Subscriptions", period=None):
    """An open envelope, of the paycheck the charge is in unless told."""
    return one_off_row_of(
        period or books.periods[1], name=name, amount="300.00", is_envelope=True,
        user_id=books.seed_user["user"].id, account_id=books.account.id,
        scenario_id=books.seed_user["scenario"].id,
        transaction_type_id=books.bill.transaction_type_id,
    )


def _filed_nothing(filing):
    """Whether an import recorded nothing and was refused nothing."""
    return not (filing.matched.applied or filing.outcome.applied or filing.outcome.refused)


class TestItIsAddedByItself:
    """Nobody presses."""

    @pytest.mark.parametrize("on_a_card, ends", [(False, "530.00"), (True, "650.00")])
    def test_to_the_bill_and_not_out_of_unplanned(
        self, seed_user, seed_periods, monkeypatch, on_a_card, ends,
    ):
        """What a Yes stores.  On the card, $1,000.00 - $350.00 is left in checking."""
        freeze_today(monkeypatch, JAN_20)
        books = paid_at_its_first_charge(seed_user, seed_periods[1], on_a_card=on_a_card)

        filing = _imported(books)

        assert bank_took(books.bill) == [(JAN_17, SEVENTY), (JAN_19, FIFTY)], _story(filing)
        assert purchases_of(books.bill) == EMPTY_TUPLE
        assert left_in_unplanned(books) == Decimal("350.00")
        assert paychecks_end(books.bill) == Decimal(ends)
        assert match_on(books.second.id).filed_at_import

    def test_of_one_he_paid_two_weeks_before_the_charge(self, books):
        """Paid by him on Jan 4, which is 15 days before it, and by the bank on Jan 17."""
        bill = taken_short(books, paid_on=date(2026, 1, 4))
        a_line(books)

        filing = _imported(books)

        assert bank_took(bill) == [(JAN_17, SEVENTY), (JAN_19, FIFTY)], _story(filing)

    def test_it_is_counted_apart_from_what_a_rule_filed(self, books):
        """-$50.00 for the bill and -$20.00 by the rule are -$70.00 in all."""
        bill = taken_short(books)
        a_line(books)
        streaming = a_line(books, "-20.00", merchant="Netflix")
        a_rule(books.seed_user, "Netflix", template_id=_an_envelope(books).template_id)

        filing = _imported(books)

        assert (filing.outcome.bill_charge_count, filing.outcome.recorded_count) == (1, 1)
        assert (filing.filed_count, filing.filed_total) == (2, Decimal("-70.00"))
        assert (filing.bill_charges_total, filing.rules_total) == (
            Decimal("-50.00"), Decimal("-20.00"),
        )
        assert [one.charged_bill for one in filing.outcome.bill_charges] == [bill.name]
        assert match_on(streaming.id).filed_at_import

    def test_its_undo_leaves_the_bill_paid(self, books):
        """As the undo of one he pressed does, and the line then says what it is the rest of."""
        bill = taken_short(books)
        line = a_line(books)
        _imported(books)

        unmatched(match_on(line.id))
        db.session.commit()

        assert bank_took(bill) == [(JAN_17, SEVENTY)]
        assert stands_at(bill, StatusEnum.DONE)
        assert text_of(only_line(books.seed_user).suggested_add.says) == (
            "the rest of Electric, $50.00 of $120.00"
        )

    def test_beside_a_match_of_the_same_import(self, books):
        """The match is made first, and the charge is still the rest of Electric."""
        bill = taken_short(books)
        water = _a_bill(books, "Water", "45.00")
        a_line(books)
        a_line(books, "-45.00")

        filing = _imported(books)

        assert filing.matched.applied_count == 1, _story(filing)
        assert bank_took(water) == [(JAN_19, Decimal("45.00"))]
        assert bank_took(bill) == [(JAN_17, SEVENTY), (JAN_19, FIFTY)]


class TestItWaits:
    """Something else could be this money, so he is asked."""

    def test_both_charges_came_in_one_file(self, books):
        """He marked it paid at $70.00; the import matches that one and asks about the other."""
        paid(books.bill, on=JAN_17, amount=SEVENTY)
        first, second = a_line(books, "-70.00", JAN_17), a_line(books)

        filing = _imported(books)

        assert match_on(first.id).filed_at_import, _story(filing)
        assert bank_took(books.bill) == [(JAN_17, SEVENTY)]
        line = only_line(books.seed_user)
        assert (line.line.line_id, line.standing) == (second.id, Standing.ALONE)

    def test_a_charge_left_from_an_earlier_import(self, books):
        """It is his to answer (ruling#7981), and the newer import has a line of its own."""
        bill = taken_short(books)
        a_line(books)
        newer = an_import(books.seed_user)
        a_bank_line(
            books.seed_user, newer, amount="-9.00", posted_on=JAN_19, description="POWER CO",
        )

        filing = _imported(books, newer)

        assert _filed_nothing(filing)
        assert bank_took(bill) == [(JAN_17, SEVENTY)]

    @pytest.mark.parametrize("store, added", [
        ("POWER COMPANY", True), ("Power Co", True), ("Shell", False), (None, True),
    ])
    def test_another_stores_charge(self, books, store, added):
        """Who Electric is paid to is known from its first charge."""
        bill = taken_short(books, merchant="Power Co")
        a_line(books, merchant=store)

        filing = _imported(books)

        assert (len(bank_took(bill)) == 2) is added, _story(filing)
        assert _filed_nothing(filing) is not added

    def test_two_charges_of_that_amount(self, books):
        """Either could be Electric's."""
        bill = taken_short(books)
        a_line(books)
        a_line(books, sequence_in_group=1)

        assert _filed_nothing(_imported(books))
        assert bank_took(bill) == [(JAN_17, SEVENTY)]

    def test_another_that_waits_from_an_earlier_import(self, books):
        """Every waiting line counts, whether or not this import may answer it."""
        bill = taken_short(books)
        a_line(books)
        newer = an_import(books.seed_user)
        a_bank_line(
            books.seed_user, newer, amount="-50.00", posted_on=date(2026, 1, 18),
            description="POWER CO",
        )

        assert _filed_nothing(_imported(books, newer))
        assert bank_took(bill) == [(JAN_17, SEVENTY)]

    def test_two_bills_with_that_much_left(self, books):
        """Gas is planned at $120.00 too, and the bank took $70.00 of it."""
        taken_short(books)
        taken_short(books, _a_bill(books, "Gas", "120.00"), sequence_in_group=1)
        a_line(books)

        assert _filed_nothing(_imported(books))
        assert only_line(books.seed_user).standing is Standing.UNANSWERED

    @pytest.mark.parametrize("line_on, bought_on", [
        # Too far from the charge of Jan 19 to be it, on a line near enough to be Electric's.
        (date(2026, 1, 5), date(2026, 1, 2)),
        # Near enough to be the charge of Jan 19, on a line too far off to be Electric's.
        (date(2026, 1, 2), date(2026, 1, 5)),
    ])
    def test_another_line_with_a_suggestion_of_its_own(self, books, line_on, bought_on):
        """$50.00 he wrote down is suggested for the older line, and either could be wrong."""
        bill = taken_short(books)
        a_purchase(
            books.seed_user, _an_envelope(books, "Fuel", books.periods[0]), amount="50.00",
            description="Shell", purchased_on=bought_on,
        )
        older, charge = a_line(books, on=line_on), a_line(books)

        assert _filed_nothing(_imported(books))
        assert bank_took(bill) == [(JAN_17, SEVENTY)]
        page = {one.line.line_id: one for one in waiting(books.seed_user).lines}
        assert page[older.id].suggested is not None
        assert text_of(page[charge.id].suggested_add.says) == (
            "the rest of Electric, $50.00 of $120.00"
        )

    def test_an_item_of_the_same_store_at_another_amount(self, books):
        """He may have written this very charge down at $47.00."""
        bill = taken_short(books)
        a_purchase(
            books.seed_user, _an_envelope(books, "Utilities"), amount="47.00",
            description="Power Co", purchased_on=JAN_19,
        )
        a_line(books, merchant="Power Co")

        assert _filed_nothing(_imported(books))
        assert bank_took(bill) == [(JAN_17, SEVENTY)]

    def test_an_item_nothing_can_price(self, books):
        """It could be this money, and nobody can say."""
        bill = taken_short(books)
        an_unpriced_bill(books.seed_user, books.account, period=books.periods[1])
        a_line(books)

        assert _filed_nothing(_imported(books))
        assert bank_took(bill) == [(JAN_17, SEVENTY)]


@pytest.mark.parametrize("is_short", [True, False])
def test_an_exact_match_waits_where_the_line_could_be_the_rest(books, is_short):
    """Phone is planned at $50.00, and the $50.00 is Phone's or the rest of Electric."""
    phone = _a_bill(books, "Phone", "50.00")
    if is_short:
        taken_short(books)
    a_line(books)

    filing = _imported(books)

    assert filing.matched.applied_count == (0 if is_short else 1), _story(filing)
    assert stands_at(phone, StatusEnum.PROJECTED if is_short else StatusEnum.DONE)


class TestAStoresRule:
    """It files no charge that is exactly the rest of a bill."""

    @pytest.fixture(name="envelope")
    def _envelope(self, books):
        """Subscriptions, where Power Co's charges go by his rule."""
        envelope = _an_envelope(books)
        a_rule(books.seed_user, "Power Co", template_id=envelope.template_id)
        db.session.commit()
        return envelope

    def test_is_not_asked_where_the_charge_is_added(self, books, envelope):
        """Nor is the line said to have been held back."""
        bill = taken_short(books, merchant="Power Co")
        a_line(books, merchant="Power Co")

        filing = _imported(books)

        assert bank_took(bill) == [(JAN_17, SEVENTY), (JAN_19, FIFTY)], _story(filing)
        assert purchases_of(envelope) == EMPTY_TUPLE
        assert filing.withheld == EMPTY_TUPLE

    def test_files_any_other_charge_of_the_store(self, books, envelope):
        """$30.00 is not what was left, and the bill is then a button (ruling#8048)."""
        taken_short(books, merchant="Power Co")
        a_line(books, "-30.00", merchant="Power Co")

        filing = _imported(books)

        assert [one.amount for one in purchases_of(envelope)] == [Decimal("30.00")]
        assert filing.withheld == EMPTY_TUPLE

    def test_is_held_back_from_the_second_charge_of_one_file(self, books, envelope):
        """The first one's match made the bill short, and the second is then asked about."""
        paid(books.bill, on=JAN_17, amount=SEVENTY)
        a_line(books, "-70.00", JAN_17, merchant="Power Co")
        second = a_line(books, merchant="Power Co")

        filing = _imported(books)

        assert purchases_of(envelope) == EMPTY_TUPLE
        assert [(one.line.line_id, one.reason) for one in filing.withheld] == [
            (second.id, _LEFT_OF_ELECTRIC),
        ]
        assert only_line(books.seed_user).suggested_add.bill_id == books.bill.id

    def test_is_held_back_from_two_charges_that_fit_one_bill(self, books, envelope):
        """The page suggests neither the rule nor the bill, and has a button for the bill."""
        bill = taken_short(books, merchant="Power Co")
        a_line(books, merchant="Power Co")
        a_line(books, merchant="Power Co", sequence_in_group=1)

        filing = _imported(books)

        assert purchases_of(envelope) == EMPTY_TUPLE
        assert [one.reason for one in filing.withheld] == [_LEFT_OF_ELECTRIC] * 2
        for line in waiting(books.seed_user).lines:
            assert (line.standing, line.suggested_add) == (Standing.UNANSWERED, None)
            assert [one.transaction_id for one in line.choices.adding.bills] == [bill.id]
            assert line.choices.adding.envelopes[0].value == str(envelope.id)
            assert line.choices.reasons == (
                f"Your rule for this store didn't add this one: {_LEFT_OF_ELECTRIC}.  Say "
                "first whether it is part of a bill.",
            )

    @pytest.mark.usefixtures("envelope")
    @pytest.mark.parametrize("name, said", [
        ("Gas", "it is exactly what was left of one of 2 bills you paid: Electric and Gas"),
        ("Electric", "it is exactly what was left of one of 2 bills you paid: Electric"),
    ])
    def test_is_held_back_from_a_charge_that_fits_two_bills(self, books, name, said):
        """It names each name once."""
        taken_short(books, merchant="Power Co")
        taken_short(books, _a_bill(books, name, "120.00"), sequence_in_group=1)
        a_line(books, merchant="Power Co")

        filing = _imported(books)

        assert [one.reason for one in filing.withheld] == [said]

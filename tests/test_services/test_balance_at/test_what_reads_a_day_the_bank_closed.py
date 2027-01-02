"""
Shekel Budget App -- what reads a card's day once it goes by the bank's own balance

Step#7917.  ``test_a_day_the_cards_bank_has_closed.py`` holds when a card's day goes by the
bank's balance and what it is set to.  This is what follows from it:

* what the card's next payment asks, and so what checking is left with, and how much of one
  nobody marked had gone (:class:`TestItsPayments`);
* what its typed balances are said to have missed (:class:`TestWhatHisBalancesMissed`);
* the figure the balance form compares a new one with (:class:`TestTheFormsFigure`);
* what a screen that names the day is told (:class:`TestTheDoorsAScreenAsks`);
* the books and the what-if without a movement (:class:`TestTheBooks`);
* interest charged at a close and cash back the card redeems by itself, near the day
  (:class:`TestInterestAndCashBack`).

**The one example**, unless a test says otherwise: $0.00 typed for Jan 20 at noon, a $30.00
bill posted that evening, and the file of Jan 24 that shows it.  By what was typed the card
owes $0.00 from Jan 20 on, and by the bank $30.00.
"""

from decimal import Decimal

import pytest

from app.enums import CardItemKindEnum
from app.extensions import db
from app.services.balance_at import (
    as_its_day_stands,
    cash_anchor_history,
    cash_balance_at,
    cash_balance_without_movement,
    records_balance_at,
    set_by_the_bank,
    statement_closed_on,
    unexplained_drop,
)
from app.services.balance_at._cash_fold import assembled_fold
from app.services.cash_ledger import resolve_anchor
from tests._card_charges import post_charge, visa_at_29_owing_800
from tests._card_files import CardWithFiles, answered, feb, jan, visa_with_files
from tests._card_items import charged_under
from tests._card_payments import (
    cancel_payment_due,
    checking_and_card,
    payday_payoff,
    payment_price,
)
from tests._card_terms import visa_earning_cash_back
from tests._events import purchases_of, unmatched
from tests._ledger_reads import linked_key_of, linked_net_by_date, trial_balance

_ZERO = Decimal("0.00")
_30 = Decimal("30.00")


@pytest.fixture(name="visa")
def _visa(seed_user, seed_periods):
    """A Visa owing nothing, its books open before every day here."""
    return visa_with_files(seed_user, seed_periods)


class TestItsPayments:
    """What the next one asks, and how much of one nobody marked a typed balance shows went."""

    def test_it_asks_what_is_owed_and_checking_pays_it(self, seed_user, visa):
        """Jan 30's asks $30.00 and leaves checking $970.00; the match undone, $0.00 and $1,000.00.

        Jan 2's and Jan 16's payments are cancelled, so Jan 30's is the next one.
        """
        payoff = payday_payoff(seed_user, visa.card)
        for payday in (jan(2), jan(16)):
            cancel_payment_due(payoff, payday)
        match = visa.types_0_and_30_posts_that_evening()

        assert payment_price(payoff, jan(30), jan(24)) == _30
        assert checking_and_card(seed_user, visa.card, jan(24), jan(30)) == (
            Decimal("970.00"), _ZERO,
        )

        unmatched(match)
        db.session.commit()

        assert payment_price(payoff, jan(30), jan(24)) == _ZERO
        assert checking_and_card(seed_user, visa.card, jan(24), jan(30)) == (
            Decimal("1000.00"), _ZERO,
        )

    def test_a_late_line_is_no_part_of_one_nobody_marked(self, seed_user, visa):
        """$900.00 asked Jan 16 and never sent: $900.00 typed Jan 28, and $30.00 that evening.

        The first balance typed after a statement's due date says how much of it went.
        The records come to ``900 + 30 = $930.00``, so the $900.00 typed read as $30.00 of
        the payment gone.  The bank's $930.00 says that none of it went.
        """
        visa.charged("900.00")
        payday_payoff(seed_user, visa.card)
        bill = visa.bill("30.00", jan(28))
        visa.types("900.00", jan(28))

        def went():
            statement = statement_closed_on(visa.card, visa.pass_at(jan(29)), jan(5))
            return statement.paid_with.payments

        assert went() == _30

        [line] = visa.file("930.00", (jan(28), "-30.00"), through=jan(29))
        answered(line, bill)

        assert went() == _ZERO


class TestWhatHisBalancesMissed:
    """A balance typed before the day's last line missed nothing once that line is read."""

    def test_nothing_is_left_unexplained(self, visa):
        """$0.00 typed where the records hold the $30.00 bill: $30.00, until its line is matched.

        A payment of $30.00 nobody marked would leave the same, so he is asked about one.
        """
        bill = visa.bill("30.00", jan(20))
        visa.types("0.00", jan(20))
        assert unexplained_drop(visa.card, visa.pass_at()).by == _30

        [line] = visa.file("30.00", (jan(20), "-30.00"), through=jan(24))
        answered(line, bill)

        assert unexplained_drop(visa.card, visa.pass_at()) is None

    def test_no_statement_says_the_card_went_down(self, seed_user, seed_periods):
        """$800.00 of Jan 3 on the Jan 5 statement, and $800.00 typed for Jan 20 at noon.

        The $30.00 bill made the records $830.00, so the statement said a balance had
        lowered the card by $30.00 since.  The bank's $830.00 lowered it by nothing.
        """
        visa = CardWithFiles(
            seed_user, seed_periods, visa_at_29_owing_800(seed_user, seed_periods),
        )
        bill = visa.bill("30.00", jan(20))
        visa.types("800.00", jan(20))
        typed = statement_closed_on(visa.card, visa.pass_at(jan(24)), jan(5))
        assert typed.lowered_by_true_ups.by == _30

        [line] = visa.file("830.00", (jan(20), "-30.00"), through=jan(24))
        answered(line, bill)

        by_the_bank = statement_closed_on(visa.card, visa.pass_at(jan(24)), jan(5))
        assert by_the_bank.lowered_by_true_ups is None

    def test_his_own_figure_stays_in_the_history(self, visa):
        """$0.00 is what he typed; the records held the $30.00 and nothing was corrected."""
        visa.types_0_and_30_posts_that_evening()

        row = cash_anchor_history(visa.card, visa.pass_at()).rows[0]

        assert (row.recorded, row.by_the_bank, row.ledger, row.correction) == (
            _ZERO, -_30, -_30, _ZERO,
        )


class TestTheFormsFigure:
    """What the balance form says the records come to, before a new balance is typed."""

    def test_a_later_days_goes_on_from_the_bank(self, visa):
        """For Jan 22 they come to $30.00, where they came to the $0.00 typed."""
        visa.types_0_and_30_posts_that_evening()

        assert records_balance_at(visa.card, visa.pass_at(), jan(22)).balance == -_30

    def test_two_typed_that_day_count_the_line_once(self, visa):
        """$0.00 at noon and $30.00 at night, both set to the bank's $30.00: $30.00.

        The second adds what the records took in between the two, which is nothing.
        Measured from the $0.00 typed it would be $30.00 more, $60.00 in all.
        """
        visa.types_0_and_30_posts_that_evening(then_types="30.00")

        assert records_balance_at(visa.card, visa.pass_at(), jan(20)).balance == -_30


class TestTheDoorsAScreenAsks:
    """What a screen naming one day, or one balance, is told it goes by."""

    def test_the_last_balance_typed_for_the_day_answers(self, visa):
        """$0.00 at noon, and $35.00 that night, which none of the day's lines explains.

        $35.00 is what the day goes by while it may hold a payment still to post, whatever
        the $0.00 before it would have been set to.
        """
        visa.types_0_and_30_posts_that_evening(then_types="35.00")

        assert set_by_the_bank(visa.card, visa.pass_at(), jan(20)) is None
        assert visa.owed(jan(20)) == ["35.00"]

    def test_a_day_nothing_was_typed_for_has_none(self, visa):
        """Jan 20 is set by the file; Jan 19 and 21 were never typed, so nothing sets them."""
        visa.types_0_and_30_posts_that_evening()

        assert [
            set_by_the_bank(visa.card, visa.pass_at(), day)
            for day in (jan(19), jan(20), jan(21))
        ] == [None, -_30, None]

    def test_the_balance_a_screen_starts_from(self, visa):
        """The last one typed, at the file's figure and for the same day."""
        visa.types_0_and_30_posts_that_evening()
        typed = resolve_anchor(visa.card)

        stands = as_its_day_stands(visa.card, visa.pass_at(), typed)

        assert (typed.balance, stands.balance) == (_ZERO, -_30)
        assert stands.observed_on == typed.observed_on == jan(20)


class TestTheBooks:
    """What reads the card beside its balance says the same."""

    def test_the_posted_books_hold_what_the_card_owes(self, visa):
        """$800.00 owed, $200.00 sent and in the $600.00 typed Jan 17, $30.00 late: $630.00.

        ``test_a_day_the_cards_bank_has_closed.py`` works it.  The books' lines through each
        day sum to what the card's balance is that day, and every line has its counter line.
        """
        visa.types_600_with_200_sent_and_30_posts_that_evening()

        nets = linked_net_by_date(
            db.session, linked_key_of(db.session, visa.card.id),
            visa.seed_user["scenario"].id,
        )

        held = [
            sum((net for on, net in nets.items() if on <= day), _ZERO)
            for day in (jan(16), jan(17), jan(19), jan(24))
        ]
        assert held == [Decimal("-800.00"), *[Decimal("-630.00")] * 3]
        assert trial_balance(db.session) == _ZERO

    def test_a_movement_left_out_leaves_the_day_as_the_bank_has_it(self, visa):
        """$20.00 charged Jan 3, $20.00 typed for Jan 20 and $30.00 that evening: $50.00.

        Without the $20.00, which the file begins after, nothing is owed on Jan 19 and the
        bank's $50.00 on Jan 20 all the same: what a paid bill's undo asks.
        """
        visa.charged("20.00")
        bill = visa.bill("30.00", jan(20))
        visa.types("20.00", jan(20))
        [line] = visa.file("50.00", (jan(20), "-30.00"), through=jan(24))
        answered(line, bill)
        ctx = visa.pass_at()
        [charge] = [
            share.side.id for share in assembled_fold(visa.card, ctx).walk.moved
            if share.amount == Decimal("-20.00")
        ]

        def without_it(day):
            return cash_balance_without_movement(visa.card, ctx, day, charge)

        assert cash_balance_at(visa.card, ctx, jan(20)) == Decimal("-50.00")
        assert [without_it(jan(19)), without_it(jan(20))] == [_ZERO, Decimal("-50.00")]


class TestInterestAndCashBack:
    """What a card is charged and redeems by itself stands once beside the bank's balance."""

    def test_interest_posted_that_night_is_counted_once(self, seed_user, seed_periods):
        """$800.00 never paid, $800.00 typed for the Feb 5 close, $19.94 charged that night.

        ``test_what_the_bank_shows_replaces_interest.py`` works the $19.94, and Mar 5's
        $18.44 on ``800 + 19.94``: $838.38.
        """
        visa = CardWithFiles(
            seed_user, seed_periods, visa_at_29_owing_800(seed_user, seed_periods),
        )
        visa.types("800.00", feb(5))
        [line] = visa.file("819.94", (feb(5), "-19.94"), through=feb(7))
        [interest] = purchases_of(charged_under(
            seed_user, seed_periods, visa.card, CardItemKindEnum.INTEREST,
            ("19.94", feb(5), None),
        ))
        answered(line, interest)

        assert visa.owed(feb(4), feb(5), feb(10), feb(28), as_of=feb(28)) == [
            "800.00", "819.94", "819.94", "819.94",
        ]
        [mar_5] = visa.owed(feb(28).replace(month=3, day=5), as_of=feb(28))
        assert mar_5 == "838.38"

    def test_cash_back_redeemed_before_the_day_is_in_the_banks(self, seed_user, seed_periods):
        """$1,250.00 of Feb 3 redeems $25.00 on Feb 4; $1,225.00 typed Feb 10, $30.00 late.

        ``1,225 + 30 = $1,255.00``, which the bank held, its $25.00 taken off already.
        """
        visa = CardWithFiles(seed_user, seed_periods, visa_earning_cash_back(seed_user))
        post_charge(seed_user, visa.card, seed_periods[2], "1250.00", feb(3))
        bill = visa.bill("30.00", feb(10))
        visa.types("1225.00", feb(10))
        [line] = visa.file(
            "1255.00", (feb(10), "-30.00"), begins=feb(5), through=feb(12),
        )
        answered(line, bill)

        assert visa.owed(feb(4), feb(9), feb(10), feb(12), as_of=feb(12)) == [
            "1225.00", "1225.00", "1255.00", "1255.00",
        ]

    def test_cash_back_the_late_line_brings_comes_off_after_it(self, seed_user, seed_periods):
        """$1,000.00 of Feb 3 is $23.00 of cash back; $100.00 late on Feb 10 makes it $25.00.

        So the card redeems $25.00 on Feb 11, which its file shows and nobody has answered:
        the bank held ``1,075 + 25 = $1,100.00`` on Feb 10, and $1,075.00 is owed after it.
        """
        visa = CardWithFiles(seed_user, seed_periods, visa_earning_cash_back(seed_user))
        post_charge(seed_user, visa.card, seed_periods[2], "1000.00", feb(3))
        bill = visa.bill("100.00", feb(10))
        visa.types("1000.00", feb(10))
        late, _redeemed = visa.file(
            "1075.00", (feb(10), "-100.00"), (feb(11), "25.00"),
            begins=feb(5), through=feb(12),
        )
        answered(late, bill)

        assert visa.owed(feb(9), feb(10), feb(11), feb(12), as_of=feb(12)) == [
            "1000.00", "1100.00", "1075.00", "1075.00",
        ]

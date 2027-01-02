"""
Shekel Budget App -- a card's day goes by the bank's own balance once a file has shown it whole

Step#7917.  A balance typed for a card is what its website said at a moment of the day, and
the card counted it as what was owed at the day's end.  $0.00 typed for Jan 20 at noon and
$30.00 posted that evening: the card read $0.00 from Jan 20 on, until a balance was typed
again.

The rule is ``balance_at._closed_days``, and each part of it has its class here:

* one file covers the day and the one after (:class:`TestTheBankHasClosedTheDay`);
* every line through the day is matched or skipped (:class:`TestItsLinesAreAnswered`);
* what was typed is explained by the day's own lines, or has had time to be
  (:class:`TestWhatWasTypedIsExplained`);
* the day is then set to the bank's balance, with the money the typed one held and the bank
  took later, and without what the bank took and the typed one did not hold
  (:class:`TestTheFigure`);
* each balance typed is asked by itself (:class:`TestSeveralBalances`), and of a card alone.

What reads the figure is ``test_what_reads_a_day_the_bank_closed.py``'s.

**The card's first file begins Jan 5** and says what was owed at the end of its last day, so
what the bank held on any day is that figure with the lines after the day taken back out.
Every read is held at Jan 31, and every figure is dollars owed: one below zero is in credit.
"""

from decimal import Decimal

import pytest

from app.extensions import db
from app.models.statement_import import StatementImport
from app.services.balance_at import cash_balance_at
from app.services.balance_at._cash_fold import assembled_fold
from app.services.statement_import import delete_import, remove_line
from tests._card_files import CardWithFiles, answered, jan, visa_with_files
from tests._card_terms import visa_opened_owing
from tests._empty import EMPTY_DICT, EMPTY_LIST
from tests._events import in_balance, unmatched
from tests._test_helpers import create_hysa_account
from tests._typed_balances import last_balance_typed


@pytest.fixture(name="visa")
def _visa(seed_user, seed_periods):
    """A Visa owing nothing, its books open before every day here."""
    return visa_with_files(seed_user, seed_periods)


def _by_the_bank(visa):
    """``(day, what it is set to)`` for each typed balance whose day goes by the bank."""
    walk = assembled_fold(visa.card, visa.pass_at()).walk
    return [
        (anchor.observed_on.civil.day, str(-walk.set_by_bank[anchor.anchor_id]))
        for anchor in walk.anchor_facts if anchor.anchor_id in walk.set_by_bank
    ]


class TestTheWorkedExample:
    """$0.00 typed for Jan 20 at noon; $30.00 posts that evening; the file of Jan 24 shows it."""

    _DAYS = (jan(19), jan(20), jan(22), jan(24))
    _AS_TYPED = ["0.00"] * 4
    _BY_THE_BANK = ["0.00", "30.00", "30.00", "30.00"]

    def test_the_line_answered_the_day_is_the_banks(self, visa):
        """$0.00 until the line is answered, and $30.00 from Jan 20 on once it is.

        The file says $30.00 on Jan 24 and no line follows Jan 20, so the bank held $30.00
        on Jan 20 too; $0.00 typed is that less the $30.00 line.  The bill it is matched to
        was inside the $0.00 by its date, as every bill on the card is (ruling#2926).
        """
        bill = visa.bill("30.00", jan(20))
        visa.types("0.00", jan(20))
        assert visa.owed(*self._DAYS) == self._AS_TYPED

        [line] = visa.file("30.00", (jan(20), "-30.00"), through=jan(24))
        assert visa.owed(*self._DAYS) == self._AS_TYPED
        assert _by_the_bank(visa) == EMPTY_LIST

        answered(line, bill)
        assert visa.owed(*self._DAYS) == self._BY_THE_BANK
        assert _by_the_bank(visa) == [(20, "30.00")]

    def test_the_match_undone_the_typed_balance_is_back(self, visa):
        """Undone, the line is nobody's again and Jan 20 is the $0.00 typed."""
        match = visa.types_0_and_30_posts_that_evening()
        assert visa.owed(*self._DAYS) == self._BY_THE_BANK

        unmatched(match)
        db.session.commit()

        assert visa.owed(*self._DAYS) == self._AS_TYPED

    def test_the_file_deleted_the_typed_balance_is_back(self, visa):
        """Its line, its balance and the match go with it: Jan 20 is the $0.00 typed."""
        visa.types_0_and_30_posts_that_evening()
        assert visa.owed(*self._DAYS) == self._BY_THE_BANK

        [statement] = db.session.query(StatementImport).all()
        delete_import(statement.id, visa.card.user_id, visa.card.id)
        db.session.commit()

        assert visa.owed(*self._DAYS) == self._AS_TYPED

    def test_a_charge_and_money_back_that_evening(self, visa):
        """$2.00 spent and $12.00 given back after the $0.00: $10.00 in credit, then $80.00 owed.

        The file says $80.00 on Jan 24, its $90.00 of Jan 21 the last line: on Jan 20 the
        bank held ``80 - 90 = -10``.  The card read $10.00 too much owed on each day.
        """
        visa.types("0.00", jan(20))
        lines = visa.file(
            "80.00", (jan(20), "-2.00"), (jan(20), "12.00"), (jan(21), "-90.00"),
            through=jan(24),
        )
        made = visa.buys(("2.00", jan(19)), ("-12.00", jan(18)), ("90.00", jan(21)))
        for line, purchase in zip(lines, made, strict=True):
            answered(line, purchase)

        assert visa.owed(jan(19), jan(20), jan(21), jan(24)) == [
            "0.00", "-10.00", "80.00", "80.00",
        ]


class TestTheBankHasClosedTheDay:
    """One and the same file covers the day and the one after it, and says a balance."""

    @pytest.mark.parametrize(("last", "owed"), [
        (jan(20), "0.00"), (jan(21), "30.00"),
    ], ids=["it ends on the day", "it holds the day after"])
    def test_a_file_that_ends_on_the_day_may_be_of_that_noon(self, visa, last, owed):
        """One taken on Jan 20 says nothing of what posted after it; one taken on Jan 21 does."""
        visa.types_0_and_30_posts_that_evening(through=last)

        assert visa.owed(jan(20), jan(24)) == [owed, owed]

    def test_two_files_that_meet_after_it_do_not_close_it(self, visa):
        """Jan 5 to 20 and Jan 21 to 24: what posted late on Jan 20 may be on neither."""
        visa.types_0_and_30_posts_that_evening(through=jan(20))
        visa.file("30.00", begins=jan(21), through=jan(24))

        assert visa.owed(jan(20), jan(24)) == ["0.00", "0.00"]

    def test_a_file_that_says_no_balance_does_not(self, visa):
        """Lines alone say what moved and never what was owed."""
        bill = visa.bill("30.00", jan(20))
        visa.types("0.00", jan(20))
        [line] = visa.file(None, (jan(20), "-30.00"), through=jan(24))
        answered(line, bill)

        assert visa.owed(jan(20), jan(24)) == ["0.00", "0.00"]

    def test_the_file_of_that_noon_said_what_was_typed(self, visa):
        """A file of Jan 20 says $0.00 owed, so does he, and $30.00 posts that evening.

        The file to Jan 24 holds the line and says $30.00, so Jan 20 closed at $30.00: the
        first file's own balance was of its noon too.
        """
        bill = visa.bill("30.00", jan(20))
        visa.file("0.00", through=jan(20))
        visa.types("0.00", jan(20))
        [line] = visa.file("30.00", (jan(20), "-30.00"), through=jan(24))
        assert visa.owed(jan(20), jan(24)) == ["0.00", "0.00"]

        answered(line, bill)

        assert visa.owed(jan(19), jan(20), jan(24)) == ["0.00", "30.00", "30.00"]

    def test_a_line_removed_from_the_day_after_opens_it_again(self, visa):
        """Jan 21's $7.00 taken off: no file covers Jan 21 any more, nor closes Jan 20."""
        bill = visa.bill("30.00", jan(20))
        visa.types("0.00", jan(20))
        late, after = visa.file(
            "37.00", (jan(20), "-30.00"), (jan(21), "-7.00"), through=jan(24),
        )
        answered(late, bill)
        assert visa.owed(jan(20)) == ["30.00"]

        remove_line(after.id, visa.card.user_id, visa.card.id)
        db.session.commit()

        assert visa.owed(jan(20)) == ["0.00"]


class TestItsLinesAreAnswered:
    """Every line from the day after the books opened through the day is matched or skipped."""

    def test_an_earlier_line_holds_the_day_back_until_it_is(self, visa):
        """$5.00 of Jan 12 on no record: $5.00 typed stands until it is skipped, then $35.00.

        The bank held ``5 + 30 = $35.00`` on Jan 20, and $5.00 is that less the $30.00.
        """
        bill = visa.bill("30.00", jan(20))
        visa.types("5.00", jan(20))
        older, late = visa.file(
            "35.00", (jan(12), "-5.00"), (jan(20), "-30.00"), through=jan(24),
        )
        answered(late, bill)
        assert visa.owed(jan(20), jan(24)) == ["5.00", "5.00"]

        visa.skips(older)

        assert visa.owed(jan(20), jan(24)) == ["35.00", "35.00"]

    def test_the_days_own_line_may_be_skipped(self, visa):
        """$30.00 he does not budget for is owed all the same: skipped, Jan 20 is $30.00."""
        visa.types("0.00", jan(20))
        [line] = visa.file("30.00", (jan(20), "-30.00"), through=jan(24))
        visa.skips(line)

        assert visa.owed(jan(20), jan(24)) == ["30.00", "30.00"]

    def test_a_later_line_does_not_hold_it_back(self, visa):
        """Jan 22's $50.00 is still to answer: Jan 20 is $30.00, and $80.00 follows from it.

        Waiting for it would put a day already right back to $0.00 when a new file came.
        """
        bill, next_bill = visa.bill("30.00", jan(20)), visa.bill("50.00", jan(23))
        visa.types("0.00", jan(20))
        late, later = visa.file(
            "80.00", (jan(20), "-30.00"), (jan(22), "-50.00"), through=jan(24),
        )
        answered(late, bill)
        assert visa.owed(jan(20), jan(22)) == ["30.00", "30.00"]

        answered(later, next_bill)

        assert visa.owed(jan(20), jan(22)) == ["30.00", "80.00"]

    def test_a_line_from_before_the_books_opened_is_not_asked(self, seed_user, seed_periods):
        """The books opened owing $100.00 on Jan 16, and Jan 12's $40.00 is in that.

        $100.00 typed for Jan 20, and $30.00 that evening: $130.00.
        """
        visa = CardWithFiles(
            seed_user, seed_periods, visa_opened_owing(seed_user, "100.00", jan(16)),
        )
        bill = visa.bill("30.00", jan(20))
        visa.types("100.00", jan(20))
        _before, late = visa.file(
            "130.00", (jan(12), "-40.00"), (jan(20), "-30.00"), through=jan(24),
        )
        answered(late, bill)

        assert visa.owed(jan(16), jan(19), jan(20)) == ["100.00", "100.00", "130.00"]

    def test_the_balance_a_card_was_opened_with_is_a_typed_one(self, seed_user, seed_periods):
        """Opened owing $0.00 on Jan 16 at noon, and $30.00 that evening: $30.00.

        No record can be dated on the day the books opened, so its line is not waited for.
        """
        visa = CardWithFiles(
            seed_user, seed_periods, visa_opened_owing(seed_user, "0.00", jan(16)),
        )
        visa.file("30.00", (jan(16), "-30.00"), through=jan(24))

        assert visa.owed(jan(16), jan(20)) == ["30.00", "30.00"]


class TestWhatWasTypedIsExplained:
    """The day's own lines explain the difference, or the files have read five days past it."""

    def test_some_of_the_days_lines_may_be_in_it(self, visa):
        """$12.00 that morning, in the $12.00 typed; $30.00 and $5.00 back that evening: $37.00.

        ``12 + 30 - 5 = 37``, and $12.00 is that less the last two.
        """
        visa.types("12.00", jan(20))
        lines = visa.file(
            "37.00", (jan(20), "-12.00"), (jan(20), "-30.00"), (jan(20), "5.00"),
            through=jan(21),
        )
        made = visa.buys(("12.00", jan(20)), ("30.00", jan(20)), ("-5.00", jan(20)))
        for line, purchase in zip(lines, made, strict=True):
            answered(line, purchase)

        assert visa.owed(jan(20)) == ["37.00"]

    @pytest.mark.parametrize(("last", "owed"), [
        (jan(18), "600.00"), (jan(21), "600.00"), (jan(22), "800.00"),
    ], ids=["the day after", "four days after", "five days after"])
    def test_a_payment_sent_and_not_recorded_has_five_days_to_show(self, visa, last, owed):
        """$800.00 owed, $200.00 sent and off the website, $600.00 typed for Jan 17.

        The bank still held $800.00 that day.  Going by it at once would ask him to send the
        $200.00 again.  Money takes five days at most to post, so a file through Jan 22
        showing none says that none was sent.
        """
        visa.charged("800.00")
        visa.types("600.00", jan(17))
        visa.file("800.00", through=last)

        assert visa.owed(jan(17)) == [owed]

    @pytest.mark.parametrize("skipped", [False, True], ids=["not answered", "skipped"])
    def test_its_line_shown_and_not_matched_the_typed_balance_stands(self, visa, skipped):
        """Jan 19's $200.00 is on the file and on no record: $600.00, the payment in it."""
        visa.charged("800.00")
        visa.types("600.00", jan(17))
        [line] = visa.file("600.00", (jan(19), "200.00"), through=jan(24))
        if skipped:
            visa.skips(line)

        assert visa.owed(jan(17), jan(19)) == ["600.00", "600.00"]

    @pytest.mark.parametrize(("posted", "owed"), [
        (jan(22), "600.00"), (jan(23), "800.00"),
    ], ids=["the fifth day after", "the sixth"])
    def test_its_line_may_post_on_the_fifth_day_and_no_later(self, visa, posted, owed):
        """$200.00 back, on no record: money sent Jan 17 posts by Jan 22, so a later one is not it.

        The bank held ``600 + 200 = $800.00`` on Jan 17.
        """
        visa.charged("800.00")
        visa.types("600.00", jan(17))
        visa.file("600.00", (posted, "200.00"), through=jan(24))

        assert visa.owed(jan(17)) == [owed]

    def test_a_purchase_of_the_next_day_explains_nothing(self, visa):
        """$200.00 bought Jan 18 is no reason for $600.00 typed Jan 17: it stands, then $800.00."""
        visa.charged("800.00")
        visa.types("600.00", jan(17))
        [line] = visa.file("1000.00", (jan(18), "-200.00"), through=jan(19))
        answered(line, visa.bill("200.00", jan(18)))

        assert visa.owed(jan(17), jan(18)) == ["600.00", "800.00"]

    @pytest.mark.parametrize(("last", "owed"), [
        (jan(24), ["300.00", "307.00"]), (jan(25), ["30.00", "37.00"]),
    ], ids=["four days after", "five days after"])
    def test_a_slip_is_put_right_when_they_have_passed(self, visa, last, owed):
        """$300.00 typed for $30.00 on Jan 20, and $7.00 of Jan 22 after it, matched."""
        visa.charged("30.00")
        visa.types("300.00", jan(20))
        [line] = visa.file("37.00", (jan(22), "-7.00"), through=last)
        answered(line, visa.bill("7.00", jan(22)))

        assert visa.owed(jan(20), jan(22)) == owed


class TestTheFigure:
    """The bank's balance, plus what the typed one held and it lacks, less the other way."""

    def test_a_payment_in_it_that_posts_later_counts_once(self, visa):
        """$800.00 owed, $200.00 sent Jan 17, $600.00 typed, $30.00 that evening: $630.00.

        The payment's line is of Jan 19 and says it was sent on the 17th.  The bank held
        ``800 + 30 = $830.00`` on Jan 17, and the $200.00 was off the website by then
        (ruling#6700): ``830 - 200 = 630``, on the 19th and after it too.
        """
        visa.types_600_with_200_sent_and_30_posts_that_evening()

        assert _by_the_bank(visa) == [(17, "630.00")]
        assert visa.owed(jan(17), jan(18), jan(19), jan(21)) == ["630.00"] * 4

    def test_a_payment_said_not_to_be_in_it_counts_once(self, visa):
        """$800.00 typed Jan 17, then $200.00 sent and $30.00 posted that day: $630.00.

        The bank held ``800 - 200 + 30 = $630.00`` that night with the payment in it.  The
        typed balance did not have it, so the day is set to ``630 + 200 = $830.00`` and the
        payment counts on top.
        """
        visa.charged("800.00")
        bill = visa.bill("30.00", jan(17))
        visa.types("800.00", jan(17))
        payment = visa.sends("200.00", jan(17), not_in_the_balance=True)
        late, paid_in = visa.file(
            "630.00", (jan(17), "-30.00"), (jan(17), "200.00"), through=jan(21),
        )
        answered(paid_in, payment)
        answered(late, bill)

        assert _by_the_bank(visa) == [(17, "830.00")]
        assert visa.owed(jan(17), jan(18), jan(21)) == ["630.00"] * 3

    def test_a_payment_no_line_shows_yet_keeps_the_typed_balance(self, visa):
        """$200.00 sent and in the $600.00 typed, no line yet, $30.00 that evening: $600.00.

        The bank's $830.00 does not hold the payment and nothing of the bank's says it
        will, so the two are $230.00 apart and the $30.00 explains $30.00 of it.
        """
        visa.charged("800.00")
        visa.sends("200.00", jan(17))
        bill = visa.bill("30.00", jan(17))
        visa.types("600.00", jan(17))
        [late] = visa.file("830.00", (jan(17), "-30.00"), through=jan(19))
        answered(late, bill)

        assert visa.owed(jan(17), jan(19)) == ["600.00", "600.00"]

    def test_a_purchase_nobody_has_seen_post_stays_on_top(self, visa):
        """$55.00 bought Jan 19 and on no line: $30.00 from the bank and $55.00 with it, $85.00."""
        visa.buys(("55.00", jan(19)))
        bill = visa.bill("30.00", jan(20))
        visa.types("0.00", jan(20))
        assert visa.owed(jan(20)) == ["55.00"]
        [late] = visa.file("30.00", (jan(20), "-30.00"), through=jan(21))
        answered(late, bill)

        assert _by_the_bank(visa) == [(20, "30.00")]
        assert visa.owed(jan(20), jan(24)) == ["85.00", "85.00"]

    def test_a_purchase_ticked_as_in_it_that_posts_later_counts_once(self, visa):
        """$30.00 bought Jan 20 and in the $30.00 typed for it, its line of Jan 22: $30.00.

        The bank held $0.00 on Jan 20, and the tick says the typed balance had the $30.00.
        """
        [purchase] = visa.buys(("30.00", jan(20)))
        visa.types("30.00", jan(20))
        ticked = in_balance(last_balance_typed(visa.card), purchase)
        db.session.commit()
        [line] = visa.file("30.00", (jan(22), "-30.00"), through=jan(24))
        answered(line, ticked)

        assert _by_the_bank(visa) == [(20, "30.00")]
        assert visa.owed(jan(19), jan(20), jan(22)) == ["0.00", "30.00", "30.00"]


class TestSeveralBalances:
    """Each is asked by itself, in the one order they stand in, and of a card alone."""

    def test_two_typed_for_one_day(self, visa):
        """$0.00 at noon and $30.00 at night: the bank's $30.00 is what both are set to."""
        visa.types_0_and_30_posts_that_evening(then_types="30.00")

        assert _by_the_bank(visa) == [(20, "30.00"), (20, "30.00")]
        assert visa.owed(jan(20), jan(24)) == ["30.00", "30.00"]

    def test_two_days_with_a_late_line_each(self, visa):
        """$0.00 for Jan 20 with $30.00 late, and $37.00 for Jan 22 with $25.00 late.

        Jan 21's $7.00 is between them: $30.00, ``30 + 7 = 37`` and ``37 + 25 = 62``.
        """
        bills = [
            visa.bill("30.00", jan(20)), visa.bill("7.00", jan(21)),
            visa.bill("25.00", jan(22)),
        ]
        visa.types("0.00", jan(20))
        visa.types("37.00", jan(22))
        lines = visa.file(
            "62.00", (jan(20), "-30.00"), (jan(21), "-7.00"), (jan(22), "-25.00"),
            through=jan(24),
        )
        for line, bill in zip(lines, bills, strict=True):
            answered(line, bill)

        assert visa.owed(jan(20), jan(21), jan(22)) == ["30.00", "37.00", "62.00"]

    @pytest.mark.parametrize("typed", ["0.00", "500.00"])
    def test_one_typed_for_a_day_already_closed(self, visa, typed):
        """The file is in and answered, and then Jan 20 is typed: the bank's $30.00 all the same.

        $0.00 is explained by the $30.00 line, and $500.00 by nothing, five days on.
        """
        bill = visa.bill("30.00", jan(20))
        [line] = visa.file("30.00", (jan(20), "-30.00"), through=jan(25))
        answered(line, bill)

        visa.types(typed, jan(20))

        assert visa.owed(jan(20), jan(25)) == ["30.00", "30.00"]

    def test_an_account_whose_interest_is_estimated_keeps_its_own(
        self, seed_user, seed_periods,
    ):
        """$1,000.00 typed for Jan 20 in savings where the bank held $970.00: $1,000.00."""
        savings = CardWithFiles(seed_user, seed_periods, create_hysa_account(
            seed_user, db.session, seed_periods[0], Decimal("970.00"),
        ))
        savings.types("-1000.00", jan(20))
        savings.file("-970.00", through=jan(31))

        ctx = savings.pass_at()

        assert assembled_fold(savings.card, ctx).walk.set_by_bank == EMPTY_DICT
        assert cash_balance_at(savings.card, ctx, jan(20)) == Decimal("1000.00")

"""
Shekel Budget App -- what the bank shows takes the place of the interest the app works out

Step#1247's Decisions, task#6678.  The interest worked out for a close
(``test_card_interest_is_owed.py``'s subject) gives way to what the card's records and
its bank's files say:

* a recorded interest charge, for the last close on or before its day or one within two
  days after it, on the statement that closed, and no new purchase of the cycle after;
* one recorded by hand, posted on the day it is given, so a balance typed since holds it;
* files that cover every day from two before the close to two after, every charge on them
  recorded and none of them its interest: $0.00;
* a fee, and money given back, take no charge's place.

**The card** is ``test_card_interest_for_a_cycle.py``'s: $800.00 bought Jan 3 at 29%,
closing on the 5th and due on the 27th.  Never paid, it is charged $19.94 on Feb 5 and
$18.44 on Mar 5, worked there.  Every other figure is worked by hand beside its test from
that module's table of ``n`` days' growth.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import CardItemKindEnum, CardPaymentModeEnum, StatementSourceEnum
from app.extensions import db
from app.services.balance_at import (
    card_charges_in,
    cash_balance_without_movement,
    InterestRecorded,
    statement_closed_on,
)
from app.services.card_interest import AprNotStated
from app.services.card_statement import CycleWindow
from app.services.entry_service import update_entry
from app.services.statement_import import remove_line
from app.services.statement_match import skip_line
from tests._card_charges import groceries_envelope, post_charge, visa_at_29_owing_800
from tests._card_items import charged_under, posting_days_cleared
from tests._card_payments import cancel_payment_due, payment_price, worked_out_payment
from tests._card_terms import a_visa
from tests._events import bought, matched, purchases_of
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import an_entered_day
from tests._typed_balances import true_up_card
from tests.test_services.test_card_interest_for_a_cycle import _charge, _paid
from tests.test_services.test_card_interest_is_owed import _owes, _pass

_ZERO = Decimal("0.00")
_JAN_5 = date(2026, 1, 5)
_JAN_20 = date(2026, 1, 20)
_FEB_3 = date(2026, 2, 3)
_FEB_4 = date(2026, 2, 4)
_FEB_5 = date(2026, 2, 5)
_FEB_6 = date(2026, 2, 6)
_FEB_7 = date(2026, 2, 7)
_FEB_10 = date(2026, 2, 10)
_FEB_15 = date(2026, 2, 15)
_FEB_27 = date(2026, 2, 27)
_MAR_5 = date(2026, 3, 5)
_APR_5 = date(2026, 4, 5)

_INTEREST = CardItemKindEnum.INTEREST
_FEE = CardItemKindEnum.FEE
_THE_BANKS = InterestRecorded(Decimal("19.94"))


@pytest.fixture(name="card")
def _missed(seed_user, seed_periods):
    """The card, nothing paid."""
    return visa_at_29_owing_800(seed_user, seed_periods)


@pytest.fixture(name="unpriced")
def _no_apr(seed_user, seed_periods):
    """The same card and purchase, no APR stated, so nothing it charges can be worked out."""
    card = a_visa(seed_user)
    post_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
    return card


def _statement(card, closes):
    """The balance of the statement closing on *closes*, read Apr 6."""
    return statement_closed_on(card, _pass(card), closes).balance


def _days(row):
    """The date and the posting day of the one entry under *row*."""
    (entry,) = purchases_of(row)
    bank_day = entry.sides[0].bank_day
    return entry.happened_on, None if bank_day is None else bank_day.day


class TestARecordedCharge:
    """It is the close's charge, wherever its day falls around it."""

    @pytest.mark.parametrize("dated", [
        _FEB_3, _FEB_4, _FEB_5, _FEB_6, _FEB_15, _FEB_27,
    ])
    @pytest.mark.parametrize("cleared", [False, True], ids=["posted", "day cleared"])
    def test_it_is_counted_once_on_the_statement_that_closed(
        self, seed_user, seed_periods, card, dated, cleared,
    ):
        """$19.94 dated around Feb 5: 819.94 on its statement, then + 18.44 on Mar 5.

        Never $839.88, the charge beside the one worked out, and never a new purchase of
        the cycle after.  Feb 27 is nearer Mar 5, and Mar 5's is not yet charged then.
        """
        row = charged_under(
            seed_user, seed_periods, card, _INTEREST, ("19.94", dated, dated),
        )
        if cleared:
            posting_days_cleared(row)

        assert _charge(card, _FEB_5) == _THE_BANKS
        assert _statement(card, _FEB_5) == Decimal("819.94")
        assert _owes(card, max(dated, _FEB_5)) == Decimal("819.94")
        assert _charge(card, _MAR_5) == Decimal("18.44")
        assert _statement(card, _MAR_5) == Decimal("838.38")
        assert _owes(card, _MAR_5) == Decimal("838.38")

    def test_the_balance_takes_it_in_on_its_own_day(
        self, seed_user, seed_periods, card,
    ):
        """Dated Feb 7: $800.00 owed on Feb 5 and 6, as the bank had it, $819.94 from Feb 7."""
        charged_under(
            seed_user, seed_periods, card, _INTEREST, ("19.94", _FEB_7, _FEB_7),
        )

        assert [_owes(card, day) for day in (_FEB_5, _FEB_6, _FEB_7)] == [
            Decimal("800.00"), Decimal("800.00"), Decimal("819.94"),
        ]

    @pytest.mark.parametrize(("dated", "feb_5", "mar_5"), [
        (date(2026, 3, 2), _THE_BANKS, Decimal("18.44")),
        (date(2026, 3, 3), Decimal("19.94"), _THE_BANKS),
    ], ids=["three days before", "two days before"])
    def test_two_days_before_the_next_close_it_is_that_ones(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, seed_user, seed_periods, card, dated, feb_5, mar_5,
    ):
        """Mar 2 is the last day of Feb 5's charge, and Mar 3 the first of Mar 5's.

        Pylint: ``too-many-arguments``, ``too-many-positional-arguments`` (7/5) -- the
        three fixtures, the day and the two closes' charges.
        """
        charged_under(
            seed_user, seed_periods, card, _INTEREST, ("19.94", dated, dated),
        )

        assert _charge(card, _FEB_5) == feb_5
        assert _charge(card, _MAR_5) == mar_5

    def test_the_banks_figure_is_the_one_owed(self, seed_user, seed_periods, card):
        """$25.00 where $19.94 was worked out: 825.00, and Mar 5 charges on it.

        825 x 0.022486844 = 18.551646.
        """
        charged_under(
            seed_user, seed_periods, card, _INTEREST, ("25.00", _FEB_6, _FEB_6),
        )

        assert _charge(card, _FEB_5) == InterestRecorded(Decimal("25.00"))
        assert _statement(card, _FEB_5) == Decimal("825.00")
        assert _charge(card, _MAR_5) == Decimal("18.55")

    def test_two_charges_of_one_close_are_both_its(self, seed_user, seed_periods, card):
        """$19.94 on purchases and $0.50 on a cash advance: $820.44, x 0.022486844 = 18.449106."""
        charged_under(
            seed_user, seed_periods, card, _INTEREST,
            ("19.94", _FEB_6, _FEB_6), ("0.50", _FEB_6, _FEB_6),
        )

        assert _charge(card, _FEB_5) == InterestRecorded(Decimal("20.44"))
        assert _statement(card, _FEB_5) == Decimal("820.44")
        assert _charge(card, _MAR_5) == Decimal("18.45")

    def test_the_payment_of_that_statement_pays_it(self, seed_user, seed_periods, card):
        """The statement balance on Feb 27 asks $819.94 of a charge dated Feb 15; Mar 27, the rest.

        Paid on its due date, so Mar 5 charges its 21 days: 819.94 x 0.016818166 =
        13.789887, and 7 days of that alone, x 0.005574918 = 0.076877: 13.866764.
        """
        charged_under(
            seed_user, seed_periods, card, _INTEREST, ("19.94", _FEB_15, _FEB_15),
        )
        template = worked_out_payment(
            seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE, on_due_dates=True,
        )
        cancel_payment_due(template, date(2026, 1, 27))

        assert payment_price(template, _FEB_27, _FEB_15) == Decimal("819.94")
        assert _charge(card, _MAR_5, _FEB_15) == Decimal("13.87")
        assert payment_price(template, date(2026, 3, 27), _FEB_15) == Decimal("13.87")

    def test_a_balance_typed_since_is_measured_with_it(
        self, seed_user, seed_periods, card,
    ):
        """$819.94 typed Feb 10 over a charge dated Feb 6 moves nothing; $800.00 is $19.94 paid."""
        charged_under(
            seed_user, seed_periods, card, _INTEREST, ("19.94", _FEB_6, _FEB_6),
        )
        true_up_card(card, "819.94", _FEB_10)
        assert statement_closed_on(card, _pass(card), _FEB_5).lowered_by_true_ups is None

        true_up_card(card, "800.00", _FEB_10)
        dropped = statement_closed_on(card, _pass(card), _FEB_5).lowered_by_true_ups
        assert dropped.by == Decimal("19.94")

    @pytest.mark.parametrize("recorded", [False, True], ids=["worked out", "recorded"])
    def test_and_so_is_the_statement_before_it(
        self, seed_user, seed_periods, card, recorded,
    ):
        """$800.00 typed Feb 10, asked of January's $800.00: $19.94 went only where recorded.

        The app's own Feb 5 charge rests on whether January's was paid, so it is no
        measure of that; the bank's rests on nothing.
        """
        if recorded:
            charged_under(
                seed_user, seed_periods, card, _INTEREST, ("19.94", _FEB_5, _FEB_5),
            )
        true_up_card(card, "800.00", _FEB_10)

        dropped = statement_closed_on(card, _pass(card), _JAN_5).lowered_by_true_ups
        assert (None if dropped is None else dropped.by) == (
            Decimal("19.94") if recorded else None
        )

    def test_it_counts_where_none_could_be_worked_out(
        self, seed_user, seed_periods, unpriced,
    ):
        """No APR stated: nothing is worked out, and the bank's $19.94 is owed all the same."""
        assert isinstance(_charge(unpriced, _FEB_5), AprNotStated)
        charged_under(
            seed_user, seed_periods, unpriced, _INTEREST, ("19.94", _FEB_6, _FEB_6),
        )

        assert _charge(unpriced, _FEB_5) == _THE_BANKS
        assert _statement(unpriced, _FEB_5) == Decimal("819.94")

    def test_it_counts_on_a_statement_paid_on_time(self, seed_user, seed_periods, card):
        """All $800.00 paid Jan 20 and the bank charged $1.00 anyway: that statement is $1.00."""
        _paid(seed_user, card, seed_periods[1], ("800.00", _JAN_20, _JAN_20))
        charged_under(
            seed_user, seed_periods, card, _INTEREST, ("1.00", _FEB_6, _FEB_6),
        )

        assert _charge(card, _FEB_5) == InterestRecorded(Decimal("1.00"))
        assert _statement(card, _FEB_5) == Decimal("1.00")

    def test_without_it_the_worked_out_charge_is_back(
        self, seed_user, seed_periods, card,
    ):
        """What a statement line's match compares: the card less the entry, $19.94 from Feb 5."""
        row = charged_under(
            seed_user, seed_periods, card, _INTEREST, ("25.00", _FEB_6, _FEB_6),
        )
        (charge,) = purchases_of(row)

        assert cash_balance_without_movement(
            card, _pass(card), _FEB_10, charge.ref,
        ) == Decimal("-819.94")

    def test_the_cycle_after_does_not_list_it(self, seed_user, seed_periods, card):
        """Dated Feb 6, it is in what the Feb 5 statement holds, not the open cycle's purchases."""
        charged_under(
            seed_user, seed_periods, card, _INTEREST, ("19.94", _FEB_6, _FEB_6),
        )
        listed = {
            closes: [
                charge.owed
                for charge in card_charges_in(
                    card, _pass(card), CycleWindow(previous_close=opened_on, closes=closes),
                )
            ]
            for opened_on, closes in ((_JAN_5, _FEB_5), (_FEB_5, _MAR_5))
        }

        assert listed == {_FEB_5: [Decimal("19.94")], _MAR_5: []}


class TestAChargeRecordedByHand:
    """Posted on the day it is given, so a balance typed on or after that day holds it."""

    @pytest.mark.parametrize("typed_first", [True, False])
    def test_a_balance_typed_since_holds_it(
        self, seed_user, seed_periods, card, typed_first,
    ):
        """$819.94 typed Feb 10 and $19.94 recorded for Feb 5, in either order: $819.94.

        On top it owed $839.88, and Mar 5 charged 839.88 x 0.022486844 = $18.89.
        """
        if typed_first:
            true_up_card(card, "819.94", _FEB_10)
        charged_under(seed_user, seed_periods, card, _INTEREST, ("19.94", _FEB_5, None))
        if not typed_first:
            true_up_card(card, "819.94", _FEB_10)

        assert _owes(card, _FEB_10) == Decimal("819.94")
        assert _charge(card, _FEB_5) == _THE_BANKS
        assert _charge(card, _MAR_5) == Decimal("18.44")

    def test_a_balance_typed_before_its_day_does_not(self, seed_user, seed_periods, card):
        """$800.00 typed Feb 5, $19.94 recorded for Feb 6: $819.94 from Feb 6."""
        true_up_card(card, "800.00", _FEB_5)
        charged_under(seed_user, seed_periods, card, _INTEREST, ("19.94", _FEB_6, None))

        assert _owes(card, _FEB_6) == Decimal("819.94")

    def test_nor_does_one_it_was_cleared_from(self, seed_user, seed_periods, card):
        """Its Posted day cleared, no statement has shown it: on top of the $819.94 typed."""
        row = charged_under(
            seed_user, seed_periods, card, _INTEREST, ("19.94", _FEB_5, None),
        )
        posting_days_cleared(row)
        true_up_card(card, "819.94", _FEB_10)

        assert _owes(card, _FEB_10) == Decimal("839.88")

    def test_a_fee_is_the_same(self, seed_user, seed_periods, card):
        """$829.00 typed Feb 2, then Jan 28's $29.00 late fee recorded: $829.00."""
        true_up_card(card, "829.00", date(2026, 2, 2))
        charged_under(
            seed_user, seed_periods, card, _FEE, ("29.00", date(2026, 1, 28), None),
        )

        assert _owes(card, _FEB_4) == Decimal("829.00")

    def test_a_purchase_on_the_card_still_waits(self, seed_user, seed_periods, card):
        """$20.00 of Groceries bought Feb 5 may not have posted: $839.94 (ruling#5060)."""
        true_up_card(card, "819.94", _FEB_10)
        bought(
            groceries_envelope(seed_user, seed_periods[2], "20.00"), Decimal("20.00"), _FEB_5,
            account=card,
        )
        db.session.commit()

        assert _owes(card, _FEB_10) == Decimal("839.94")

    def test_its_date_put_right_moves_the_day_it_posted(
        self, seed_user, seed_periods, card,
    ):
        """Recorded for Feb 27, then put right to Feb 5: the $819.94 typed Feb 10 holds it."""
        true_up_card(card, "819.94", _FEB_10)
        row = charged_under(
            seed_user, seed_periods, card, _INTEREST, ("19.94", _FEB_27, None),
        )
        assert _owes(card, _FEB_27) == Decimal("839.88")
        (charge,) = purchases_of(row)

        update_entry(charge.ref, seed_user["user"].id, purchased_on=_FEB_5)
        db.session.commit()

        assert _owes(card, _FEB_27) == Decimal("819.94")

    @pytest.mark.parametrize("posted", [_FEB_6, None], ids=["its own day", "cleared"])
    def test_a_posting_day_of_its_own_stays(
        self, seed_user, seed_periods, card, posted,
    ):
        """Posted Feb 6, or cleared, then its date put right to Feb 4: Posted stays as it was."""
        row = charged_under(
            seed_user, seed_periods, card, _INTEREST, ("19.94", _FEB_5, _FEB_6),
        )
        if posted is None:
            posting_days_cleared(row)
        (charge,) = purchases_of(row)

        update_entry(charge.ref, seed_user["user"].id, purchased_on=_FEB_4)
        db.session.commit()

        assert _days(row) == (_FEB_4, posted)

    @pytest.mark.parametrize("posted", [_FEB_6, None], ids=["typed", "cleared"])
    def test_so_does_one_said_in_the_same_save(
        self, seed_user, seed_periods, card, posted,
    ):
        """Its date put right from Feb 27 to Feb 5 and Posted typed as Feb 6, or cleared."""
        row = charged_under(
            seed_user, seed_periods, card, _INTEREST, ("19.94", _FEB_27, None),
        )
        (charge,) = purchases_of(row)

        update_entry(
            charge.ref, seed_user["user"].id, purchased_on=_FEB_5,
            settle_day=None if posted is None else an_entered_day(posted),
        )
        db.session.commit()

        assert _days(row) == (_FEB_5, posted)

    def test_a_purchase_keeps_its_own(self, seed_user, seed_periods):
        """Groceries bought and posted Feb 10, then bought Feb 7: still posted Feb 10."""
        row = groceries_envelope(seed_user, seed_periods[2], "20.00")
        purchase = bought(row, Decimal("20.00"), _FEB_10, bank_day=_FEB_10)

        update_entry(purchase.ref, seed_user["user"].id, purchased_on=_FEB_7)
        db.session.commit()

        assert _days(row) == (_FEB_7, _FEB_10)


class TestWhatTakesNoChargesPlace:
    """A fee, and money given back under either item."""

    def test_a_late_fee_stands_beside_the_interest(self, seed_user, seed_periods, card):
        """$29.00 on Jan 28 accrues 9 days: 19.940753 + 29 x 0.007173453 = 20.148783.

        So Feb 5 charges $20.15 and its statement is 800 + 29 + 20.15 = $849.15; with the
        fee in the interest's place it would be $829.00.
        """
        day = date(2026, 1, 28)
        charged_under(seed_user, seed_periods, card, _FEE, ("29.00", day, day))

        assert _charge(card, _FEB_5) == Decimal("20.15")
        assert _statement(card, _FEB_5) == Decimal("849.15")

    @pytest.mark.parametrize("kind", [_INTEREST, _FEE])
    def test_money_given_back_leaves_the_charge(
        self, seed_user, seed_periods, card, kind,
    ):
        """$19.94 back on Feb 6: Feb 5 still charges $19.94, and the card owes 800.00 after."""
        charged_under(seed_user, seed_periods, card, kind, ("-19.94", _FEB_6, _FEB_6))

        assert _charge(card, _FEB_5) == Decimal("19.94")
        assert _statement(card, _FEB_5) == Decimal("819.94")
        assert _owes(card, _FEB_6) == Decimal("800.00")


def _imported(seed_user, card, first, last):
    """A file of the card's, showing nothing yet, declaring *first* to *last*."""
    return an_import(
        seed_user, card, declared=(first, last),
        source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
    )


class TestAFileThatShowsNone:
    """Feb 3 to Feb 7 covered, and every charge on them recorded as something else."""

    @pytest.mark.parametrize(("windows", "charged"), [
        ([(date(2026, 1, 6), _FEB_5)], "19.94"),
        ([(date(2026, 1, 6), _FEB_6)], "19.94"),
        ([(date(2026, 1, 6), _FEB_7)], "0.00"),
        ([(date(2026, 2, 3), _FEB_7)], "0.00"),
        ([(_FEB_4, _MAR_5)], "19.94"),
        ([(date(2026, 1, 6), _FEB_5), (_FEB_6, _MAR_5)], "0.00"),
        ([(date(2026, 1, 6), _FEB_4), (_FEB_6, _MAR_5)], "19.94"),
    ], ids=[
        "to the closing day", "to the day after", "to two days after",
        "just the five days", "from the day before", "two files that follow on",
        "two files, the closing day in neither",
    ])
    def test_the_days_its_files_cover(self, seed_user, card, windows, charged):
        """With no line at all on them, $0.00 is known only from the five days together."""
        for first, last in windows:
            _imported(seed_user, card, first, last)
        db.session.commit()

        assert _charge(card, _FEB_5) == Decimal(charged)
        assert _owes(card, _FEB_10) == Decimal("800.00") + Decimal(charged)

    def test_the_next_close_accrues_without_it(self, seed_user, card):
        """Feb 5 waived: Mar 5 charges 800 x 0.022486844 = 17.989475."""
        _imported(seed_user, card, date(2026, 1, 6), _FEB_7)
        db.session.commit()

        assert _charge(card, _MAR_5) == Decimal("17.99")

    @pytest.mark.parametrize(("amount", "posted_on", "charged"), [
        ("-19.94", date(2026, 2, 2), "0.00"),
        ("-19.94", date(2026, 2, 3), "19.94"),
        ("-19.94", _FEB_6, "19.94"),
        ("-19.94", _FEB_7, "19.94"),
        ("-19.94", date(2026, 2, 8), "0.00"),
        ("19.94", _FEB_6, "0.00"),
    ])
    @pytest.mark.parametrize("skipped", [False, True], ids=["to explain", "skipped"])
    def test_a_line_no_one_has_said_what_it_is(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, seed_user, card, amount, posted_on, charged, skipped,
    ):
        """Money out on one of the five days may be the interest, so the charge stays.

        Skipping it says only that the owner did not say.  Money in is no interest, and
        neither is a charge outside the days.

        Pylint: ``too-many-arguments``, ``too-many-positional-arguments`` (7/5) -- the two
        fixtures, and one line's four facts.
        """
        line = a_bank_line(
            seed_user, _imported(seed_user, card, date(2026, 1, 6), _MAR_5),
            amount=amount, posted_on=posted_on, description="LINE",
        )
        db.session.commit()
        if skipped:
            skip_line(line.id, seed_user["user"].id, card.id)
            db.session.commit()

        assert _charge(card, _FEB_5) == Decimal(charged)

    def test_a_line_recorded_as_a_purchase_is_counted_once(
        self, seed_user, seed_periods, card,
    ):
        """The bank's $19.94 filed as Groceries: owed as that, and no interest beside it."""
        groceries = groceries_envelope(seed_user, seed_periods[2], "20.00")
        line = a_bank_line(
            seed_user, _imported(seed_user, card, date(2026, 1, 6), _MAR_5),
            amount="-19.94", posted_on=_FEB_6, description="LINE",
        )
        db.session.commit()
        matched(line, bought(groceries, Decimal("19.94"), _FEB_6, account=card))
        db.session.commit()

        assert _charge(card, _FEB_5) == _ZERO
        assert _owes(card, _FEB_10) == Decimal("819.94")

    def test_a_line_recorded_as_interest_is_the_banks_charge(
        self, seed_user, seed_periods, card,
    ):
        """Dated Feb 10 by hand, then matched to the bank's Feb 6 line: the close's, once."""
        row = charged_under(
            seed_user, seed_periods, card, _INTEREST, ("19.94", _FEB_10, None),
        )
        line = a_bank_line(
            seed_user, _imported(seed_user, card, date(2026, 1, 6), _MAR_5),
            amount="-19.94", posted_on=_FEB_6, description="INTEREST CHARGE",
        )
        db.session.commit()
        matched(line, *purchases_of(row))
        db.session.commit()

        assert _charge(card, _FEB_5) == _THE_BANKS
        assert _owes(card, _FEB_10) == Decimal("819.94")

    def test_a_removed_line_opens_its_day_again(self, seed_user, card):
        """The Feb 6 line removed (ruling#5438): that day is no longer covered, so $19.94 stays."""
        line = a_bank_line(
            seed_user, _imported(seed_user, card, date(2026, 1, 6), _MAR_5),
            amount="5.00", posted_on=_FEB_6, description="LINE",
        )
        db.session.commit()
        assert _charge(card, _FEB_5) == _ZERO

        remove_line(line.id, seed_user["user"].id, card.id)
        db.session.commit()

        assert _charge(card, _FEB_5) == Decimal("19.94")

    def test_it_says_none_where_the_app_could_not_say(self, seed_user, unpriced):
        """No APR stated, so the charge is not known; the file showing none makes it $0.00."""
        _imported(seed_user, unpriced, date(2026, 1, 6), _FEB_7)
        db.session.commit()

        assert _charge(unpriced, _FEB_5) == _ZERO

    def test_another_accounts_file_says_nothing(self, seed_user, card):
        """Checking's file covers the days and shows no interest: the card's charge stays."""
        an_import(seed_user, declared=(date(2026, 1, 6), _APR_5))
        db.session.commit()

        assert _charge(card, _FEB_5) == Decimal("19.94")

"""
Shekel Budget App -- a card's cash back, one walk from its books' opening (step#1038)

task#5576, :func:`app.services.balance_at.card_rewards` (ruling#5566,
ruling#5567, ruling#5569 and ruling#5571), each figure computed by hand in the
test that asserts it.  The figures are invented: none is the owner's.

**The one card**: a Visa whose books open Jan 1 2026 holding $3.00 of cash back.
Its terms are two versions: from Dec 1 2025, 1.50% and redeem by hand (no
threshold); from Feb 1 2026, 2.00% and redeemed automatically at $25.00.
**Paydays are Jan 2, Jan 16, Jan 30, Feb 13, Feb 27 2026 and every 14 days on,
the last saved one May 8**, so the saved schedule ends May 21.

* :class:`TestEachPurchaseEarnsItsOwnFigure` -- rounded per purchase, where
  rounding the sum once reads a cent more; a refund takes back its own
  rounded figure, on the day it posts.
* :class:`TestTheRateAndTheDay` -- the purchase day's rate, earned on the
  posting day.
* :class:`TestRedemptions` -- an entry under the Cash back item lowers the cash
  back, whether a statement has shown it or not, and one the card took back
  puts it back (task#5679); other money into the card moves nothing.
* :class:`TestInterestAndFeesEarnNothing` -- an entry under the card's Interest
  or Fees item, posted or not, charged or given back (finding#5582).
* :class:`TestAutomaticRedemptions` -- exactly the threshold, the day after the
  cash back reaches it, repeating; none by hand; each on its own day, passed or
  not, and a recorded one outranks it (task#6167).
* :class:`TestTheOpening` and :class:`TestPastTheSavedSchedule`.
* :class:`TestARedemptionTheCashBackDoesNotCover` -- the first day a recorded
  redemption leaves the cash back short (task#6168): its own day, or a later
  redemption's, never a later refund's or a day cash back is taken back; an
  automatic redemption gives way to a recorded one (task#6167).
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import CardItemKindEnum, SettledDayBasisEnum, StatusEnum
from app.extensions import db
from app.models.transaction_entry import TransactionEntry
from app.services.balance_at import (
    AutomaticRedemption,
    BalanceContext,
    CashBackShort,
    card_rewards,
)
from app.services.balance_at._cash_fold import assembled_fold
from app.services.card_item import card_item_for
from app.services.card_terms import set_terms
from app.services.cash_ledger import account_opening_fact
from app.services.one_off import place_row_of
from app.services.opening_service import BooksOpening, apply_opening_restatement
from app.services.settle_day import SettleDay, record_settle_day
from tests._card_items import held_cash_back_item
from tests._events import bought, paid
from tests._test_helpers import (
    add_entry,
    add_txn,
    create_account_of_type,
    derived_span,
    make_expense_template,
)
from tests.test_services.test_card_payment_price import _one_off
from tests.test_services.test_statement_match._builders import redeemed_by_hand

_ZERO = Decimal("0.00")
_THRESHOLD = Decimal("25.00")
_DEC_1_2025 = date(2025, 12, 1)
_FEB_1 = date(2026, 2, 1)


def _day(month, day):
    """The civil day *month*/*day* of 2026."""
    return date(2026, month, day)


def _terms(rate, threshold):
    """A whole terms version: due 27, 22 days, minimum 2% or $25, the rate and threshold given."""
    return {
        "payment_due_day": 27, "days_from_close_to_due": 22,
        "min_payment_percent": Decimal("0.0200"),
        "min_payment_floor": Decimal("25.00"),
        "cashback_rate": Decimal(rate), "auto_redeem_threshold": threshold,
        "credit_limit": None,
    }


def _visa(seed_user, *, opening="3.00", threshold_from_feb=True):
    """The module's card, committed: books open Jan 1 holding *opening* of cash back.

    *opening* ``None`` leaves the figure unstated; *threshold_from_feb* ``False``
    keeps the card on its December terms alone, redeemed by hand.
    """
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Visa",
        anchor_balance=_ZERO, observed_on=_day(1, 2),
    )
    db.session.flush()
    set_terms(card.id, card.user_id, _DEC_1_2025, _terms("0.0150", None))
    if threshold_from_feb:
        set_terms(card.id, card.user_id, _FEB_1, _terms("0.0200", _THRESHOLD))
    db.session.commit()
    standing = account_opening_fact(card.id)
    assert standing.opened_on == _day(1, 1)
    if opening is not None:
        apply_opening_restatement(account=card, opening=BooksOpening(
            standing.opened_on, standing.opening_equity, rewards=Decimal(opening),
        ))
    return card


def _period(seed_periods, day):
    """The saved paycheck holding *day*: the last to start by it."""
    return [period for period in seed_periods if period.start_date <= day][-1]


def _bought(seed_user, seed_periods, card, *purchases):
    """One row on *card* holding each purchase ``(amount, made_on, posted_on)``, committed.

    Budgeted at what they net to, so it holds nothing back and only its
    movements move the card.  A negative amount is a refund; ``posted_on``
    ``None`` is a purchase the bank has not been seen to take.
    """
    made_on = purchases[0][1]
    row = add_txn(
        db.session, seed_user, _period(seed_periods, made_on), "Groceries",
        sum((Decimal(amount) for amount, _, _ in purchases), _ZERO),
        due_date=made_on, account=card,
    )
    for amount, on, posted_on in purchases:
        add_entry(db.session, seed_user, row, Decimal(amount), on, settled_on=posted_on)
    db.session.commit()


def _bill(seed_user, seed_periods, card, amount, on):
    """A projected bill of *amount* on *card* dated *on*, committed."""
    add_txn(
        db.session, seed_user, _period(seed_periods, on), "Insurance",
        Decimal(amount), due_date=on, account=card,
    )
    db.session.commit()


def _redemption(seed_user, card, amount, on, *, shown):
    """$*amount* redeemed on *card* on *on*, *shown* on a statement that day or not yet."""
    redeemed_by_hand(
        seed_user, card, amount, on=on,
        posted=(
            SettleDay(day=on, basis=SettledDayBasisEnum.OBSERVED) if shown else None
        ),
    )


def _read(seed_user, card, as_of):
    """The card's cash back on a fresh pass held at *as_of*."""
    return card_rewards(card, BalanceContext.build(seed_user["user"].id, as_of=as_of))


def _auto(month, day):
    """An automatic redemption of the threshold on *month*/*day* 2026."""
    return AutomaticRedemption(on=_day(month, day), amount=_THRESHOLD)


class TestEachPurchaseEarnsItsOwnFigure:
    """ruling#5566: round_money(rate x amount) per purchase; a refund takes back its own."""

    def test_three_purchases_earn_their_three_figures(self, seed_user, seed_periods):
        """Three $10.30 purchases at 1.50%: 0.1545 rounds to $0.15 each, $0.45 together.

        3.00 + 0.15 + 0.15 + 0.15 = $3.45.  Rounded once over the sum, 30.90 x
        1.5% = 0.4635 would read $0.46, so $3.46: the cent this case is for.
        """
        card = _visa(seed_user)
        _bought(
            seed_user, seed_periods, card,
            ("10.30", _day(1, 6), _day(1, 6)),
            ("10.30", _day(1, 8), _day(1, 8)),
            ("10.30", _day(1, 10), _day(1, 10)),
        )

        assert _read(seed_user, card, _day(1, 20)).balance == Decimal("3.45")

    def test_a_refund_takes_back_its_own_figure_the_day_it_posts(
        self, seed_user, seed_periods,
    ):
        """$50.50 posted Jan 7 earns $0.76; $10.30 back, made Jan 12, posted Jan 14: -$0.15.

        50.50 x 1.5% = 0.7575, $0.76; 10.30 x 1.5% = 0.1545, $0.15.  Jan 13
        reads 3.00 + 0.76 = $3.76, the refund not yet posted; Jan 20 reads
        3.76 - 0.15 = $3.61.  Once over the net, 40.20 x 1.5% = 0.603 would
        read $3.60.
        """
        card = _visa(seed_user)
        _bought(
            seed_user, seed_periods, card,
            ("50.50", _day(1, 7), _day(1, 7)),
            ("-10.30", _day(1, 12), _day(1, 14)),
        )

        assert _read(seed_user, card, _day(1, 13)).balance == Decimal("3.76")
        assert _read(seed_user, card, _day(1, 20)).balance == Decimal("3.61")


class TestTheRateAndTheDay:
    """ruling#5571: the rate is the purchase day's, earned on the posting day."""

    def test_bought_before_the_rate_change_and_posted_after(
        self, seed_user, seed_periods,
    ):
        """$50.50 bought Jan 30 at 1.50% posts Feb 2: $0.76, not 2.00%'s $1.01.

        Feb 1 reads $3.00: it has not posted.  Feb 2 reads 3.00 + 0.76 = $3.76.
        A second $50.50 bought Feb 2, posted Feb 3, earns 2.00%: 1.01, so Feb 3
        reads $4.77.
        """
        card = _visa(seed_user)
        _bought(
            seed_user, seed_periods, card,
            ("50.50", _day(1, 30), _day(2, 2)),
            ("50.50", _day(2, 2), _day(2, 3)),
        )

        assert _read(seed_user, card, _FEB_1).balance == Decimal("3.00")
        assert _read(seed_user, card, _day(2, 2)).balance == Decimal("3.76")
        assert _read(seed_user, card, _day(2, 3)).balance == Decimal("4.77")

    def test_a_purchase_in_flight_earns_no_earlier_than_tomorrow(
        self, seed_user, seed_periods,
    ):
        """$1,100 bought Feb 9, not seen to post, read Feb 10: $3.00 today, $25.00 Feb 11.

        1,100 x 2% = $22.00, earned the pass's tomorrow, Feb 11: 3.00 + 22.00 =
        $25.00 at its close, so the card redeems $25.00 on Feb 12.  Earned on the
        day it was made, today would read $25.00 and the redemption fall Feb 11.
        """
        card = _visa(seed_user)
        _bought(seed_user, seed_periods, card, ("1100.00", _day(2, 9), None))

        rewards = _read(seed_user, card, _day(2, 10))

        assert rewards.balance == Decimal("3.00")
        assert rewards.automatic == (_auto(2, 12),)


class TestRedemptions:
    """An entry under the Cash back item lowers the cash back; other money in moves nothing."""

    def test_one_a_statement_shows_lowers_it_the_day_it_was_credited(
        self, seed_user, seed_periods,
    ):
        """$200 posted Jan 6 earns $3.00; $2.00 redeemed Jan 20.

        Jan 19: 3.00 + 3.00 = $6.00.  Jan 25: 6.00 - 2.00 = $4.00.
        """
        card = _visa(seed_user)
        _bought(seed_user, seed_periods, card, ("200.00", _day(1, 6), _day(1, 6)))
        _redemption(seed_user, card, "2.00", _day(1, 20), shown=True)

        assert _read(seed_user, card, _day(1, 19)).balance == Decimal("6.00")
        assert _read(seed_user, card, _day(1, 25)).balance == Decimal("4.00")

    def test_one_no_statement_has_shown_lowers_it_on_its_date(
        self, seed_user, seed_periods,
    ):
        """$1.00 redeemed Jan 22, on no statement yet: $6.00 on Jan 21, $5.00 on Jan 25."""
        card = _visa(seed_user)
        _bought(seed_user, seed_periods, card, ("200.00", _day(1, 6), _day(1, 6)))
        _redemption(seed_user, card, "1.00", _day(1, 22), shown=False)

        assert _read(seed_user, card, _day(1, 21)).balance == Decimal("6.00")
        assert _read(seed_user, card, _day(1, 25)).balance == Decimal("5.00")

    @pytest.mark.parametrize("shown", (True, False))
    def test_cash_back_taken_back_puts_it_back_and_earns_nothing(
        self, seed_user, seed_periods, shown,
    ):
        """$2.00 redeemed Jan 20 and taken back Jan 23: $4.00, then $6.00 again.

        Jan 22: 3.00 + 3.00 - 2.00 = $4.00.  Jan 25: 4.00 + 2.00 = $6.00.  Read
        as a purchase of $2.00 it would earn 2.00 x 1.5% = $0.03 and put
        nothing back, so $4.03.
        """
        card = _visa(seed_user)
        _bought(seed_user, seed_periods, card, ("200.00", _day(1, 6), _day(1, 6)))
        _redemption(seed_user, card, "2.00", _day(1, 20), shown=True)
        _redemption(seed_user, card, "-2.00", _day(1, 23), shown=shown)

        assert _read(seed_user, card, _day(1, 22)).balance == Decimal("4.00")
        assert _read(seed_user, card, _day(1, 25)).balance == Decimal("6.00")

    def test_other_money_into_the_card_moves_nothing(self, seed_user, seed_periods):
        """A $15.00 statement credit and a $100.00 payment: still $6.00 on Jan 25.

        Neither is under the Cash back item, so neither redeems, and neither is
        a purchase, so neither earns.
        """
        card = _visa(seed_user)
        _bought(seed_user, seed_periods, card, ("200.00", _day(1, 6), _day(1, 6)))
        add_txn(
            db.session, seed_user, seed_periods[0], "Statement credit",
            Decimal("15.00"), status_enum=StatusEnum.RECEIVED, is_income=True,
            due_date=_day(1, 9), account=card, settled_on=_day(1, 9),
        )
        db.session.commit()
        _one_off(seed_user, card, seed_periods[0], "100.00", _day(1, 9))

        assert _read(seed_user, card, _day(1, 25)).balance == Decimal("6.00")

    def test_they_are_found_by_the_item_not_by_a_name(self, seed_user, seed_periods):
        """Renamed, the item's entry is still a redemption: $5.00 on Jan 25."""
        card = _visa(seed_user)
        _bought(seed_user, seed_periods, card, ("200.00", _day(1, 6), _day(1, 6)))
        _redemption(seed_user, card, "1.00", _day(1, 22), shown=True)
        held_cash_back_item(card.id).name = "Venture rewards"
        db.session.commit()

        assert _read(seed_user, card, _day(1, 25)).balance == Decimal("5.00")


@pytest.mark.parametrize("kind", [CardItemKindEnum.INTEREST, CardItemKindEnum.FEE])
class TestInterestAndFeesEarnNothing:
    """What the card charged is no purchase, so it earns nothing and gives nothing back."""

    @staticmethod
    def _charged(seed_user, seed_periods, card, kind, *entries):
        """The Paid row of the card's *kind* item holding each ``(amount, on, posted_on)``."""
        on = entries[0][1]
        row = place_row_of(
            card_item_for(card, kind), derived_span(_period(seed_periods, on)),
            scenario_id=seed_user["scenario"].id,
        )
        db.session.flush()
        for amount, made_on, posted_on in entries:
            bought(row, Decimal(amount), made_on, bank_day=posted_on)
        paid(row, on=on)
        db.session.commit()

    def test_a_posted_charge_and_money_back_move_nothing(
        self, seed_user, seed_periods, kind,
    ):
        """$100.00 charged Jan 20 beside $100.00 of groceries: $4.50, then $4.50 still.

        100.00 x 1.5% = $1.50 for the groceries alone: 3.00 + 1.50 = $4.50,
        where the charge earning too would read $6.00.  $40.00 of the charge
        given back Jan 26 leaves $4.50; as a refund it would take back 40.00 x
        1.5% = $0.60 and read $3.90.
        """
        card = _visa(seed_user)
        _bought(seed_user, seed_periods, card, ("100.00", _day(1, 20), _day(1, 20)))
        self._charged(
            seed_user, seed_periods, card, kind,
            ("100.00", _day(1, 20), _day(1, 20)),
            ("-40.00", _day(1, 26), _day(1, 26)),
        )

        assert _read(seed_user, card, _day(1, 25)).balance == Decimal("4.50")
        assert _read(seed_user, card, _day(1, 28)).balance == Decimal("4.50")

    def test_a_charge_no_statement_has_shown_brings_no_redemption(
        self, seed_user, seed_periods, kind,
    ):
        """$1,100 charged Feb 9, not seen to post, read Feb 10: $3.00, and nothing redeemed.

        As a purchase it would earn 1,100 x 2% = $22.00 on Feb 11, reach $25.00
        and be redeemed on Feb 12 (:class:`TestTheRateAndTheDay`'s case).
        """
        card = _visa(seed_user)
        self._charged(
            seed_user, seed_periods, card, kind, ("1100.00", _day(2, 9), None),
        )

        rewards = _read(seed_user, card, _day(2, 10))

        assert rewards.balance == Decimal("3.00")
        assert rewards.automatic == ()


class TestAutomaticRedemptions:
    """ruling#5569: exactly the threshold, the day after the cash back reaches it."""

    def test_reaching_the_threshold_redeems_it_the_next_day(
        self, seed_user, seed_periods,
    ):
        """Read Feb 5 holding $3.00; bills at 2.00% Feb 10, Feb 20 and Mar 5.

        Feb 10: $600 earns 12.00, $15.00.  Feb 20: $500 earns 10.00, $25.00, at
        the threshold, so $25.00 on Feb 21, $0.00.  Mar 5: $1,300 earns 26.00,
        so $25.00 on Mar 6, $1.00 left.
        """
        card = _visa(seed_user)
        _bill(seed_user, seed_periods, card, "600.00", _day(2, 10))
        _bill(seed_user, seed_periods, card, "500.00", _day(2, 20))
        _bill(seed_user, seed_periods, card, "1300.00", _day(3, 5))

        rewards = _read(seed_user, card, _day(2, 5))

        assert rewards.balance == Decimal("3.00")
        assert rewards.threshold == _THRESHOLD
        assert rewards.automatic == (_auto(2, 21), _auto(3, 6))
        assert rewards.next_automatic == _auto(2, 21)
        assert rewards.through == date(2026, 5, 21)

    def test_twice_the_threshold_redeems_on_two_days(self, seed_user, seed_periods):
        """$2,600 Feb 10 earns 52.00: $55.00, then $25.00 Feb 11 and Feb 12, $5.00 left."""
        card = _visa(seed_user)
        _bill(seed_user, seed_periods, card, "2600.00", _day(2, 10))

        assert _read(seed_user, card, _day(2, 5)).automatic == (
            _auto(2, 11), _auto(2, 12),
        )

    def test_a_card_redeemed_by_hand_works_out_none(self, seed_user, seed_periods):
        """December's terms alone: $2,600 at 1.50% earns 39.00, and nothing is redeemed."""
        card = _visa(seed_user, threshold_from_feb=False)
        _bill(seed_user, seed_periods, card, "2600.00", _day(2, 10))

        rewards = _read(seed_user, card, _day(2, 5))

        assert rewards.threshold is None
        assert rewards.automatic == ()
        assert rewards.next_automatic is None

    def test_a_threshold_set_later_redeems_from_its_day(self, seed_user, seed_periods):
        """$2,000 posted Jan 6 at 1.50% earns 30.00: $33.00, by hand until Feb 1.

        Read Jan 20, no threshold is in force, and none is worked out in January.
        Feb 1's terms set $25.00, so the close of Feb 1 is at or above it and the
        card redeems $25.00 on Feb 2, $8.00 left.
        """
        card = _visa(seed_user)
        _bought(seed_user, seed_periods, card, ("2000.00", _day(1, 6), _day(1, 6)))

        rewards = _read(seed_user, card, _day(1, 20))

        assert rewards.balance == Decimal("33.00")
        assert rewards.threshold is None
        assert rewards.automatic == (_auto(2, 2),)

    def test_one_nobody_recorded_is_worked_out_on_its_own_day(
        self, seed_user, seed_periods,
    ):
        """$1,250 posted Feb 3 at 2.00% earns 25.00: $28.00, so $25.00 on Feb 4, read Feb 10.

        No line says so yet, and the card redeemed all the same: 28.00 - 25.00 =
        $3.00 is left, and nothing more is due to be redeemed.
        """
        card = _visa(seed_user)
        _bought(seed_user, seed_periods, card, ("1250.00", _day(2, 3), _day(2, 3)))

        rewards = _read(seed_user, card, _day(2, 10))

        assert rewards.balance_on(_day(2, 3)) == Decimal("28.00")
        assert rewards.balance == Decimal("3.00")
        assert rewards.automatic == rewards.unrecorded == (_auto(2, 4),)
        assert rewards.unrecorded_total == _THRESHOLD
        assert rewards.next_automatic is None

    def test_a_recorded_one_on_its_day_is_that_days_own(self, seed_user, seed_periods):
        """$3,750 posted Feb 3 earns 75.00: $78.00; the first of three $25.00 recorded Feb 4.

        Feb 4's is the record's, so Feb 5's and Feb 6's are worked out, and
        78.00 - 75.00 = $3.00 is left.  Both on Feb 4, with the record covered
        (78.00 - 50.00 = $28.00), would leave Feb 5's the last.
        """
        card = _visa(seed_user)
        _bought(seed_user, seed_periods, card, ("3750.00", _day(2, 3), _day(2, 3)))
        _redemption(seed_user, card, "25.00", _day(2, 4), shown=True)

        rewards = _read(seed_user, card, _day(2, 10))

        assert rewards.automatic == (_auto(2, 5), _auto(2, 6))
        assert rewards.balance == Decimal("3.00")

    def test_one_recorded_days_later_takes_its_place(self, seed_user, seed_periods):
        """$28.00 on Feb 3 and $25.00 recorded Feb 6: none worked out, $3.00 left.

        Feb 4's would leave Feb 6 at 28.00 - 25.00 - 25.00 = -$22.00, so the
        record is what became of it.
        """
        card = _visa(seed_user)
        _bought(seed_user, seed_periods, card, ("1250.00", _day(2, 3), _day(2, 3)))
        _redemption(seed_user, card, "25.00", _day(2, 6), shown=True)

        rewards = _read(seed_user, card, _day(2, 10))

        assert rewards.automatic == ()
        assert rewards.balance_on(_day(2, 5)) == Decimal("28.00")
        assert rewards.balance == Decimal("3.00")

    def test_one_a_later_record_leaves_room_for_is_worked_out(
        self, seed_user, seed_periods,
    ):
        """$28.00 on Feb 3 and $3.00 by hand Feb 6: Feb 4's $25.00 leaves it 3.00, to the cent.

        28.00 - 25.00 - 3.00 = $0.00 on Feb 6.  $3.01 by hand would leave
        -$0.01, so none would be worked out and 28.00 - 3.01 = $24.99 is left.
        """
        card = _visa(seed_user)
        _bought(seed_user, seed_periods, card, ("1250.00", _day(2, 3), _day(2, 3)))
        _redemption(seed_user, card, "3.00", _day(2, 6), shown=True)

        rewards = _read(seed_user, card, _day(2, 10))
        assert (rewards.automatic, rewards.balance) == ((_auto(2, 4),), _ZERO)

        _redemption(seed_user, card, "0.01", _day(2, 6), shown=True)

        rewards = _read(seed_user, card, _day(2, 10))
        assert (rewards.automatic, rewards.balance) == ((), Decimal("24.99"))

    def test_none_is_worked_out_again_until_the_record_it_gives_way_to_has_passed(
        self, seed_user, seed_periods,
    ):
        """$28.00 on Feb 3, $25.00 recorded Feb 6, $1,100 posted Feb 8: $25.00 on Feb 9.

        Feb 6 leaves 28.00 - 25.00 = $3.00; Feb 8 earns 22.00, $25.00, at the
        threshold with no record after it.
        """
        card = _visa(seed_user)
        _bought(
            seed_user, seed_periods, card,
            ("1250.00", _day(2, 3), _day(2, 3)), ("1100.00", _day(2, 8), _day(2, 8)),
        )
        _redemption(seed_user, card, "25.00", _day(2, 6), shown=True)

        rewards = _read(seed_user, card, _day(2, 10))

        assert rewards.automatic == (_auto(2, 9),)
        assert rewards.balance == _ZERO


class TestTheOpening:
    """ruling#5567: the walk starts from the figure on the opening record."""

    def test_an_unstated_opening_counts_from_nothing_and_says_so(
        self, seed_user, seed_periods,
    ):
        """No figure stated: $200 posted Jan 6 reads $3.00, the opening ``None``."""
        card = _visa(seed_user, opening=None)
        _bought(seed_user, seed_periods, card, ("200.00", _day(1, 6), _day(1, 6)))

        rewards = _read(seed_user, card, _day(1, 20))

        assert rewards.opening is None
        assert rewards.opened_on == _day(1, 1)
        assert rewards.balance == Decimal("3.00")

    @pytest.mark.usefixtures("seed_periods")
    def test_a_card_with_no_terms_and_an_account_that_is_no_card_have_none(
        self, seed_user,
    ):
        """A dormant card and checking: ``None``, nothing derived."""
        dormant = create_account_of_type(
            seed_user, db.session, "Credit Card", "Amex",
            anchor_balance=_ZERO, observed_on=_day(1, 2),
        )
        db.session.commit()

        assert _read(seed_user, dormant, _day(1, 20)) is None
        assert _read(seed_user, seed_user["account"], _day(1, 20)) is None


class TestPastTheSavedSchedule:
    """The estimated tier's spending on the card earns too, read past May 21."""

    @pytest.mark.usefixtures("seed_periods")
    def test_an_estimated_bill_earns_the_day_it_lands(self, seed_user):
        """$1,100 every paycheck on the card, no row written: 22.00 on each projected payday.

        Past May 21 the paydays are May 22, Jun 5 and Jun 19.  3.00 + 22.00 =
        $25.00 at the close of May 22, so $25.00 on May 23, $0.00; Jun 5 brings
        $22.00; Jun 19 $44.00, so $25.00 on Jun 20, $19.00 left.
        """
        card = _visa(seed_user)
        make_expense_template(
            db.session, seed_user, amount="1100.00", name="Rent on the card",
            account=card,
        )
        db.session.commit()
        ctx = BalanceContext.build(seed_user["user"].id, as_of=_day(2, 5))
        folded = assembled_fold(card, ctx)

        rewards = folded.rewards.walked(date(2026, 6, 30))

        assert rewards.balance == Decimal("3.00")
        assert rewards.automatic == (
            AutomaticRedemption(on=date(2026, 5, 23), amount=_THRESHOLD),
            AutomaticRedemption(on=date(2026, 6, 20), amount=_THRESHOLD),
        )


class TestARedemptionTheCashBackDoesNotCover:
    """task#6168: it is recorded, and the walk says the first day that ends short."""

    @pytest.mark.parametrize("redeemed, short", [
        ("33.00", None),
        ("33.01", CashBackShort(on=_day(1, 20), closes_at=Decimal("-0.01"))),
        ("34.00", CashBackShort(on=_day(1, 20), closes_at=Decimal("-1.00"))),
    ])
    def test_its_own_day_covers_it_to_the_cent(
        self, seed_user, seed_periods, redeemed, short,
    ):
        """By hand only: $2,000 posted Jan 6 at 1.50% earns 30.00, so $33.00 from Jan 6.

        $33.00 redeemed on Jan 20 ends the day at $0.00, $33.01 at -$0.01 and
        $34.00 at -$1.00, each the page's own figure for the day.
        """
        card = _visa(seed_user, threshold_from_feb=False)
        _bought(seed_user, seed_periods, card, ("2000.00", _day(1, 6), _day(1, 6)))
        _redemption(seed_user, card, redeemed, _day(1, 20), shown=False)

        rewards = _read(seed_user, card, _day(1, 20))

        assert rewards.short == short
        assert rewards.balance == Decimal("33.00") - Decimal(redeemed)

    def test_a_purchase_not_yet_shown_covers_it_once_it_posts(
        self, seed_user, seed_periods,
    ):
        """$3.00 held, $2,000 bought Jan 18 not shown yet, $33.00 redeemed Jan 20.

        Read Jan 20 the purchase earns nothing yet: 3.00 - 33.00 = -$30.00.
        Shown posted Jan 19 it earns 30.00 that day, and Jan 20 ends at $0.00.
        """
        card = _visa(seed_user, threshold_from_feb=False)
        _bought(seed_user, seed_periods, card, ("2000.00", _day(1, 18), None))
        _redemption(seed_user, card, "33.00", _day(1, 20), shown=True)

        assert _read(seed_user, card, _day(1, 20)).short == CashBackShort(
            on=_day(1, 20), closes_at=Decimal("-30.00"),
        )

        purchase = (
            db.session.query(TransactionEntry)
            .filter_by(account_id=card.id, amount=Decimal("2000.00")).one()
        )
        record_settle_day(purchase, SettleDay(
            day=_day(1, 19), basis=SettledDayBasisEnum.OBSERVED,
        ))
        db.session.commit()

        rewards = _read(seed_user, card, _day(1, 20))
        assert (rewards.short, rewards.balance) == (None, _ZERO)

    def test_a_later_redemption_it_leaves_too_little_for(
        self, seed_user, seed_periods,
    ):
        """$33.00 redeemed Jan 25, as the statement brought it in, and $10.00 by hand Jan 20.

        Jan 20 is covered (33.00 - 10.00 = $23.00) and Jan 25 ends at 23.00 -
        33.00 = -$10.00: the same redemption recorded twice.
        """
        card = _visa(seed_user, threshold_from_feb=False)
        _bought(seed_user, seed_periods, card, ("2000.00", _day(1, 6), _day(1, 6)))
        _redemption(seed_user, card, "33.00", _day(1, 25), shown=True)
        assert _read(seed_user, card, _day(1, 28)).short is None

        _redemption(seed_user, card, "10.00", _day(1, 20), shown=False)

        rewards = _read(seed_user, card, _day(1, 28))
        assert rewards.balance_on(_day(1, 20)) == Decimal("23.00")
        assert rewards.short == CashBackShort(
            on=_day(1, 25), closes_at=Decimal("-10.00"),
        )

    def test_the_first_of_two_days_is_the_one_said_and_what_it_earns_later_hides_neither(
        self, seed_user, seed_periods,
    ):
        """$3.00 held: $5.00 on Jan 8 and $1.00 on Jan 10, then $2,000 posted Jan 12.

        Jan 8 ends at -$2.00 and Jan 10 at -$3.00.  30.00 earned Jan 12 brings
        the cash back to $27.00, and Jan 8 is still said: $5.00 was more than
        this app knows the card held.
        """
        card = _visa(seed_user, threshold_from_feb=False)
        _redemption(seed_user, card, "5.00", _day(1, 8), shown=True)
        _redemption(seed_user, card, "1.00", _day(1, 10), shown=True)
        _bought(seed_user, seed_periods, card, ("2000.00", _day(1, 12), _day(1, 12)))

        rewards = _read(seed_user, card, _day(1, 20))

        assert rewards.balance == Decimal("27.00")
        assert rewards.short == CashBackShort(
            on=_day(1, 8), closes_at=Decimal("-2.00"),
        )

    def test_a_later_refund_leaves_no_redemption_short(self, seed_user, seed_periods):
        """$2,000 posted Jan 6 earns 30.00; $1,000 back, posted Jan 24, takes back 15.00.

        All $33.00 redeemed on Jan 20 ends that day at $0.00, and the refund
        then takes the cash back to -$15.00, which the issuer holds; no
        redemption follows it, so nothing is short.
        """
        card = _visa(seed_user, threshold_from_feb=False)
        _bought(
            seed_user, seed_periods, card,
            ("2000.00", _day(1, 6), _day(1, 6)),
            ("-1000.00", _day(1, 22), _day(1, 24)),
        )
        _redemption(seed_user, card, "33.00", _day(1, 20), shown=True)

        rewards = _read(seed_user, card, _day(1, 28))

        assert rewards.balance == Decimal("-15.00")
        assert rewards.short is None

    def test_a_later_day_cash_back_is_taken_back_leaves_none_short(
        self, seed_user, seed_periods,
    ):
        """The refund's case above, with $5.00 the card takes back on Jan 26.

        Jan 26 ends at 0.00 - 15.00 + 5.00 = -$10.00, which is the refund's
        doing: nothing is redeemed that day, so nothing is short.
        """
        card = _visa(seed_user, threshold_from_feb=False)
        _bought(
            seed_user, seed_periods, card,
            ("2000.00", _day(1, 6), _day(1, 6)),
            ("-1000.00", _day(1, 22), _day(1, 24)),
        )
        _redemption(seed_user, card, "33.00", _day(1, 20), shown=True)
        _redemption(seed_user, card, "-5.00", _day(1, 26), shown=True)

        rewards = _read(seed_user, card, _day(1, 28))

        assert rewards.balance == Decimal("-10.00")
        assert rewards.short is None

    @pytest.mark.parametrize("on, redeemed, short", [
        (10, "10.00", None),
        (11, "28.00", CashBackShort(on=_day(2, 15), closes_at=Decimal("-18.00"))),
    ])
    def test_one_already_recorded_after_it_is_asked_about(
        self, seed_user, seed_periods, on, redeemed, short,
    ):
        """$1,250 posted Feb 3 at 2.00% earns 25.00: $28.00; $18.00 redeemed Feb 15.

        Feb 4's $25.00 would leave Feb 15 at 28.00 - 25.00 - 18.00 = -$15.00, so
        the record outranks it and none is worked out.  $10.00 by hand on Feb
        10 leaves Feb 15 at 28.00 - 10.00 - 18.00 = $0.00: covered.  $28.00 by
        hand on Feb 11 ends that day at $0.00 and Feb 15 at -$18.00.
        """
        card = _visa(seed_user)
        _bought(seed_user, seed_periods, card, ("1250.00", _day(2, 3), _day(2, 3)))
        _redemption(seed_user, card, "18.00", _day(2, 15), shown=False)
        rewards = _read(seed_user, card, _day(2, 11))
        assert rewards.automatic == ()
        assert rewards.balance_on(_day(2, 15)) == Decimal("10.00")

        _redemption(seed_user, card, redeemed, _day(2, on), shown=False)

        assert _read(seed_user, card, _day(2, 11)).short == short

    @pytest.mark.parametrize("redeemed, short", [
        ("28.00", None),
        ("28.01", CashBackShort(on=_day(2, 10), closes_at=Decimal("-0.01"))),
    ])
    def test_one_the_card_made_by_itself_gives_way(
        self, seed_user, seed_periods, redeemed, short,
    ):
        """$28.00 on Feb 3, $25.00 worked out Feb 4, $3.00 left on Feb 10: $28.00 is covered.

        The $25.00 may be the one being recorded, so it gives way: 28.00 - 28.00
        = $0.00, and $28.01 is a cent more than the card ever held.
        """
        card = _visa(seed_user)
        _bought(seed_user, seed_periods, card, ("1250.00", _day(2, 3), _day(2, 3)))
        before = _read(seed_user, card, _day(2, 10))
        assert (before.automatic[0], before.balance) == (_auto(2, 4), Decimal("3.00"))

        _redemption(seed_user, card, redeemed, _day(2, 10), shown=False)

        rewards = _read(seed_user, card, _day(2, 10))
        assert rewards.short == short
        assert rewards.balance == Decimal("28.00") - Decimal(redeemed)

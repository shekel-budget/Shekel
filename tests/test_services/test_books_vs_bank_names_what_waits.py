"""
Shekel Budget App -- Books vs bank compares what posted and names what waits

Plan step **credit_card:CC-6**, its task#5379 (**ruling#5371**, answer A), the comparison's
half of what task#5378 set apart in a day's facts: a card purchase the bank has not
posted yet is waiting to post, never a day the books and the bank disagree.  So the day
it was bought sets what the books recorded against the bank's lines and names the rest
as waiting; the level keeps its whole gap and says how much of it waits; and what reads
the level as a verdict (the Reconcile hero's off by and Done, the standing gap and the
constant offset) reads the gap less what waits.

**The one example** is the ruling's: a card whose books open Jan 14, owing nothing; a
$250.00 bill on it dated Jan 17; $55.00 bought on it Jan 18 and not posted; $250.00 typed
for it on Jan 20; and the card's file for Jan 15 - Jan 21 holding the bill's line alone,
priced at -$250.00 on Jan 21.  The $55.00 is a purchase ticked CC with no posting day, or
a row Credit put on the card and not ticked (ruling#5061): the same either way.

* Jan 17: recorded -$250.00, the bank's line -$250.00.  Jan 18: recorded $0.00, waiting
  -$55.00, the bank $0.00.  No day disagrees.
* Jan 21: the books -$305.00 (250 + 55 owed), the bank -$250.00, apart -$55.00, all of it
  waiting: off by -55 - -55 = $0.00.
* Once the bank posts it Jan 23 and its line is matched, Jan 23 reads -$55.00 on both
  sides and nothing waits.

**The failing control** is the tree before the task: Jan 18's recorded held the $55.00,
so the day disagreed by -$55.00, the hero read off by -$55.00 and was never Done, and the
Outstanding difference card's footer counted one day disagreeing.

**Paydays are Jan 2, Jan 16, Jan 30 and Feb 13.**  Every read is held at Jan 22 but the
hero's, which is read where the Reconcile page reads it, on the suite's frozen today.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.statement_import import BankStatementLine
from app.models.transaction import Transaction
from app.services import bank_agreement
from app.services.balance_at import BalanceContext
from app.services.card_terms import set_terms
from app.services.outstanding_difference import outstanding_difference
from app.services.statement_match import Tab, accept_match, reconcile_page
from tests._events import event
from tests._test_helpers import create_account_via_service
from tests.test_services.test_a_card_purchase_waits_for_its_tick import _bought
from tests.test_services.test_a_credit_row_waits_for_its_tick import _put_on_the_card
from tests.test_services.test_card_payment_follows_what_is_owed import _true_up
from tests.test_services.test_card_payment_price import _spend
from tests.test_services.test_due_date_repeat_read_pass import _TERMS_FROM, _terms
from tests.test_services.test_statement_import._placement_builder import _seed_import
from tests.test_services.test_statement_match._builders import a_scope, a_submission

_JAN_14 = date(2026, 1, 14)
_JAN_15 = date(2026, 1, 15)
_JAN_17 = date(2026, 1, 17)
_JAN_18 = date(2026, 1, 18)
_JAN_20 = date(2026, 1, 20)
_JAN_21 = date(2026, 1, 21)
_JAN_22 = date(2026, 1, 22)
_JAN_23 = date(2026, 1, 23)
_JAN_24 = date(2026, 1, 24)
_JAN_28 = date(2026, 1, 28)
_ZERO = Decimal("0.00")
_WAITING = Decimal("-55.00")

_HOW = pytest.mark.parametrize("how", ["cc_tick", "credit"])


def _a_card(seed_user):
    """A card whose books open Jan 14 owing nothing, closing on the 5th, due on the 27th."""
    card = create_account_via_service(
        seed_user, db.session, "Credit Card", "Visa", _ZERO, _JAN_14,
    )
    set_terms(card.id, card.user_id, _TERMS_FROM, _terms(27, 22))
    db.session.commit()
    return card


def _example(how, seed_user, seed_periods):
    """The ruling's example, its file imported.

    Returns:
        ``(card, the $55.00's movement, the bill)``: the movement is the purchase ticked
        CC, or the payment Credit put on the card; the bill is the $250.00 row.
    """
    card = _a_card(seed_user)
    _spend(seed_user, card, seed_periods[1], "250.00", _JAN_17)
    if how == "cc_tick":
        movement = _bought(seed_user, seed_periods, card, _JAN_18)
    else:
        movement = _put_on_the_card(seed_user, seed_periods, _JAN_18)
    _true_up(card, "250.00", _JAN_20)
    _seed_import(
        db, card, stated="-250.00", effective_on=_JAN_21, proved=True,
        lines=[(_JAN_17, "-250.00")], period=(_JAN_15, _JAN_21),
        file_name="jan.ofx",
    )
    db.session.commit()
    bill = db.session.query(Transaction).filter_by(account_id=card.id).one()
    return card, movement, bill


def _agreement(seed_user, card, as_of=_JAN_22):
    """*card*'s Books vs bank, read *as_of*."""
    return bank_agreement.bank_agreement(
        card, BalanceContext.build(seed_user["user"].id, as_of=as_of),
    )


def _on(agreement, day):
    """The comparison's *day*."""
    return next(each for each in agreement.days if each.day == day)


def _line_on(card, day):
    """*card*'s one bank line posted *day*."""
    return (
        db.session.query(BankStatementLine)
        .filter_by(account_id=card.id, posted_on=day)
        .one()
    )


def _match(seed_user, card, line, *, transactions=(), entries=()):
    """Accept *line* against what *card*'s Reconcile page offers, as the owner would."""
    scope = a_scope(seed_user, card)
    accept_match(
        a_submission(
            scope, lines=[line], transactions=transactions,
            entries=[event(entry.id) for entry in entries],
        ),
        scope,
    )
    db.session.commit()


class TestTheDayItWasBought:
    """Jan 18 sets what posted against the bank's lines and names the rest."""

    @_HOW
    def test_it_agrees_and_names_what_waits(self, seed_user, seed_periods, how):
        """Jan 18: recorded $0.00 against the bank's $0.00, waiting -$55.00; no day disagrees.

        Jan 17 sets the bill's -$250.00 against its line's -$250.00.  Across the drawn days
        -$55.00 waits, all of it on Jan 18.
        """
        card, _movement, _bill = _example(how, seed_user, seed_periods)

        agreement = _agreement(seed_user, card)

        jan_17, jan_18 = _on(agreement, _JAN_17), _on(agreement, _JAN_18)
        assert (jan_17.recorded, jan_17.waiting, jan_17.bank_lines) == (
            Decimal("-250.00"), _ZERO, Decimal("-250.00"),
        )
        assert (jan_18.recorded, jan_18.waiting, jan_18.bank_lines) == (
            _ZERO, _WAITING, _ZERO,
        )
        assert jan_18.agrees is True
        assert agreement.disagreeing == []
        assert [day.day for day in agreement.waiting_days] == [_JAN_18]
        assert agreement.waiting_total == _WAITING

    @_HOW
    def test_its_drill_down_marks_it_waiting_by_its_movement(
        self, seed_user, seed_periods, how,
    ):
        """Jan 18 lists the $55.00 once, waiting, under its movement; Jan 17's bill waits not.

        The rows waiting sum to the day's waiting, -$55.00, and the rest to its recorded:
        $0.00 on Jan 18, the bill's -$250.00 on Jan 17, which no movement records yet.
        """
        card, movement, _bill = _example(how, seed_user, seed_periods)
        ctx = BalanceContext.build(seed_user["user"].id, as_of=_JAN_22)

        jan_18 = bank_agreement.day_detail(card, ctx, _JAN_18)
        jan_17 = bank_agreement.day_detail(card, ctx, _JAN_17)

        assert [
            (row.entry_id, row.amount, row.waiting, row.matched) for row in jan_18.rows
        ] == [(movement.id, _WAITING, True, False)]
        assert [
            (row.entry_id, row.amount, row.waiting, row.description)
            for row in jan_17.rows
        ] == [(None, Decimal("-250.00"), False, "Groceries")]


class TestTheLevel:
    """The gap stays whole and says how much waits; the verdicts read what is left."""

    @_HOW
    def test_the_gap_is_all_waiting_so_nothing_is_off(
        self, seed_user, seed_periods, how,
    ):
        """Jan 21: books -$305.00, bank -$250.00, apart -$55.00, -$55.00 waiting, off $0.00.

        Every day the books state a balance for is off by $0.00: Jan 15 and Jan 16 before
        anything moved, Jan 17 at -250 against -250, Jan 18 - Jan 21 at -305 - -250 - -55.
        So the standing gap is $0.00, and the constant offset $0.00 where the bare gap,
        $0.00 then -$55.00, is constant across nothing.
        """
        card, _movement, _bill = _example(how, seed_user, seed_periods)

        agreement = _agreement(seed_user, card)

        jan_21 = _on(agreement, _JAN_21)
        assert (
            jan_21.app_balance, jan_21.bank_balance, jan_21.gap,
            jan_21.waiting_through, jan_21.off_by,
        ) == (
            Decimal("-305.00"), Decimal("-250.00"), _WAITING, _WAITING, _ZERO,
        )
        assert {day.off_by for day in agreement.days} == {_ZERO}
        assert (agreement.standing_gap, agreement.constant_offset) == (_ZERO, _ZERO)


class TestTheReconcileHero:
    """Off by nothing with $55.00 waiting, and Done."""

    @_HOW
    def test_it_is_done_with_the_purchase_waiting(self, seed_user, seed_periods, how):
        """Jan 21: bank -$250.00, books -$305.00, off by $0.00, -$55.00 waiting, Done.

        The bill's line is matched to the bill, so nothing is left to explain.
        """
        card, _movement, bill = _example(how, seed_user, seed_periods)
        _match(seed_user, card, _line_on(card, _JAN_17), transactions=[bill])
        agreement = bank_agreement.bank_agreement(
            card, BalanceContext.build(seed_user["user"].id),
        )

        page = reconcile_page(a_scope(seed_user, card), agreement, Tab.TO_EXPLAIN)

        assert (
            page.hero.day, page.hero.bank, page.hero.books, page.hero.off_by,
            page.hero.waiting, page.hero.to_explain, page.hero.unpriced_after,
        ) == (
            _JAN_21, Decimal("-250.00"), Decimal("-305.00"), _ZERO, _WAITING, 0, 0,
        )
        assert page.is_done is True


class TestTheOutstandingDifference:
    """Its footer, folded out of this comparison, reconciles the span."""

    @_HOW
    def test_its_footer_reconciles(self, seed_user, seed_periods, how):
        """Jan 15 - Jan 20, all imported and compared, none disagreeing.

        The figure is $0.00: the books, 250 owed, beside the $250.00 typed, the $55.00
        left out of both (ruling#5060).
        """
        card, _movement, _bill = _example(how, seed_user, seed_periods)

        found = outstanding_difference(
            card, BalanceContext.build(seed_user["user"].id, as_of=_JAN_22),
        )

        verdict = found.reconciliation
        assert (verdict.first_day, verdict.last_day) == (_JAN_15, _JAN_20)
        assert (verdict.day_count, verdict.compared, verdict.disagreeing) == (6, 6, 0)
        assert verdict.reconciles is True
        assert (found.difference.amount, found.difference.on_top) == (_ZERO, _WAITING)


class TestOnceItPosts:
    """Posted Jan 23 and matched, it reads on both sides that day and waits no more."""

    @_HOW
    def test_its_line_matched_reads_on_both_sides(self, seed_user, seed_periods, how):
        """Jan 23: recorded -$55.00, the bank's line -$55.00; Jan 18 and the level wait not.

        Read Jan 24 with the card's next file, Jan 22 - Jan 28, holding the line.  Jan 21's
        books are back at -$250.00, the bank's, with nothing waiting.
        """
        card, movement, _bill = _example(how, seed_user, seed_periods)
        _seed_import(
            db, card, lines=[(_JAN_23, "-55.00")], period=(_JAN_22, _JAN_28),
            file_name="jan2.ofx",
        )
        db.session.commit()
        if how == "cc_tick":
            _match(seed_user, card, _line_on(card, _JAN_23), entries=[movement])
        else:
            _match(
                seed_user, card, _line_on(card, _JAN_23),
                transactions=[movement.transaction],
            )

        agreement = _agreement(seed_user, card, as_of=_JAN_24)

        jan_18, jan_21, jan_23 = (
            _on(agreement, _JAN_18), _on(agreement, _JAN_21), _on(agreement, _JAN_23),
        )
        assert (jan_23.recorded, jan_23.waiting, jan_23.bank_lines) == (
            _WAITING, _ZERO, _WAITING,
        )
        assert (jan_18.recorded, jan_18.waiting) == (_ZERO, _ZERO)
        assert (jan_21.app_balance, jan_21.waiting_through, jan_21.off_by) == (
            Decimal("-250.00"), _ZERO, _ZERO,
        )
        assert (agreement.disagreeing, agreement.waiting_total) == ([], _ZERO)

"""
Shekel Budget App -- the words of the card page's warning, and which are drawn

Plan step **credit_card:CC-6**, its task#4189, from task#4119's review and
task#4185's: the warning names the payment that pays a statement after its due
date (L3), the payments apart from a refund (L4), what more meets the minimum
where less of the statement is owed now than is left of it (M1), and how much a
choice is above what is left (task#4185's L2); and of the statements paid in
part only the nearest is drawn, every one below its minimum always (M3).  Every
request goes through the doors a browser posts.

**The calendar, the card and the clock** are
:mod:`tests.test_routes.test_card_statement_payment`'s: paychecks from Fri Jan
2 2026; the Visa closes on the 5th and falls due on the 27th, its minimum 2% with
a $25.00 floor; $800 goes on it Jan 3, so the Jan 5 statement is $800.00 with a
$25.00 minimum, due Jan 27; today is held at Jan 8.  Inside the saved horizon
(May 21) it falls due Jan 27, Feb 27, Mar 27 and Apr 27.
"""

import re
from datetime import date
from decimal import Decimal

import pytest

from app.enums import CardPaymentModeEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.services.card_terms import set_terms
from tests._card_charges import plan_charge
from tests._card_payments import (
    cancel_payment,
    due_date_payment,
    one_off_payment,
    type_over_payment,
)
from tests._card_terms import a_visa as _service_card, card_terms
from tests._test_helpers import add_txn, freeze_today
from tests._typed_balances import true_up_card
from tests.test_routes.test_a_terms_change_moves_the_payments import _row_on
from tests.test_routes.test_card_payment_doors import _flashes
from tests.test_routes.test_card_statement_payment import (
    _door,
    _form,
    _page,
    _planned,
    _post,
    _press,
    _scheduled_minimum,
    _unpaid,
)
from tests.test_routes.test_the_card_payment_door import _card, _with_its_payoff

_TODAY = date(2026, 1, 8)
_JAN_10 = date(2026, 1, 10)
_JAN_16 = date(2026, 1, 16)
_JAN_28 = date(2026, 1, 28)
_FEB_3 = date(2026, 2, 3)
_FEB_27 = date(2026, 2, 27)
_MAR_6 = date(2026, 3, 6)
_MAR_13 = date(2026, 3, 13)
_MAR_19 = date(2026, 3, 19)
_MAR_27 = date(2026, 3, 27)
_APR_27 = date(2026, 4, 27)

#: The late sentence of a statement with nothing planned after its due date.
_NOTHING_AFTER = (
    "Anything paid after Jan 27 is late: the minimum is missed, so a late fee, "
    "and interest."
)


@pytest.fixture(autouse=True)
def _frozen(monkeypatch):
    """Hold every clock the doors and their passes read at Jan 8."""
    freeze_today(monkeypatch, _TODAY)


def _region(page, due_key):
    """The markup of the warning listed under *due_key*, to the end of its own form.

    The form is the last thing a warning draws, so nothing below it on the page
    is read as the warning's: not the next warning, and not, under the last one,
    the cash back card's Redeem form, whose box is named ``amount`` too
    (task#5577).
    """
    region, closed, _below = page.split(
        f'id="card-statement-{due_key}"', 1,
    )[1].partition("</form>")
    assert closed and '<div class="alert' not in region, (
        f"the warning listed under {due_key} draws no form of its own"
    )
    return region


def _words(page, due_key):
    """The text of the warning listed under *due_key*, its form's labels included.

    The tags are dropped and the whitespace closed up, so a sentence reads as
    the owner reads it.
    """
    return " ".join(re.sub(r"<[^>]+>", "", _region(page, due_key)).split())


def _drawn(page):
    """The due dates whose warning *page* draws, in order."""
    return re.findall(r'id="card-statement-(\d{4}-\d{2}-\d{2})"', page)


def _cancel_after(template, day):
    """Cancel each of *template*'s rows dated after *day*."""
    for row in db.session.query(Transfer).filter(
        Transfer.transfer_template_id == template.id, Transfer.due_date > day,
    ).all():
        cancel_payment(row)


def _cut_cycle(seed_user):
    """A Visa due the 19th, 27 days after its close; from Mar 1, due the 6th, 1 day after.

    ``test_card_statements_to_fall_due``'s cut cycle: Mar 19 pays the Mar 5
    statement, which holds all of the Feb 20 statement's balance, so that
    statement is listed under Mar 6 and Mar 19 both.

    Returns:
        The card, flushed.
    """
    card = _service_card(seed_user, due_day=19, days=27)
    set_terms(card.id, card.user_id, date(2026, 3, 1), card_terms(6, 1))
    db.session.commit()
    return card


class TestTheLatePayment:
    """L3: the warning names the payment that pays the statement after its due date."""

    def test_the_payoff_row_after_the_due_date(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """ruling#4116's example: Jan 16 cancelled, so Jan 30's $800.00 is late."""
        with app.app_context():
            card, _payoff = _unpaid(seed_user, seed_periods)

            words = _words(_page(auth_client, card), "2026-01-27")

            assert (
                "The statement closing Jan 5 needs at least $25.00 by Jan 27. "
                "Your payments by then come to $0.00. Your next payment to the "
                "card, $800.00 on Jan 30, is after Jan 27: the minimum is missed, "
                "so a late fee, and interest."
            ) in words
            assert "Anything paid after" not in words
            assert "still owed" not in words

    def test_a_one_off_after_the_due_date(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """$800 sent dated Jan 28 is named, not Jan 30's row, which it empties."""
        with app.app_context():
            card, _payoff = _unpaid(seed_user, seed_periods)
            one_off_payment(seed_user, card, seed_periods[1], "800.00", _JAN_28)

            words = _words(_page(auth_client, card), "2026-01-27")

            assert "Your next payment to the card, $800.00 on Jan 28, is after Jan 27:" in words

    def test_nothing_saved_after_it(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Every saved payoff cancelled: the estimated May 22 is named, and every statement drawn.

        Nothing saved pays the card after Jan 27, to the last saved paycheck's
        end, May 21; the first projected payday, May 22, pays the $800.00 the
        card owes at the end of May 21 (ruling#4546 and ruling#4556).  This
        case read "Anything paid after Jan 27 is late" until task#4551.
        Each statement holds the one before it unpaid, so each is below its
        $25.00 minimum, and none below its minimum is folded away.
        """
        with app.app_context():
            card, payoff = _unpaid(seed_user, seed_periods)
            _cancel_after(payoff, _JAN_16)

            page = _page(auth_client, card)

            assert (
                "Your next payment to the card, $800.00 on May 22, is after Jan 27:"
            ) in _words(page, "2026-01-27")
            assert _drawn(page) == [
                "2026-01-27", "2026-02-27", "2026-03-27", "2026-04-27",
            ]
            assert "The statement closing Feb 5 needs at least $25.00 by Feb 27." in (
                _words(page, "2026-02-27")
            )

    def test_nothing_to_name_once_a_refund_clears_the_card(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Every saved payoff cancelled and an $800 refund Feb 1: no payment to name.

        The refund comes after Jan 27, so the Jan 5 statement is still $25.00
        short by then; it is no payment (ruling#4258).  It leaves the card
        owing nothing from Feb 1, so the first projected payday, May 22, pays
        the card at the end of May 21, ``800.00 - 800.00 = 0.00``, which is no
        payment (ruling#3854), and the warning reads no further
        (ruling#4556): the general sentence.  The Feb 5 statement holds nothing,
        so only Jan 27's is drawn.
        """
        with app.app_context():
            card, payoff = _unpaid(seed_user, seed_periods)
            _cancel_after(payoff, _JAN_16)
            add_txn(
                db.session, seed_user, seed_periods[2], "Visa refund",
                Decimal("800.00"), is_income=True, due_date=date(2026, 2, 1),
                account=card,
            )
            db.session.commit()

            page = _page(auth_client, card)

            assert _NOTHING_AFTER in _words(page, "2026-01-27")
            assert _drawn(page) == ["2026-01-27"]


class TestARefundIsNoPayment:
    """L4: the payments by the due date are named apart from a refund."""

    def test_the_note_paid_in_part_counts_it(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """$300 typed over Jan 16's row and a $50 refund Jan 10: $300.00 paid, plus $50.00.

        The note keeps ruling#4118's words and names the refund apart, which
        lowers what is owed but is no payment (ruling#4258), in the words
        of ruling#4272.
        """
        with app.app_context():
            card = _card(seed_user)
            payoff = _with_its_payoff(seed_user, seed_periods, card)
            type_over_payment(_row_on(payoff, _JAN_16), "300.00")
            add_txn(
                db.session, seed_user, seed_periods[0], "Visa refund",
                Decimal("50.00"), is_income=True, due_date=_JAN_10, account=card,
            )
            db.session.commit()

            words = _words(_page(auth_client, card), "2026-01-27")

            assert (
                "$300.00 of the $800.00 statement is paid by Jan 27, plus $50.00 in "
                "refunds and other credits, so the card will charge interest on the "
                "rest."
            ) in words

    def test_a_refund_on_the_card(self, app, auth_client, seed_user, seed_periods):
        """A $10 refund Jan 10: $0.00 of payments, and the refund no payment; $25.00 left.

        The refund lowers what is owed but is no payment toward the minimum
        (ruling#4258), so all ``25.00`` of it is still to pay; the words
        are ruling#4272's.
        """
        with app.app_context():
            card, _payoff = _unpaid(seed_user, seed_periods)
            add_txn(
                db.session, seed_user, seed_periods[0], "Visa refund",
                Decimal("10.00"), is_income=True, due_date=_JAN_10, account=card,
            )
            db.session.commit()

            words = _words(_page(auth_client, card), "2026-01-27")

            assert (
                "Your payments by then come to $0.00. Refunds and other credits "
                "($10.00) don't count toward the minimum."
            ) in words
            assert "The minimum, $25.00" in words
            assert "The statement balance, $790.00" in words


class TestAMinimumTheCardNowOwesLessThan:
    """M1: a true-up or a refund left less of the statement owed than is left of its minimum."""

    def test_a_true_up_to_10(self, app, auth_client, seed_user, seed_periods):
        """Trued up to $10 today: the $25.00 minimum stands, and $10.00 meets it.

        ruling#4159: the minimum is the statement's; what is still to pay
        of it is ``min(25.00 - 0.00, 10.00) = 10.00``, the minimum's choice, and
        Jan 30's row is the ``10.00`` owed.  Planned, ``min(25.00 - 10.00, 10.00
        - 10.00) = 0.00`` is left of the minimum and of the statement, so it is
        drawn no more: the sentence is true.
        """
        with app.app_context():
            card, _payoff = _unpaid(seed_user, seed_periods)
            true_up_card(card, "10.00", _TODAY)

            page = _page(auth_client, card)
            words = _words(page, "2026-01-27")

            assert (
                "The statement closing Jan 5 needs at least $25.00 by Jan 27. "
                "Less of it is owed now, so $10.00 more by then meets the minimum. "
                "Your payments by then come to $0.00. Your next payment to the "
                "card, $10.00 on Jan 30, is after Jan 27:"
            ) in words
            assert "The balance went down $790.00 by Jan 8 with no payment recorded." in words
            assert "The minimum, $10.00" in words

            _press(auth_client, card, page, "minimum")

            assert _flashes(auth_client) == [
                "Planned $10.00 from Checking to Visa, due Jan 27, 2026.",
            ]
            assert "2026-01-27" not in _drawn(_page(auth_client, card))

    def test_a_refund_after_the_close(self, app, auth_client, seed_user, seed_periods):
        """A $790 refund Jan 10: the $25.00 minimum stands, and $10.00 meets it.

        ruling#4258: the refund lowers what is owed but is no payment, so
        what is still to pay of the minimum is ``min(25.00 - 0.00, 800.00 -
        790.00) = 10.00``, and Jan 30's row is the ``10.00`` owed.  Planned,
        ``min(25.00 - 10.00, 10.00 - 10.00) = 0.00`` is left of the minimum
        and of the statement, so it is drawn no more.  No true-up, so no drop
        is named.
        """
        with app.app_context():
            card, _payoff = _unpaid(seed_user, seed_periods)
            add_txn(
                db.session, seed_user, seed_periods[0], "Visa refund",
                Decimal("790.00"), is_income=True, due_date=_JAN_10, account=card,
            )
            db.session.commit()

            page = _page(auth_client, card)
            words = _words(page, "2026-01-27")

            assert (
                "The statement closing Jan 5 needs at least $25.00 by Jan 27. "
                "Less of it is owed now, so $10.00 more by then meets the minimum. "
                "Your payments by then come to $0.00. Refunds and other credits "
                "($790.00) don't count toward the minimum. Your next payment to "
                "the card, $10.00 on Jan 30, is after Jan 27:"
            ) in words
            assert "The balance went down" not in words
            assert "The minimum, $10.00" in words

            _press(auth_client, card, page, "minimum")

            assert _flashes(auth_client) == [
                "Planned $10.00 from Checking to Visa, due Jan 27, 2026.",
            ]
            assert "2026-01-27" not in _drawn(_page(auth_client, card))

    def test_the_figure_counts_the_card_payment_paying_less(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The review's case: trued up to $10, $7 sent dated Jan 28: $10.00, not $7.00.

        Jan 16's payoff row counts the $7 in its paycheck: ``10.00 - 7.00 =
        3.00``, so $3.00 is paid by Jan 27 and ``7.00`` of the minimum is left;
        but a payment planned Jan 27 is in that paycheck too, and the row drops
        by it, so ``10.00`` is what meets the minimum, ``3.00`` above what is
        left.  Planned, the row is ``0.00`` and the statement paid in full.
        """
        with app.app_context():
            card = _card(seed_user)
            _with_its_payoff(seed_user, seed_periods, card)
            true_up_card(card, "10.00", _TODAY)
            one_off_payment(seed_user, card, seed_periods[1], "7.00", _JAN_28)

            page = _page(auth_client, card)
            words = _words(page, "2026-01-27")

            assert (
                "Less of it is owed now, so $10.00 more by then meets the minimum. "
                "Your payments by then come to $3.00."
            ) in words
            assert (
                "The minimum, $10.00 ($3.00 more than is left, as your card "
                "payment then pays less)"
            ) in words

            _press(auth_client, card, page, "minimum")

            assert _flashes(auth_client) == [
                "Planned $10.00 from Checking to Visa, due Jan 27, 2026.",
            ]
            assert "2026-01-27" not in _drawn(_page(auth_client, card))


class TestWhichNotesAreDrawn:
    """M3: every statement below its minimum, and only the nearest paid in part."""

    def test_a_scheduled_minimum_draws_the_nearest_alone(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Each statement to the horizon is paid in part; Jan 27's note names the three after.

        One form is drawn, Jan 27's.
        """
        with app.app_context():
            card, _template = _scheduled_minimum(seed_user, seed_periods)

            page = _page(auth_client, card)

            assert _drawn(page) == ["2026-01-27"]
            assert page.count(f'"{_door(card.id)}"') == 1
            assert (
                "3 later statements, the last due Apr 27, 2026, are paid in part "
                "too; each is noted here once those before it are paid in full."
            ) in _words(page, "2026-01-27")

    def test_a_later_statement_below_its_minimum_is_drawn(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Mar 27's and Apr 27's minimums cancelled: both drawn; Feb 27 folded into Jan 27's.

        Feb 27's row pays the $25.00 minimum of the ``800.00 - 25.00 =
        775.00`` Feb 5 statement, so it is paid in part; nothing pays the Mar 5
        and Apr 5 statements.
        """
        with app.app_context():
            card, template = _scheduled_minimum(seed_user, seed_periods)
            cancel_payment(_row_on(template, _MAR_27))
            cancel_payment(_row_on(template, _APR_27))

            page = _page(auth_client, card)

            assert _drawn(page) == ["2026-01-27", "2026-03-27", "2026-04-27"]
            assert (
                "The statement due Feb 27, 2026 is paid in part too; it is noted "
                "here once this one is paid in full."
            ) in _words(page, "2026-01-27")
            assert "The statement closing Mar 5 needs at least" in _words(page, "2026-03-27")

    def test_paid_in_full_the_next_is_nearest(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """$100 more bought Feb 3; the Jan 5 statement planned in full: Feb 27's note is drawn.

        Planned, the Jan 5 statement is paid in full.  The Feb 5 statement is
        the ``100.00`` bought Feb 3, its minimum ``25.00`` paid by Feb 27's row,
        so it is paid in part and the nearest, naming Mar 27 and Apr 27.
        """
        with app.app_context():
            card, _template = _scheduled_minimum(seed_user, seed_periods)
            plan_charge(seed_user, card, seed_periods[2], "100.00", _FEB_3)
            page = _page(auth_client, card)
            assert _drawn(page) == ["2026-01-27"]

            _press(auth_client, card, page, "statement")

            redrawn = _page(auth_client, card)
            assert _drawn(redrawn) == ["2026-02-27"]
            words = _words(redrawn, "2026-02-27")
            assert "$25.00 of the $100.00 statement is paid by Feb 27," in words
            assert (
                "2 later statements, the last due Apr 27, 2026, are paid in part too;"
            ) in words


class TestWhatAChoiceSaysAboveWhatIsLeft:
    """task#4185's review (L2): a choice above what is left says by how much, and why."""

    def test_the_scheduled_minimum(self, app, auth_client, seed_user, seed_periods):
        """ruling#4195's example: $800.00 offered where $775.00 is left."""
        with app.app_context():
            card, _template = _scheduled_minimum(seed_user, seed_periods)

            words = _words(_page(auth_client, card), "2026-01-27")

            assert "$25.00 of the $800.00 statement is paid by Jan 27," in words
            assert (
                "The statement balance, $800.00 ($25.00 more than is left, as your "
                "card payment then pays less)"
            ) in words
            assert (
                "Everything on the card, $800.00 ($25.00 more than is left, as your "
                "card payment then pays less)"
            ) in words

    def test_nothing_dropped_says_nothing(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Jan 16 cancelled: no row counts the payment, so each figure is what is left."""
        with app.app_context():
            card, _payoff = _unpaid(seed_user, seed_periods)

            page = _page(auth_client, card)

            assert "The statement balance, $800.00 Everything on the card" in _words(
                page, "2026-01-27",
            )
            assert "more than is left" not in page



class TestTheFoldIsByStatement:
    """L1 of the review: a statement listed under two due dates is one statement."""

    def test_a_statement_listed_twice_is_named_once(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Due the 19th, then the 6th from Mar 1: the Mar 5 statement counts once.

        The seam lists the Mar 5 statement under Mar 6 and Mar 19
        (``test_card_statements_to_fall_due``'s cut cycle).  With the minimum
        scheduled on each due date and $800 bought Jan 3, the Jan 23 statement,
        due Feb 19, is the nearest paid in part; after it come the Mar 5
        statement (Mar 6 and Mar 19), Apr 5 (Apr 6) and May 5 (May 6): three
        statements, not four listings.
        """
        with app.app_context():
            card = _cut_cycle(seed_user)
            due_date_payment(seed_user, card, CardPaymentModeEnum.MINIMUM_PAYMENT)
            plan_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))

            page = _page(auth_client, card)

            assert _drawn(page) == ["2026-02-19"]
            assert (
                "3 later statements, the last due May 6, 2026, are paid in part too;"
            ) in _words(page, "2026-02-19")

    def test_a_later_listing_of_the_nearest_is_no_other(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The same terms, $800 bought Feb 25 instead: the Mar 5 statement is the nearest.

        Feb 25 is in the Feb 21 - Mar 5 cycle, so nothing is owed before the Mar
        5 statement, which the seam lists under Mar 6 and Mar 19.  Its note
        names the Apr 5 and May 5 statements alone: its own later listing is
        no other statement.
        """
        with app.app_context():
            card = _cut_cycle(seed_user)
            due_date_payment(seed_user, card, CardPaymentModeEnum.MINIMUM_PAYMENT)
            plan_charge(seed_user, card, seed_periods[3], "800.00", date(2026, 2, 25))

            page = _page(auth_client, card)

            assert _drawn(page) == ["2026-03-06"]
            assert (
                "2 later statements, the last due May 6, 2026, are paid in part too;"
            ) in _words(page, "2026-03-06")


class TestEachWarningPostsItsOwnForm:
    """task#4119's review (L2): every warning's form posts to one door, each its own statement.

    A browser posts the one form pressed, so each case names it by the warning
    around it (ruling#4560) and checks the ``due_on`` it posts, then
    presses a later one: a payload holding an earlier form's fields would be
    planned toward the earlier due date, as the door reads the first of each
    repeated field.
    """

    def test_two_statements_below_the_minimum(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Every saved payoff cancelled: Feb 27's minimum pressed plans $25.00 due Feb 27.

        Nothing pays the card by any due date, so each statement to the
        horizon is below its ``max(25.00, 0.02 x 800.00 = 16.00) = 25.00``
        minimum, the ``800.00`` owed since Jan 3 its balance.  Planned, the
        $25.00 is the Jan 5 statement's late payment, and pays the Feb 5
        statement's minimum: ``800.00 - 25.00 = 775.00`` of it left.
        """
        with app.app_context():
            card, payoff = _unpaid(seed_user, seed_periods)
            _cancel_after(payoff, _JAN_16)
            page = _page(auth_client, card)
            for due_on in _drawn(page):
                assert dict(_form(page, card.id, date.fromisoformat(due_on)))[
                    "due_on"
                ] == due_on
            fields = dict(_form(page, card.id, _FEB_27))
            assert (
                fields["shown_minimum"], fields["shown_statement"],
                fields["shown_everything"],
            ) == ("25.00", "800.00", "800.00")

            _post(auth_client, card.id, _form(page, card.id, _FEB_27), "minimum")

            assert _flashes(auth_client) == [
                "Planned $25.00 from Checking to Visa, due Feb 27, 2026.",
            ]
            assert _planned(card) == {
                "Pay Visa by Feb 27, 2026": (_FEB_27, _FEB_27, seed_user["account"].id),
            }
            redrawn = _page(auth_client, card)
            words = _words(redrawn, "2026-01-27")
            assert "Your payments by then come to $0.00." in words
            assert "Your next payment to the card, $25.00 on Feb 27, is after Jan 27:" in words
            assert "$25.00 of the $800.00 statement is paid by Feb 27," in _words(
                redrawn, "2026-02-27",
            )

    def test_one_statement_listed_under_two_due_dates(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The cut cycle's Mar 5 statement under Mar 6 and Mar 19: Mar 19's press plans Mar 19.

        With the minimum scheduled on each due date and $800 bought Jan 3,
        Feb 19's row pays the Jan 23 statement's ``25.00``, so the Mar 5
        statement holds ``800.00 - 25.00 = 775.00``, its minimum
        ``max(25.00, 0.02 x 775.00 = 15.50) = 25.00``.  The Mar 6 and Mar 19
        rows cancelled, it is below that minimum under both due dates, each
        listing a form of its own offering the same figures.  Planned, the
        $25.00 is late for Mar 6, as its warning then says.
        """
        with app.app_context():
            card = _cut_cycle(seed_user)
            template = due_date_payment(seed_user, card, CardPaymentModeEnum.MINIMUM_PAYMENT)
            plan_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
            cancel_payment(_row_on(template, _MAR_6))
            cancel_payment(_row_on(template, _MAR_19))
            page = _page(auth_client, card)
            assert ["2026-03-06", "2026-03-19"] == [
                due_on for due_on in _drawn(page) if due_on.startswith("2026-03")
            ]
            for due_on in (_MAR_6, _MAR_19):
                fields = dict(_form(page, card.id, due_on))
                assert (
                    fields["due_on"], fields["shown_minimum"],
                    fields["shown_statement"], fields["shown_everything"],
                ) == (due_on.isoformat(), "25.00", "775.00", "775.00")

            _post(auth_client, card.id, _form(page, card.id, _MAR_19), "minimum")

            assert _flashes(auth_client) == [
                "Planned $25.00 from Checking to Visa, due Mar 19, 2026.",
            ]
            assert _planned(card) == {
                "Pay Visa by Mar 19, 2026": (_MAR_19, _MAR_13, seed_user["account"].id),
            }
            assert (
                "Your next payment to the card, $25.00 on Mar 19, is after Mar 6:"
            ) in _words(_page(auth_client, card), "2026-03-06")


class TestTypingAnAmountPicksAnotherAmount:
    """task#4562's drive: each amount box picks its own warning's "Another amount"."""

    def test_each_box_names_the_radio_in_its_own_warning(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Four warnings: each box names its own ``typed`` radio, and the page loads the script.

        ``card_statement_warning.js`` checks the radio a box names in
        ``data-picks-choice`` as the owner types; a script reading a missing or
        wrong id fails silently, and a box naming another warning's radio would
        pick a choice in a form not pressed, so the hook is graded here.  Each
        box also asks the browser not to refill it, so Back cannot carry an
        amount typed against figures the payment just planned has moved.
        """
        with app.app_context():
            card, payoff = _unpaid(seed_user, seed_periods)
            _cancel_after(payoff, _JAN_16)

            page = _page(auth_client, card)

            drawn = _drawn(page)
            assert drawn == ["2026-01-27", "2026-02-27", "2026-03-27", "2026-04-27"]
            for due_key in drawn:
                region = _region(page, due_key)
                (box,) = re.findall(r'<input[^>]*name="amount"[^>]*>', region)
                assert f'data-picks-choice="card-statement-{due_key}-typed"' in box
                assert 'autocomplete="off"' in box
                assert re.search(
                    rf'<input[^>]*type="radio"[^>]*id="card-statement-{due_key}-typed"'
                    r'[^>]*value="typed"',
                    region,
                )
            assert "js/card_statement_warning.js" in page

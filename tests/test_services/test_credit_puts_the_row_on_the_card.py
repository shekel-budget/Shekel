"""
Shekel Budget App -- Credit puts the row on the card (task#2929)

**ruling#2887** and **ruling#2888**: Credit stays as the way the owner says a
purchase went on the card, and the press now records it ON the card -- the row
settles with its money moved on the card from its own date
(``transaction_service.mark_as_credit``, the settle verb with the card as its
tender) and no CC Payback row is written.  Since task#3056 the press
takes the day its popover shows or the owner typed, and the card picked, and
the popover and the C key read which cards it could mean from the same
producer (``credit_cards``).

**The one example**: $800 of groceries dated Jan 3, its row in the Jan 2
paycheck, on a card whose books open before Jan 2, closing on the 5th and
falling due on the 27th.  **Paydays are Jan 2, Jan 16, Jan 30, Feb 13 and Feb
27.**  Checking opens at $1,000.00.  Each figure is computed by hand in the test
that asserts it.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import NotFoundError, ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.services import movement_account, transaction_service
from app.services.cash_ledger import account_opening_fact
from app.services.grid_view_service import drawn_status
from app.utils.dates import display_today
from tests._card_payments import checking_and_card, payday_payoff
from tests._card_terms import a_visa
from tests._cards import DRAWN_CREDIT, add_card
from tests._events import event_of, events_of
from tests._test_helpers import (
    add_txn,
    create_account_via_service,
    generate_row_of,
    make_expense_template,
    open_books_before_the_first_assertion,
)

_ZERO = Decimal("0.00")
_EIGHT_HUNDRED = Decimal("800.00")
_JAN_2 = date(2026, 1, 2)
_JAN_3 = date(2026, 1, 3)
_JAN_10 = date(2026, 1, 10)
_JAN_15 = date(2026, 1, 15)
_JAN_16 = date(2026, 1, 16)


def _groceries(seed_user, period, *, due_date=_JAN_3, account=None):
    """The $800 Groceries row in *period*, dated *due_date*, committed."""
    row = add_txn(
        db.session, seed_user, period, "Groceries", _EIGHT_HUNDRED,
        due_date=due_date, account=account,
    )
    db.session.commit()
    return row


def _card_opened_on(seed_user, day):
    """A Visa owing nothing, its books opening on *day* as the factory writes them, committed."""
    card = create_account_via_service(
        seed_user, db.session, "Credit Card", "Visa", _ZERO, day,
    )
    db.session.commit()
    return card


def _card_with_books_before(seed_user, day):
    """A Visa owing nothing, its books opening before *day* (and the schedule), committed."""
    card = create_account_via_service(seed_user, db.session, "Credit Card", "Visa", _ZERO)
    open_books_before_the_first_assertion(db.session, card, also_before=day)
    db.session.commit()
    return card


def _press(row, **kwargs):
    """Press Credit on *row* and commit; return the row read fresh."""
    transaction_service.mark_as_credit(row, **kwargs)
    db.session.commit()
    db.session.expire_all()
    return db.session.get(Transaction, row.id)


def _assert_untouched(row_id):
    """Assert the row is still Projected and no money moved on it."""
    db.session.rollback()
    db.session.expire_all()
    row = db.session.get(Transaction, row_id)
    assert row.status_id == ref_cache.status_id(StatusEnum.PROJECTED)
    assert not events_of(row)


class TestThePressPutsTheRowOnTheCard:
    """The row settles with its money moved on the card, and nothing else."""

    def test_the_row_is_paid_on_the_card_from_its_date(self, seed_user, seed_periods):
        """$800 dated Jan 3: Paid, ONE payment of $800.00 on the card, on Jan 3."""
        card = a_visa(seed_user)
        row = _press(_groceries(seed_user, seed_periods[0]))

        assert row.status_id == ref_cache.status_id(StatusEnum.DONE)
        payment = event_of(row)
        assert payment.happened_on == _JAN_3
        assert (payment.side.account_id, payment.amount) == (card.id, _EIGHT_HUNDRED)

    def test_the_card_owes_it_from_its_date_and_checking_does_not_move(
        self, seed_user, seed_periods,
    ):
        """Read Jan 10: the card $0.00 Jan 2 and -$800.00 Jan 3; checking $1,000.00 both days.

        No payoff row yet, so nothing leaves checking: 1000 - 0 = 1000.00, and
        the card owes the $800 from its own date, 0 - 800 = -800.00.
        """
        card = a_visa(seed_user)
        _press(_groceries(seed_user, seed_periods[0]))

        assert checking_and_card(seed_user, card, _JAN_10, _JAN_2) == (Decimal("1000.00"), _ZERO)
        assert checking_and_card(seed_user, card, _JAN_10, _JAN_3) == (
            Decimal("1000.00"), Decimal("-800.00"),
        )

    def test_with_the_payoff_row_checking_is_the_old_credit_to_the_cent(
        self, seed_user, seed_periods,
    ):
        """S3 of the trace, read Jan 10: checking $1,000.00 Jan 15 and $200.00 Jan 16.

        The old Credit read the same: its payback took the $800 in Jan 16's
        paycheck, 1000 - 800 = 200.00.  The payoff row pays what the card
        owes the day before (ruling R-CC22), $800, so the card reads -$800.00
        Jan 15 and -800 + 800 = $0.00 Jan 16.
        """
        card = a_visa(seed_user)
        payday_payoff(seed_user, card)
        _press(_groceries(seed_user, seed_periods[0]))

        assert checking_and_card(seed_user, card, _JAN_10, _JAN_15) == (
            Decimal("1000.00"), Decimal("-800.00"),
        )
        assert checking_and_card(seed_user, card, _JAN_10, _JAN_16) == (Decimal("200.00"), _ZERO)

    def test_a_second_press_changes_nothing(self, seed_user, seed_periods):
        """A double click: the same one payment, the same day."""
        a_visa(seed_user)
        row = _press(_groceries(seed_user, seed_periods[0]))
        ref = event_of(row).ref

        row = _press(row)

        payment = event_of(row)
        assert payment.ref == ref
        assert payment.happened_on == _JAN_3

    def test_a_row_paid_and_undone_goes_on_the_card(self, seed_user, seed_periods):
        """Paid on checking, undone, then Credit: one $800.00 payment, new, on the card.

        The undo took the checking payment away (step#6229); it was kept, and the
        press moved it, until then.
        """
        card = a_visa(seed_user)
        row = _groceries(seed_user, seed_periods[0])
        transaction_service.settle_transaction(row)
        db.session.commit()
        undone_ref = event_of(row).ref
        transaction_service.apply_requested_status(
            row, ref_cache.status_id(StatusEnum.PROJECTED),
        )
        db.session.commit()

        row = _press(row)

        payment = event_of(row)
        assert payment.ref != undone_ref
        assert (payment.side.account_id, payment.amount) == (card.id, _EIGHT_HUNDRED)


class TestTheDay:
    """The row's own date; today if it has not come."""

    def test_a_date_that_has_not_come_is_today(self, seed_user, seed_periods):
        """Dated ten days ahead: put on the card today, since money cannot move in the future."""
        a_visa(seed_user)
        ahead = display_today() + timedelta(days=10)
        row = _press(_groceries(seed_user, seed_periods[0], due_date=ahead))

        assert event_of(row).happened_on == display_today()

    def test_a_day_inside_the_cards_opening_is_refused(self, seed_user, seed_periods):
        """Dated the day the card's books open: the opening already holds it, so refused."""
        card = a_visa(seed_user)
        opened_on = account_opening_fact(card.id).opened_on
        row = _groceries(seed_user, seed_periods[0], due_date=opened_on)

        with pytest.raises(ValidationError, match=f"Money cannot have moved on {opened_on}"):
            transaction_service.mark_as_credit(row)
        _assert_untouched(row.id)


class TestTheDayTyped:
    """The day the popover's "Money moved on" box posts (task#3056)."""

    def test_a_typed_day_is_the_day_it_goes_on_the_card(self, seed_user, seed_periods):
        """Dated Jan 3, Jan 5 typed: its payment on the card happened on Jan 5."""
        card = a_visa(seed_user)
        jan_5 = date(2026, 1, 5)
        row = _press(_groceries(seed_user, seed_periods[0]), day=jan_5)

        payment = event_of(row)
        assert (payment.side.account_id, payment.happened_on, payment.amount) == (
            card.id, jan_5, _EIGHT_HUNDRED,
        )

    def test_a_typed_day_that_has_not_come_is_refused(self, seed_user, seed_periods):
        """Tomorrow typed: money cannot have moved in the future (R-EJ), nothing written."""
        a_visa(seed_user)
        row = _groceries(seed_user, seed_periods[0])

        with pytest.raises(ValidationError):
            transaction_service.mark_as_credit(
                row, day=display_today() + timedelta(days=1),
            )
        _assert_untouched(row.id)

    def test_a_typed_day_inside_the_cards_opening_is_refused(self, seed_user, seed_periods):
        """The card's opening day, Jan 9, typed over Jan 3: the opening holds it, refused.

        After the schedule's Jan 2 start, so only the card's books can refuse it.
        """
        card = _card_opened_on(seed_user, date(2026, 1, 10))
        opened_on = account_opening_fact(card.id).opened_on
        assert opened_on > seed_periods[0].start_date, "precondition: inside the schedule"
        row = _groceries(seed_user, seed_periods[0])

        with pytest.raises(ValidationError, match=f"Money cannot have moved on {opened_on}"):
            transaction_service.mark_as_credit(row, day=opened_on)
        _assert_untouched(row.id)

    def test_a_typed_day_before_the_schedule_is_refused(self, seed_user, seed_periods):
        """Dec 1, 2025 typed, the schedule starting Jan 2, 2026: refused (R-EL), nothing written.

        The card's books open before Dec 1, so only the schedule's floor can
        refuse it.  Measured by task#3056's review before the fix: the press
        put the $800.00 on the card from Dec 1.
        """
        card = _card_with_books_before(seed_user, date(2025, 12, 1))
        assert account_opening_fact(card.id).opened_on < date(2025, 12, 1), (
            "precondition: the card's books reach Dec 1"
        )
        row = _groceries(seed_user, seed_periods[0])

        with pytest.raises(ValidationError, match="before this budget's schedule starts"):
            transaction_service.mark_as_credit(row, day=date(2025, 12, 1))
        _assert_untouched(row.id)

    def test_the_day_shown_is_not_bounded_by_the_schedule(self, seed_user, seed_periods):
        """Dated Dec 30, 2025 and posted back untouched: on the card from Dec 30.

        The day the popover showed is the press's own (``credit_day``), as an
        unnamed press uses it, so the floor that bounds a typed day does not
        refuse it.
        """
        card = _card_with_books_before(seed_user, date(2025, 12, 30))
        dec_30 = date(2025, 12, 30)
        row = _press(_groceries(seed_user, seed_periods[0], due_date=dec_30), day=dec_30)

        payment = event_of(row)
        assert payment.happened_on == dec_30
        assert payment.side.account_id == card.id


class TestARowTrackingItsPurchases:
    """The press refuses a row whose purchases are tracked: Credit is per purchase there."""

    def test_legacy_credit_blocked_on_tracked(self, app, seed_entry_template):
        """4.9: mark_as_credit raises ValidationError on tracked transactions.

        Entry-capable transactions put each purchase on the card (its CC
        tick), not the whole row.  Moved here from the deleted
        ``test_entry_credit_workflow`` (step#1034), its assertion unchanged.
        """
        with app.app_context():
            txn = seed_entry_template["transaction"]

            with pytest.raises(ValidationError, match="individual purchase tracking"):
                transaction_service.mark_as_credit(txn)


class TestNothingToPutOnTheCard:
    """A row whose settle records $0.00 moves nothing onto the card."""

    def test_a_zero_row_is_refused_in_words(self, seed_user, seed_periods):
        """$0.00 Groceries: refused with a sentence, nothing written.

        Measured before the fix: an ``AttributeError`` (the press's log line
        read the movement a $0.00 settle never writes), a 500 at the door.
        """
        a_visa(seed_user)
        row = add_txn(
            db.session, seed_user, seed_periods[0], "Groceries", _ZERO, due_date=_JAN_3,
        )
        db.session.commit()

        with pytest.raises(ValidationError, match="Groceries is \\$0.00, so there is nothing"):
            transaction_service.mark_as_credit(row)
        _assert_untouched(row.id)


class TestWhichCard:
    """The owner's one card; none or two refused unnamed; a named one gated."""

    def test_with_no_card_the_press_is_refused(self, seed_user, seed_periods):
        """No credit card in the app: refused with a sentence, nothing written."""
        row = _groceries(seed_user, seed_periods[0])

        with pytest.raises(ValidationError, match="there is no credit card in the app yet"):
            transaction_service.mark_as_credit(row)
        _assert_untouched(row.id)

    def test_with_two_cards_the_press_must_name_one(self, seed_user, seed_periods):
        """Two cards and none named: refused; the second named: the $800 is on it."""
        a_visa(seed_user)
        second = add_card(seed_user, name="Amex")
        db.session.commit()
        row = _groceries(seed_user, seed_periods[0])

        with pytest.raises(ValidationError, match="You have 2 credit cards"):
            transaction_service.mark_as_credit(row)
        _assert_untouched(row.id)

        row = _press(db.session.get(Transaction, row.id), card_account_id=second.id)
        payment = event_of(row)
        assert (payment.side.account_id, payment.amount) == (second.id, _EIGHT_HUNDRED)

    def test_a_row_on_a_card_goes_on_the_other_card(self, seed_user, seed_periods):
        """A row living on the Amex, with two cards and none named: on the Visa, the other one.

        ruling#3225: on a bill that lives on a card, Paid with its card
        picked records that it went on it, so Credit means another card.
        """
        visa = a_visa(seed_user)
        amex = add_card(seed_user, name="Amex")
        db.session.commit()
        row = _press(_groceries(seed_user, seed_periods[0], account=amex))

        payment = event_of(row)
        assert (payment.side.account_id, payment.amount) == (visa.id, _EIGHT_HUNDRED)
        assert drawn_status(row) == DRAWN_CREDIT

    def test_a_row_on_the_only_card_is_refused_in_words(self, seed_user, seed_periods):
        """The Visa alone, the row living on it: no other card to put it on, nothing written."""
        visa = a_visa(seed_user)
        db.session.commit()
        row = _groceries(seed_user, seed_periods[0], account=visa)

        with pytest.raises(ValidationError, match=(
            "Groceries cannot go on another credit card: Groceries lives on Visa, "
            "your only card. Add the card it went on under Accounts, then press Credit again."
        )):
            transaction_service.mark_as_credit(row)
        _assert_untouched(row.id)

    def test_a_row_on_one_of_three_cards_must_name_another(self, seed_user, seed_periods):
        """Visa, Amex and Discover, the row on the Amex, none named: refused, naming two others."""
        a_visa(seed_user)
        amex = add_card(seed_user, name="Amex")
        add_card(seed_user, name="Discover")
        db.session.commit()
        row = _groceries(seed_user, seed_periods[0], account=amex)

        with pytest.raises(ValidationError, match=(
            "Groceries lives on Amex, and you have 2 other credit cards: "
            "pick the one Groceries went on."
        )):
            transaction_service.mark_as_credit(row)
        _assert_untouched(row.id)

    def test_a_named_account_of_another_owner_is_not_found(
        self, seed_user, seed_second_user, seed_periods,
    ):
        """Another owner's card: not found, as "Paid from" answers it, nothing written."""
        a_visa(seed_user)
        theirs = add_card(seed_second_user, name="Theirs")
        db.session.commit()
        row = _groceries(seed_user, seed_periods[0])

        with pytest.raises(NotFoundError):
            transaction_service.mark_as_credit(row, card_account_id=theirs.id)
        _assert_untouched(row.id)

    @pytest.mark.parametrize("named, sentence", [
        ("checking", "is not a credit card"),
        ("an archived card", "is archived"),
    ])
    def test_a_named_account_that_is_not_an_active_card_is_refused_in_words(
        self, seed_user, seed_periods, named, sentence,
    ):
        """Checking, or the owner's archived card: refused with a sentence, nothing written."""
        a_visa(seed_user)
        if named == "checking":
            account_id = seed_user["account"].id
        else:
            old = add_card(seed_user, name="Old")
            old.is_active = False
            account_id = old.id
        db.session.commit()
        row = _groceries(seed_user, seed_periods[0])

        with pytest.raises(ValidationError, match=sentence):
            transaction_service.mark_as_credit(row, card_account_id=account_id)
        _assert_untouched(row.id)


class TestTheCardsAPressCouldMean:
    """``credit_cards``: what the popover and the C key ask.

    ``credit_cards`` is ``movement_account``'s since task#2930, which
    moved it where the purchase doors' CC tick asks it too.
    """

    def _cards(self, row):
        """The cards a press naming none could put *row* on."""
        return movement_account.credit_cards(row, movement_account.owner_accounts(row.user_id))

    def test_none_one_and_two_cards(self, seed_user, seed_periods):
        """No card: none; the Visa: it; the Visa and the Amex: both, in member order."""
        row = _groceries(seed_user, seed_periods[0])
        assert not self._cards(row)

        visa = a_visa(seed_user)
        db.session.commit()
        assert [c.id for c in self._cards(row)] == [visa.id]

        amex = add_card(seed_user, name="Amex")
        db.session.commit()
        assert [c.id for c in self._cards(row)] == [visa.id, amex.id]

    def test_a_row_on_a_card_means_the_other_cards(self, seed_user, seed_periods):
        """A row on the Visa alone: none; beside the Amex: the Amex alone (ruling#3225)."""
        visa = a_visa(seed_user)
        db.session.commit()
        row = _groceries(seed_user, seed_periods[0], account=visa)
        assert not self._cards(row)
        assert transaction_service.credit_offered(row, self._cards(row)) is False

        amex = add_card(seed_user, name="Amex")
        db.session.commit()

        assert [c.id for c in self._cards(row)] == [amex.id]
        assert transaction_service.credit_offered(row, self._cards(row)) is True

    def test_a_row_on_an_archived_card_means_the_active_ones(self, seed_user, seed_periods):
        """The Visa archived under its row: none, then the Amex alone, never the Visa."""
        visa = a_visa(seed_user)
        row = _groceries(seed_user, seed_periods[0], account=visa)
        visa.is_active = False
        db.session.commit()
        assert not self._cards(row)
        assert transaction_service.credit_offered(row, self._cards(row)) is False

        amex = add_card(seed_user, name="Amex")
        db.session.commit()

        assert [c.id for c in self._cards(row)] == [amex.id]
        assert transaction_service.credit_offered(row, self._cards(row)) is True

    def test_a_row_on_checking_with_no_card_still_offers_credit(self, seed_user, seed_periods):
        """No card at all, the row on checking: offered, drawn beside the ask to add one."""
        row = _groceries(seed_user, seed_periods[0])

        assert transaction_service.credit_offered(row, self._cards(row)) is True


class TestTheDoor:
    """The route over the verb: the owner's press, and a companion's 404."""

    def test_the_owners_press_puts_the_row_on_the_card(
        self, auth_client, seed_user, seed_periods,
    ):
        """POST mark-credit: 200, the grid refreshed, the $800.00 on the card from Jan 3."""
        card = a_visa(seed_user)
        row = _groceries(seed_user, seed_periods[0])

        response = auth_client.post(f"/transactions/{row.id}/mark-credit")

        assert response.status_code == 200
        assert response.headers["HX-Trigger"] == "gridRefresh"
        assert "800.00" in response.get_data(as_text=True)
        db.session.expire_all()
        payment = event_of(row)
        assert (payment.side.account_id, payment.amount) == (card.id, _EIGHT_HUNDRED)

    def test_a_companion_s_press_is_not_found(
        self, companion_client, seed_user, seed_periods,
    ):
        """Review J: the companion may see the row, and the press is still a 404."""
        a_visa(seed_user)
        template = make_expense_template(
            db.session, seed_user, amount="800.00", name="Groceries",
            category_key="Groceries", companion_visible=True,
        )
        row = generate_row_of(template, seed_periods[0])
        db.session.commit()

        response = companion_client.post(f"/transactions/{row.id}/mark-credit")

        assert response.status_code == 404
        _assert_untouched(row.id)

    def test_the_refusal_says_why_on_the_cell(self, auth_client, seed_user, seed_periods):
        """No card: a 400 cell carrying the sentence, the row unchanged."""
        row = _groceries(seed_user, seed_periods[0])

        response = auth_client.post(f"/transactions/{row.id}/mark-credit")

        assert response.status_code == 400
        assert "there is no credit card in the app yet" in response.get_data(as_text=True)
        _assert_untouched(row.id)

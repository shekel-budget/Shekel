"""
Shekel Budget App -- the card's list shows the payments its typed balance already holds, ticked

**ruling#5128** (developer 2026-12-21), task#5130.  A balance typed for a card holds
every payment dated on or before it.  The card's website can lag, so the window that opens
before the balance is saved (**ruling#7208**) and the card's own "Has your bank taken these
yet?" list show those payments, each ticked, and unticking one says that balance did not have
it.

**The one example.**  Checking opens at $1,000.00.  $800.00 is bought on the card Jan 3 and
its payoff repeats each payday.  The Jan 16 payoff is marked paid on Jan 16, and on Jan 17 the
card's website still says $800.00, so that is typed.  By hand: checking 1,000 - 800 = $200.00,
the card owes 800 - 800 = $0.00, and Jan 30's payoff asks $0.00.

**The failing control**, measured at 3b3dd0502, which showed no such row: the card owes
$800.00, Jan 30 asks $800.00, and checking reads 200 - 800 = -$600.00.

Every save posts what the list rendered, less the boxes a person unticks.
"""

from datetime import date
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.services import reconcile_service, transfer_service
from app.services.transfer_service import BalanceAnswer
from app.utils.balance_predicates import is_projected
from tests._card_charges import only_row_on, plan_charge
from tests._card_payments import (
    checking_and_card,
    due_date_payment,
    one_off_payment,
    payday_payoff,
    payment_price,
)
from tests._card_terms import a_visa
from tests._events import WhoSaid, event_of, share_for, shown
from tests._held_clock import held_at
from tests._reconcile_ticks import panel_of, sides_of, tick_and_save
from tests._recurring_items import price_read_at, row_answering
from tests._statement_forms import form_fields, reconcile_offerable
from tests._test_helpers import create_account_via_service
from tests._typed_balances import balance_it_is_not_in, say_checking_holds
from tests.test_routes.test_a_typed_payoff_asks_about_the_balance import (
    _chosen,
    _said,
    _saved,
    _typed,
    _words,
)

_JAN_3 = date(2026, 1, 3)
_JAN_10 = date(2026, 1, 10)
_JAN_15 = date(2026, 1, 15)
_JAN_16 = date(2026, 1, 16)
_JAN_17 = date(2026, 1, 17)
_JAN_19 = date(2026, 1, 19)
_JAN_27 = date(2026, 1, 27)
_JAN_28 = date(2026, 1, 28)
_JAN_30 = date(2026, 1, 30)
_FEB_27 = date(2026, 2, 27)

_ZERO = Decimal("0.00")
#: ``(checking on Jan 30, what the card owes, what Jan 30's payoff asks)``, by hand above.
_CLEARED = (Decimal("200.00"), _ZERO, _ZERO)
#: The $800.00 counted inside the $800.00 typed.
_STILL_OWED = (Decimal("-600.00"), Decimal("800.00"), Decimal("800.00"))

_HEADING = "Already marked paid"
_GONE = (
    "Nothing was saved: this page was out of date. A payment you unticked is no longer one "
    "this balance holds."
)


@pytest.fixture(name="on_jan_17", autouse=True)
def _on_jan_17():
    """Today is Jan 17, the day the balance is typed, from before the client signs in."""
    with held_at(_JAN_17):
        yield


@pytest.fixture(name="client")
def _client(request):
    """The signed-in client."""
    return request.getfixturevalue("auth_client")


@pytest.fixture(name="card")
def _the_card(seed_user, seed_periods):
    """The module's card: $800.00 bought on it Jan 3."""
    card = a_visa(seed_user)
    plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    return card


@pytest.fixture(name="payoff")
def _the_payoff(seed_user, card):
    """The module's payoff definition, a payment each payday."""
    return payday_payoff(seed_user, card)


@pytest.fixture(name="bill_ticked")
def _the_bill_ticked(request, seed_user, card):
    """The $800.00 bill, ticked on Jan 10's balance, so it is on no list after.

    *payoff* is built first, as it is in every case.
    """
    request.getfixturevalue("payoff")
    _typed(card, "800.00", _JAN_10)
    assert tick_and_save(panel_of(seed_user, card), rows={only_row_on(card).id}) == 1


@pytest.fixture(name="paid")
def _the_paid_row(payoff):
    """Jan 16's payoff, marked paid that day at the $800.00 it asked."""
    row = row_answering(payoff, _JAN_16)
    _pay(row, _JAN_16)
    assert event_of(row).amount == Decimal("800.00")
    return row


def _pay(row, on):
    """Mark *row* paid on *on*, a day the client's sign-in does not reach."""
    with held_at(on):
        transfer_service.settle_transfer(row.id, row.user_id)
        db.session.commit()
    db.session.refresh(row)


def _ends_at(seed_user, card, payoff, *, as_of=_JAN_17):
    """``(checking on Jan 30, what the card owes *as_of*, what Jan 30's payoff asks)``."""
    db.session.expire_all()
    checking, _ = checking_and_card(seed_user, card, as_of, _JAN_30)
    _, held = checking_and_card(seed_user, card, as_of, as_of)
    return checking, -held, price_read_at(row_answering(payoff, _JAN_30), as_of)


def _door(account):
    """The address *account*'s list is read from and saved to."""
    return f"/accounts/{account.id}/reconcile"


def _list(client, account):
    """*account*'s list, as its page draws it."""
    response = client.get(_door(account))
    assert response.status_code == 200
    return response


def _field(row):
    """The name *row*'s box posts under."""
    return f"transfer_balance_answer-{row.id}"


def _shown(response):
    """``{(field, value)}`` for each payment *response* draws, ticked as it is drawn."""
    page = response.get_data(as_text=True)
    return {
        (name, value) for name, value in reconcile_offerable(page)
        if name.startswith("transfer_balance_answer-") and value is not None
    }


def _save(client, account, drawn, *, untick=(), tick=()):
    """Save *drawn* with the payments *untick* unticked and the unpaid *tick* ticked."""
    fields = _left_ticked(drawn, _door(account), "hx-post", untick)
    return client.post(_door(account), data=MultiDict(
        [*fields, *(("transfer_ids", str(row.id)) for row in tick)],
    ))


def _left_ticked(drawn, door, attribute, untick):
    """What *drawn*'s form to *door* posts, with the payments *untick* unticked."""
    fields = form_fields(drawn.get_data(as_text=True), door, attribute=attribute)
    for row in untick:
        boxes = [
            pair for pair in fields
            if pair[0] == _field(row) and BalanceAnswer.read(pair[1]).already_in
        ]
        assert len(boxes) == 1, "the list draws one box for it, ticked"
        fields.remove(boxes[0])
    return fields


def _unticked(client, card, row):
    """Untick *row* on *card*'s list as it is drawn now, and save."""
    response = _save(client, card, _list(client, card), untick=(row,))
    assert response.status_code == 200, _words(response)
    db.session.refresh(row)
    return response


def _unticked_on(day, seed_user, card, row):
    """:func:`_unticked` on *day*, asked of the service: the sign-in does not reach it."""
    with held_at(day):
        statement = panel_of(seed_user, card)
        listed = {
            payment.transfer_id: payment
            for payment in reconcile_service.marked_payments(statement).held
        }
        reconcile_service.record_reconciliation(
            statement,
            reconcile_service.Ticks(
                entry_ids=set(), transaction_ids=set(),
                corrections={}, transfer_ids=set(), transfer_corrections={},
            ),
            balance_answers={
                payment.transfer_id: (
                    payment.unticked if payment.transfer_id == row.id else payment.ticked
                ) for payment in listed.values()
            },
        )
        assert row.id in listed
        db.session.commit()
    db.session.refresh(row)


def _entered(client, card, owed, on=_JAN_17):
    """Type *owed* for *card* in the balance editor, as it renders, and press Enter."""
    door = f"/accounts/{card.id}/true-up"
    page = client.get(f"/accounts/{card.id}/anchor-form").get_data(as_text=True)
    return client.patch(door, data={
        **dict(form_fields(page, door, attribute="hx-patch")),
        "anchor_balance": owed, "observed_on": on.isoformat(),
    })


def _window(client, card, owed):
    """The window Enter opens over the editor (ruling#7208), nothing stored."""
    response = _entered(client, card, owed)
    assert response.status_code == 400, _words(response)
    assert "What does this balance already include?" in _words(response)
    return response


def _saved_in(client, card, window, *, untick=()):
    """Save *window* with the payments *untick* unticked."""
    door = f"/accounts/{card.id}/true-up"
    response = client.patch(
        door, data=MultiDict(_left_ticked(window, door, "hx-patch", untick)),
    )
    assert response.status_code == 200, _words(response)
    return response


class TestTheWindowThatOpens:
    """The task's example, from the balance editor to the figures."""

    @pytest.mark.usefixtures("bill_ticked")
    def test_unticked_it_comes_off_after_the_balance(
        self, client, seed_user, card, payoff, paid,
    ):
        """$800.00 typed, the payment unticked: $200.00, $0.00, $0.00.

        Nothing else on the list, so only this payment opens it.
        """
        before = panel_of(seed_user, card).anchor.anchor_id
        window = _window(client, card, "800.00")

        assert panel_of(seed_user, card).anchor.anchor_id == before, "nothing is saved yet"
        assert _HEADING in _words(window)
        assert "01/16" in _words(window) and "$800.00" in _words(window)
        assert "First tick" not in _words(window)
        assert {name for name, _ in _shown(window)} == {_field(paid)}

        _saved_in(client, card, window, untick=(paid,))

        balance = panel_of(seed_user, card).anchor.anchor_id
        db.session.refresh(paid)
        assert balance != before
        assert balance_it_is_not_in(paid, card) == balance
        assert _ends_at(seed_user, card, payoff) == _CLEARED
        # Checking is unmoved: the money left it on Jan 16.
        assert sides_of(paid)[seed_user["account"].id][0] == _JAN_16

    @pytest.mark.usefixtures("bill_ticked")
    def test_left_ticked_it_is_inside_the_balance(
        self, client, seed_user, card, payoff, paid,
    ):
        """The failing control's figures, which are right when he says the website had it."""
        _saved_in(client, card, _window(client, card, "800.00"))

        db.session.refresh(paid)
        assert balance_it_is_not_in(paid, card) is None
        assert _ends_at(seed_user, card, payoff) == _STILL_OWED

    def test_left_ticked_at_nothing_owed(self, client, seed_user, card, payoff, paid):
        """$0.00 typed, the website having it: $200.00, $0.00, $0.00, and nothing written."""
        version = paid.version_id
        _saved_in(client, card, _window(client, card, "0.00"))

        db.session.refresh(paid)
        assert (balance_it_is_not_in(paid, card), paid.version_id) == (None, version)
        assert _ends_at(seed_user, card, payoff) == _CLEARED

    @pytest.mark.usefixtures("bill_ticked")
    def test_the_save_answers_with_what_the_balance_leaves_out(
        self, client, card, paid,
    ):
        """The row goes, and the list says where the $800.00 went, as the page beside it does."""
        _typed(card, "800.00")
        answer = _unticked(client, card, paid)

        assert _shown(answer) == set() and _HEADING not in _words(answer)
        assert "Everything else recorded on this account up to Jan 17" in _words(answer)
        assert (
            "Your balance for Jan 17 leaves out $800.00 you marked paid. It comes off what "
            "you owe after that balance."
        ) in _words(answer)
        beside = client.get(f"/accounts/{card.id}/outstanding-difference")
        assert "Leaves out $800.00 paid to the card" in _words(beside)

    def test_the_popup_shows_it_and_can_say_otherwise(
        self, client, seed_user, card, payoff, paid,
    ):
        """Unticked by mistake: the payoff's popup has "not in it" chosen, and turns it back."""
        balance = _typed(card, "800.00")
        _unticked(client, card, paid)
        assert _chosen(client, paid) == _said(balance, False)

        _saved(client, paid, balance_answer=_said(balance, True))
        assert balance_it_is_not_in(paid, card) is None
        assert _ends_at(seed_user, card, payoff) == _STILL_OWED
        assert _shown(_list(client, card)) == {(_field(paid), _said(balance, True))}


class TestEveryKindOfPayment:
    """Not only the payoff: any payment into the card."""

    def test_a_one_time_payment(self, client, seed_user, seed_periods, card):
        """$200.00 dated and paid Jan 16, $800.00 typed Jan 17: owes 800 - 200 = $600.00.

        Checking: 1,000 - 200 = $800.00.  The control owes $800.00.
        """
        extra = one_off_payment(seed_user, card, seed_periods[1], "200.00", _JAN_16)
        _pay(extra, _JAN_16)
        _typed(card, "800.00")
        assert checking_and_card(seed_user, card, _JAN_17, _JAN_17)[1] == Decimal("-800.00")

        _unticked(client, card, extra)
        db.session.expire_all()
        assert checking_and_card(seed_user, card, _JAN_17, _JAN_17) == (
            Decimal("800.00"), Decimal("-600.00"),
        )

    def test_a_payment_on_the_due_date(self, seed_user, card):
        """$800.00 due and paid Jan 27, not in the $800.00 typed Jan 28: nothing owed.

        Feb 27's payment asks $0.00, and the control asked $800.00.
        """
        template = due_date_payment(seed_user, card)
        row = row_answering(template, _JAN_27)
        _pay(row, _JAN_27)
        with held_at(_JAN_28):
            _typed(card, "800.00", _JAN_28)
            assert payment_price(template, _FEB_27, _JAN_28) == Decimal("800.00")
        _unticked_on(_JAN_28, seed_user, card, row)

        db.session.expire_all()
        assert checking_and_card(seed_user, card, _JAN_28, _JAN_28)[1] == _ZERO
        assert payment_price(template, _FEB_27, _JAN_28) == _ZERO

    def test_a_day_typed_before_the_balance(self, client, seed_user, card, payoff, paid):
        """Jan 15 typed for checking: listed by that day, and unticked it still comes off."""
        _typed(card, "800.00")
        _saved(client, paid, settled_on_from=_JAN_15.isoformat())
        drawn = _list(client, card)
        assert "01/15" in _words(drawn)

        _save(client, card, drawn, untick=(paid,))
        assert _ends_at(seed_user, card, payoff) == _CLEARED
        assert sides_of(paid)[seed_user["account"].id][0] == _JAN_15

    def test_two_payments_answered_apart(
        self, client, seed_user, seed_periods, card, paid,
    ):
        """$100.00 the website shows and $800.00 it does not, $800.00 typed: nothing owed.

        By hand: 800 typed, which already took the $100.00 off, less 800 = $0.00.
        """
        extra = one_off_payment(seed_user, card, seed_periods[1], "100.00", _JAN_16)
        _pay(extra, _JAN_16)
        balance = _typed(card, "800.00")
        assert _shown(_list(client, card)) == {
            (_field(row), _said(balance, True)) for row in (paid, extra)
        }
        _unticked(client, card, paid)

        db.session.refresh(extra)
        assert (balance_it_is_not_in(paid, card), balance_it_is_not_in(extra, card)) == (
            balance, None,
        )
        db.session.expire_all()
        assert checking_and_card(seed_user, card, _JAN_17, _JAN_17)[1] == _ZERO


class TestTheNextBalance:
    """Which balance asks about a payment."""

    def test_one_an_earlier_balance_held_is_not_asked_again(
        self, client, card, paid,
    ):
        """Left ticked on Jan 17's: Jan 19's list is empty, and a balance then opens no window."""
        _typed(card, "0.00")
        assert _shown(_list(client, card)) != set()
        with held_at(_JAN_19):
            _typed(card, "50.00", _JAN_19)
        assert _shown(_list(client, card)) == set()
        saved = _entered(client, card, "60.00")
        assert saved.status_code == 200, _words(saved)
        assert _field(paid) not in saved.get_data(as_text=True)

    def test_still_not_shown_on_a_later_balance(
        self, client, seed_user, card, payoff, paid,
    ):
        """Unticked on Jan 17's $800.00 and again on Jan 19's: it comes off once.

        Jan 19's holds it until it is unticked there: $800.00 owed, then $0.00.
        """
        _typed(card, "800.00")
        _unticked(client, card, paid)
        with held_at(_JAN_19):
            second = _typed(card, "800.00", _JAN_19)
        assert _ends_at(seed_user, card, payoff, as_of=_JAN_19) == _STILL_OWED
        assert _shown(_list(client, card)) == {(_field(paid), _said(second, True))}

        _unticked_on(_JAN_19, seed_user, card, paid)
        assert balance_it_is_not_in(paid, card) == second
        assert _ends_at(seed_user, card, payoff, as_of=_JAN_19) == _CLEARED

    def test_shown_by_a_later_balance(self, client, seed_user, card, payoff, paid):
        """Unticked on Jan 17's $800.00, then $0.00 typed Jan 19 and left ticked: $0.00."""
        first = _typed(card, "800.00")
        _unticked(client, card, paid)
        with held_at(_JAN_19):
            _typed(card, "0.00", _JAN_19)
        assert _save(client, card, _list(client, card)).status_code == 200

        db.session.refresh(paid)
        assert balance_it_is_not_in(paid, card) == first
        assert _ends_at(seed_user, card, payoff, as_of=_JAN_19) == _CLEARED

    def test_a_second_balance_the_same_day_asks_again(
        self, client, seed_user, card, payoff, paid,
    ):
        """$80.00 typed by mistake, then $800.00 for Jan 17 too: unticked there, $0.00 owed."""
        _typed(card, "80.00")
        second = _typed(card, "800.00")
        assert _shown(_list(client, card)) == {(_field(paid), _said(second, True))}

        _unticked(client, card, paid)
        assert balance_it_is_not_in(paid, card) == second
        assert _ends_at(seed_user, card, payoff) == _CLEARED

    def test_unticked_then_shown_the_same_day(
        self, client, seed_user, card, payoff, paid,
    ):
        """Unticked at $800.00, the website catches up and $0.00 is typed for Jan 17: $0.00."""
        _typed(card, "800.00")
        _unticked(client, card, paid)
        second = _typed(card, "0.00")

        assert _shown(_list(client, card)) == {(_field(paid), _said(second, True))}
        assert _ends_at(seed_user, card, payoff) == _CLEARED


class TestWhatIsNotListed:
    """A payment the balance does not hold, or the card itself showed."""

    def test_marked_after_the_balance(self, client, card, payoff):
        """Paid the day $800.00 was typed: not in it already, so there is nothing to untick.

        A tick here would count it inside a balance that never held it.
        """
        _typed(card, "800.00")
        row = row_answering(payoff, _JAN_16)
        _pay(row, _JAN_17)

        drawn = _list(client, card)
        assert _shown(drawn) == set()
        assert "leaves out $800.00 you marked paid" in _words(drawn)

    def test_ticked_on_this_list_before_it_was_marked(
        self, client, seed_user, card, payoff,
    ):
        """The card's balance showed it: he said so by the tick (ruling#3046)."""
        _typed(card, "800.00")
        row = row_answering(payoff, _JAN_16)
        assert tick_and_save(panel_of(seed_user, card), transfers={row.id}) == 1
        assert _shown(_list(client, card)) == set()

    @pytest.mark.parametrize("side", ["card", "checking"])
    def test_matched_to_a_bank_line(self, client, seed_user, card, payoff, side):
        """The card's own line is the card showing it; checking's says nothing of the card."""
        account, amount = (
            (card, "800.00") if side == "card" else (seed_user["account"], "-800.00")
        )
        row = row_answering(payoff, _JAN_16)
        with held_at(_JAN_16):
            shown(row, Decimal(amount), _JAN_16, account=account)
            db.session.commit()
        db.session.refresh(row)
        balance = _typed(card, "800.00")
        assert _shown(_list(client, card)) == (
            set() if side == "card" else {(_field(row), _said(balance, True))}
        )

    def test_not_paid(self, client, card, paid):
        """Set back to Projected: offered to be ticked as paid, as before."""
        _typed(card, "800.00")
        _saved(client, paid, status_id=str(ref_cache.status_id(StatusEnum.PROJECTED)))
        drawn = _list(client, card)
        assert _shown(drawn) == set()
        assert ("transfer_ids", str(paid.id)) in reconcile_offerable(
            drawn.get_data(as_text=True),
        )

    def test_the_paying_accounts_list(self, client, seed_user, card, paid):
        """Checking's list says nothing of it, before or after checking's balance."""
        _typed(card, "800.00")
        say_checking_holds(seed_user, "200.00")
        drawn = _list(client, seed_user["account"])
        assert _HEADING not in _words(drawn)
        assert _field(paid) not in drawn.get_data(as_text=True)


class TestAPageOutOfDate:
    """An untick is refused where the list would not draw the row now; nothing is saved."""

    def test_a_balance_typed_since(self, client, seed_user, card, payoff, paid):
        """Drawn at Jan 17's $800.00, then $810.00 typed: the untick was about the first."""
        _typed(card, "800.00")
        drawn = _list(client, card)
        _typed(card, "810.00")
        response = _save(client, card, drawn, untick=(paid,))

        assert response.status_code == 400
        assert "The balance it asked about is no longer the last one" in _words(response)
        db.session.refresh(paid)
        assert balance_it_is_not_in(paid, card) is None
        assert _ends_at(seed_user, card, payoff)[1] == Decimal("810.00")

    def test_set_back_to_unpaid_since(self, client, card, paid):
        """Reverted in another tab: refused, and the list drawn as it is now."""
        _typed(card, "800.00")
        drawn = _list(client, card)
        _saved(client, paid, status_id=str(ref_cache.status_id(StatusEnum.PROJECTED)))
        response = _save(client, card, drawn, untick=(paid,))

        assert response.status_code == 400
        assert _GONE in _words(response)
        assert _shown(response) == set()
        db.session.refresh(paid)
        assert paid.after_balance_id is None

    def test_left_ticked_there_is_nothing_to_refuse(self, client, card, paid):
        """The same page with nothing unticked: it says nothing, so it saves."""
        _typed(card, "800.00")
        drawn = _list(client, card)
        _saved(client, paid, status_id=str(ref_cache.status_id(StatusEnum.PROJECTED)))
        assert _save(client, card, drawn).status_code == 200
        db.session.refresh(paid)
        assert is_projected(paid)

    def test_a_refused_untick_saves_no_tick(
        self, client, seed_user, seed_periods, card, paid,
    ):
        """A bill of the list ticked beside it: neither is recorded."""
        extra = one_off_payment(seed_user, card, seed_periods[1], "50.00", _JAN_16)
        _typed(card, "800.00")
        drawn = _list(client, card)
        _typed(card, "810.00")
        response = _save(client, card, drawn, untick=(paid,), tick=(extra,))

        assert response.status_code == 400
        db.session.expire_all()
        assert is_projected(db.session.get(Transfer, extra.id))

    @pytest.mark.parametrize("whose", ["nobody", "another-card"])
    def test_a_payment_this_list_never_drew(self, client, seed_user, card, paid, whose):
        """A crafted id: one answer, whether it names nothing or another card's payment."""
        balance = _typed(card, "800.00")
        other = create_account_via_service(
            seed_user, db.session, "Credit Card", "Second", _ZERO, _JAN_3,
        )
        named = paid.id if whose == "another-card" else paid.id + 1000
        opened = _typed(other, "20.00")
        account, asked = (other, opened) if whose == "another-card" else (card, balance)
        response = client.post(_door(account), data={
            f"transfer_balance_answer-{named}": _said(asked, False),
        })

        assert response.status_code == 400
        assert _GONE in _words(response)
        db.session.refresh(paid)
        assert balance_it_is_not_in(paid, card) is None


def test_ticks_are_saved_first(client, seed_user, seed_periods, card, payoff):
    """A payoff ticked as drawn beside a payment unticked is booked as worked out, not typed.

    $200.00 paid Jan 16 that the website does not show, and $600.00 typed Jan 17, which it
    does show the unmarked payoff in.  The records come to 800 - 200 = $600.00, so nothing is
    unexplained and the list offers the payoff (step#7183).  Its box reads $600.00.  With the
    $200.00 taken out first it would ask 600 - 200 = $400.00, and the $600.00 in its box would
    read as a figure he typed, which a later Paid never works out again.

    By hand the card owes 600 - 200 = $400.00.
    """
    extra = one_off_payment(seed_user, card, seed_periods[1], "200.00", _JAN_16)
    _pay(extra, _JAN_16)
    balance = _typed(card, "600.00")
    row = row_answering(payoff, _JAN_16)
    response = _save(client, card, _list(client, card), untick=(extra,), tick=(row,))

    assert response.status_code == 200, _words(response)
    assert "alert" not in response.get_data(as_text=True)
    db.session.expire_all()
    row, extra = (db.session.get(Transfer, xfer.id) for xfer in (row, extra))
    assert balance_it_is_not_in(extra, card) == balance
    moved = event_of(row)
    assert (moved.amount, share_for(moved, row).said_by) == (
        Decimal("600.00"), WhoSaid.PLAN,
    )
    assert checking_and_card(seed_user, card, _JAN_17, _JAN_17)[1] == Decimal("-400.00")

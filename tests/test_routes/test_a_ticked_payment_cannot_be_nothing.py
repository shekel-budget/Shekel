"""$0.00 typed as what a paid bill cost, where the owner ticked that bill in a balance he typed.

step#6236's Decision on it.  A payment of $0.00 is never stored, so the save would take the
payment away, and the tick on it is the one record that the typed balance already had the money.
So the save is refused, and says how to take a payment back that never happened.

**The example.**  Checking opened with $1,000.00.  $960.00 is typed for a day three days ago,
with Electric, $40.00, ticked in it, and the bank's line then dates Electric yesterday.  The two
agree: 1,000 - 40 = 960.  *The failing control is this card before that Decision*: $0.00 was
saved, $40.00 typed again made a payment ticked in nothing, and the page said the bank had
$40.00 less than the records.
"""

import html as html_lib
from datetime import timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.services import transaction_service
from app.services.balance_at import (
    BalanceContext,
    cash_balance_at,
    cash_outstanding_difference,
)
from app.utils.dates import display_today
from tests._cards import add_card
from tests._empty import EMPTY_TUPLE
from tests._events import (
    all_events,
    events_of,
    in_balance,
    matches,
    payment_of,
    shown,
    unmatched,
)
from tests._popup_presses import dialog_delete_values
from tests._statement_forms import with_the_banks_boxes_open
from tests._test_helpers import (
    add_txn,
    append_balance_assertion,
    make_its_typed_balance_set_it,
    paycheck_holding,
    settle_instant_on,
)
from tests.test_routes._undo_button import undo_button
from tests.test_routes.test_a_revert_below_the_books import _first_rent_row
from tests.test_routes.test_a_row_on_the_card_is_drawn_as_credit import (
    _fresh,
    _popover,
    _the_save,
)
from tests.test_routes.test_archived_rows_bound_the_books import _restate_directly
from tests.test_routes.test_cc5_4a3_captions import _matched_note

_AGREES = (Decimal("960.00"), Decimal("0.00"))


def _ticked(seed_user, periods, *, name="Electric", amount="40.00", typed="960.00", income=False):
    """*name* ticked in the balance typed three days ago, its line dated yesterday: the row's
    id.
    """
    checking, typed_for = seed_user["account"], display_today() - timedelta(days=3)
    row = add_txn(
        db.session, seed_user, paycheck_holding(periods, typed_for), name, amount,
        due_date=typed_for, is_income=income,
    )
    balance = append_balance_assertion(
        db.session, checking, Decimal(typed), settle_instant_on(typed_for),
    )
    db.session.commit()
    paid = in_balance(balance, row)
    shown(
        paid, Decimal(amount) if income else -Decimal(amount), typed_for + timedelta(days=2),
    )
    db.session.commit()
    assert payment_of(row).side.in_balance_id == balance.id, "fixture: the line left the tick"
    return row.id


def _undo_its_match():
    """Undo the match :func:`_ticked` made: the payment stays, and so does its tick."""
    (match,) = matches()
    unmatched(match)
    db.session.commit()


def _on_the_page(seed_user):
    """``(what the records say for the typed day, what is unexplained)`` on Checking's page."""
    db.session.expire_all()
    read = cash_outstanding_difference(
        seed_user["account"], BalanceContext.build(seed_user["user"].id),
    )
    return read.books, read.amount


def _saved_at(auth_client, row_id, figure, **also):
    """The page's own Save, with *figure* typed as what was paid, and *also* in other boxes.

    Where it is matched its amount and day are the bank line's, and the page has those boxes
    turned off (ruling#7314): turned on here, for what the save says to one that is sent.
    """
    save = _the_save(with_the_banks_boxes_open(_popover(auth_client, row_id)))
    assert {"settled_amount", *also} <= set(save), "precondition: the page draws each box"
    for box, typed in {"settled_amount": figure, **also}.items():
        save[box] = typed
    return auth_client.patch(f"/transactions/{row_id}", data=save)


def test_zero_is_refused_and_checking_still_agrees(auth_client, seed_user, seed_periods_today):
    """400 naming the undo; Electric is still $40.00, still ticked, and nothing is unexplained."""
    row_id = _ticked(seed_user, seed_periods_today)
    _undo_its_match()
    before = events_of(_fresh(row_id))
    assert _on_the_page(seed_user) == _AGREES, "precondition: the two agree"

    response = _saved_at(auth_client, row_id, "0.00")

    assert response.status_code == 400
    assert (
        "Electric is ticked in a balance you typed, so its amount cannot be $0.00. If no money "
        "moved, undo the payment; if it did, type what it was."
    ) in response.get_data(as_text=True)
    assert events_of(_fresh(row_id)) == before
    assert _on_the_page(seed_user) == _AGREES


def test_a_deposit_is_named_as_one(auth_client, seed_user, seed_periods_today):
    """A $40.00 refund ticked in $1,040.00: the same refusal, in the word its button says."""
    row_id = _ticked(
        seed_user, seed_periods_today, name="Refund", typed="1040.00", income=True,
    )
    _undo_its_match()

    response = _saved_at(auth_client, row_id, "0.00")

    assert response.status_code == 400
    assert "If no money moved, undo the deposit;" in response.get_data(as_text=True)
    assert undo_button(_popover(auth_client, row_id)).words == "Undo deposit"


def test_an_account_its_typed_balance_sets_keeps_its_balance(
    auth_client, seed_user, seed_periods_today,
):
    """A high-yield account holds the $960.00 typed, yesterday too, whatever is pressed.

    *It read 960 - 40 = $920.00 once $40.00 was typed again.*
    """
    account = make_its_typed_balance_set_it(seed_user["account"])
    row_id = _ticked(seed_user, seed_periods_today)

    refused = _saved_at(auth_client, row_id, "0.00")
    kept = _saved_at(auth_client, row_id, "40.00")

    assert (refused.status_code, kept.status_code) == (400, 200)
    assert cash_balance_at(
        account, BalanceContext.build(seed_user["user"].id),
        display_today() - timedelta(days=1),
    ) == Decimal("960.00")


@pytest.mark.parametrize("figure", ["0.01", "38.50"])
def test_any_other_figure_is_saved_and_stays_ticked(
    auth_client, seed_user, seed_periods_today, figure,
):
    """What it cost is corrected in place once its match is undone, and the balance has it."""
    row_id = _ticked(seed_user, seed_periods_today)
    _undo_its_match()
    ticked_in = payment_of(_fresh(row_id)).side.in_balance_id

    assert _saved_at(auth_client, row_id, figure).status_code == 200

    payment = payment_of(_fresh(row_id))
    assert (payment.amount, payment.side.in_balance_id) == (Decimal(figure), ticked_in)


def test_the_way_out_it_names_works(auth_client, seed_user, seed_periods_today):
    """Undo payment, then Paid at $0.00: no payment, and Checking says $40.00 is unexplained.

    He has said twice that nothing moved, so the records are $1,000.00 against his $960.00.
    """
    row_id = _ticked(seed_user, seed_periods_today)

    _undo_its_match()

    assert undo_button(_popover(auth_client, row_id)).press(auth_client).status_code == 200
    settled = auth_client.post(
        f"/transactions/{row_id}/mark-done", data={"settled_amount": "0.00"},
    )

    assert settled.status_code == 200, settled.get_data(as_text=True)
    row = _fresh(row_id)
    assert (row.status.is_settled, events_of(row)) == (True, ())
    assert _on_the_page(seed_user) == (Decimal("1000.00"), Decimal("-40.00"))


def test_a_matched_ones_page_does_not_offer_it(auth_client, seed_user, seed_periods_today):
    """The bank's line is named, and nothing of $0.00 is said: its amount box is turned off."""
    row_id = _ticked(seed_user, seed_periods_today)
    yesterday = display_today() - timedelta(days=1)

    assert _matched_note(_popover(auth_client, row_id)) == (
        f"Matched to the bank's {yesterday.month}/{yesterday.day} $40.00 line. To undo the "
        "payment, delete this, or change what is locked below, undo the match first."
    )


def test_a_later_day_he_gives_ends_the_tick_and_the_refusal(
    auth_client, seed_user, seed_periods_today,
):
    """Paid today, he says, so the balance of three days ago had not had it: $0.00 is saved then.

    Both typed in one Save are refused, since the payment is still ticked when it is asked.
    Its match is undone first: until then its day is the bank's (ruling#563).
    """
    row_id = _ticked(seed_user, seed_periods_today)
    _undo_its_match()
    before, today = events_of(_fresh(row_id)), display_today().isoformat()

    together = _saved_at(auth_client, row_id, "0.00", settled_on=today)

    assert (together.status_code, events_of(_fresh(row_id))) == (400, before)
    assert _saved_at(auth_client, row_id, "40.00", settled_on=today).status_code == 200
    assert payment_of(_fresh(row_id)).side.in_balance_id is None
    assert _saved_at(auth_client, row_id, "0.00").status_code == 200
    assert events_of(_fresh(row_id)) == EMPTY_TUPLE


class TestWhereTheUndoIsNotOpen:
    """The page draws no Undo button for these, so the refusal sends him to none.

    A repeating $10.00 rent, paid after its account opened, whose due day the opening is then
    moved to: unpaid again, no one could plan it (ruling R-PC97).
    """

    def _due_on_its_books(self, seed_user, seed_periods, pay):
        """The rent *pay* paid, then due on the day its account opens: ``(its id, that day)``."""
        account, row_id, due = _first_rent_row(seed_user, seed_periods)
        pay(account, _fresh(row_id), due)
        db.session.commit()
        _restate_directly(account, due)
        return row_id, due

    def _told(self, auth_client, row_id):
        """What a $0.00 is told, as he reads it, with nothing written and no Undo drawn."""
        before = events_of(_fresh(row_id))
        assert undo_button(_popover(auth_client, row_id)) is None, "precondition: it is not open"

        response = _saved_at(auth_client, row_id, "0.00")

        assert (response.status_code, events_of(_fresh(row_id))) == (400, before)
        return html_lib.unescape(response.get_data(as_text=True))

    def test_a_ticked_bill_names_the_delete_and_it_works(
        self, auth_client, seed_user, seed_periods,
    ):
        """400, why it cannot be undone, and the delete: pressed, no money is left."""
        def ticked_the_day_after(account, row, due):
            balance = append_balance_assertion(
                db.session, account, Decimal("-10.00"), settle_instant_on(due + timedelta(days=1)),
            )
            db.session.commit()
            assert in_balance(balance, row).side.in_balance_id == balance.id

        row_id, due = self._due_on_its_books(seed_user, seed_periods, ticked_the_day_after)

        assert (
            "Recurring rent is ticked in a balance you typed, so its amount cannot be $0.00. If "
            "no money moved, delete the item; if it did, type what it was. It cannot be undone "
            f'now. "Recurring rent" is due {due}, on or before Planned-rows account\'s books, '
            f"which open {due}, so it cannot be planned as unpaid."
        ) in self._told(auth_client, row_id)

        assert auth_client.delete(
            f"/transactions/{row_id}", query_string=dialog_delete_values(auth_client, row_id),
        ).status_code == 200
        assert (_fresh(row_id), all_events()) == (None, ())

    def test_a_bill_on_a_card_names_the_delete_too(self, auth_client, seed_user, seed_periods):
        """The refusal of a row put on a card is the same sentence in its own words."""
        card = add_card(seed_user)

        def on_the_card(_account, row, _due):
            transaction_service.mark_as_credit(row)
            assert payment_of(row).side.account_id == card.id

        row_id, _due = self._due_on_its_books(seed_user, seed_periods, on_the_card)

        assert (
            f"Recurring rent is on {card.name}, so its amount cannot be $0.00. If nothing went on "
            "the card, delete the item; if something did, type what it cost. It cannot be undone "
            'now. "Recurring rent" is due '
        ) in self._told(auth_client, row_id)

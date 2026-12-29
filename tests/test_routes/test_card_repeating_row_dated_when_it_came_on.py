"""
Shekel Budget App -- a repeating row is dated no earlier than the day it came onto the card

Plan step **credit_card:CC-6**, its task#4810 (finding#2970 and finding#2971;
**ruling#4836** and **ruling#4837**, over ruling#2965 and ruling#4598).  A bill set up on
the card, or moved onto it, was dated by its repeat alone: the paycheck's first day, or a
day of the month already past.  A true-up made since then holds a bill dated on or before
it (ruling#2926), so the card read too little and the payoff row paid nothing for it.
Each row now saves the day it came onto the card and is due the later of that day and its
repeat's.  Unchanged: off a card, an envelope, and the card's own worked-out payment.

**The failing control.**  Before this task each first row below was dated its repeat's day:
Jan 16 for every paycheck, and for the month the day typed.  Trued up to $0.00 on Jan 20,
Jan 30 then paid $0.00 and checking read $1,000.00, the figures the two findings state.

**The money unless a case says otherwise.**  The card closes on the 5th and falls due on
the 27th.  Paydays are Jan 2, Jan 16, Jan 30, Feb 13 and Feb 27, and the payoff row repeats
on each.  Checking opens at $1,000.00, a bill is $100.00, and the card is trued up to $0.00
on Jan 20.  Every save posts each control its form renders.  **A case's clock is its
fixture's**, asked for ahead of ``auth_client``, because a login followed by a travel back
answers 302; an edit on a later day is made under :func:`_later`, which signs in again.
"""

from contextlib import contextmanager
from datetime import date
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app import ref_cache
from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import recurrence_engine, transaction_service
from app.services.balance_at import BalanceContext
from app.services.generation_schedule import GenerationSchedule
from app.services.leftover_setting_service import AnswerSave, save_answer
from tests._card_payments import checking_and_card, payday_payoff, payment_price
from tests._card_terms import a_visa
from tests._seed_owner_fixtures import log_in_seed_user
from tests._statement_forms import form_fields
from tests._test_helpers import (
    create_account_of_type,
    create_savings_account,
    leftover_answer_for,
    month_brought_back,
    months_offered,
    restate_account_opening,
)
from tests._typed_balances import true_up_card
from tests.test_routes.test_card_row_with_no_date import _held_at

_JAN_16 = date(2026, 1, 16)
_JAN_18 = date(2026, 1, 18)
_JAN_20 = date(2026, 1, 20)
_JAN_22 = date(2026, 1, 22)
_JAN_24 = date(2026, 1, 24)
_JAN_25 = date(2026, 1, 25)
_JAN_28 = date(2026, 1, 28)
_JAN_29 = date(2026, 1, 29)
_JAN_30 = date(2026, 1, 30)
_FEB_3 = date(2026, 2, 3)
_FEB_13 = date(2026, 2, 13)
_FEB_18 = date(2026, 2, 18)

_EVERY_PAYCHECK = RecurrenceUnitEnum.PERIOD
_EVERY_MONTH = RecurrenceUnitEnum.MONTH
_EVERY_WEEK = RecurrenceUnitEnum.WEEK


@pytest.fixture(name="on_jan_22")
def _on_jan_22():
    """Today is Jan 22, inside Jan 16's paycheck and after the Jan 20 true-up."""
    with _held_at(_JAN_22):
        yield


@pytest.fixture(name="the_card")
def _the_card(request):
    """A card trued up to $0.00 on Jan 20, and its payoff row each payday.

    Returns:
        ``(card, payoff)``: the account and the payoff's definition.
    """
    request.getfixturevalue("on_jan_22")
    seed_user = request.getfixturevalue("seed_user")
    request.getfixturevalue("seed_periods")
    card = a_visa(seed_user)
    payoff = payday_payoff(seed_user, card)
    db.session.commit()
    true_up_card(card, "0.00", _JAN_20)
    return card, payoff


@contextmanager
def _later(client, day):
    """Hold both clocks at noon on *day*, *client* signed in again: its session has idled out."""
    with _held_at(day):
        log_in_seed_user(client)
        yield


def _post(client, page_url, door, **typed):
    """POST the form *page_url* renders to *door*, *typed* over what it renders.

    A value of ``None`` leaves the control out, as a browser does an unticked box.
    """
    page = client.get(page_url)
    assert page.status_code == 200, page.data[:400]
    payload = [
        pair for pair in form_fields(page.data.decode(), door) if pair[0] not in typed
    ]
    payload += [(name, value) for name, value in typed.items() if value is not None]
    return client.post(door, data=MultiDict(payload))


def _repeating(unit):
    """The cadence a create form posts once a browser has picked *unit*.

    ``interval_n`` is disabled until a cadence is picked; ``recurrence_form.js``
    enables it then, at its rendered 1.
    """
    return {
        "recurrence_unit": str(ref_cache.recurrence_unit_id(unit)), "interval_n": "1",
    }


def _set_up(client, seed_user, account, unit, **typed):
    """Make a $100.00 bill on *account* by the Recurring create form.

    "Starts on" is posted as rendered, which is today, unless *typed* says otherwise.
    """
    response = _post(
        client, "/templates/new", "/templates",
        name="Streaming", amount="100.00", account_id=str(account.id),
        category_id=str(seed_user["categories"]["Rent"].id),
        **{
            "leftover_answer_id": str(leftover_answer_for()),
            **_repeating(unit), **typed,
        },
    )
    assert response.status_code == 302, response.data[:600]
    return db.session.query(TransactionTemplate).filter_by(name="Streaming").one()


def _send(client, seed_user, account, unit=None, **typed):
    """Send $200.00 from checking to *account* by the transfer form, repeating by *unit*."""
    response = _post(
        client, "/transfers/new", "/transfers",
        name="Extra", amount="200.00",
        from_account_id=str(seed_user["account"].id), to_account_id=str(account.id),
        category_id=str(seed_user["categories"]["Rent"].id),
        **{**({} if unit is None else _repeating(unit)), **typed},
    )
    assert response.status_code == 302, response.data[:600]
    return db.session.query(TransferTemplate).filter_by(name="Extra").one()


def _edit(client, definition, **typed):
    """Save *definition*'s edit form with *typed* over it, and expect it saved."""
    door = (
        f"/transfers/{definition.id}" if isinstance(definition, TransferTemplate)
        else f"/templates/{definition.id}"
    )
    response = _post(client, f"{door}/edit", door, **typed)
    assert response.status_code == 302, response.data[:600]
    landed = client.get(response.headers["Location"]).data.decode()
    assert "cannot be saved" not in landed


def _popover(client, row):
    """Every control *row*'s popover renders, as a browser would post it."""
    page = client.get(f"/transactions/{row.id}/full-edit")
    assert page.status_code == 200
    return form_fields(
        page.data.decode(), f"/transactions/{row.id}", attribute="hx-patch",
    )


def _price_by_hand(client, row, price):
    """Type *price* over *row*'s own in its popover."""
    payload = [pair for pair in _popover(client, row) if pair[0] != "estimated_amount"]
    payload.append(("estimated_amount", price))
    response = client.patch(f"/transactions/{row.id}", data=MultiDict(payload))
    assert response.status_code == 200, response.data[:400]


def _apply(client, bill, decisions, **typed):
    """Save *typed* on *bill*, meet the conflict chooser, and Apply *decisions* on it."""
    asked = _post(client, f"/templates/{bill.id}/edit", f"/templates/{bill.id}", **typed)
    assert asked.status_code == 200
    for name in decisions:
        assert f'name="{name}"' in asked.data.decode()
    _edit(client, bill, **typed, conflict_apply="1", **decisions)


def _dates(definition):
    """``[(due, came onto the card)]`` for *definition*'s live rows, by occurrence."""
    db.session.expire_all()
    if isinstance(definition, TransferTemplate):
        rows = db.session.query(Transfer).filter_by(
            transfer_template_id=definition.id, is_deleted=False,
        ).order_by(Transfer.occurs_on)
    else:
        rows = db.session.query(Transaction).filter_by(
            template_id=definition.id, is_deleted=False,
        ).order_by(Transaction.occurs_on)
    return [(row.due_date, row.on_card_from) for row in rows]


def _first_row(definition):
    """The bill's earliest row, live or deleted, read fresh."""
    db.session.expire_all()
    return db.session.query(Transaction).filter_by(
        template_id=definition.id,
    ).order_by(Transaction.occurs_on).first()


class TestABillSetUpOnTheCard:
    """The Recurring create form, its account the card."""

    def test_left_at_today_it_is_dated_today_and_the_next_payday_pays_it(
        self, the_card, auth_client, seed_user,
    ):
        """Every paycheck, set up Jan 22: due Jan 22, and Jan 30 pays the $100.00.

        Checking: $1,000.00 - $100.00 on Jan 30 = $900.00, and the Jan 30 bill is paid
        on Feb 13: $800.00.
        """
        card, payoff = the_card
        bill = _set_up(auth_client, seed_user, card, _EVERY_PAYCHECK)

        assert _dates(bill)[:3] == [
            (_JAN_22, _JAN_22), (_JAN_30, _JAN_22), (_FEB_13, _JAN_22),
        ]
        assert checking_and_card(seed_user, card, _JAN_22, _JAN_29)[1] == Decimal("-100.00")
        assert payment_price(payoff, _JAN_30, _JAN_22) == Decimal("100.00")
        assert checking_and_card(seed_user, card, _JAN_22, _JAN_30)[0] == Decimal("900.00")
        assert checking_and_card(seed_user, card, _JAN_22, _FEB_13)[0] == Decimal("800.00")

    @pytest.mark.parametrize("unit", [_EVERY_PAYCHECK, _EVERY_MONTH])
    def test_a_day_typed_before_today_is_kept(
        self, the_card, auth_client, seed_user, unit,
    ):
        """"Starts on" Jan 18: due Jan 18, so the Jan 20 true-up holds it (ruling#4837).

        For every paycheck its repeat stores Jan 16, the payday, and the row is still
        dated the day typed.
        """
        card, payoff = the_card
        bill = _set_up(
            auth_client, seed_user, card, unit, starts_on=_JAN_18.isoformat(),
        )

        assert _dates(bill)[0] == (_JAN_18, _JAN_18)
        assert payment_price(payoff, _JAN_30, _JAN_22) == Decimal("0.00")
        assert checking_and_card(seed_user, card, _JAN_22, _JAN_30)[0] == Decimal("1000.00")

    def test_a_day_typed_ahead_is_kept(self, the_card, auth_client, seed_user):
        """"Starts on" Feb 3, in Jan 30's paycheck: the first row is due Feb 3."""
        card, _ = the_card
        bill = _set_up(
            auth_client, seed_user, card, _EVERY_PAYCHECK, starts_on=_FEB_3.isoformat(),
        )

        assert _dates(bill)[:2] == [(_FEB_3, _FEB_3), (_FEB_13, _FEB_3)]

    @pytest.mark.usefixtures("the_card")
    def test_on_checking_nothing_changes(self, auth_client, seed_user):
        """The same bill on checking is due on the payday and saves no day."""
        bill = _set_up(auth_client, seed_user, seed_user["account"], _EVERY_PAYCHECK)

        assert _dates(bill)[:2] == [(_JAN_16, None), (_JAN_30, None)]

    def test_an_envelope_on_the_card_keeps_its_payday(
        self, the_card, auth_client, seed_user,
    ):
        """No card counts an envelope from its date, so it saves no day either."""
        card, _ = the_card
        bill = _set_up(
            auth_client, seed_user, card, _EVERY_PAYCHECK,
            leftover_answer_id=leftover_answer_for(is_envelope=True),
        )

        assert _dates(bill)[:2] == [(_JAN_16, None), (_JAN_30, None)]

    def test_the_cards_own_payment_keeps_its_repeats_days(self, the_card):
        """The payoff row is dated each payday, Jan 16's included, and saves no day."""
        _, payoff = the_card

        assert _dates(payoff)[:3] == [
            (date(2026, 1, 2), None), (_JAN_16, None), (_JAN_30, None),
        ]


class TestALaterEditKeepsTheDay:
    """ruling#4836: "Later edits can't change it"."""

    @pytest.mark.parametrize("typed", [
        {"name": "Streaming HD"},
        {"amount": "120.00"},
        {"starts_on": _JAN_18.isoformat()},
    ], ids=["renamed", "repriced", "start retyped in the same paycheck"])
    def test_an_edit_on_jan_25_leaves_jan_22(
        self, the_card, auth_client, seed_user, typed,
    ):
        """The row set up Jan 22 is due Jan 22 after an edit three days later."""
        card, _ = the_card
        bill = _set_up(auth_client, seed_user, card, _EVERY_PAYCHECK)
        with _later(auth_client, _JAN_25):
            _edit(auth_client, bill, **typed)

        assert _dates(bill)[:2] == [(_JAN_22, _JAN_22), (_JAN_30, _JAN_22)]

    def test_a_row_an_edit_adds_comes_on_the_day_of_the_edit(
        self, the_card, auth_client, seed_user,
    ):
        """Monthly from Jan 18, made weekly from Jan 28, that day: Jan 28's row comes on then.

        The date is stated, since left alone the new schedule starts after January
        (**ruling#5684**).  Jan 18's row keeps Jan 18, and Feb 4's, a week on, is due its
        own day.
        """
        card, _ = the_card
        bill = _set_up(
            auth_client, seed_user, card, _EVERY_MONTH, starts_on=_JAN_18.isoformat(),
        )
        with _later(auth_client, _JAN_28):
            _edit(
                auth_client, bill, starts_on=_JAN_28.isoformat(), **_repeating(_EVERY_WEEK),
            )

        assert _dates(bill)[:3] == [
            (_JAN_18, _JAN_18), (_JAN_28, _JAN_28), (date(2026, 2, 4), _JAN_28),
        ]

    def test_a_past_date_typed_before_the_first_row_states_its_day_alone(
        self, the_card, auth_client, seed_user,
    ):
        """Monthly from Feb 3, its next due date typed as Jan 18 on Jan 25: due Feb 18.

        No bill was owed in January, an edit adds none (ruling#5682) and none moves to a day
        already past (ruling#5204), so Jan 18 says the 18th: February's moves there.
        """
        card, _ = the_card
        bill = _set_up(
            auth_client, seed_user, card, _EVERY_MONTH, starts_on=_FEB_3.isoformat(),
        )
        with _later(auth_client, _JAN_25):
            _edit(auth_client, bill, starts_on=_JAN_18.isoformat())

        assert _dates(bill)[:2] == [(_FEB_18, _FEB_3), (date(2026, 3, 18), _FEB_3)]

    def test_a_row_an_edit_to_a_past_day_adds_comes_on_the_day_of_the_edit(
        self, the_card, auth_client, seed_user,
    ):
        """Monthly from Jan 22, Jan 10 typed on Jan 25: "the 10th", which adds May's.

        The 22nd reached Apr 22 in the saved paychecks and the 10th reaches May 10.  A past
        date says which day of the month (ruling#5860), not when a charge came onto the
        card: May's comes on Jan 25, the day it was added.
        """
        card, _ = the_card
        bill = _set_up(auth_client, seed_user, card, _EVERY_MONTH)
        assert len(_dates(bill)) == 4
        with _later(auth_client, _JAN_25):
            _edit(auth_client, bill, starts_on="2026-01-10")

        assert _dates(bill) == [
            (_JAN_22, _JAN_22), (date(2026, 2, 10), _JAN_22), (date(2026, 3, 10), _JAN_22),
            (date(2026, 4, 10), _JAN_22), (date(2026, 5, 10), _JAN_25),
        ]

    def test_a_next_due_date_before_the_day_it_was_to_come_on_is_kept(
        self, the_card, auth_client, seed_user,
    ):
        """Set up to start Feb 3, typed Jan 28 on Jan 25: due Jan 28, on the card from then.

        The day saved was Feb 3, still ahead, so the row read Feb 3 whatever earlier day
        was typed and Jan 30's payment left it out: $0.00 where the card owes $100.00.
        """
        card, payoff = the_card
        bill = _set_up(
            auth_client, seed_user, card, _EVERY_MONTH, starts_on=_FEB_3.isoformat(),
        )
        with _later(auth_client, _JAN_25):
            _edit(auth_client, bill, starts_on=_JAN_28.isoformat())

        assert _dates(bill)[:2] == [(_JAN_28, _JAN_28), (date(2026, 2, 28), _FEB_3)]
        assert payment_price(payoff, _JAN_30, _JAN_25) == Decimal("100.00")

    def test_the_day_it_came_on_is_no_move_so_a_handed_back_row_is_not_held(
        self, the_card, auth_client, seed_user,
    ):
        """Priced $150.00 by hand, the bill re-priced, "use": the row follows its bill again.

        Its popover offers no date box, and Jan 25's re-price leaves it due Jan 22.  Read
        against the repeat's Jan 16 alone it would pass for a row moved on the card, which
        ruling#2991 keeps held and opens the box of.
        """
        card, _ = the_card
        bill = _set_up(auth_client, seed_user, card, _EVERY_PAYCHECK)
        row = _first_row(bill)
        assert "due_date" not in dict(_popover(auth_client, row))
        _price_by_hand(auth_client, row, "150.00")

        with _later(auth_client, _JAN_25):
            _apply(
                auth_client, bill, {f"conflict_decision_{row.id}": "use"}, amount="120.00",
            )

        row = _first_row(bill)
        assert row.is_override is False
        assert (row.due_date, row.on_card_from) == (_JAN_22, _JAN_22)


class TestABillMovedOntoTheCard:
    """The bill's edit form, its account changed to the card (finding#2971)."""

    def test_it_takes_today_and_the_next_payday_pays_it(
        self, the_card, auth_client, seed_user,
    ):
        """Due Jan 16 on checking, moved Jan 22: due Jan 22, and Jan 30 pays $100.00.

        A rename on Jan 25 leaves it there.
        """
        card, payoff = the_card
        bill = _set_up(auth_client, seed_user, seed_user["account"], _EVERY_PAYCHECK)
        assert _dates(bill)[0] == (_JAN_16, None)

        _edit(auth_client, bill, account_id=str(card.id))

        assert _dates(bill)[:2] == [(_JAN_22, _JAN_22), (_JAN_30, _JAN_22)]
        assert payment_price(payoff, _JAN_30, _JAN_22) == Decimal("100.00")
        assert checking_and_card(seed_user, card, _JAN_22, _JAN_30)[0] == Decimal("900.00")
        with _later(auth_client, _JAN_25):
            _edit(auth_client, bill, name="Streaming HD")
        assert _dates(bill)[0] == (_JAN_22, _JAN_22)

    def test_moved_to_a_second_card_it_takes_the_day_of_that_move(
        self, the_card, auth_client, seed_user,
    ):
        """On the Visa since Jan 22 and moved to the Amex on Jan 25: due Jan 25 there.

        The Amex is trued up to $0.00 on Jan 24.  Dated the Visa's Jan 22, that true-up
        would hold the bill and the Amex would read $0.00 on Jan 25; it owes $100.00.
        """
        card, _ = the_card
        amex = create_account_of_type(
            seed_user, db.session, "Credit Card", "Amex", anchor_balance=Decimal("0.00"),
        )
        db.session.commit()
        bill = _set_up(auth_client, seed_user, card, _EVERY_PAYCHECK)
        true_up_card(amex, "0.00", _JAN_24)

        with _later(auth_client, _JAN_25):
            _edit(auth_client, bill, account_id=str(amex.id))

        assert _dates(bill)[:2] == [(_JAN_25, _JAN_25), (_JAN_30, _JAN_25)]
        assert checking_and_card(seed_user, amex, _JAN_25, _JAN_25)[1] == Decimal("-100.00")

    def test_moved_back_off_it_takes_its_repeats_day(
        self, the_card, auth_client, seed_user,
    ):
        """Back on checking its row is due Jan 16 again, and on again Jan 25 it is Jan 25."""
        card, _ = the_card
        bill = _set_up(auth_client, seed_user, card, _EVERY_PAYCHECK)
        _edit(auth_client, bill, account_id=str(seed_user["account"].id))
        assert _dates(bill)[:2] == [(_JAN_16, None), (_JAN_30, None)]

        with _later(auth_client, _JAN_25):
            _edit(auth_client, bill, account_id=str(card.id))
        assert _dates(bill)[0] == (_JAN_25, _JAN_25)

    def test_an_envelope_made_a_bill_is_dated_that_day(
        self, the_card, auth_client, seed_user,
    ):
        """On the card all along, but counted from its date only from Jan 25 on."""
        card, _ = the_card
        bill = _set_up(
            auth_client, seed_user, card, _EVERY_PAYCHECK,
            leftover_answer_id=leftover_answer_for(is_envelope=True),
        )
        with _later(auth_client, _JAN_25):
            _edit(auth_client, bill, leftover_answer_id=leftover_answer_for())

        assert _dates(bill)[:2] == [(_JAN_25, _JAN_25), (_JAN_30, _JAN_25)]

    def test_a_row_changed_by_hand_takes_today_when_he_moves_it(
        self, the_card, auth_client, seed_user,
    ):
        """Priced $150.00 by hand, then "Move to Visa": due Jan 22, still $150.00.

        Jan 30 pays the $150.00.  No later pass dates a row he holds, so the move does.
        """
        card, payoff = the_card
        bill = _set_up(auth_client, seed_user, seed_user["account"], _EVERY_PAYCHECK)
        row = _first_row(bill)
        _price_by_hand(auth_client, row, "150.00")

        _apply(
            auth_client, bill, {f"conflict_account_{row.id}": "use"},
            account_id=str(card.id),
        )

        row = _first_row(bill)
        assert (row.due_date, row.on_card_from) == (_JAN_22, _JAN_22)
        assert row.is_override is True
        assert payment_price(payoff, _JAN_30, _JAN_22) == Decimal("150.00")

    def test_a_row_he_keeps_on_checking_keeps_its_date(
        self, the_card, auth_client, seed_user,
    ):
        """"Keep on Checking": still due Jan 16 there, and it saves no day."""
        card, _ = the_card
        bill = _set_up(auth_client, seed_user, seed_user["account"], _EVERY_PAYCHECK)
        row = _first_row(bill)
        _price_by_hand(auth_client, row, "150.00")

        _apply(
            auth_client, bill, {f"conflict_account_{row.id}": "keep"},
            account_id=str(card.id),
        )

        row = _first_row(bill)
        assert row.account_id == seed_user["account"].id
        assert (row.due_date, row.on_card_from) == (_JAN_16, None)

    def test_a_deleted_row_brought_back_after_it_takes_today(
        self, the_card, auth_client, seed_user,
    ):
        """Deleted on checking, the bill moved to the card and re-priced, and then back."""
        card, _ = the_card
        bill = _set_up(auth_client, seed_user, seed_user["account"], _EVERY_PAYCHECK)
        row = _first_row(bill)
        transaction_service.delete_transaction(row, seed_user["user"].id)
        db.session.commit()

        _edit(auth_client, bill, account_id=str(card.id), amount="120.00")
        (back,) = months_offered(bill)
        month_brought_back(bill, back)

        row = _first_row(bill)
        assert row.occurs_on == back
        assert row.account_id == card.id
        assert (row.due_date, row.on_card_from) == (_JAN_22, _JAN_22)

    def test_a_held_row_is_asked_the_books_of_the_day_the_move_gives_it(
        self, the_card, auth_client, seed_user, seed_periods,
    ):
        """A second card opens its books Jan 25; on Jan 28 the page offers the move.

        The bill starts Feb 13.  On the first card its Feb 13 row is moved to Jan 16's
        paycheck, which dates it Jan 22, and it goes back to checking on that day.  Moved to
        the second card on Jan 28 it is due Jan 28, after the books open: on Jan 22, which
        they hold, the page would say the move cannot be made.
        """
        card, _ = the_card
        bill = _set_up(
            auth_client, seed_user, card, _EVERY_PAYCHECK, starts_on=_FEB_13.isoformat(),
        )
        row = _first_row(bill)
        moved = [pair for pair in _popover(auth_client, row) if pair[0] != "pay_period_id"]
        moved.append(("pay_period_id", str(seed_periods[1].id)))
        assert auth_client.patch(
            f"/transactions/{row.id}", data=MultiDict(moved),
        ).status_code == 200
        checking = {"account_id": str(seed_user["account"].id)}
        _apply(auth_client, bill, {f"conflict_account_{row.id}": "use"}, **checking)
        assert (_first_row(bill).due_date, _first_row(bill).on_card_from) == (_JAN_22, None)

        with _later(auth_client, _JAN_28):
            second = create_account_of_type(
                seed_user, db.session, "Credit Card", "Amex",
                anchor_balance=Decimal("0.00"), observed_on=_JAN_25,
            )
            restate_account_opening(db.session, second, _JAN_25)
            db.session.commit()
            _apply(
                auth_client, bill, {f"conflict_account_{row.id}": "use"},
                account_id=str(second.id),
            )

        row = _first_row(bill)
        assert row.account_id == second.id
        assert (row.due_date, row.on_card_from) == (_JAN_28, _JAN_28)


class TestAnItemThatIsBothInTurn:
    """An envelope in one paycheck and a bill in the next, on the card (step#6530)."""

    @pytest.mark.parametrize("was_envelope, expected", [
        # Jan 16's stays the envelope it was, on its rule's day and with no day it came
        # on.  From Jan 30 it is a bill, which the card counts from its date: it came
        # on the day of the save, Jan 25.
        (True, [(_JAN_16, None), (_JAN_30, _JAN_25), (_FEB_13, _JAN_25)]),
        # And the other way: Jan 16's stays the bill set up on Jan 22, and from Jan 30
        # its rows are envelopes.
        (False, [(_JAN_22, _JAN_22), (_JAN_30, None), (_FEB_13, None)]),
    ])
    def test_each_row_is_dated_as_what_it_is_in_its_own_paycheck(  # pylint: disable=too-many-arguments
        self, the_card, auth_client, seed_user, seed_periods, *, was_envelope, expected,
    ):
        """Set up on Jan 22, changed on Jan 25 starting with Jan 30's paycheck.

        Pylint: ``too-many-arguments`` (7/5) -- the fixtures the case needs and the two values
        its table gives each arm.
        """
        card, _ = the_card
        item = _set_up(
            auth_client, seed_user, card, _EVERY_PAYCHECK,
            leftover_answer_id=leftover_answer_for(is_envelope=was_envelope),
        )

        with _later(auth_client, _JAN_25):
            _edit(
                auth_client, item,
                leftover_answer_id=leftover_answer_for(is_envelope=not was_envelope),
                leftover_start_period_id=seed_periods[2].id,
            )

        assert _dates(item)[:3] == expected

    @pytest.mark.parametrize("was_envelope, expected", [
        (True, [(_JAN_16, None), (_JAN_30, _JAN_25)]),
        # Filled late, the bill of Jan 16 is due on its rule's day, not on Jan 25.
        (False, [(_JAN_16, _JAN_16), (_JAN_30, None)]),
    ])
    def test_a_row_a_pass_adds_is_dated_the_same_way(  # pylint: disable=too-many-arguments
        self, the_card, auth_client, seed_user, seed_periods, *, was_envelope, expected,
    ):
        """Both paychecks' rows gone and filled again on Jan 25, by a pass that is no save.

        Pylint: ``too-many-arguments`` (7/5) -- the fixtures the case needs and the two values
        its table gives each arm.
        """
        card, _ = the_card
        item = _set_up(
            auth_client, seed_user, card, _EVERY_PAYCHECK,
            leftover_answer_id=leftover_answer_for(is_envelope=was_envelope),
        )
        save_answer(item, AnswerSave(
            answer_id=leftover_answer_for(is_envelope=not was_envelope),
            type_id=item.transaction_type_id, payday=_JAN_30,
        ))
        gone = (seed_periods[1].id, seed_periods[2].id)
        db.session.query(Transaction).filter(
            Transaction.template_id == item.id, Transaction.pay_period_id.in_(gone),
        ).delete(synchronize_session=False)
        db.session.commit()

        with _held_at(_JAN_25):
            filled = recurrence_engine.generate_for_template(
                item,
                GenerationSchedule.for_period_ids(
                    BalanceContext.build(item.user_id), gone,
                ),
                seed_user["scenario"].id,
            )
            db.session.commit()

        assert [(row.due_date, row.on_card_from) for row in filled] == expected

    @pytest.mark.parametrize("was_envelope, moved", [
        # Jan 28's is an envelope in Jan 16's paycheck and a bill in Jan 30's: it comes
        # onto the card the day of the edit that takes it there.
        (True, (_JAN_30, _JAN_25)),
        # And the other way: a bill on the card since Jan 22, an envelope where it goes.
        (False, (_JAN_30, None)),
    ])
    def test_a_row_a_new_date_moves_is_dated_as_what_it_is_where_it_goes(
        self, the_card, auth_client, seed_user, *, was_envelope, moved,
    ):
        """Monthly, due Jan 28, and changed from Jan 30's paycheck: "Next due" Jan 30."""
        card, _ = the_card
        item = _set_up(
            auth_client, seed_user, card, _EVERY_MONTH, starts_on=_JAN_28.isoformat(),
            leftover_answer_id=leftover_answer_for(is_envelope=was_envelope),
        )
        save_answer(item, AnswerSave(
            answer_id=leftover_answer_for(is_envelope=not was_envelope),
            type_id=item.transaction_type_id, payday=_JAN_30,
        ))
        db.session.commit()

        with _later(auth_client, _JAN_25):
            _edit(auth_client, item, starts_on=_JAN_30.isoformat())

        assert _dates(item)[0] == moved


class TestAStandingTransferIntoTheCard:
    """The transfer form, its destination the card: the same rule (ruling#4836)."""

    def test_set_up_on_jan_22_it_is_dated_and_lowers_the_card_from_then(
        self, the_card, auth_client, seed_user,
    ):
        """$800.00 owed on Jan 21 and $200.00 sent: $600.00 owed from Jan 22.

        Dated Jan 16 the true-up held it and the card read $800.00 until Jan 30.
        """
        card, _ = the_card
        true_up_card(card, "800.00", date(2026, 1, 21))
        extra = _send(auth_client, seed_user, card, _EVERY_PAYCHECK)

        assert _dates(extra)[:2] == [(_JAN_22, _JAN_22), (_JAN_30, _JAN_22)]
        assert checking_and_card(seed_user, card, _JAN_22, _JAN_29)[1] == Decimal("-600.00")

    def test_a_typed_start_is_kept_and_a_rename_leaves_it(
        self, the_card, auth_client, seed_user,
    ):
        """"Starts on" Jan 18: due Jan 18, and still Jan 18 after a Jan 25 rename."""
        card, _ = the_card
        extra = _send(
            auth_client, seed_user, card, _EVERY_PAYCHECK, starts_on=_JAN_18.isoformat(),
        )
        assert _dates(extra)[0] == (_JAN_18, _JAN_18)

        with _later(auth_client, _JAN_25):
            _edit(auth_client, extra, name="Extra to the Visa")
        assert _dates(extra)[:2] == [(_JAN_18, _JAN_18), (_JAN_30, _JAN_18)]

    def test_a_past_date_typed_before_the_first_row_states_its_day_alone(
        self, the_card, auth_client, seed_user,
    ):
        """Monthly from Feb 3, its next due date typed as Jan 18 on Jan 25: due Feb 18.

        No bill was owed in January, an edit adds none (ruling#5682) and none moves to a day
        already past (ruling#5204), so Jan 18 says the 18th: February's moves there.
        """
        card, _ = the_card
        extra = _send(
            auth_client, seed_user, card, _EVERY_MONTH, starts_on=_FEB_3.isoformat(),
        )
        with _later(auth_client, _JAN_25):
            _edit(auth_client, extra, starts_on=_JAN_18.isoformat())

        assert _dates(extra)[:2] == [(_FEB_18, _FEB_3), (date(2026, 3, 18), _FEB_3)]

    def test_sent_to_the_card_by_an_edit_it_takes_that_day_and_loses_it_after(
        self, the_card, auth_client, seed_user,
    ):
        """Into savings it is due Jan 16; into the card Jan 25; back in savings Jan 16."""
        card, _ = the_card
        savings = self._savings(seed_user)
        extra = _send(auth_client, seed_user, savings, _EVERY_PAYCHECK)
        assert _dates(extra)[0] == (_JAN_16, None)

        with _later(auth_client, _JAN_25):
            _edit(auth_client, extra, to_account_id=str(card.id))
            assert _dates(extra)[:2] == [(_JAN_25, _JAN_25), (_JAN_30, _JAN_25)]
            _edit(auth_client, extra, to_account_id=str(savings.id))
        assert _dates(extra)[:2] == [(_JAN_16, None), (_JAN_30, None)]

    def test_a_one_time_transfer_sent_to_the_card_takes_that_day(
        self, the_card, auth_client, seed_user, seed_periods,
    ):
        """Once, in Jan 16's paycheck, into savings: edited into the card it is due Jan 22."""
        card, _ = the_card
        once = _send(
            auth_client, seed_user, self._savings(seed_user),
            start_period_id=str(seed_periods[1].id),
        )
        assert _dates(once) == [(_JAN_16, None)]

        _edit(auth_client, once, to_account_id=str(card.id))
        assert _dates(once) == [(_JAN_22, _JAN_22)]
        with _later(auth_client, _JAN_25):
            _edit(auth_client, once, name="Once to the Visa")
        assert _dates(once) == [(_JAN_22, _JAN_22)]

    @staticmethod
    def _savings(seed_user):
        """A savings account whose books open before every row here, committed."""
        savings = create_savings_account(
            seed_user, db.session, "Savings", Decimal("500.00"),
            observed_on=date(2026, 1, 2),
        )
        db.session.commit()
        return savings


class TestAPaycheckTheScheduleGains:
    """A pass that fills a paycheck for a bill already on the card."""

    def test_a_paycheck_recorded_late_is_not_dated_late(
        self, the_card, auth_client, seed_user, seed_periods,
    ):
        """Jan 16's paycheck filled on Jan 25 for a bill on the card since Jan 2: Jan 16.

        Feb 13's, ahead, is due on its payday.
        """
        card, _ = the_card
        bill = _set_up(
            auth_client, seed_user, card, _EVERY_PAYCHECK,
            starts_on=date(2026, 1, 2).isoformat(),
        )
        late = (seed_periods[1].id, seed_periods[3].id)
        db.session.query(Transaction).filter(
            Transaction.template_id == bill.id, Transaction.pay_period_id.in_(late),
        ).delete(synchronize_session=False)
        db.session.commit()

        with _held_at(_JAN_25):
            filled = recurrence_engine.generate_for_template(
                bill,
                GenerationSchedule.for_period_ids(
                    BalanceContext.build(bill.user_id), late,
                ),
                seed_user["scenario"].id,
            )
            db.session.commit()

        assert [(row.due_date, row.on_card_from) for row in filled] == [
            (_JAN_16, _JAN_16), (_FEB_13, _JAN_25),
        ]
